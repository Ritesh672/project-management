def test_health_reports_ok_with_database(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_unknown_route_returns_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_openapi_docs_are_served(client):
    assert client.get("/openapi.json").status_code == 200
