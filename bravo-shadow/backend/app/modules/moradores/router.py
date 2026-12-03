import os

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.authorization import AuthenticatedPrincipal, require_capability_dependency
from app.core.audit import AuditEvent
from .schemas import Morador, MoradorInput, MoradorImportBatch, MoradorResumo
from .service import MoradoresService
from .import_validation import preview_import

router = APIRouter(prefix="/api/v1/moradores", tags=["Moradores"])


def get_service(request: Request) -> MoradoresService:
    return request.app.state.services.moradores


def audit_resident_read(
    request: Request,
    actor: AuthenticatedPrincipal,
    action: str,
    item_id: str | None = None,
) -> None:
    """Registra consultas a dados pessoais sem armazenar filtros ou conteúdo."""
    sink = getattr(get_service(request), "audit_sink", None)
    if sink is None:
        if getattr(request.app.state, "storage_backend", None) == "postgres":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Auditoria indisponível. A consulta não foi concluída.",
            )
        return
    event = AuditEvent(
        actor_subject=actor.subject.strip(),
        action=f"moradores:{action}",
        entity_type="morador",
        entity_id=item_id,
        outcome="success",
        request_id=getattr(request.state, "request_id", None),
    )
    try:
        sink.append(event)
    except Exception as exc:
        # Não expor dados pessoais quando a auditoria persistente está indisponível.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Auditoria indisponível. A consulta não foi concluída.",
        ) from exc


@router.get("", response_model=list[MoradorResumo])
def list_residents(
    request: Request,
    bloco: str | None = None,
    busca: str | None = None,
    condicao: str | None = None,
    tem_pet: bool | None = None,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:read")),
) -> list[MoradorResumo]:
    audit_resident_read(request, actor, "list")
    items = get_service(request).list(bloco=bloco, busca=busca, condicao=condicao)
    summaries = []
    for item in items:
        has_pet = bool(item.petNome.strip())
        if tem_pet is None or has_pet == tem_pet:
            summaries.append(MoradorResumo(
                id=item.id, bloco=item.bloco, apartamento=item.apartamento,
                nome=item.nome, condicao=item.condicao, temPet=has_pet, inativo=item.inativo,
            ))
    return summaries


@router.get("/exclusao/status")
def resident_delete_status(
    request: Request,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:read")),
):
    service = get_service(request)
    return {"habilitada": (
        os.environ.get("BRAVO_ENABLE_RESIDENT_DELETE", "").strip() == "1"
        and service.audit_sink is not None
        and callable(getattr(service.audit_sink, "append_in_transaction", None))
        and callable(getattr(service.repository, "delete_audited", None))
    )}


@router.get("/{item_id}", response_model=Morador)
def get_resident(
    request: Request,
    item_id: str,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:read")),
) -> Morador:
    audit_resident_read(request, actor, "read", item_id)
    return get_service(request).get(item_id)


@router.post("", response_model=Morador, status_code=status.HTTP_201_CREATED)
def create_resident(
    request: Request,
    data: MoradorInput,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:create")),
) -> Morador:
    return get_service(request).create(data, actor=actor, request_id=getattr(request.state, 'request_id', None))


@router.put("/{item_id}", response_model=Morador)
def update_resident(
    request: Request,
    item_id: str,
    data: MoradorInput,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:update")),
) -> Morador:
    return get_service(request).update(item_id, data, actor=actor, request_id=getattr(request.state, 'request_id', None))


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resident(
    request: Request,
    item_id: str,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:delete")),
) -> None:
    service = get_service(request)
    if getattr(request.app.state, "storage_backend", None) == "postgres" and (
        os.environ.get("BRAVO_ENABLE_RESIDENT_DELETE", "").strip() != "1"
        or service.audit_sink is None
        or not callable(getattr(service.audit_sink, "append_in_transaction", None))
    ):
        raise HTTPException(status_code=503, detail="Exclusão física não habilitada.")
    service.delete(item_id, actor=actor, request_id=getattr(request.state, 'request_id', None))


@router.post("/importar/previa")
def preview_resident_import(
    request: Request,
    batch: MoradorImportBatch,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:import")),
    reader: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:read")),
):
    if len(batch.moradores) > 500:
        raise HTTPException(status_code=422, detail="Limite de 500 cadastros por lote.")
    audit_resident_read(request, reader, "list")
    service = get_service(request)
    result = preview_import(batch.moradores, service.list())
    result["gravacao_habilitada"] = (
        os.environ.get("BRAVO_ENABLE_RESIDENT_BATCH_IMPORT", "").strip() == "1"
        and service.audit_sink is not None
        and callable(getattr(service.audit_sink, "append_in_transaction", None))
        and callable(getattr(service.repository, "import_batch_audited", None))
    )
    return result


@router.post("/importar", status_code=status.HTTP_200_OK)
def import_residents(
    request: Request,
    batch: MoradorImportBatch,
    actor: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:import")),
    creator: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:create")),
    reader: AuthenticatedPrincipal = Depends(require_capability_dependency("moradores:read")),
) -> dict[str, int]:
    return {"importados": get_service(request).import_batch(batch, actor=actor, request_id=getattr(request.state, 'request_id', None))}
