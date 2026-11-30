import hashlib
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Error as PostgresError

from app.core.authentication import get_current_principal
from app.core.authorization import (
    AuthenticatedPrincipal, capabilities_for, require_capability_dependency,
)
from app.core.postgres_connection import create_postgres_connection_factory

router = APIRouter(prefix="/api/v1/auth", tags=["Autenticação"])
logger = logging.getLogger(__name__)


def _preview_is_master(subject: str) -> bool:
    digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()
    try:
        with create_postgres_connection_factory()() as connection:
            row = connection.execute(
                "SELECT bravo_shadow.preview_is_master(%s)", (digest,)
            ).fetchone()
        return row is not None and row[0] is True
    except (PostgresError, RuntimeError, ValueError):
        logger.warning("Consulta de identidade Master indisponível na prévia.")
        return False


@router.get("/me")
def current_user(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, object]:
    """Retorna somente a identidade já validada e o perfil interno."""
    data: dict[str, object] = {
        "subject": principal.subject,
        "email": principal.email,
        "profile": principal.profile,
        "status": principal.account_status,
        "capabilities": list(capabilities_for(principal)),
    }

    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") == "true"
        and request.app.state.storage_backend == "postgres"
    ):
        data["is_master"] = principal.profile == "Admin" and _preview_is_master(principal.subject)
    return data



@router.post("/master/review-rehearsal")
def rehearse_master_review(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("configuracoes:update")),
) -> dict[str, object]:
    """Check the live Master session against a fixed synthetic rehearsal."""
    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") != "true"
        or request.app.state.storage_backend != "postgres"
    ):
        raise HTTPException(404, "Simulação indisponível.")
    if principal.profile != "Admin" or not _preview_is_master(principal.subject):
        raise HTTPException(403, "Apenas o Master vinculado pode simular a aprovação.")
    return {"simulation": True, "batch": "tyflex-homologacao", "records": 167}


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
