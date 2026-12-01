from fastapi.testclient import TestClient

from app.main import create_app
from app.modules.usuarios.schemas import UsuarioInput


def test_auth_me_requires_bearer_token():
    client = TestClient(create_app(storage_backend="memory"))
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_auth_me_rejects_non_bearer_authorization_scheme():
    client = TestClient(create_app(storage_backend="memory"))

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Basic dXNlcjpwYXNz"},
    )

    assert response.status_code == 401


def test_auth_me_accepts_verified_google_identity_and_internal_active_user():
    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": "google-123",
        "email": "admin@example.com",
        "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(
            email="admin@example.com",
            nome="Admin de teste",
            loja="Bravo Shadow",
            cargo="Gestor",
            perfil="Admin",
            status="Ativo",
        )
    )

    client = TestClient(application)
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-de-teste"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["subject"] == "google-123"
    assert body["email"] == "admin@example.com"
    assert body["profile"] == "Admin"
    assert body["status"] == "Ativo"
    assert body["capabilities"]
    assert body["capabilities"] == sorted(set(body["capabilities"]))


def test_auth_me_denies_unknown_google_email():
    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": "google-456",
        "email": "unknown@example.com",
        "email_verified": True,
    }
    response = TestClient(application).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-de-teste"},
    )
    assert response.status_code == 403


def test_auth_me_denies_invalid_google_token():
    application = create_app(storage_backend="memory")

    def reject(token):
        raise ValueError("invalid token")

    application.state.google_token_verifier = reject
    response = TestClient(application).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-invalido"},
    )
    assert response.status_code == 401

def test_auth_me_returns_service_unavailable_when_google_is_not_configured(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    client = TestClient(create_app(storage_backend="memory"))

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-de-teste"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Autenticação Google não configurada no servidor."


def test_auth_me_rejects_google_identity_without_verified_email():
    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": "google-unverified",
        "email": "admin@example.com",
        "email_verified": False,
    }
    application.state.services.usuarios.create(
        UsuarioInput(
            email="admin@example.com",
            nome="Admin de teste",
            loja="Bravo Shadow",
            cargo="Gestor",
            perfil="Admin",
            status="Ativo",
        )
    )

    response = TestClient(application).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-de-teste"},
    )

    assert response.status_code == 401


def test_public_auth_config_script_is_disabled_without_postgres(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "846780362249-example.apps.googleusercontent.com")
    client = TestClient(create_app(storage_backend="memory"))

    response = client.get("/api/v1/auth/config.js")

    assert response.status_code == 200
    assert '"enabled":false' in response.text
    assert '"clientId":null' in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_public_auth_config_script_enables_google_only_for_postgres_shadow(monkeypatch):
    client_id = "846780362249-example.apps.googleusercontent.com"
    monkeypatch.setenv("GOOGLE_CLIENT_ID", client_id)
    application = create_app(
        storage_backend="postgres",
        postgres_connection_factory=lambda: None,
    )

    response = TestClient(application).get("/api/v1/auth/config.js")

    assert response.status_code == 200
    assert '"enabled":true' in response.text
    assert client_id in response.text
    assert "window.location.origin" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_auth_me_returns_capabilities_from_internal_operator_profile_only():
    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": "google-operator-123",
        "email": "operador@example.com",
        "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(
            email="operador@example.com",
            nome="Operador de teste",
            loja="Bravo Shadow",
            cargo="Operação",
            perfil="Operador",
            status="Ativo",
        )
    )

    response = TestClient(application).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token-de-teste"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["profile"] == "Operador"
    assert "financeiro:read" in body["capabilities"]
    assert "usuarios:read" not in body["capabilities"]
    assert "usuarios:create" not in body["capabilities"]
    assert body["capabilities"] == sorted(set(body["capabilities"]))



def test_preview_master_uses_verified_subject_and_stays_off_by_default(monkeypatch):
    from app.modules.auth import router as auth_router_module

    monkeypatch.delenv("BRAVO_MASTER_PREVIEW_CHECK", raising=False)
    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": "google-master", "email": "admin@example.com", "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(email="admin@example.com", nome="Master de teste",
                     cargo="Gestor", perfil="Admin")
    )
    application.state.storage_backend = "postgres"
    checks = []

    def check(subject):
        checks.append(subject)
        return subject == "google-master"

    monkeypatch.setattr(auth_router_module, "_preview_is_master", check)
    with TestClient(application) as client:
        headers = {"Authorization": "Bearer synthetic"}
        assert "is_master" not in client.get("/api/v1/auth/me", headers=headers).json()
        assert not checks
        monkeypatch.setenv("BRAVO_MASTER_PREVIEW_CHECK", "true")
        assert client.get("/api/v1/auth/me?subject=arbitrary", headers=headers).json()["is_master"]
        assert checks == ["google-master"]



def test_master_approval_rehearsal_requires_the_linked_google_identity(monkeypatch):
    from app.modules.auth import router as auth_router_module

    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": token, "email": "admin@example.com", "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(email="admin@example.com", nome="Master fictício",
                     cargo="Gestor", perfil="Admin")
    )
    application.state.storage_backend = "postgres"
    monkeypatch.setattr(auth_router_module, "_preview_is_master", lambda subject: subject == "master-ficticio")
    url = "/api/v1/auth/master/review-rehearsal"
    master = {"Authorization": "Bearer master-ficticio"}
    other = {"Authorization": "Bearer outro-admin"}
    with TestClient(application) as client:
        monkeypatch.delenv("BRAVO_MASTER_PREVIEW_CHECK", raising=False)
        assert client.post(url, headers=master).status_code == 404
        monkeypatch.setenv("BRAVO_MASTER_PREVIEW_CHECK", "true")
        assert client.post(url).status_code == 401
        assert client.post(url, headers=other, json={"subject": "master-ficticio"}).status_code == 403
        response = client.post(url, headers=master, json={"records": 1})
        assert response.status_code == 200
        assert response.json() == {
            "simulation": True, "batch": "tyflex-homologacao", "records": 167,
        }



