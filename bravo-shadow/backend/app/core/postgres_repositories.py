from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi import HTTPException

from app.core.postgres import PostgresUnitOfWork
from app.modules.financeiro.schemas import FinanceiroTitulo
from app.modules.plano_contas.schemas import PlanoConta


class _PostgresRepository:
    """Base DB-API: uma transação curta por operação, sem fallback em memória."""

    def __init__(self, connection_factory: Callable[[], Any]) -> None:
        self._connection_factory = connection_factory

    def _query(self, sql: str, params: tuple[Any, ...] = (), *, fetch: str = "none"):
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("A conexão PostgreSQL não foi aberta.")
            cursor = connection.cursor()
            try:
                cursor.execute(sql, params)
                if fetch == "all":
                    return cursor.fetchall()
                if fetch == "one":
                    return cursor.fetchone()
                return cursor.rowcount
            finally:
                cursor.close()

    def _replace_if_version(
        self,
        *,
        table: str,
        assignments: str,
        values: tuple[Any, ...],
        item_id: str,
        expected_version: int,
        missing_detail: str,
        conflict_detail: str,
    ) -> int:
        """Atualiza somente a versão lida; distingue 404 de conflito em uma transação."""
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("A conexão PostgreSQL não foi aberta.")
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"UPDATE {table} SET {assignments}, updated_at = now(), "
                    "version = version + 1 WHERE id = %s AND version = %s",
                    (*values, item_id, expected_version),
                )
                if cursor.rowcount == 1:
                    return expected_version + 1
                cursor.execute(f"SELECT version FROM {table} WHERE id = %s", (item_id,))
                existing = cursor.fetchone()
                if existing is None:
                    raise HTTPException(status_code=404, detail=missing_detail)
                raise HTTPException(status_code=409, detail=conflict_detail)
            finally:
                cursor.close()

    @staticmethod
    def _sqlstate(error: Exception) -> str | None:
        return getattr(error, "sqlstate", None) or getattr(error, "pgcode", None)


