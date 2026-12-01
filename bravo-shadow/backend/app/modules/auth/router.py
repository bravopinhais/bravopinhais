import hashlib
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Error as PostgresError
from pydantic import BaseModel, ConfigDict, Field

from app.core.authentication import SESSION_COOKIE, get_current_principal, require_browser_session_request
from app.core.authentication import bearer_scheme
from fastapi.security import HTTPAuthorizationCredentials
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
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, object]:
    """Retorna somente a identidade já validada e o perfil interno."""
    response.headers["Cache-Control"] = "no-store"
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



@router.post("/session")
def start_browser_session(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
):
    require_browser_session_request(request)
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Credencial Google obrigatória.")
    response.set_cookie(
        SESSION_COOKIE, credentials.credentials, max_age=3600, path="/",
        secure=True, httponly=True, samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return current_user(request, response, principal)


@router.delete("/session", status_code=204)
def end_browser_session(request: Request):
    require_browser_session_request(request)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return response


@router.get("/master/stock-access-check", include_in_schema=False)
def master_stock_access_check(
    request: Request,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("configuracoes:update")),
) -> dict[str, object]:
    """Read-only capability probe; never returns a connection string or stock data."""
    response.headers["Cache-Control"] = "no-store"
    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") != "true"
        or request.app.state.storage_backend != "postgres"
    ):
        raise HTTPException(404, "Consulta indisponível.")
    if principal.profile != "Admin" or not _preview_is_master(principal.subject):
        raise HTTPException(403, "Consulta exclusiva do Master.")
    try:
        with create_postgres_connection_factory()() as connection:
            row = connection.execute("""
                SELECT current_user = 'bravo_shadow_auth_preview_login'
                    OR pg_has_role(current_user, 'bravo_shadow_auth_preview', 'USAGE'),
                    has_column_privilege(current_user, 'bravo_shadow.estoque', 'fornecedor', 'SELECT'),
                    has_column_privilege(current_user, 'bravo_shadow.estoque', 'origem', 'SELECT'),
                    has_column_privilege(current_user, 'bravo_shadow.estoque', 'senha_cadeado', 'SELECT'),
                    has_column_privilege(current_user, 'bravo_shadow.estoque', 'item', 'INSERT'),
                    has_column_privilege(current_user, 'bravo_shadow.estoque', 'item', 'UPDATE')
            """).fetchone()
    except (PostgresError, RuntimeError, ValueError):
        logger.warning("Consulta de permissões do estoque indisponível.")
        raise HTTPException(503, "Consulta indisponível.") from None
    if row is None:
        raise HTTPException(503, "Consulta indisponível.")
    return dict(zip(("restricted_role", "supplier_read", "origin_read", "lock_code_read",
                     "item_insert", "item_update"), map(bool, row)))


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


@router.get("/master/review-draft")
def current_master_review_draft(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("configuracoes:update")),
) -> dict[str, object]:
    """Return only the pending review summary for the verified Master."""
    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") != "true"
        or request.app.state.storage_backend != "postgres"
    ):
        raise HTTPException(404, "Consulta indisponível.")
    digest = hashlib.sha256(principal.subject.encode("utf-8")).hexdigest()
    try:
        with create_postgres_connection_factory()() as connection:
            row = connection.execute(
                "SELECT bravo_shadow.preview_tyflex_review_metadata(%s)", (digest,)
            ).fetchone()
    except (PostgresError, RuntimeError, ValueError):
        logger.warning("Consulta da minuta Tyflex indisponível.")
        raise HTTPException(503, "Consulta da minuta indisponível.") from None
    if row is None or row[0] is None:
        raise HTTPException(403, "A minuta está disponível apenas para o Master vinculado.")
    draft = row[0]
    return {key: draft[key] for key in ("destination", "counts", "manifest_sha256")}


class MasterManifestReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/master/review-draft")
def record_master_manifest_review(
    request: Request,
    review: MasterManifestReview,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("configuracoes:update")),
) -> dict[str, object]:
    """Record the Master review of one specific manifest, without applying it."""
    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") != "true"
        or request.app.state.storage_backend != "postgres"
    ):
        raise HTTPException(404, "Registro de revisão indisponível.")
    digest = hashlib.sha256(principal.subject.encode("utf-8")).hexdigest()
    try:
        with create_postgres_connection_factory()() as connection:
            row = connection.execute(
                "SELECT bravo_shadow.preview_record_tyflex_manifest_review(%s, %s)",
                (digest, review.manifest_sha256),
            ).fetchone()
    except (PostgresError, RuntimeError, ValueError):
        logger.warning("Registro da revisão Tyflex indisponível.")
        raise HTTPException(503, "Registro de revisão indisponível.") from None
    if row is None or row[0] is not True:
        raise HTTPException(403, "O Master precisa consultar o manifesto pendente antes de confirmar.")
    return {"recorded": True, "manifest_sha256": review.manifest_sha256}


class TyflexExecutionApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/master/execution-approval")
def approve_tyflex_execution(
    request: Request,
    approval: TyflexExecutionApproval,
    principal: AuthenticatedPrincipal = Depends(require_capability_dependency("configuracoes:update")),
) -> dict[str, object]:
    if (
        os.getenv("BRAVO_MASTER_PREVIEW_CHECK") != "true"
        or request.app.state.storage_backend != "postgres"
    ):
        raise HTTPException(404, "Aprovação indisponível.")
    digest = hashlib.sha256(principal.subject.encode("utf-8")).hexdigest()
    try:
        with create_postgres_connection_factory()() as connection:
            row = connection.execute(
                "SELECT bravo_shadow.preview_approve_tyflex_execution(%s, %s)",
                (digest, approval.plan_sha256),
            ).fetchone()
    except (PostgresError, RuntimeError, ValueError):
        logger.warning("Registro da aprovação Tyflex indisponível.")
        raise HTTPException(503, "Registro da aprovação indisponível.") from None
    if row is None or row[0] is not True:
        raise HTTPException(403, "A aprovação exige o Master e um plano válido.")
    return {"approved": True, "plan_sha256": approval.plan_sha256}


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
