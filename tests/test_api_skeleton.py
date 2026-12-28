"""Deploy-skeleton tests for api/main.py.

Scope: /health and the static mount of ui/ only. No business endpoints
(/api/*) exist yet — those are Phase 3/4's job.
"""
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_health_ok():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_root_serves_dashboard_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" in resp.text or "<!doctype html>" in resp.text.lower()


def test_health_route_not_shadowed_by_static_mount():
    # Route order matters: /health is registered before the "/" StaticFiles
    # mount, so it must still resolve to the health handler and not to a
    # (nonexistent) ui/health file/404 from the static mount.
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
