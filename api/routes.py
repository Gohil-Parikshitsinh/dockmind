"""api/routes.py — Phase 5 REST endpoints (P5-1), plus live replay + SSE
(P5-2).

Implements ARCHITECTURE.md §4's API contract (minus `/health`, which stays in
`api/main.py`).

Every handler is a thin pass-through onto already-built modules:
  * `agent/tools.py` (the ONLY sanctioned way to read agent-layer data, per
    CLAUDE.md) backs `/api/frames`, `/api/alerts`, `/api/entities`,
    `/api/summary`.
  * `data/index.py` is called directly (read-only, or via its own
    `update_alert_status()`) for what `agent/tools.py` doesn't cover yet:
    `/api/logs`, `/api/alerts/{id}/ack`, `/api/alerts/{id}/status`,
    `/api/frames`'s per-frame detections (`get_frame`).
  * `/api/ask` (WIRE-1) is a thin pass-through onto `agent.qa.ask()` (P4-4,
    now built) -- it never does its own validation/filtering beyond the
    request body's own `question: str` shape, since `agent/qa.py` already
    handles untrusted/injection-style input, offline/live `agent/llm.py`
    routing and grounding internally.
  * `/api/rules/from-text` backs onto a Phase 4 module (`agent/nl_rules.py`)
    that is NOT YET BUILT. Per the Phase 5 brief: "If a Phase 4 module isn't
    DONE yet, return a clear `501` with `{"detail": "not available yet"}` —
    never crash." This is a clean 501 stub; whoever builds P4-6 wires the
    real logic in without needing to touch this route's signature.
  * `/api/metrics` reads `eval/results.json` directly (Phase 6 output); 501
    with the same shape if the file doesn't exist yet. Never invents fake
    metrics.
  * `/api/run` and `/api/stream` (P5-2) drive `core.pipeline.run_scenario()`
    in the background and fan its `on_event()` callback out over SSE — see
    the "Live replay + SSE" section near the bottom of this file for the
    full design writeup (single-db decision, concurrency guard, per-request
    connections).

Never calls any LLM/network code directly (CLAUDE.md: "Every LLM call goes
through `agent/llm.py`") — nothing here does any LLM call at all.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent.qa import ask as _ask
from agent.tools import (
    get_summary as _get_summary,
    list_alerts as _list_alerts,
    list_entities as _list_entities,
    search_frames as _search_frames,
)
from api.sse import Broadcaster, format_sse
from core.pipeline import run_scenario
from data.index import (
    get_frame as _get_frame,
    init_db as _init_db,
    list_logs as _list_logs,
    update_alert_status as _update_alert_status,
)
from shared.models import AlertStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

# eval/results.json — Phase 6 output, may not exist yet.
EVAL_RESULTS_PATH = Path(__file__).resolve().parents[1] / "eval" / "results.json"


def get_conn(request: Request):
    """FastAPI dependency: a short-lived `sqlite3.Connection`, opened fresh
    for this one request against `app.state.db_path` and closed again once
    the request completes (generator dependency: FastAPI runs the code after
    `yield` as teardown).

    P5-1 originally handed out the single long-lived `app.state.conn` opened
    once at startup -- fine as long as there was no concurrent writer. P5-2
    introduces exactly that: `POST /api/run` drives `core.pipeline.
    run_scenario()` on a background worker thread, which opens and writes
    through its *own* connection to the same `db_path` for the whole
    replay. A `sqlite3.Connection` is not safe for concurrent use by
    multiple requests at once (no internal locking across Python-level
    calls), so continuing to share one connection across concurrent
    request-handling coroutines -- now genuinely concurrent with a live
    writer thread -- is exactly the "database is locked" / corruption risk
    ARCHITECTURE.md §8 calls out. Short-lived per-request connections
    (`PRAGMA journal_mode=WAL`, set by `data.index.init_db()`, plus a
    `busy_timeout` set here) let SQLite's own WAL-mode concurrency do the
    work: readers never block the one writer and vice versa, and
    `busy_timeout` absorbs the brief lock window around a writer's commit
    instead of raising immediately.

    `app.state.conn` (opened once in `api/main.py`'s lifespan) is kept only
    for the startup empty-db check and is closed at shutdown; it is no
    longer read from on the request path.
    """
    conn = _init_db(request.app.state.db_path)
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        yield conn
    finally:
        conn.close()


def _get_alert_by_id(conn, alert_id: str) -> dict | None:
    """Fetch one alert row as a plain dict (same shape as
    `data.index.list_alerts()`'s rows -- `evidence_frames` decoded from
    JSON), or `None` if not found. Implemented here as a direct read-only
    query against the frozen SCHEMA.md `alerts` table rather than in
    `data/index.py` (owned by `sde-core`; it exposes `list_alerts`/
    `update_alert_status` but no get-by-id) -- `api/` is free to read the
    connection it's handed with plain SQL without editing that module. Never
    raises -- returns `None` on any query error."""
    try:
        cur = conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,))
        row = cur.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in cur.description]
        d = dict(zip(cols, row))
        d["evidence_frames"] = json.loads(d.pop("evidence_frames_json") or "[]")
        return d
    except Exception:
        logger.exception("_get_alert_by_id: failed to read alert_id=%r", alert_id)
        return None


# ---------------------------------------------------------------------------
# GET /api/frames?start=&end=&object=&zone=&q=
# ---------------------------------------------------------------------------
@router.get("/frames")
def get_frames(
    start: str | None = None,
    end: str | None = None,
    object: str | None = None,
    zone: str | None = None,
    q: str | None = None,
    conn=Depends(get_conn),
):
    """GET /api/frames?start=&end=&object=&zone=&q= -> `Frame[]` with nested
    `detections` (ARCHITECTURE.md §4). `agent.tools.search_frames()` (which
    wraps `data.index.query_frames()`) returns frame rows without nested
    detections, so each matching frame is re-fetched via
    `data.index.get_frame()` to attach its `detections` list, matching the
    `Frame` shape in SCHEMA.md."""
    rows = _search_frames(conn, start=start, end=end, object=object, zone=zone, text=q)
    frames = []
    for row in rows:
        full = _get_frame(conn, row["frame_id"])
        frames.append(full if full is not None else row)
    return frames


# ---------------------------------------------------------------------------
# GET /api/alerts?severity=&status=
# ---------------------------------------------------------------------------
@router.get("/alerts")
def get_alerts(severity: str | None = None, status: str | None = None, conn=Depends(get_conn)):
    """GET /api/alerts?severity=&status= -> `Alert[]`."""
    return _list_alerts(conn, severity=severity, status=status)


class AckBody(BaseModel):
    """Optional body for `POST /api/alerts/{id}/ack`. `status`, if given,
    overrides the default `"ack"` -- mirrors `ui/api.js`'s existing
    `ackAlert(id, {status})` workaround (Confirm -> "open", Dismiss ->
    "false_positive", plain Ack -> "ack")."""

    status: str | None = None


# ---------------------------------------------------------------------------
# POST /api/alerts/{id}/ack
# ---------------------------------------------------------------------------
@router.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: str, body: AckBody | None = None, conn=Depends(get_conn)):
    """POST /api/alerts/{id}/ack -> updated `Alert`. Sets `status` to the
    body's `status` if given, else `"ack"`. 404 if `alert_id` is unknown."""
    status_value = (body.status if body and body.status else None) or AlertStatus.ack.value
    ok = _update_alert_status(conn, alert_id, status_value)
    if not ok:
        raise HTTPException(status_code=404, detail="alert not found")
    return _get_alert_by_id(conn, alert_id)


class StatusBody(BaseModel):
    """Body for `POST /api/alerts/{id}/status` (Phase 5 approved addition)."""

    status: AlertStatus


# ---------------------------------------------------------------------------
# POST /api/alerts/{id}/status -- approved addition (Phase 5 brief)
# ---------------------------------------------------------------------------
@router.post("/alerts/{alert_id}/status")
def set_alert_status(alert_id: str, body: StatusBody, conn=Depends(get_conn)):
    """POST /api/alerts/{id}/status {"status": "open"|"false_positive"|"ack"|
    "resolved"|"needs_review"} -> updated `Alert`. Backs the dashboard Review
    queue's Confirm (-> "open") / Dismiss (-> "false_positive") actions.
    404 if `alert_id` is unknown."""
    ok = _update_alert_status(conn, alert_id, body.status.value)
    if not ok:
        raise HTTPException(status_code=404, detail="alert not found")
    return _get_alert_by_id(conn, alert_id)


# ---------------------------------------------------------------------------
# GET /api/entities
# ---------------------------------------------------------------------------
@router.get("/entities")
def get_entities(conn=Depends(get_conn)):
    """GET /api/entities -> `Entity[]`."""
    return _list_entities(conn)


# ---------------------------------------------------------------------------
# GET /api/logs
# ---------------------------------------------------------------------------
@router.get("/logs")
def get_logs(conn=Depends(get_conn)):
    """GET /api/logs -> `LogLine[]`. `agent/tools.py` has no logs wrapper
    (not one of ARCHITECTURE.md §5's agent tools), so this calls
    `data.index.list_logs()` directly."""
    return _list_logs(conn)


# ---------------------------------------------------------------------------
# GET /api/telemetry?start=&end= -- G-8, approved backend exception (read-only,
# additive-only; see docs/ui_glass/TRACKER.md). Returns `TelemetryPoint[]` from
# the existing `telemetry` table, ordered by `ts` ascending, same optional
# `start`/`end` inclusive-range param style as GET /api/frames.
# ---------------------------------------------------------------------------
@router.get("/telemetry")
def get_telemetry(start: str | None = None, end: str | None = None, conn=Depends(get_conn)):
    """GET /api/telemetry?start=&end= -> `TelemetryPoint[]`.

    `data/index.py` has `write_telemetry()` (P3-era ingest) but no read/list
    helper for this table -- only frames/alerts/entities/logs have one. Rather
    than add a new persistence-layer function to a module owned by `sde-core`,
    this reads the request-scoped connection directly with plain SQL, the same
    pattern `_get_alert_by_id()` above already uses for a table with no
    existing read helper. Every column returned is exactly one of
    `TelemetryPoint`'s own fields (`shared/models.py`, unchanged) -- no field
    is invented and no new table/column is added. Never raises -- returns `[]`
    on any query error, matching `data.index.list_logs()`'s own never-raise
    contract.
    """
    try:
        sql = (
            "SELECT telemetry_id, mission_id, ts, lat, lon, alt_m, heading_deg, battery_pct, zone_id, mode "
            "FROM telemetry WHERE 1=1"
        )
        params: list = []
        if start:
            sql += " AND ts >= ?"
            params.append(start)
        if end:
            sql += " AND ts <= ?"
            params.append(end)
        sql += " ORDER BY ts"
        cur = conn.execute(sql, params)
        cols = ["telemetry_id", "mission_id", "ts", "lat", "lon", "alt_m", "heading_deg", "battery_pct", "zone_id", "mode"]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        logger.exception("get_telemetry: query failed (start=%r end=%r)", start, end)
        return []


# ---------------------------------------------------------------------------
# GET /api/summary
# ---------------------------------------------------------------------------
@router.get("/summary")
def get_summary_endpoint(start: str | None = None, end: str | None = None, conn=Depends(get_conn)):
    """GET /api/summary -> `{"text": str, "source": "live"|"cached"|"fallback"}`.

    Backed by `agent.tools.get_summary()` (WIRE-2), which now forwards
    directly onto `agent.summary.one_sentence_summary()` (P4-3) -- its
    `{"text": str, "source": str}` return shape already matches this
    endpoint's documented contract exactly, so no reshaping is needed.

    One translation: `agent/summary.py` uses `source="deterministic"` for
    its offline/no-rephrase case (and on any rejected live rephrase), which
    is its own internal, good-reason vocabulary -- not one of this
    endpoint's three documented contract values. Map it to `"fallback"`
    here (the closest contract value -- deterministic, no LLM involved)
    so the external API contract stays exactly `live|cached|fallback` per
    ARCHITECTURE.md §4, without needing any change to the already-approved
    `agent/summary.py`.
    """
    data = _get_summary(conn, start=start, end=end)
    source = "fallback" if data.get("source") in ("deterministic", "error") else data.get("source")
    return {"text": data["text"], "source": source}


class AskBody(BaseModel):
    """Body for `POST /api/ask`. `question` must be a non-empty string --
    FastAPI/Pydantic rejects a missing, empty, or non-string `question` with
    a clean `422` before `agent.qa.ask()` (which has its own separate
    untrusted-input handling for anything that *does* reach it, e.g.
    injection-style text) is ever called."""

    question: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# POST /api/ask {question} -- wired onto agent.qa.ask() (WIRE-1).
# ---------------------------------------------------------------------------
@router.post("/ask")
def ask(body: AskBody, conn=Depends(get_conn)):
    """POST /api/ask {question} -> `{answer, cited_frames[], source}`.

    Thin pass-through onto `agent.qa.ask(question, conn)` (P4-4) -- the
    request body's `question: str` field is required by `AskBody` (a missing/
    empty/malformed body is rejected by FastAPI/Pydantic with a clean `422`
    before this handler ever runs). `agent.qa.ask()` never raises and already
    handles untrusted/injection-style questions (refusal, zero cited_frames,
    no side effects) and offline/live `agent/llm.py` routing internally, so
    this route adds no validation/filtering of its own and returns its
    result dict unmodified -- it already matches this endpoint's contract
    shape exactly.
    """
    return _ask(body.question, conn)


class RulesFromTextBody(BaseModel):
    """Body for `POST /api/rules/from-text`."""

    text: str


# ---------------------------------------------------------------------------
# POST /api/rules/from-text {text} -- 501 STUB, see module docstring.
# ---------------------------------------------------------------------------
@router.post("/rules/from-text")
def rules_from_text(body: RulesFromTextBody):
    """POST /api/rules/from-text {text} -> `{yaml, valid, diff}` (needs
    approval).

    STUB: `agent/nl_rules.py` (P4-6) is not built yet. Returns a clean `501
    {"detail": "not available yet"}` rather than crashing, per the Phase 5
    brief. Whoever builds P4-6 implements the real NL->YAML rule-draft logic
    behind this same route (still gated on human approval before any rule
    file is written -- see ARCHITECTURE.md §7).
    """
    raise HTTPException(status_code=501, detail="not available yet")


# ---------------------------------------------------------------------------
# GET /api/metrics -> contents of eval/results.json
# ---------------------------------------------------------------------------
@router.get("/metrics")
def get_metrics():
    """GET /api/metrics -> parsed JSON contents of `eval/results.json`
    (Phase 6 output). Returns a clean `501 {"detail": "not available yet"}`
    if the file doesn't exist yet -- never invents fake metrics."""
    if not EVAL_RESULTS_PATH.exists():
        raise HTTPException(status_code=501, detail="not available yet")
    try:
        return json.loads(EVAL_RESULTS_PATH.read_text())
    except Exception:
        logger.exception("get_metrics: failed to read/parse eval/results.json")
        raise HTTPException(status_code=501, detail="not available yet")


# ---------------------------------------------------------------------------
# Live replay + SSE (P5-2): POST /api/run, GET /api/stream.
#
# Single-database decision (documented per the P5-2 brief's "your call, but
# document clearly"): `/api/run` resets and replays into the SAME physical
# SQLite file every other `/api/*` endpoint already reads (`app.state.
# db_path`, seeded once at startup by `api/main.py`'s lifespan handler) --
# it does NOT spin up a second "demo" database file. There is exactly one
# demo database in this single-process app; ARCHITECTURE.md §8's "Deploy
# seeding" note ("`/api/run` is idempotent/guarded against concurrent
# duplicate triggers, so a second viewer or a redeploy can't reset another
# viewer's in-progress session") only makes sense read this way -- it is
# explicitly describing *one* shared session/database that must not be
# clobbered mid-replay by a second trigger, not two independent databases
# that could never race in the first place. A dashboard's "Replay day"
# button therefore genuinely resets what every connected viewer sees, which
# matches the single-reviewer demo this is built for.
#
# Idempotency/concurrency guard: `_replay_in_progress`, a plain module-level
# bool. It is checked and set with no `await` in between inside the same
# coroutine (see `start_run()` below), which is atomic on a single-process
# asyncio event loop (no other coroutine gets a turn between the check and
# the set) -- exactly the "a simple in-process lock/flag ... is sufficient"
# the brief calls for, with no `asyncio.Lock` needed on top of it.
# ---------------------------------------------------------------------------
_broadcaster = Broadcaster()
_replay_in_progress = False


def _reset_demo_db(db_path: str) -> None:
    """Wipe every table's *rows* (schema/DDL untouched -- no DROP TABLE) so a
    replay triggered via `POST /api/run` starts from a clean slate on the
    one shared demo database. Opens and closes its own short-lived
    connection (never a request's `get_conn()` connection) so the wipe is
    fully committed and the connection is gone *before*
    `core.pipeline.run_scenario()` opens its own writer connection to the
    same `db_path` -- same "only one writer connection open at a time"
    discipline `api/main.py`'s lifespan handler already uses for its own
    startup seed.
    """
    conn = _init_db(db_path)
    try:
        for table in ("detections", "frames_fts", "frames", "entities", "events", "alerts", "logs", "telemetry"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
    finally:
        conn.close()


def _replay_job(scenario: str, speed: float | None, db_path: str) -> None:
    """The actual blocking work for one `/api/run` replay: reset the demo db,
    then run the scenario, forwarding every `on_event()` call to
    `_broadcaster`. Runs entirely inside one `asyncio.to_thread(...)` worker
    thread (see `_replay_task()`) -- `run_scenario()`'s own real-time pacing
    (`speed` > 0) uses blocking `time.sleep` between frames, which must
    never run on the asyncio event loop's own thread, or every other request
    in this single-process app would stall for the whole replay."""
    _reset_demo_db(db_path)
    run_scenario(
        scenario,
        db_path=db_path,
        speed=speed,
        on_event=lambda kind, payload: _broadcaster.publish_threadsafe(kind, payload),
    )


async def _replay_task(scenario: str, speed: float | None, db_path: str) -> None:
    """Background task kicked off by `POST /api/run` (via `asyncio.
    create_task`, not awaited by the request handler, so the HTTP response
    returns immediately). Clears `_replay_in_progress` in `finally` --
    whether the replay finishes cleanly or raises -- so a later `/api/run`
    can start once this one is done."""
    global _replay_in_progress
    try:
        await asyncio.to_thread(_replay_job, scenario, speed, db_path)
    except Exception:
        logger.exception("_replay_task: replay failed (scenario=%r speed=%r)", scenario, speed)
    finally:
        _replay_in_progress = False


@router.post("/run")
async def start_run(request: Request, scenario: str = "day1", speed: float | None = 60):
    """POST /api/run?scenario=day1&speed=60 -> `{"status": "started", ...}`.

    Resets the demo database and replays `scenario` through
    `core.pipeline.run_scenario()` in the background (see the module-level
    comment above this section for the single-database decision). Does not
    block on the replay -- it runs on a background `asyncio` task backed by
    a worker thread, so this handler returns as soon as the task is
    scheduled.

    `speed` is passed straight through to `run_scenario()`'s own `speed`
    parameter, which already supports real-time pacing: `speed=60` paces
    replay at 60x -- real seconds of wall-clock delay between frames equal
    to `(simulated_ts_delta_seconds / speed)` (see `core/pipeline.py`'s own
    docstring) -- `speed=None` (or any non-positive value) means "replay as
    fast as possible" with no pacing at all.

    Idempotency/concurrency guard (ARCHITECTURE.md §8): if a replay is
    already running, returns a clear `409 {"detail": "replay already in
    progress"}` instead of starting a second overlapping writer against the
    same SQLite file.
    """
    global _replay_in_progress
    if _replay_in_progress:
        raise HTTPException(status_code=409, detail="replay already in progress")
    _replay_in_progress = True
    _broadcaster.bind_loop(asyncio.get_running_loop())
    db_path = request.app.state.db_path
    asyncio.create_task(_replay_task(scenario, speed, db_path))
    return {"status": "started", "scenario": scenario, "speed": speed}


@router.get("/stream")
async def stream(request: Request):
    """GET /api/stream -> SSE stream of `frame`/`log`/`alert` events, emitted
    live as `core.pipeline.run_scenario()` produces them during whichever
    `/api/run` replay is currently in flight (if any -- the connection just
    idles, with no events, if no replay is running).

    Hand-rolled `text/event-stream` body (see `api/sse.py`'s module
    docstring for why no `sse-starlette` dependency was added): each message
    is `event: <kind>\\ndata: <json>\\n\\n`, exactly what `ui/api.js`'s
    `createStream()` already expects from a browser `EventSource` with
    `.addEventListener("frame"|"log"|"alert", ...)`.

    Each connected client gets its own subscriber queue (`_broadcaster.
    subscribe()`); events are read off it with a 1s timeout so the generator
    can periodically check whether the client disconnected
    (`request.is_disconnected()`) rather than blocking forever once nothing
    is publishing anymore. The queue is always unsubscribed in `finally`,
    however the generator exits.
    """
    queue = _broadcaster.subscribe()
    _broadcaster.bind_loop(asyncio.get_running_loop())

    async def event_gen():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    kind, payload = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                yield format_sse(kind, payload)
        finally:
            _broadcaster.unsubscribe(queue)

    return StreamingResponse(event_gen(), media_type="text/event-stream")
