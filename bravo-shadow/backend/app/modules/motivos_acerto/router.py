from fastapi import APIRouter, Depends, Request, status

from app.core.authorization import AuthenticatedPrincipal, require_capability_dependency

from .schemas import MotivoAcerto, MotivoAcertoInput
from .service import MotivosAcertoService

router = APIRouter(
    prefix="/api/v1/motivos-acerto-estoque",
    tags=["Motivos de Acerto de Estoque"],
)


def get_service(request: Request) -> MotivosAcertoService:
    return request.app.state.services.motivos_acerto


@router.get("", response_model=list[MotivoAcerto])
def list_reasons(
    request: Request,
    _principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:read")),
):
    return get_service(request).list()


@router.post("", response_model=MotivoAcerto, status_code=status.HTTP_201_CREATED)
def create_reason(
    data: MotivoAcertoInput,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:create")),
):
    return get_service(request).create(data, actor=principal, request_id=getattr(request.state, "request_id", None))


@router.put("/{item_id}", response_model=MotivoAcerto)
def update_reason(
    item_id: str,
    data: MotivoAcertoInput,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:update")),
):
    return get_service(request).update(item_id, data, actor=principal, request_id=getattr(request.state, "request_id", None))


@router.post("/{item_id}/inativar", response_model=MotivoAcerto)
def inativar_item(
    item_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:update")),
):
    return get_service(request).set_inactive(item_id, True, actor=principal, request_id=getattr(request.state, "request_id", None))


@router.post("/{item_id}/reativar", response_model=MotivoAcerto)
def reativar_item(
    item_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:update")),
):
    return get_service(request).set_inactive(item_id, False, actor=principal, request_id=getattr(request.state, "request_id", None))


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reason(
    item_id: str,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("motivos_estoque:delete")),
):
    get_service(request).delete(item_id, actor=principal, request_id=getattr(request.state, "request_id", None))
