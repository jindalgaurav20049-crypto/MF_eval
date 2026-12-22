"""Production settings: safe defaults, URL forms that hosts hand out, and CORS."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings, normalize_database_url
from app.main import app


def make(**values):
    return Settings(_env_file=None, **values)


def test_a_postgres_url_from_a_host_is_converted_for_sqlalchemy():
    assert normalize_database_url("postgres://u:p@host/db") == "postgresql://u:p@host/db"
    assert normalize_database_url("postgresql://u:p@host/db") == "postgresql://u:p@host/db"
    assert normalize_database_url(None) is None


def test_the_setting_converts_the_url_and_keeps_ssl_options():
    s = make(database_url="postgres://u:p@ep-x.neon.tech/neondb?sslmode=require")
    assert s.database_url == "postgresql://u:p@ep-x.neon.tech/neondb?sslmode=require"


def test_production_refuses_a_weak_secret_key():
    for weak in ("change-me", "change-me-in-production-use-random-32-char-string", "Secret"):
        with pytest.raises(ValidationError, match="SECRET_KEY"):
            make(app_env="production", secret_key=weak)


def test_production_accepts_a_real_secret_key():
    assert make(app_env="production", secret_key="x" * 40).app_env == "production"


def test_development_allows_the_default_secret_key():
    assert make(app_env="development").secret_key == "change-me"


def test_cors_origins_are_split_and_trimmed():
    s = make(cors_origins=" https://fundlens.example.com , http://localhost:8081 ,")
    assert s.cors_origin_list == ["https://fundlens.example.com", "http://localhost:8081"]
    assert make().cors_origin_list == ["*"]


def test_the_api_answers_browser_requests_from_another_site_without_credentials():
    client = TestClient(app)
    response = client.get("/health", headers={"Origin": "https://example.com"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers
