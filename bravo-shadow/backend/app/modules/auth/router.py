import os
import re

from fastapi import APIRouter, Depends, Request, Response

from app.core.authentication import get_current_principal
from app.core.authorization import AuthenticatedPrincipal, capabilities_for

router = APIRouter(prefix="/api/v1/auth", tags=["Autenticação"])


@router.get("/me")
async def current_user(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, object]:
    """Retorna somente a identidade já validada e o perfil interno."""
    return {
        "subject": principal.subject,
        "email": principal.email,
        "profile": principal.profile,
        "status": principal.account_status,
        "capabilities": list(capabilities_for(principal)),
    }


@router.get("/config")
async def public_auth_config(request: Request, response: Response) -> dict[str, object]:
    """Expõe somente o Client ID público e habilita login apenas no PostgreSQL Shadow."""
    response.headers["Cache-Control"] = "no-store"
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    valid_client_id = bool(
        re.fullmatch(r"\\d+-[a-z0-9-]+\\.apps\\.googleusercontent\\.com", client_id, re.IGNORECASE)
    )
    enabled = request.app.state.storage_backend == "postgres" and valid_client_id
    return {
        "enabled": enabled,
        "clientId": client_id if enabled else None,
    }
