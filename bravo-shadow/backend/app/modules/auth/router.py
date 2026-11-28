import json
import os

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



@router.get("/config.js", response_class=Response)
async def public_auth_config(request: Request) -> Response:
    """Entrega configuração pública mínima por script same-origin; nunca expõe segredos."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_parts = client_id.split("-", 1)
    valid_client_id = (
        len(client_parts) == 2
        and client_parts[0].isdigit()
        and client_parts[0] != ""
        and client_parts[1].endswith(".apps.googleusercontent.com")
        and len(client_parts[1]) > len(".apps.googleusercontent.com")
    )
    enabled = request.app.state.storage_backend == "postgres" and valid_client_id
    config = {
        "enabled": enabled,
        "clientId": client_id if enabled else None,
        "apiBase": "window.location.origin",
    }
    script = (
        "window.BRAVO_SHADOW_CONFIG = Object.freeze("
        + json.dumps(config, separators=(",", ":")).replace(
            '"apiBase":"window.location.origin"',
            '"apiBase":window.location.origin',
        )
        + ");"
    )
    return Response(
        content=script,
        media_type="application/javascript",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
