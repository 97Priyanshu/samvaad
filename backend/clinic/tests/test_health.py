import pytest
from django.test import Client


@pytest.mark.django_db
class TestHealthCheckEndpoint:
    def test_health_check_returns_200_ok(self):
        client = Client()
        response = client.get("/api/health/")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert response["Content-Type"] == "application/json"

    def test_health_check_does_not_require_auth(self):
        client = Client()
        # No Authorization header, no X-Agent-Key header
        response = client.get("/api/health/")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_check_does_not_touch_database(self, django_assert_num_queries):
        client = Client()
        with django_assert_num_queries(0):
            response = client.get("/api/health/")
            assert response.status_code == 200

    def test_health_check_rejects_non_get_methods(self):
        client = Client()
        response = client.post("/api/health/", {})
        assert response.status_code == 405