def test_review_draft_uses_only_verified_subject_and_limits_response(monkeypatch):
    import hashlib
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.modules.auth import router as auth_router_module

    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": token, "email": "admin@example.com", "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(email="admin@example.com", nome="Master fictício",
                     cargo="Gestor", perfil="Admin")
    )
    application.state.storage_backend = "postgres"
    expected = {"destination": "tyflex-ficticio", "counts": {"moradores": 128},
                "manifest_sha256": "a" * 64}

    def execute(sql, params):
        assert sql == "SELECT bravo_shadow.preview_tyflex_review_metadata(%s)"
        digest = hashlib.sha256(b"master-ficticio").hexdigest()
        value = {**expected, "private_field": "omit"} if params == (digest,) else None
        return SimpleNamespace(fetchone=lambda: (value,))

    monkeypatch.setenv("BRAVO_MASTER_PREVIEW_CHECK", "true")
    monkeypatch.setattr(auth_router_module, "create_postgres_connection_factory",
                        lambda: lambda: nullcontext(SimpleNamespace(execute=execute)))
    url = "/api/v1/auth/master/review-draft"
    with TestClient(application) as client:
        assert client.get(url).status_code == 401
        assert client.get(url + "?subject=master-ficticio",
                          headers={"Authorization": "Bearer outro-admin"}).status_code == 403
        response = client.get(url, headers={"Authorization": "Bearer master-ficticio"})
        assert response.status_code == 200
        assert response.json() == expected



def test_manifest_review_registers_only_linked_master_and_exact_hash(monkeypatch):
    import hashlib
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.modules.auth import router as auth_router_module

    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": token, "email": "admin@example.com", "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(email="admin@example.com", nome="Master fictício", cargo="Gestor", perfil="Admin")
    )
    application.state.storage_backend = "postgres"
    expected_hash = "a" * 64
    expected_digest = hashlib.sha256(b"master-ficticio").hexdigest()

    def execute(sql, params):
        assert sql == "SELECT bravo_shadow.preview_record_tyflex_manifest_review(%s, %s)"
        return SimpleNamespace(fetchone=lambda: (params == (expected_digest, expected_hash),))

    monkeypatch.setenv("BRAVO_MASTER_PREVIEW_CHECK", "true")
    monkeypatch.setattr(auth_router_module, "create_postgres_connection_factory",
                        lambda: lambda: nullcontext(SimpleNamespace(execute=execute)))
    url = "/api/v1/auth/master/review-draft"
    master = {"Authorization": "Bearer master-ficticio"}
    other = {"Authorization": "Bearer outro-admin"}
    payload = {"manifest_sha256": expected_hash}
    with TestClient(application) as client:
        assert client.post(url, json=payload).status_code == 401
        assert client.post(url, headers=other, json=payload).status_code == 403
        assert client.post(url, headers=master, json={"manifest_sha256": "b" * 64}).status_code == 403
        assert client.post(url, headers=master, json={"manifest_sha256": "invalid"}).status_code == 422
        assert client.post(url, headers=master, json={**payload, "approve_import": True}).status_code == 422
        response = client.post(url, headers=master, json=payload)
        assert response.status_code == 200
        assert response.json() == {"recorded": True, "manifest_sha256": expected_hash}


def test_master_stock_access_check_is_read_only_and_restricted(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.modules.auth import router as auth_router_module

    application = create_app(storage_backend="memory")
    application.state.google_token_verifier = lambda token: {
        "sub": token, "email": "admin@example.com", "email_verified": True,
    }
    application.state.services.usuarios.create(
        UsuarioInput(email="admin@example.com", nome="Master fictício",
                     cargo="Gestor", perfil="Admin")
    )
    application.state.storage_backend = "postgres"
    monkeypatch.setattr(auth_router_module, "_preview_is_master",
                        lambda subject: subject == "master-ficticio")
    queries = []

    def execute(sql):
        queries.append(sql)
        assert sql.strip().startswith("SELECT")
        return SimpleNamespace(fetchone=lambda: (True, False, False, False, False, False))

    monkeypatch.setattr(auth_router_module, "create_postgres_connection_factory",
                        lambda: lambda: nullcontext(SimpleNamespace(execute=execute)))
    url = "/api/v1/auth/master/stock-access-check"
    master = {"Authorization": "Bearer master-ficticio"}
    other = {"Authorization": "Bearer outro-admin"}
    with TestClient(application) as client:
        monkeypatch.delenv("BRAVO_MASTER_PREVIEW_CHECK", raising=False)
        assert client.get(url, headers=master).status_code == 404
        monkeypatch.setenv("BRAVO_MASTER_PREVIEW_CHECK", "true")
        assert client.get(url).status_code == 401
        assert client.get(url, headers=other).status_code == 403
        assert queries == []
        response = client.get(url, headers=master)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "restricted_role": True, "supplier_read": False, "origin_read": False,
            "lock_code_read": False, "item_insert": False, "item_update": False,
        }
        assert len(queries) == 1
        assert url not in client.get("/openapi.json").json()["paths"]
