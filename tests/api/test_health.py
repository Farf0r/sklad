from app import __version__
from app.config import settings


def test_version_identifies_running_release(client, monkeypatch):
    commit = "a" * 40
    monkeypatch.setattr(settings, "release_commit", commit)
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": __version__, "commit": commit}


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok", "version": __version__}


def test_response_has_request_id(client):
    response = client.get("/health")
    assert response.headers.get("X-Request-ID")


def test_unknown_api_route_returns_json_404(client):
    response = client.get("/api/nothing-here")
    assert response.status_code == 404
    assert response.json()["detail"] == "Не найдено"
