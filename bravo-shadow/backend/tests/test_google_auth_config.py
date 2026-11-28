from fastapi.testclient import TestClient

from app.main import create_app


CLIENT_ID = "846780362249-mrg8k8hh8q9vcmmm4cbophuk4tcjdsu9.apps.googleusercontent.com"


def test_public_google_config_is_disabled_for_memory_backend(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    app = create_app(storage_backend="memory")

    response = TestClient(app).get("/api/v1/auth/config.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert '\"enabled\":false' in response.text
    assert CLIENT_ID not in response.text


def test_public_google_config_is_disabled_without_client_id(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    app = create_app(
        storage_backend="postgres",
        postgres_connection_factory=lambda: (_ for _ in ()).throw(
            AssertionError("Configuração pública não deve abrir conexão PostgreSQL.")
        ),
    )

    response = TestClient(app).get("/api/v1/auth/config.js")

    assert response.status_code == 200
    assert '\"enabled\":false' in response.text
    assert '\"clientId\":null' in response.text


def test_public_google_config_enables_only_public_client_id_for_postgres(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    app = create_app(
        storage_backend="postgres",
        postgres_connection_factory=lambda: (_ for _ in ()).throw(
            AssertionError("Configuração pública não deve abrir conexão PostgreSQL.")
        ),
    )

    response = TestClient(app).get("/api/v1/auth/config.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert '\"enabled\":true' in response.text
    assert CLIENT_ID in response.text
    assert "clientSecret" not in response.text
    assert "service_role" not in response.text
