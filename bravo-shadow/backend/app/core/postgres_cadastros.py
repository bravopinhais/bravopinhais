from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from fastapi import HTTPException

from app.core.postgres import PostgresUnitOfWork
from app.modules.contas_bancarias.schemas import ContaBancaria
from app.modules.empregados.schemas import Empregado
from app.modules.fornecedores.schemas import Fornecedor
from app.modules.moradores.schemas import Morador


class _PostgresCadastroRepository:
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

    @staticmethod
    def _missing(detail: str) -> HTTPException:
        return HTTPException(status_code=404, detail=detail)

    def _execute_audited(self, sql: str, params: tuple[Any, ...], event: Any, audit_sink: Any, *, missing_detail: str | None = None) -> None:
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(sql, params)
                if missing_detail is not None and cursor.rowcount != 1:
                    raise self._missing(missing_detail)
                append(connection, event)
            finally:
                cursor.close()


class PostgresMoradoresRepository(_PostgresCadastroRepository):
    _table = "bravo_shadow.moradores"
    _columns = (
        "id, bloco, apartamento, nome, email, telefone, cpf, pet_nome, vaga_garagem, condicao, proprietario_nome, proprietario_tel"
    )

    @staticmethod
    def _entity(row) -> Morador | None:
        if row is None:
            return None
        return Morador(
            id=row[0], bloco=row[1], apartamento=row[2], nome=row[3],
            email=row[4], telefone=row[5], cpf=row[6], petNome=row[7],
            vagaGaragem=row[8], condicao=row[9] or "",
            proprietarioNome=row[10] or "", proprietarioTel=row[11] or "", inativo=row[12],
        )

    @staticmethod
    def _values(item: Morador) -> tuple[Any, ...]:
        return (
            item.bloco, item.apartamento, item.nome, item.email, item.telefone,
            item.cpf, item.petNome, item.vagaGaragem,
            item.condicao, item.proprietarioNome, item.proprietarioTel,
        )

    def list(self) -> list[Morador]:
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY bloco, apartamento, nome, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> Morador | None:
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: Morador) -> None:
        self._query(
            f"INSERT INTO {self._table} "
            "(id, bloco, apartamento, nome, email, telefone, cpf, pet_nome, vaga_garagem, condicao, proprietario_nome, proprietario_tel) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, *self._values(item)),
        )

    def replace(self, item_id: str, item: Morador) -> None:
        changed = self._query(
            f"UPDATE {self._table} SET bloco = %s, apartamento = %s, nome = %s, "
            "email = %s, telefone = %s, cpf = %s, pet_nome = %s, vaga_garagem = %s, condicao = %s, proprietario_nome = %s, proprietario_tel = %s, "
            "updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (*self._values(item), item_id),
        )
        if not changed:
            raise self._missing("Morador não encontrado.")

    def delete(self, item_id: str) -> None:
        changed = self._query(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
        if not changed:
            raise self._missing("Morador não encontrado.")

    def add_audited(self, item: Morador, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"INSERT INTO {self._table} (id, bloco, apartamento, nome, email, telefone, cpf, pet_nome, vaga_garagem, condicao, proprietario_nome, proprietario_tel) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (item.id, *self._values(item)), event, audit_sink,
        )

    def replace_audited(self, item_id: str, item: Morador, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"UPDATE {self._table} SET bloco = %s, apartamento = %s, nome = %s, email = %s, telefone = %s, cpf = %s, pet_nome = %s, vaga_garagem = %s, condicao = %s, proprietario_nome = %s, proprietario_tel = %s, updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (*self._values(item), item_id), event, audit_sink, missing_detail="Morador não encontrado.",
        )

    def import_batch_audited(self, incoming, items, events, audit_sink) -> None:
        from app.modules.moradores.import_validation import preview_import

        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append) or not (len(incoming) == len(items) == len(events)):
            raise HTTPException(status_code=503, detail="Importação transacional indisponível.")
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise HTTPException(status_code=503, detail="Conexão indisponível.")
            cursor = connection.cursor()
            try:
                # Serializa o lote com outros INSERT/UPDATE/DELETE da tabela.
                cursor.execute("SET LOCAL lock_timeout = '5s'")
                cursor.execute(f"LOCK TABLE {self._table} IN SHARE ROW EXCLUSIVE MODE")
                cursor.execute(f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table}")
                existing = [self._entity(row) for row in cursor.fetchall()]
                preview = preview_import(incoming, existing)
                if preview["pendencias"]:
                    raise HTTPException(status_code=409, detail="Lote contém pendências. Valide novamente; nenhum cadastro foi importado.")
                for item, event in zip(items, events):
                    cursor.execute(
                        f"INSERT INTO {self._table} ({self._columns}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (item.id, *self._values(item)),
                    )
                    append(connection, event)
            finally:
                cursor.close()

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        self._execute_audited(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,), event, audit_sink, missing_detail="Morador não encontrado.")


