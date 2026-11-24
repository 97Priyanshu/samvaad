import pytest
from django.test import Client, override_settings


@pytest.mark.django_db
class TestCorsHeaders:
    def test_allowed_origin_gets_access_control_allow_origin(self):
        client = Client()
        response = client.get(
            "/api/health/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        assert response.status_code == 200
        assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"

    def test_disallowed_origin_does_not_get_allow_origin_header(self):
        client = Client()
        response = client.get(
            "/api/health/",
            HTTP_ORIGIN="https://malicious-site.example.com",
        )
        assert response.status_code == 200
        assert "Access-Control-Allow-Origin" not in response.headers

    def test_preflight_options_succeeds_without_token(self):
        """
        Preflight OPTIONS request to a protected endpoint (/api/calls/) must succeed
        with 200/204 without any Authorization token, and return proper CORS headers.
        """
        client = Client()
        response = client.options(
            "/api/calls/",
            HTTP_ORIGIN="http://localhost:5173",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization, content-type",
        )
        assert response.status_code == 200
        assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:5173"
        allowed_headers = response.headers.get("Access-Control-Allow-Headers", "").lower()
        assert "authorization" in allowed_headers
        assert "content-type" in allowed_headers

    def test_preflight_options_for_disallowed_origin_does_not_get_allow_origin(self):
        client = Client()
        response = client.options(
            "/api/calls/",
            HTTP_ORIGIN="https://unauthorized-domain.com",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization, content-type",
        )
        assert "Access-Control-Allow-Origin" not in response.headers

    def test_cors_only_applies_to_api_urls(self):
        """
        Non-API endpoints should not have CORS headers attached.
        """
        client = Client()
        response = client.get(
            "/non-api-path/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        assert "Access-Control-Allow-Origin" not in response.headers

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://samvaad-dusky.vercel.app"]
    )
    def test_custom_allowed_origin_from_settings(self):
        client = Client()
        response = client.get(
            "/api/health/",
            HTTP_ORIGIN="https://samvaad-dusky.vercel.app",
        )
        assert response.status_code == 200
        assert response.headers.get("Access-Control-Allow-Origin") == "https://samvaad-dusky.vercel.app"

        # Localhost should now be disallowed with this override
        response_local = client.get(
            "/api/health/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        assert "Access-Control-Allow-Origin" not in response_local.headers