class PostgresPlanoContasRepository(_PostgresRepository):
    """Adaptador PostgreSQL para Plano de Contas; requer schema bravo_shadow."""

    _columns = "id, codigo, nome, tipo, version"
    _table = "bravo_shadow.plano_contas"

    @staticmethod
    def _entity(row) -> PlanoConta | None:
        return PlanoConta(id=row[0], codigo=row[1], nome=row[2], tipo=row[3], version=row[4], inativo=row[5]) if row else None

    def list(self) -> list[PlanoConta]:
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY codigo",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> PlanoConta | None:
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: PlanoConta) -> None:
        try:
            self._query(
                f"INSERT INTO {self._table} (id, codigo, nome, tipo) VALUES (%s, %s, %s, %s)",
                (item_id, item.codigo, item.nome, item.tipo),
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23505":
                raise HTTPException(status_code=409, detail="Registro já existente.") from exc
            raise

    def add_audited(self, item: PlanoConta, event: Any, audit_sink: Any) -> None:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            business_inserted = False
            try:
                cursor.execute(
                    f"INSERT INTO {self._table} (id, codigo, nome, tipo) VALUES (%s, %s, %s, %s)",
                    (item.id, item.codigo, item.nome, item.tipo),
                )
                business_inserted = True
                append(connection, event)
            except BaseException as exc:
                try:
                    cursor.close()
                except BaseException as close_error:
                    add_note = getattr(exc, "add_note", None)
                    if callable(add_note):
                        add_note(f"Falha secundária ao fechar cursor: {type(close_error).__name__}.")
                if not business_inserted and self._sqlstate(exc) == "23505":
                    raise HTTPException(status_code=409, detail="Já existe uma conta com este código.") from exc
                raise
            else:
                cursor.close()

    def replace_if_version_audited(
        self, item: PlanoConta, expected_version: int, event: Any, audit_sink: Any
    ) -> int:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            business_updated = False
            try:
                cursor.execute(
                    f"UPDATE {self._table} SET codigo = %s, nome = %s, tipo = %s, "
                    "updated_at = now(), version = version + 1 WHERE id = %s AND version = %s AND excluido_em IS NULL",
                    (item.codigo, item.nome, item.tipo, item.id, expected_version),
                )
                business_updated = cursor.rowcount == 1
                if not business_updated:
                    cursor.execute(f"SELECT version FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item.id,))
                    existing = cursor.fetchone()
                    if existing is None:
                        raise HTTPException(status_code=404, detail="Conta não encontrada.")
                    raise HTTPException(
                        status_code=409,
                        detail="A conta foi alterada por outra operação. Recarregue os dados antes de tentar novamente.",
                    )
                append(connection, event)
            except BaseException as exc:
                try:
                    cursor.close()
                except BaseException as close_error:
                    add_note = getattr(exc, "add_note", None)
                    if callable(add_note):
                        add_note(f"Falha secundária ao fechar cursor: {type(close_error).__name__}.")
                if not business_updated and self._sqlstate(exc) == "23505":
                    raise HTTPException(status_code=409, detail="Já existe uma conta com este código.") from exc
                raise
            else:
                cursor.close()
        return expected_version + 1

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            business_deleted = False
            try:
                cursor.execute(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
                business_deleted = cursor.rowcount == 1
                if not business_deleted:
                    raise HTTPException(status_code=404, detail="Conta não encontrada.")
                append(connection, event)
            except BaseException as exc:
                try:
                    cursor.close()
                except BaseException as close_error:
                    add_note = getattr(exc, "add_note", None)
                    if callable(add_note):
                        add_note(f"Falha secundária ao fechar cursor: {type(close_error).__name__}.")
                if not business_deleted and self._sqlstate(exc) == "23503":
                    raise HTTPException(
                        status_code=409,
                        detail="Esta conta possui lançamentos financeiros vinculados e não pode ser excluída.",
                    ) from exc
                raise
            else:
                cursor.close()

    def replace(self, item_id: str, item: PlanoConta) -> None:
        try:
            changed = self._query(
                f"UPDATE {self._table} SET codigo = %s, nome = %s, tipo = %s, "
                "updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
                (item.codigo, item.nome, item.tipo, item_id),
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23505":
                raise HTTPException(status_code=409, detail="Registro já existente.") from exc
            raise
        if not changed:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")

    def replace_if_version(self, item_id: str, item: PlanoConta, expected_version: int) -> int:
        try:
            return self._replace_if_version(
                table=self._table,
                assignments="codigo = %s, nome = %s, tipo = %s",
                values=(item.codigo, item.nome, item.tipo),
                item_id=item_id,
                expected_version=expected_version,
                missing_detail="Conta não encontrada.",
                conflict_detail="A conta foi alterada por outra operação. Recarregue os dados antes de tentar novamente.",
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23505":
                raise HTTPException(status_code=409, detail="Registro já existente.") from exc
            raise

    def delete(self, item_id: str) -> None:
        try:
            changed = self._query(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
        except Exception as exc:
            if self._sqlstate(exc) == "23503":
                raise HTTPException(
                    status_code=409,
                    detail="Esta conta possui lançamentos financeiros vinculados e não pode ser excluída.",
                ) from exc
            raise
        if not changed:
            raise HTTPException(status_code=404, detail="Conta não encontrada.")


class PostgresFinanceiroRepository(_PostgresRepository):
    """Adaptador PostgreSQL para títulos financeiros; valores permanecem Decimal."""

    _columns = "id, tipo, plano_conta_id, historico, valor, version, competencia, vencimento, liquidacao, situacao"
    supports_financeiro_metadata = True
    _table = "bravo_shadow.financeiro"

    @staticmethod
    def _entity(row) -> FinanceiroTitulo | None:
        if not row:
            return None
        return FinanceiroTitulo(
            id=row[0],
            tipo=row[1],
            planoContaId=row[2] or "",
            historico=row[3],
            valor=Decimal(row[4]),
            version=row[5],
            competencia=row[6], vencimento=row[7],
            liquidacao=row[8], situacao=row[9],
        )

    def list(self) -> list[FinanceiroTitulo]:
        rows = self._query(
            f"SELECT {self._columns} FROM {self._table} ORDER BY created_at, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> FinanceiroTitulo | None:
        return self._entity(self._query(
            f"SELECT {self._columns} FROM {self._table} WHERE id = %s",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: FinanceiroTitulo) -> None:
        try:
            self._query(
                f"INSERT INTO {self._table} (id, tipo, plano_conta_id, historico, valor, competencia, vencimento, liquidacao, situacao) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (item_id, item.tipo, item.planoContaId or None, item.historico, item.valor, item.competencia, item.vencimento, item.liquidacao, item.situacao),
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23503":
                raise HTTPException(
                    status_code=409,
                    detail="A conta do Plano de Contas informada não existe.",
                ) from exc
            raise

    def replace(self, item_id: str, item: FinanceiroTitulo) -> None:
        try:
            changed = self._query(
                f"UPDATE {self._table} SET tipo = %s, plano_conta_id = %s, "
                "historico = %s, valor = %s, competencia = %s, vencimento = %s, liquidacao = %s, situacao = %s, updated_at = now(), version = version + 1 "
                "WHERE id = %s",
                (item.tipo, item.planoContaId or None, item.historico, item.valor, item.competencia, item.vencimento, item.liquidacao, item.situacao, item_id),
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23503":
                raise HTTPException(
                    status_code=409,
                    detail="A conta do Plano de Contas informada não existe.",
                ) from exc
            raise
        if not changed:
            raise HTTPException(status_code=404, detail="Título não encontrado.")

    def replace_if_version(self, item_id: str, item: FinanceiroTitulo, expected_version: int) -> int:
        try:
            return self._replace_if_version(
                table=self._table,
                assignments="tipo = %s, plano_conta_id = %s, historico = %s, valor = %s, competencia = %s, vencimento = %s, liquidacao = %s, situacao = %s",
                values=(item.tipo, item.planoContaId or None, item.historico, item.valor, item.competencia, item.vencimento, item.liquidacao, item.situacao),
                item_id=item_id,
                expected_version=expected_version,
                missing_detail="Título não encontrado.",
                conflict_detail="O título foi alterado por outra operação. Recarregue os dados antes de tentar novamente.",
            )
        except Exception as exc:
            if self._sqlstate(exc) == "23503":
                raise HTTPException(
                    status_code=409,
                    detail="A conta do Plano de Contas informada não existe.",
                ) from exc
            raise

    def delete(self, item_id: str) -> None:
        changed = self._query(f"DELETE FROM {self._table} WHERE id = %s", (item_id,))
        if not changed:
            raise HTTPException(status_code=404, detail="Título não encontrado.")

    def has_plan_account_reference(self, account_id: str) -> bool:
        row = self._query(
            f"SELECT 1 FROM {self._table} WHERE plano_conta_id = %s LIMIT 1",
            (account_id,), fetch="one",
        )
        return row is not None


    def add_audited(self, item: FinanceiroTitulo, event: Any, audit_sink: Any) -> None:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            inserted = False
            try:
                cursor.execute(
                    f"INSERT INTO {self._table} (id, tipo, plano_conta_id, historico, valor, competencia, vencimento, liquidacao, situacao) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (item.id, item.tipo, item.planoContaId or None, item.historico, item.valor, item.competencia, item.vencimento, item.liquidacao, item.situacao),
                )
                inserted = True
                append(connection, event)
            except BaseException as exc:
                try:
                    cursor.close()
                except BaseException:
                    pass
                if not inserted and self._sqlstate(exc) == "23503":
                    raise HTTPException(status_code=409, detail="A conta do Plano de Contas informada não existe.") from exc
                if not inserted and self._sqlstate(exc) == "23505":
                    raise HTTPException(status_code=409, detail="Registro financeiro já existente.") from exc
                raise
            else:
                cursor.close()

    def replace_if_version_audited(self, item: FinanceiroTitulo, expected_version: int, event: Any, audit_sink: Any) -> int:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            updated = False
            try:
                cursor.execute(
                    f"UPDATE {self._table} SET tipo = %s, plano_conta_id = %s, historico = %s, valor = %s, competencia = %s, vencimento = %s, liquidacao = %s, situacao = %s, updated_at = now(), version = version + 1 WHERE id = %s AND version = %s",
                    (item.tipo, item.planoContaId or None, item.historico, item.valor, item.competencia, item.vencimento, item.liquidacao, item.situacao, item.id, expected_version),
                )
                updated = cursor.rowcount == 1
                if not updated:
                    cursor.execute(f"SELECT version FROM {self._table} WHERE id = %s", (item.id,))
                    if cursor.fetchone() is None:
                        raise HTTPException(status_code=404, detail="Título não encontrado.")
                    raise HTTPException(status_code=409, detail="O título foi alterado por outra operação. Recarregue os dados antes de tentar novamente.")
                append(connection, event)
            except BaseException as exc:
                try:
                    cursor.close()
                except BaseException:
                    pass
                if not updated and self._sqlstate(exc) == "23503":
                    raise HTTPException(status_code=409, detail="A conta selecionada não está disponível para este lançamento.") from exc
                raise
            else:
                cursor.close()
        return expected_version + 1

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(f"DELETE FROM {self._table} WHERE id = %s", (item_id,))
                if cursor.rowcount != 1:
                    raise HTTPException(status_code=404, detail="Título não encontrado.")
                append(connection, event)
            except BaseException:
                try:
                    cursor.close()
                except BaseException:
                    pass
                raise
            else:
                cursor.close()


class PostgresFormasMonetariasRepository(_PostgresRepository):
    """Adaptador PostgreSQL para formas monetárias; mantém o contrato legado."""

    _table = "bravo_shadow.formas_monetarias"
    _columns = "id, nome, multa_pct"

    @staticmethod
    def _entity(row):
        from app.modules.formas_monetarias.schemas import FormaMonetaria

        return FormaMonetaria(id=row[0], nome=row[1], multaPct=float(row[2]), inativo=row[3]) if row else None

    def list(self):
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY created_at, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str):
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item) -> None:
        self._query(
            f"INSERT INTO {self._table} (id, nome, multa_pct) VALUES (%s, %s, %s)",
            (item_id, item.nome, item.multaPct),
        )

    def replace(self, item_id: str, item) -> None:
        changed = self._query(
            f"UPDATE {self._table} SET nome = %s, multa_pct = %s, "
            "updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (item.nome, item.multaPct, item_id),
        )
        if not changed:
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Forma monetária não encontrada.")

    def delete(self, item_id: str) -> None:
        changed = self._query(
            f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,),
        )
        if not changed:
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Forma monetária não encontrada.")

    def _audit_ready(self, audit_sink: Any):
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        return append

    def add_audited(self, item, event: Any, audit_sink: Any) -> None:
        append = self._audit_ready(audit_sink)
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"INSERT INTO {self._table} (id, nome, multa_pct) VALUES (%s, %s, %s)",
                    (item.id, item.nome, item.multaPct),
                )
                append(connection, event)
            finally:
                cursor.close()

    def replace_audited(self, item_id: str, item, event: Any, audit_sink: Any) -> None:
        append = self._audit_ready(audit_sink)
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"UPDATE {self._table} SET nome = %s, multa_pct = %s, updated_at = now(), "
                    "version = version + 1 WHERE id = %s AND excluido_em IS NULL",
                    (item.nome, item.multaPct, item_id),
                )
                if cursor.rowcount != 1:
                    raise HTTPException(status_code=404, detail="Forma monetária não encontrada.")
                append(connection, event)
            finally:
                cursor.close()

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        append = self._audit_ready(audit_sink)
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
                if cursor.rowcount != 1:
                    raise HTTPException(status_code=404, detail="Forma monetária não encontrada.")
                append(connection, event)
            finally:
                cursor.close()