class PostgresFornecedoresRepository(_PostgresCadastroRepository):
    _table = "bravo_shadow.fornecedores"
    _columns = "id, cnpj, razao_social"

    @staticmethod
    def _entity(row) -> Fornecedor | None:
        return Fornecedor(id=row[0], cnpj=row[1], razaoSocial=row[2], inativo=row[3]) if row else None

    def list(self) -> list[Fornecedor]:
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY razao_social, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> Fornecedor | None:
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: Fornecedor) -> None:
        self._query(
            f"INSERT INTO {self._table} (id, cnpj, razao_social) VALUES (%s, %s, %s)",
            (item_id, item.cnpj, item.razaoSocial),
        )

    def replace(self, item_id: str, item: Fornecedor) -> None:
        changed = self._query(
            f"UPDATE {self._table} SET cnpj = %s, razao_social = %s, "
            "updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (item.cnpj, item.razaoSocial, item_id),
        )
        if not changed:
            raise self._missing("Fornecedor não encontrado.")

    def delete(self, item_id: str) -> None:
        changed = self._query(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
        if not changed:
            raise self._missing("Fornecedor não encontrado.")

    def add_audited(self, item: Fornecedor, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"INSERT INTO {self._table} (id, cnpj, razao_social) VALUES (%s, %s, %s)",
            (item.id, item.cnpj, item.razaoSocial), event, audit_sink,
        )

    def replace_audited(self, item_id: str, item: Fornecedor, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"UPDATE {self._table} SET cnpj = %s, razao_social = %s, updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (item.cnpj, item.razaoSocial, item_id), event, audit_sink, missing_detail="Fornecedor não encontrado.",
        )

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        self._execute_audited(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,), event, audit_sink, missing_detail="Fornecedor não encontrado.")


class PostgresEmpregadosRepository(_PostgresCadastroRepository):
    _table = "bravo_shadow.empregados"
    _columns = (
        "id, nome, cargo, empresa, endereco, telefone, contato_emergencia_nome, "
        "contato_emergencia_tel"
    )

    @staticmethod
    def _entity(row) -> Empregado | None:
        if row is None:
            return None
        return Empregado(
            id=row[0], nome=row[1], cargo=row[2], empresa=row[3],
            endereco=row[4], telefone=row[5],
            contatoEmergenciaNome=row[6], contatoEmergenciaTel=row[7], inativo=row[8],
        )

    @staticmethod
    def _values(item: Empregado) -> tuple[Any, ...]:
        return (
            item.nome, item.cargo, item.empresa, item.endereco, item.telefone,
            item.contatoEmergenciaNome, item.contatoEmergenciaTel,
        )

    def list(self) -> list[Empregado]:
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY nome, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> Empregado | None:
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: Empregado) -> None:
        self._query(
            f"INSERT INTO {self._table} "
            "(id, nome, cargo, empresa, endereco, telefone, contato_emergencia_nome, "
            "contato_emergencia_tel) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, *self._values(item)),
        )

    def replace(self, item_id: str, item: Empregado) -> None:
        changed = self._query(
            f"UPDATE {self._table} SET nome = %s, cargo = %s, empresa = %s, "
            "endereco = %s, telefone = %s, contato_emergencia_nome = %s, "
            "contato_emergencia_tel = %s, updated_at = now(), version = version + 1 "
            "WHERE id = %s AND excluido_em IS NULL",
            (*self._values(item), item_id),
        )
        if not changed:
            raise self._missing("Empregado não encontrado.")

    def delete(self, item_id: str) -> None:
        changed = self._query(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
        if not changed:
            raise self._missing("Empregado não encontrado.")

    def add_audited(self, item: Empregado, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"INSERT INTO {self._table} (id, nome, cargo, empresa, endereco, telefone, contato_emergencia_nome, contato_emergencia_tel) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (item.id, *self._values(item)), event, audit_sink,
        )

    def replace_audited(self, item_id: str, item: Empregado, event: Any, audit_sink: Any) -> None:
        self._execute_audited(
            f"UPDATE {self._table} SET nome = %s, cargo = %s, empresa = %s, endereco = %s, telefone = %s, contato_emergencia_nome = %s, contato_emergencia_tel = %s, updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (*self._values(item), item_id), event, audit_sink, missing_detail="Empregado não encontrado.",
        )

    def delete_audited(self, item_id: str, event: Any, audit_sink: Any) -> None:
        self._execute_audited(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,), event, audit_sink, missing_detail="Empregado não encontrado.")


