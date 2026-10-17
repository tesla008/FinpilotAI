"""Session cookie attributes. A browser silently drops SameSite=Lax cookies on
cross-site requests (Netlify frontend -> Render API), so a deployment that
serves the frontend over https must get SameSite=None; Secure — even if
APP_ENV was never set."""
import pytest
from fastapi import Response

from app.core import security


def cookie_headers(monkeypatch, *, app_env, cors_origins, frontend_url="http://localhost:5173") -> list[str]:
    monkeypatch.setattr(security.settings, "app_env", app_env)
    monkeypatch.setattr(security.settings, "cors_origins", cors_origins)
    monkeypatch.setattr(security.settings, "frontend_url", frontend_url)
    response = Response()
    security.set_auth_cookies(response, "access-token", "refresh-token")
    return [v.decode() for k, v in response.raw_headers if k == b"set-cookie"]


def test_local_development_keeps_lax_non_secure_cookies(monkeypatch):
    headers = cookie_headers(monkeypatch, app_env="development", cors_origins=["http://localhost:5173"])
    assert len(headers) == 2
    for h in headers:
        assert "samesite=lax" in h.lower()
        assert "secure" not in h.lower().replace("samesite", "")  # plain http://localhost needs non-Secure cookies
        assert "httponly" in h.lower()


def test_production_env_gets_samesite_none_secure(monkeypatch):
    headers = cookie_headers(monkeypatch, app_env="production", cors_origins=["https://app.example.com"])
    for h in headers:
        assert "samesite=none" in h.lower()
        assert "; secure" in h.lower()
        assert "httponly" in h.lower()


@pytest.mark.parametrize(
    "cors_origins, frontend_url",
    [
        (["https://finpilot-ai-tesla008.netlify.app"], "http://localhost:5173"),  # FRONTEND_URL forgotten too
        (["http://localhost:5173"], "https://finpilot-ai-tesla008.netlify.app"),
        (["http://localhost:5173", "https://finpilot-ai-tesla008.netlify.app"], "http://localhost:5173"),
    ],
)
def test_forgotten_app_env_on_an_https_deployment_still_gets_cross_site_cookies(monkeypatch, cors_origins, frontend_url):
    # APP_ENV defaults to "development"; this is the real-world misconfiguration.
    headers = cookie_headers(monkeypatch, app_env="development", cors_origins=cors_origins, frontend_url=frontend_url)
    for h in headers:
        assert "samesite=none" in h.lower(), h
        assert "; secure" in h.lower(), h


def test_http_only_origins_in_development_are_not_treated_as_cross_site(monkeypatch):
    monkeypatch.setattr(security.settings, "cors_origins", ["http://localhost:5173", "http://127.0.0.1:5173"])
    monkeypatch.setattr(security.settings, "frontend_url", "http://localhost:5173")
    assert security.is_cross_site_deployment() is False
