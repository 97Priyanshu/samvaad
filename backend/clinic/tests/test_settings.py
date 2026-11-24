import os
import pytest
from django.core.exceptions import ImproperlyConfigured
import dj_database_url


def compute_settings(env):
    """
    Simulates the settings logic from config.settings for unit testing.
    """
    debug = (env.get("DEBUG") or env.get("DJANGO_DEBUG", "False")).lower() in ("true", "1", "t", "yes")

    default_secret = "django-insecure-#$9_!gh#!^0%8@@!bn^u)io1m#vc5a9)mkwu2ktv@ql5gvc-!2"
    secret_key = env.get("SECRET_KEY") or env.get("DJANGO_SECRET_KEY")

    if not secret_key:
        if debug:
            secret_key = default_secret
        else:
            raise ImproperlyConfigured("SECRET_KEY environment variable is required when DEBUG is False.")
    elif not debug and secret_key == default_secret:
        raise ImproperlyConfigured("SECRET_KEY cannot use the default insecure key when DEBUG is False.")

    allowed_hosts_str = env.get("ALLOWED_HOSTS") or env.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")
    allowed_hosts = [h.strip() for h in allowed_hosts_str.split(",") if h.strip()]

    render_host = env.get("RENDER_EXTERNAL_HOSTNAME")
    if render_host and render_host not in allowed_hosts:
        allowed_hosts.append(render_host)

    csrf_trusted_str = env.get("CSRF_TRUSTED_ORIGINS", "")
    csrf_trusted = [origin.strip() for origin in csrf_trusted_str.split(",") if origin.strip()]
    if render_host:
        render_origin = f"https://{render_host}"
        if render_origin not in csrf_trusted:
            csrf_trusted.append(render_origin)

    cors_origins_env = env.get("CORS_ALLOWED_ORIGINS")
    if cors_origins_env is not None and cors_origins_env.strip():
        cors_allowed_origins = [
            origin.strip().rstrip('/')
            for origin in cors_origins_env.split(',')
            if origin.strip().rstrip('/')
        ]
    else:
        cors_allowed_origins = [
            'http://localhost:5173',
        ]

    default_db_url = (
        f"postgresql://{env.get('DB_USER', 'clinic')}:{env.get('DB_PASSWORD', 'clinic_pass')}"
        f"@{env.get('DB_HOST', 'localhost')}:{env.get('DB_PORT', '5433')}/{env.get('DB_NAME', 'clinic')}"
    )

    db_config = dj_database_url.config(
        default=env.get("DATABASE_URL", default_db_url),
        conn_max_age=600,
        conn_health_checks=True,
    )

    return {
        "DEBUG": debug,
        "SECRET_KEY": secret_key,
        "ALLOWED_HOSTS": allowed_hosts,
        "CSRF_TRUSTED_ORIGINS": csrf_trusted,
        "CORS_ALLOWED_ORIGINS": cors_allowed_origins,
        "DB_CONFIG": db_config,
    }


class TestSettingsLogic:
    def test_debug_defaults_to_false_in_production(self):
        result = compute_settings({"SECRET_KEY": "a-secure-production-secret-key"})
        assert result["DEBUG"] is False

    def test_debug_respects_env(self):
        result = compute_settings({"DEBUG": "True", "SECRET_KEY": "some-key"})
        assert result["DEBUG"] is True

        result_f = compute_settings({"DEBUG": "False", "SECRET_KEY": "some-key"})
        assert result_f["DEBUG"] is False

    def test_secret_key_required_when_debug_off(self):
        with pytest.raises(ImproperlyConfigured, match="SECRET_KEY environment variable is required"):
            compute_settings({"DEBUG": "False"})

    def test_secret_key_cannot_be_insecure_default_when_debug_off(self):
        insecure_key = "django-insecure-#$9_!gh#!^0%8@@!bn^u)io1m#vc5a9)mkwu2ktv@ql5gvc-!2"
        with pytest.raises(ImproperlyConfigured, match="cannot use the default insecure key"):
            compute_settings({"DEBUG": "False", "SECRET_KEY": insecure_key})

    def test_secret_key_falls_back_to_default_when_debug_on(self):
        result = compute_settings({"DEBUG": "True"})
        assert "django-insecure" in result["SECRET_KEY"]

    def test_allowed_hosts_parsing(self):
        result = compute_settings({
            "DEBUG": "True",
            "ALLOWED_HOSTS": "api.clinic.com, clinic.onrender.com , localhost",
        })
        assert result["ALLOWED_HOSTS"] == ["api.clinic.com", "clinic.onrender.com", "localhost"]

    def test_render_external_hostname_appended(self):
        result = compute_settings({
            "DEBUG": "True",
            "ALLOWED_HOSTS": "127.0.0.1",
            "RENDER_EXTERNAL_HOSTNAME": "samvaad-api.onrender.com",
        })
        assert "samvaad-api.onrender.com" in result["ALLOWED_HOSTS"]
        assert "https://samvaad-api.onrender.com" in result["CSRF_TRUSTED_ORIGINS"]

    def test_csrf_trusted_origins_parsing(self):
        result = compute_settings({
            "DEBUG": "True",
            "CSRF_TRUSTED_ORIGINS": "https://frontend.vercel.app, https://samvaad.com",
        })
        assert result["CSRF_TRUSTED_ORIGINS"] == ["https://frontend.vercel.app", "https://samvaad.com"]

    def test_database_url_from_env(self):
        result = compute_settings({
            "DEBUG": "True",
            "DATABASE_URL": "postgresql://render_user:secret_pass@dpg-abc123-a.oregon-postgres.render.com/render_db",
        })
        assert result["DB_CONFIG"]["HOST"] == "dpg-abc123-a.oregon-postgres.render.com"
        assert result["DB_CONFIG"]["NAME"] == "render_db"
        assert result["DB_CONFIG"]["USER"] == "render_user"
        assert result["DB_CONFIG"]["PASSWORD"] == "secret_pass"
        assert result["DB_CONFIG"]["CONN_MAX_AGE"] == 600

    def test_database_url_fallback_port_5433(self):
        result = compute_settings({
            "DEBUG": "True",
        })
        assert result["DB_CONFIG"]["PORT"] == 5433
        assert result["DB_CONFIG"]["NAME"] == "clinic"
        assert result["DB_CONFIG"]["HOST"] == "localhost"

    def test_cors_allowed_origins_default_to_localhost_5173(self):
        result = compute_settings({
            "DEBUG": "True",
        })
        assert result["CORS_ALLOWED_ORIGINS"] == ["http://localhost:5173"]

    def test_cors_allowed_origins_parsing_and_trimming(self):
        result = compute_settings({
            "DEBUG": "True",
            "CORS_ALLOWED_ORIGINS": " http://localhost:5173/ , https://samvaad-dusky.vercel.app/ , https://preview.example.com ",
        })
        assert result["CORS_ALLOWED_ORIGINS"] == [
            "http://localhost:5173",
            "https://samvaad-dusky.vercel.app",
            "https://preview.example.com",
        ]

    def test_cors_allowed_origins_empty_string_falls_back_to_default(self):
        result = compute_settings({
            "DEBUG": "True",
            "CORS_ALLOWED_ORIGINS": "   ",
        })
        assert result["CORS_ALLOWED_ORIGINS"] == ["http://localhost:5173"]

