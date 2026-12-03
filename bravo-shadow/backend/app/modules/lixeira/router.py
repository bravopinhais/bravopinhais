from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from psycopg.errors import CheckViolation

from app.core.audit import AuditEvent
from app.core.authentication import get_current_principal
from app.core.authorization import AuthenticatedPrincipal, require_capability
from app.core.postgres import PostgresUnitOfWork


router = APIRouter(prefix="/api/v1/lixeira", tags=["Cadastros"])


class Cadastro(StrEnum):
    MORADORES = "moradores"
    FORNECEDORES = "fornecedores"
    EMPREGADOS = "empregados"
    ESTOQUE = "estoque"
    CONSELHEIROS = "conselheiros"
    CONTAS_BANCARIAS = "contas_bancarias"
    FORMAS_MONETARIAS = "formas_monetarias"
    PLANO_CONTAS = "plano_contas"
    DOCUMENTOS = "documentos"


class Acao(StrEnum):
    EXCLUIR = "excluir"
    RESTAURAR = "restaurar"
    INATIVAR = "inativar"
    REATIVAR = "reativar"


def _storage(request: Request):
    connection_factory = request.app.state.lifecycle_connection_factory
    audit = request.app.state.services.audit_sink
    if connection_factory is None or audit is None:
        raise HTTPException(503, "Armazenamento de cadastros indisponível.")
    return connection_factory, audit



class RegistroExcluido(BaseModel):
    id: str
    nome: str
    excluido_em: datetime


_NOMES = {
    Cadastro.MORADORES: "nome",
    Cadastro.FORNECEDORES: "razao_social",
    Cadastro.EMPREGADOS: "nome",
    Cadastro.ESTOQUE: "item",
    Cadastro.CONSELHEIROS: "nome",
    Cadastro.CONTAS_BANCARIAS: "banco",
    Cadastro.FORMAS_MONETARIAS: "nome",
    Cadastro.PLANO_CONTAS: "nome",
    Cadastro.DOCUMENTOS: "titulo",
}


def _require_trash_read(cadastro: Cadastro, principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    require_capability(principal, f"{cadastro}:read")
    require_capability(principal, f"{cadastro}:delete")
    return principal


def _require_trash_change(cadastro: Cadastro, acao: Acao, principal: AuthenticatedPrincipal = Depends(get_current_principal)):
    require_capability(principal, f"{cadastro}:read")
    capability = "delete" if acao in (Acao.EXCLUIR, Acao.RESTAURAR) else "update"
    require_capability(principal, f"{cadastro}:{capability}")
    return principal


@router.get("/{cadastro}", response_model=list[RegistroExcluido])
def list_trash(
    cadastro: Cadastro,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(_require_trash_read),
):
    connection_factory, audit = _storage(request)
    with PostgresUnitOfWork(connection_factory) as uow:
        with uow.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT id, {_NOMES[cadastro]}, excluido_em FROM bravo_shadow.{cadastro.value} "
                "WHERE excluido_em IS NOT NULL ORDER BY excluido_em DESC, id"
            )
            result = [
                RegistroExcluido(id=item_id, nome=name, excluido_em=deleted_at)
                for item_id, name, deleted_at in cursor.fetchall()
            ]
        audit.append_in_transaction(uow.connection, AuditEvent(
            actor_subject=principal.subject.strip(),
            action=f"{cadastro}:lixeira",
            entity_type=cadastro.value,
            request_id=request.state.request_id,
        ))
    return result


@router.post("/{cadastro}/{item_id}/{acao}", status_code=204, response_class=Response)
def change_registration_state(
    cadastro: Cadastro,
    item_id: str,
    acao: Acao,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(_require_trash_change),
):
    connection_factory, audit = _storage(request)
    actor = principal.subject.strip()

    if acao is Acao.EXCLUIR:
        change = "excluido_em = now(), excluido_por = %s"
        condition = "excluido_em IS NULL"
        values = (actor,)
    elif acao is Acao.RESTAURAR:
        change = "excluido_em = NULL, excluido_por = NULL"
        condition = "excluido_em IS NOT NULL"
        values = ()
    elif cadastro is Cadastro.ESTOQUE:
        new_status = "Inativo" if acao is Acao.INATIVAR else "Ativo"
        change = "status = %s"
        condition = "excluido_em IS NULL AND status IS DISTINCT FROM %s"
        values = (new_status,)
    elif acao is Acao.INATIVAR:
        change = "inativado_em = now(), inativado_por = %s"
        condition = "excluido_em IS NULL AND inativado_em IS NULL"
        values = (actor,)
    else:
        change = "inativado_em = NULL, inativado_por = NULL"
        condition = "excluido_em IS NULL AND inativado_em IS NOT NULL"
        values = ()

    params = (*values, item_id, *values) if cadastro is Cadastro.ESTOQUE and acao in (
        Acao.INATIVAR, Acao.REATIVAR
    ) else (*values, item_id)

    with PostgresUnitOfWork(connection_factory) as uow:
        with uow.connection.cursor() as cursor:
            try:
                cursor.execute(
                    f"UPDATE bravo_shadow.{cadastro.value} SET {change}, "
                    "updated_at = now(), version = version + 1 "
                    f"WHERE id = %s AND {condition}",
                    params,
                )
            except CheckViolation as error:
                if error.diag.constraint_name == "plano_contas_lixeira_sem_lancamentos":
                    raise HTTPException(409, "Esta conta tem lançamentos vinculados. Você pode inativá-la.") from error
                raise
            if cursor.rowcount != 1:
                raise HTTPException(409, "Cadastro indisponível para esta ação. Atualize a lista.")
        audit.append_in_transaction(uow.connection, AuditEvent(
            actor_subject=actor,
            action=f"{cadastro}:{acao}",
            entity_type=cadastro.value,
            entity_id=item_id,
            request_id=request.state.request_id,
        ))
    return Response(status_code=204)
