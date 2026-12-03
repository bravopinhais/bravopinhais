"""Regressão: todas as rotas de negócio da API exigem identidade Google."""

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.authentication import get_current_principal
from app.core.authorization import CAPABILITIES
from app.main import create_app
from app.modules.lixeira.router import Cadastro, Acao, _require_trash_read, _require_trash_change
from unittest.mock import patch, call
import pytest
from fastapi import HTTPException


def _depends_on_google_identity(dependant) -> bool:
    """Percorre dependências aninhadas do FastAPI, sem executar handlers."""
    if dependant.call is get_current_principal:
        return True
    return any(
        _depends_on_google_identity(child)
        for child in dependant.dependencies
    )


def test_every_business_api_route_requires_google_identity():
    application = create_app(storage_backend="memory")
    business_routes = [
        route
        for route in application.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/api/v1/")
        and route.path != "/api/v1/health"
        and route.path != "/api/v1/auth/config.js"
    ]

    assert business_routes, "A API deve registrar rotas de negócio para auditar."

    unprotected = [
        f"{','.join(sorted(route.methods or []))} {route.path}"
        for route in business_routes
        # Logout must also clear an expired session; it exposes no business data.
        if not (route.path == "/api/v1/auth/session" and route.methods == {"DELETE"})
        and not _depends_on_google_identity(route.dependant)
    ]

    assert not unprotected, (
        "Rotas de negócio sem dependência de identidade Google: "
        + "; ".join(unprotected)
    )



def _has_capability_gate(dependant) -> bool:
    """Identifica uma barreira de capacidade em qualquer nível da rota."""
    capability = getattr(dependant.call, "__bravo_required_capability__", None)
    if dependant.call in (_require_trash_read, _require_trash_change):
        return _depends_on_google_identity(dependant)
    if capability in CAPABILITIES:
        return True
    return any(_has_capability_gate(child) for child in dependant.dependencies)


def test_every_business_api_route_has_capability_gate_or_is_identity_endpoint():
    application = create_app(storage_backend="memory")
    business_routes = [
        route
        for route in application.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/api/v1/")
        and route.path != "/api/v1/health"
    ]

    # /auth/me apenas confirma a identidade já validada; não concede acesso
    # a dados ou operações de negócio. Todas as demais rotas exigem capacidade.
    unguarded = [
        f"{','.join(sorted(route.methods or []))} {route.path}"
        for route in business_routes
        if route.path not in {"/api/v1/auth/me", "/api/v1/auth/config.js"}
        and not (route.path == "/api/v1/auth/session" and route.methods in ({"POST"}, {"DELETE"}))
        and not _has_capability_gate(route.dependant)
    ]

    assert not unguarded, (
        "Rotas de negócio sem barreira de capacidade: " + "; ".join(unguarded)
    )


def test_browser_logout_rejects_cross_origin_and_missing_session_header():
    client = TestClient(create_app(storage_backend="memory"), base_url="https://testserver")
    assert client.delete("/api/v1/auth/session").status_code == 403
    assert client.delete("/api/v1/auth/session", headers={
        "X-Bravo-Session": "1", "Sec-Fetch-Site": "cross-site",
    }).status_code == 403
    response = client.delete("/api/v1/auth/session", headers={
        "X-Bravo-Session": "1", "Sec-Fetch-Site": "same-origin",
    })
    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert "max-age=0" in cookie
    assert response.headers["cache-control"] == "no-store"


def test_browser_session_creation_requires_google_identity():
    application = create_app(storage_backend="memory")
    route = next(route for route in application.routes
                 if isinstance(route, APIRoute) and route.path == "/api/v1/auth/session"
                 and route.methods == {"POST"})
    assert _depends_on_google_identity(route.dependant)


@pytest.mark.parametrize("cadastro", list(Cadastro))
def test_trash_read_requires_read_and_delete(cadastro):
    principal = object()
    with patch("app.modules.lixeira.router.require_capability") as gate:
        assert _require_trash_read(cadastro, principal) is principal
        assert gate.call_args_list == [call(principal, f"{cadastro}:read"),
                                       call(principal, f"{cadastro}:delete")]
        gate.side_effect = HTTPException(403, "Acesso negado")
        with pytest.raises(HTTPException) as exc:
            _require_trash_read(cadastro, principal)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("cadastro", list(Cadastro))
@pytest.mark.parametrize("acao", list(Acao))
def test_trash_change_requires_read_and_action_capability(cadastro, acao):
    principal = object()
    operation = "delete" if acao in (Acao.EXCLUIR, Acao.RESTAURAR) else "update"
    with patch("app.modules.lixeira.router.require_capability") as gate:
        assert _require_trash_change(cadastro, acao, principal) is principal
        assert gate.call_args_list == [call(principal, f"{cadastro}:read"),
                                       call(principal, f"{cadastro}:{operation}")]
        gate.side_effect = [None, HTTPException(403, "Acesso negado")]
        with pytest.raises(HTTPException) as exc:
            _require_trash_change(cadastro, acao, principal)
        assert exc.value.status_code == 403