class PostgresContasBancariasRepository(_PostgresCadastroRepository):
    _table = "bravo_shadow.contas_bancarias"
    _columns = "id, banco, saldo"

    @staticmethod
    def _entity(row) -> ContaBancaria | None:
        return ContaBancaria(id=row[0], banco=row[1], saldo=Decimal(row[2]), inativo=row[3]) if row else None

    def list(self) -> list[ContaBancaria]:
        rows = self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE excluido_em IS NULL ORDER BY banco, id",
            fetch="all",
        )
        return [self._entity(row) for row in rows]

    def get(self, item_id: str) -> ContaBancaria | None:
        return self._entity(self._query(
            f"SELECT {self._columns}, inativado_em IS NOT NULL FROM {self._table} WHERE id = %s AND excluido_em IS NULL",
            (item_id,), fetch="one",
        ))

    def exists(self, item_id: str) -> bool:
        return self.get(item_id) is not None

    def add(self, item_id: str, item: ContaBancaria) -> None:
        self._query(
            f"INSERT INTO {self._table} (id, banco, saldo) VALUES (%s, %s, %s)",
            (item_id, item.banco, item.saldo),
        )

    def replace(self, item_id: str, item: ContaBancaria) -> None:
        changed = self._query(
            f"UPDATE {self._table} SET banco = %s, saldo = %s, "
            "updated_at = now(), version = version + 1 WHERE id = %s AND excluido_em IS NULL",
            (item.banco, item.saldo, item_id),
        )
        if not changed:
            raise self._missing("Conta bancária não encontrada.")

    def delete(self, item_id: str) -> None:
        changed = self._query(f"DELETE FROM {self._table} WHERE id = %s AND excluido_em IS NULL", (item_id,))
        if not changed:
            raise self._missing("Conta bancária não encontrada.")

    @staticmethod
    def _audit_ready(audit_sink: Any):
        append = getattr(audit_sink, "append_in_transaction", None)
        if not callable(append):
            raise HTTPException(status_code=503, detail="Auditoria transacional indisponível.")
        return append

    def add_audited(self, item: ContaBancaria, event: Any, audit_sink: Any) -> None:
        append = self._audit_ready(audit_sink)
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"INSERT INTO {self._table} (id, banco, saldo) VALUES (%s, %s, %s)",
                    (item.id, item.banco, item.saldo),
                )
                append(connection, event)
            finally:
                cursor.close()

    def replace_audited(self, item_id: str, item: ContaBancaria, event: Any, audit_sink: Any) -> None:
        append = self._audit_ready(audit_sink)
        with PostgresUnitOfWork(self._connection_factory) as uow:
            connection = uow.connection
            if connection is None:
                raise RuntimeError("Conexão PostgreSQL indisponível.")
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f"UPDATE {self._table} SET banco = %s, saldo = %s, updated_at = now(), "
                    "version = version + 1 WHERE id = %s AND excluido_em IS NULL",
                    (item.banco, item.saldo, item_id),
                )
                if cursor.rowcount != 1:
                    raise self._missing("Conta bancária não encontrada.")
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
                    raise self._missing("Conta bancária não encontrada.")
                append(connection, event)
            finally:
                cursor.close()
