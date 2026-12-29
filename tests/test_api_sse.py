"""tests/test_api_sse.py — P5-2 live replay + SSE tests.

Covers this task's two acceptance criteria:
  1. `test_stream_receives_alert_event_during_replay` — reads >= 1 `alert`
     event off `GET /api/stream` during a fast `POST /api/run` replay.
  2. `test_frames_and_alerts_readable_during_replay` — fires repeated
     `/api/frames` / `/api/alerts` GETs while a replay is actively writing,
     asserting none of them ever hit "database is locked" (or any 5xx).

Plus direct tests of the idempotency/concurrency guard (ARCHITECTURE.md §8)
and of `api/sse.py`'s `Broadcaster`/`format_sse` helpers in isolation.

Why criterion 1 needs a REAL server (not `fastapi.testclient.TestClient`):
Starlette's `TestClient` (and `httpx.ASGITransport` generally) drives the
whole ASGI app call through a single `await self.app(scope, receive, send)`
and only builds its `Response` object once that call returns -- which, for
a `StreamingResponse` whose generator runs until the client disconnects (as
`GET /api/stream`'s does, correctly, in production), never happens within
one `TestClient` call. Confirmed empirically while writing this test: even
just opening `with client.stream("GET", "/api/stream") as resp:` deadlocks
before `resp.status_code` is available, because the transport fully drains
the body server-side first. A real server (`uvicorn`, spawned as a
subprocess against a real TCP port) uses real sockets, which support
genuine incremental/partial reads, so this test spins one up via the
`live_server` fixture below instead.

Every other test here reuses the same `TestClient` pattern as
tests/test_api_endpoints.py (safe: none of them touch the indefinite
`/api/stream` generator), and polls `api.routes._replay_in_progress` back
down to `False` (with a generous timeout) before returning, so no
background replay thread from one test is still running (and sleeping)
when the next test's `TestClient` -- which reuses the very same
`api.main.app` / `api.routes` module globals -- starts. `_reset_replay_flag`
(autouse) additionally forces a clean flag at the start and end of every
test as a belt-and-braces reset, independent of whether a given test's own
polling loop completed in time.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import api.routes as routes
from api.main import app
from api.sse import Broadcaster, format_sse

_REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _reset_replay_flag():
    """Force `_replay_in_progress` to a clean `False` before and after every
    test in this file -- see module docstring."""
    routes._replay_in_progress = False
    yield
    routes._replay_in_progress = False


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Yield `(TestClient, db_path)` for a fresh, empty DB seeded by the
    app's own startup lifespan (same fixture shape as test_api_endpoints.py)."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DOCKMIND_DB_PATH", str(db_path))
    with TestClient(app) as c:
        yield c, str(db_path)


def _wait_for_replay_to_finish(timeout: float = 10.0) -> None:
    """Poll `api.routes._replay_in_progress` back down to `False`, so a
    test's background replay thread is confirmed finished (not left
    sleeping) before the test returns -- see module docstring."""
    deadline = time.time() + timeout
    while routes._replay_in_progress and time.time() < deadline:
        time.sleep(0.05)


def _find_free_port() -> int:
    """Ask the OS for a free local TCP port (bind to port 0, read it back,
    close immediately) -- used to give the `live_server` fixture below its
    own address, avoiding collisions with any other test/process."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live_server(tmp_path):
    """Spawn a real `uvicorn` subprocess serving `api.main:app` on a free
    local port, with its own throwaway `DOCKMIND_DB_PATH`, and yield its
    base URL. See the module docstring for why a real server (real sockets)
    is required for the SSE streaming test -- `TestClient` cannot do it.
    Terminates the subprocess (and waits for it) on teardown.
    """
    db_path = tmp_path / "live.db"
    port = _find_free_port()
    env = os.environ.copy()
    env["DOCKMIND_DB_PATH"] = str(db_path)
    env["DOCKMIND_LLM_MODE"] = "offline"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=str(_REPO_ROOT),
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 20
        started = False
        while time.time() < deadline:
            if proc.poll() is not None:
                pytest.fail(f"live server process exited early with code {proc.returncode}")
            try:
                r = httpx.get(f"{base_url}/health", timeout=1)
                if r.status_code == 200:
                    started = True
                    break
            except Exception:
                pass
            time.sleep(0.2)
        if not started:
            pytest.fail("live uvicorn server did not become healthy in time")
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


