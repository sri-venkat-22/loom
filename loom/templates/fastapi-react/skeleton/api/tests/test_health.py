from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_health():
    for path in ("/health", "/api/health"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_unknown_routes_are_404():
    assert client.get("/api/nope").status_code == 404
