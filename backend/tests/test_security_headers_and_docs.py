import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.config
import backend.main


def _load_app_with_debug(monkeypatch, debug_value: str):
    """Reload config and main with the given DEBUG flag and return the FastAPI app."""
    monkeypatch.setenv("DEBUG", debug_value)
    importlib.reload(backend.config)
    importlib.reload(backend.main)
    return backend.main.app


@pytest.fixture(autouse=True)
def _restore_default_app(monkeypatch):
    """Restore DEBUG=False module state after each test."""
    yield
    monkeypatch.setenv("DEBUG", "False")
    importlib.reload(backend.config)
    importlib.reload(backend.main)


def test_security_headers_present_on_health_prod(monkeypatch):
    app = _load_app_with_debug(monkeypatch, "False")
    with TestClient(app) as client:
        resp = client.get("/health")

    assert resp.status_code == 200
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in resp.headers["Permissions-Policy"]
    assert resp.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
    assert resp.headers.get("Cache-Control") != "no-store"


def test_hsts_omitted_on_http_when_debug_true_but_set_for_https_proxy(monkeypatch):
    app = _load_app_with_debug(monkeypatch, "True")
    with TestClient(app) as client:
        http_resp = client.get("/health")
        https_proxy_resp = client.get("/health", headers={"X-Forwarded-Proto": "https"})

    assert "Strict-Transport-Security" not in http_resp.headers
    assert https_proxy_resp.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_api_responses_set_cache_control_no_store_and_preserve_cors(monkeypatch):
    app = _load_app_with_debug(monkeypatch, "False")
    with TestClient(app) as client:
        api_resp = client.get("/api/candidate/status")
        assert api_resp.status_code == 200
        assert api_resp.headers["Cache-Control"] == "no-store"
        assert api_resp.headers["X-Content-Type-Options"] == "nosniff"

        preflight = client.options(
            "/api/candidate/status",
            headers={
                "Origin": "https://nipun-platform.web.app",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["Access-Control-Allow-Origin"] == "https://nipun-platform.web.app"
        assert preflight.headers["X-Content-Type-Options"] == "nosniff"
        assert preflight.headers.get("Cache-Control") != "no-store"


def test_docs_disabled_by_default_when_debug_false(monkeypatch):
    app = _load_app_with_debug(monkeypatch, "False")
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            resp = client.get(path)
            assert resp.status_code == 404, f"Expected 404 for {path} when DEBUG=False"


def test_docs_enabled_when_debug_true(monkeypatch):
    app = _load_app_with_debug(monkeypatch, "True")
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            resp = client.get(path)
            assert resp.status_code == 200, f"Expected 200 for {path} when DEBUG=True"


def test_firebase_json_security_headers_and_csp():
    firebase_path = Path(__file__).resolve().parents[2] / "firebase.json"
    data = json.loads(firebase_path.read_text(encoding="utf-8"))

    headers_rules = data["hosting"]["headers"]
    global_rule = next(rule for rule in headers_rules if rule["source"] == "**")
    header_map = {h["key"]: h["value"] for h in global_rule["headers"]}

    assert header_map["X-Content-Type-Options"] == "nosniff"
    assert header_map["X-Frame-Options"] == "DENY"
    assert header_map["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in header_map["Permissions-Policy"]

    csp = header_map["Content-Security-Policy-Report-Only"]
    for required_origin in (
        "https://www.gstatic.com",
        "https://apis.google.com",
        "https://fonts.googleapis.com",
        "https://fonts.gstatic.com",
        "https://accounts.google.com",
        "https://ai-resume-screener-backend-t2e0.onrender.com",
    ):
        assert required_origin in csp