# ---------------------------------------------------------------------------
# Acceptance criterion 1: >= 1 `alert` event read off the SSE stream during
# a fast replay. Needs `live_server` (see module docstring).
# ---------------------------------------------------------------------------
def test_stream_receives_alert_event_during_replay(live_server):
    base_url = live_server
    alert_seen = False
    frame_or_log_seen = False

    with httpx.Client(timeout=30.0) as client:
        with client.stream("GET", f"{base_url}/api/stream") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")

            # The GET /api/stream connection (and its broadcaster
            # subscription) is already established -- the line above only
            # returns once the server has sent response headers -- so
            # triggering the replay now can't race past any early event.
            run_resp = client.post(f"{base_url}/api/run", params={"scenario": "day1", "speed": 100000})
            assert run_resp.status_code == 200
            assert run_resp.json()["status"] == "started"

            current_event = None
            seen_kinds: set[str] = set()
            for line in resp.iter_lines():
                if line.startswith("event:"):
                    current_event = line.split(":", 1)[1].strip()
                    seen_kinds.add(current_event)
                    if current_event in ("frame", "log"):
                        frame_or_log_seen = True
                elif line.startswith("data:") and current_event == "alert":
                    assert '"alert_id"' in line  # a real Alert payload, not a placeholder
                    alert_seen = True
                    break

    assert alert_seen, "never read an alert event off /api/stream during the replay"
    assert frame_or_log_seen, "expected at least one frame/log event too, saw only alert(s)"


# ---------------------------------------------------------------------------
# Acceptance criterion 2: concurrent /api/frames + /api/alerts reads during
# an active replay never hit "database is locked" / any 5xx.
# ---------------------------------------------------------------------------
def test_frames_and_alerts_readable_during_replay(client):
    c, _ = client
    run_resp = c.post("/api/run", params={"scenario": "day1", "speed": 20000})
    assert run_resp.status_code == 200

    errors = []
    deadline = time.time() + 10
    polls = 0
    while routes._replay_in_progress and time.time() < deadline:
        polls += 1
        r1 = c.get("/api/frames")
        r2 = c.get("/api/alerts")
        for r in (r1, r2):
            if r.status_code >= 500 or "database is locked" in r.text.lower():
                errors.append((r.status_code, r.text))
        time.sleep(0.05)

    assert polls > 0, "replay finished before any concurrent read was issued -- test didn't exercise concurrency"
    assert errors == [], f"concurrent reads failed during replay: {errors}"
    assert not routes._replay_in_progress, "replay never finished within the test timeout"


# ---------------------------------------------------------------------------
# Idempotency/concurrency guard (ARCHITECTURE.md §8).
# ---------------------------------------------------------------------------
def test_run_rejects_concurrent_trigger(client):
    """A second POST /api/run while `_replay_in_progress` is already True
    gets a clear 409, never a second overlapping writer. Flips the flag
    directly rather than racing a real background thread, so this is a
    deterministic test of the guard itself."""
    c, _ = client
    routes._replay_in_progress = True
    resp = c.post("/api/run", params={"scenario": "day1", "speed": 1})
    assert resp.status_code == 409
    assert resp.json() == {"detail": "replay already in progress"}


def test_run_allows_a_new_trigger_once_previous_finished(client):
    """Once `_replay_in_progress` is back to False (previous replay done),
    a new /api/run is accepted normally."""
    c, _ = client
    resp = c.post("/api/run", params={"scenario": "day1", "speed": 100000})
    assert resp.status_code == 200
    assert resp.json()["status"] == "started"
    _wait_for_replay_to_finish()


# ---------------------------------------------------------------------------
# api/sse.py helpers, in isolation (no FastAPI app involved).
# ---------------------------------------------------------------------------
def test_format_sse_shape():
    msg = format_sse("alert", {"alert_id": "A-1", "message": "hi"})
    assert msg.startswith("event: alert\n")
    assert 'data: {"alert_id": "A-1", "message": "hi"}' in msg
    assert msg.endswith("\n\n")


def test_format_sse_handles_pydantic_model():
    from datetime import datetime, timezone

    from shared.models import LogLine

    line = LogLine(ts=datetime(2026, 1, 1, tzinfo=timezone.utc), frame_id="F-000001", entity_id=None, message="hi.")
    msg = format_sse("log", line)
    assert msg.startswith("event: log\n")
    assert '"message": "hi."' in msg


def test_broadcaster_publish_fans_out_to_every_subscriber():
    b = Broadcaster()
    q1 = b.subscribe()
    q2 = b.subscribe()
    b.publish_threadsafe("frame", {"frame_id": "F-1"})
    assert q1.get_nowait() == ("frame", {"frame_id": "F-1"})
    assert q2.get_nowait() == ("frame", {"frame_id": "F-1"})


def test_broadcaster_unsubscribe_stops_delivery():
    b = Broadcaster()
    q = b.subscribe()
    b.unsubscribe(q)
    b.publish_threadsafe("log", {"message": "x"})
    assert q.empty()


def test_broadcaster_publish_never_raises_on_bad_subscriber():
    """A subscriber queue that raises on put_nowait must never abort the
    publish call for the other subscribers (mirrors run_scenario()'s own
    on_event() crash-isolation guarantee)."""

    class _ExplodingQueue:
        def put_nowait(self, item):
            raise RuntimeError("boom")

    b = Broadcaster()
    b._subscribers.add(_ExplodingQueue())
    good = b.subscribe()
    b.publish_threadsafe("alert", {"alert_id": "A-1"})  # must not raise
    assert good.get_nowait() == ("alert", {"alert_id": "A-1"})
