from fastapi import APIRouter, Depends, Request, status

from app.core.authorization import AuthenticatedPrincipal, require_capability_dependency
from .schemas import EstoqueInput, EstoqueItem
from .service import EstoqueService

router = APIRouter(prefix="/api/v1/estoque", tags=["Estoque e Inventário"])


def get_service(request: Request) -> EstoqueService:
    return request.app.state.services.estoque


@router.get("", response_model=list[EstoqueItem], dependencies=[Depends(require_capability_dependency("estoque:read"))])
def list_items(request: Request):
    return get_service(request).list()


@router.post("", response_model=EstoqueItem, status_code=status.HTTP_201_CREATED)
def create_item(
    data: EstoqueInput,
    request: Request,
    _principal: AuthenticatedPrincipal = Depends(require_capability_dependency("estoque:create")),
):
    return get_service(request).create(
        data, actor=_principal, request_id=getattr(request.state, "request_id", None)
    )


@router.put("/{item_id}", response_model=EstoqueItem)
def update_item(
    item_id: str,
    data: EstoqueInput,
    request: Request,
    _principal: AuthenticatedPrincipal = Depends(require_capability_dependency("estoque:update")),
):
    return get_service(request).update(
        item_id, data, actor=_principal, request_id=getattr(request.state, "request_id", None)
    )


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: str,
    request: Request,
    _principal: AuthenticatedPrincipal = Depends(require_capability_dependency("estoque:delete")),
):
    get_service(request).delete(
        item_id, actor=_principal, request_id=getattr(request.state, "request_id", None)
    )


# Vistorias: registros independentes, sem movimentação de saldo.
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID
import json

from fastapi import HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from app.core.audit import AuditEvent
from app.core.postgres import PostgresUnitOfWork


class VistoriaLinha(BaseModel):
    model_config = ConfigDict(extra="forbid")
    produto_id: str = Field(min_length=1, max_length=200)
    quantidade_conferida: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    situacao: Literal["", "OK", "Não utilizado", "Faltando", "Danificado"] = ""
    observacoes: str = Field(default="", max_length=300)


class VistoriaInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: UUID
    setor: str = Field(min_length=1, max_length=120)
    data_vistoria: date
    tipo: Literal["Entrega antes do uso", "Devolução após o uso", "Conferência de rotina"]
    morador: str = Field(default="", max_length=120)
    unidade: str = Field(default="", max_length=60)
    evento: str = Field(default="", max_length=120)
    observacoes: str = Field(default="", max_length=1200)
    itens: list[VistoriaLinha] = Field(min_length=1, max_length=500)


def _vistoria_storage(request):
    factory = getattr(request.app.state, "lifecycle_connection_factory", None)
    sink = request.app.state.services.audit_sink
    if not callable(factory) or not callable(getattr(sink, "append_in_transaction", None)):
        raise HTTPException(503, "Armazenamento de vistorias indisponível.")
    return factory, sink


def _vistoria_event(request, principal, action, entity_id=None):
    return AuditEvent(actor_subject=principal.subject, action=action,
                      entity_type="vistoria_estoque", entity_id=entity_id,
                      request_id=getattr(request.state, "request_id", None))


@router.post("/vistorias", status_code=201)
def criar_vistoria(data: VistoriaInput, request: Request,
                    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("estoque:create"))):
    factory, sink = _vistoria_storage(request)
    ids = [linha.produto_id for linha in data.itens]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "Não repita produtos na vistoria.")
    with PostgresUnitOfWork(factory) as uow:
        conn = uow.connection
        cur = conn.cursor()
        try:
            cur.execute("SELECT id, item, etiqueta, quantidade, unidade, setor FROM bravo_shadow.estoque "
                        "WHERE id = ANY(%s) AND excluido_em IS NULL AND status = 'Ativo' FOR SHARE", (ids,))
            products = {row[0]: row for row in cur.fetchall()}
            snapshots = []
            for linha in data.itens:
                product = products.get(linha.produto_id)
                if product is None or (product[5] or "Geral / Não definido") != data.setor:
                    raise HTTPException(422, "Produto indisponível ou fora do setor selecionado.")
                snapshots.append({**linha.model_dump(mode="json"), "item": product[1],
                                  "etiqueta": product[2], "quantidade_esperada": str(product[3]),
                                  "unidade": product[4]})
            cur.execute("INSERT INTO bravo_shadow.vistorias_estoque "
                        "(id, criado_por, setor, data_vistoria, tipo, morador, unidade, evento, observacoes, itens) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT (id) DO NOTHING RETURNING criado_em",
                        (str(data.id), principal.subject, data.setor, data.data_vistoria, data.tipo,
                         data.morador, data.unidade, data.evento, data.observacoes, json.dumps(snapshots, ensure_ascii=False)))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(409, "Identificação de vistoria já registrada. Consulte o histórico.")
            sink.append_in_transaction(conn, _vistoria_event(request, principal, "estoque:vistoria_create", str(data.id)))
            return {"id": str(data.id), "criado_em": row[0], "itens": snapshots}
        finally:
            cur.close()


@router.get("/vistorias")
def listar_vistorias(request: Request, limit: int = Query(50, ge=1, le=100),
                     offset: int = Query(0, ge=0),
                     principal: AuthenticatedPrincipal = Depends(require_capability_dependency("estoque:read"))):
    factory, sink = _vistoria_storage(request)
    with PostgresUnitOfWork(factory) as uow:
        conn = uow.connection
        cur = conn.cursor()
        try:
            cur.execute("SELECT id, criado_em, criado_por, setor, data_vistoria, tipo, morador, unidade, evento, observacoes, itens "
                        "FROM bravo_shadow.vistorias_estoque ORDER BY criado_em DESC, id LIMIT %s OFFSET %s", (limit, offset))
            keys = ("id", "criado_em", "criado_por", "setor", "data_vistoria", "tipo", "morador", "unidade", "evento", "observacoes", "itens")
            result = [dict(zip(keys, row)) for row in cur.fetchall()]
            sink.append_in_transaction(conn, _vistoria_event(request, principal, "estoque:vistoria_read"))
            return result
        finally:
            cur.close()
