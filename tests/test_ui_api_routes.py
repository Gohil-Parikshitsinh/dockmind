"""tests/test_ui_api_routes.py — P5-3 acceptance criterion: "a test that
every ui/api.js function hits an existing route (compare to FastAPI's real
route table)".

Approach: statically extract every `/api/...` or `/health` path literal that
`ui/api.js` actually fetches in its REAL (non-MOCK) code path, then check
each one's "shape" (segment-by-segment, with `${...}` JS interpolations and
`{...}` FastAPI path params both treated as wildcards) matches at least one
route FastAPI has actually registered, by introspecting `api.main.app.routes`
directly (not a hardcoded guess at the route table).

JS comments are stripped first so a path mentioned only in prose (e.g.
`getTelemetryPath()`'s doc comment explaining there is NO dedicated
telemetry endpoint) is not mistaken for a real fetch call.
"""
from __future__ import annotations

import re
from pathlib import Path

from api.main import app

API_JS_PATH = Path(__file__).resolve().parents[1] / "ui" / "api.js"


def _strip_js_comments(src: str) -> str:
    """Remove /* ... */ and // ... comments. Good enough for ui/api.js,
    which contains no string literals with a bare `//` inside them (unlike
    ui/app.js, which embeds tile-server URLs -- not touched by this test)."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"//[^\n]*", "", src)
    return src


def _extract_path_literals(src: str) -> list[str]:
    """Find every `/api/...` or `/health` path-shaped substring in the
    (comment-stripped) source, keeping `${...}` interpolations intact so
    `_normalize()` can treat them as wildcard segments."""
    pattern = re.compile(r"/(?:api|health)[\w\-\$\{\}/]*")
    return pattern.findall(src)


def _normalize(path: str) -> list[str]:
    """Segment-wise shape of a path: a `${...}`-style JS interpolation or a
    `{...}`-style FastAPI path param both become a `*` wildcard segment, so
    `/api/alerts/${id}/status` and `/api/alerts/{alert_id}/status` compare
    equal."""
    path = path.split("?")[0]
    segments = [s for s in path.split("/") if s != ""]
    return ["*" if s.startswith("$") or s.startswith("{") else s for s in segments]


def _registered_route_shapes() -> list[list[str]]:
    shapes = []
    for route in app.routes:
        path = getattr(route, "path", None)
        if path:
            shapes.append(_normalize(path))
    return shapes


def test_every_api_js_real_path_matches_a_registered_route():
    src = _strip_js_comments(API_JS_PATH.read_text())
    literals = _extract_path_literals(src)
    assert literals, "expected to find at least one /api or /health path literal in ui/api.js"

    route_shapes = _registered_route_shapes()
    unmatched = []
    for literal in literals:
        shape = _normalize(literal)
        if shape not in route_shapes:
            unmatched.append(literal)

    assert not unmatched, f"ui/api.js references path(s) with no matching FastAPI route: {unmatched}"


def test_api_js_covers_every_api_prefixed_route():
    """The inverse check: every `/api/...` route FastAPI actually serves
    (plus `/health`) is referenced somewhere in ui/api.js's real-mode code,
    so no endpoint from ARCHITECTURE.md §4 was silently left unwired."""
    src = _strip_js_comments(API_JS_PATH.read_text())
    literal_shapes = {tuple(_normalize(p)) for p in _extract_path_literals(src)}

    route_paths = [
        getattr(route, "path", None)
        for route in app.routes
        if getattr(route, "path", "").startswith("/api") or getattr(route, "path", None) == "/health"
    ]
    assert route_paths, "expected api.main.app to register /api/* routes and /health"

    missing = [p for p in route_paths if tuple(_normalize(p)) not in literal_shapes]
    assert not missing, f"FastAPI route(s) not referenced anywhere in ui/api.js: {missing}"
