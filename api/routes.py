"""api/routes.py — Phase 5 REST endpoints (P5-1).

Implements ARCHITECTURE.md §4's API contract (minus `/health`, which stays in
`api/main.py`, and minus `/api/run` / `/api/stream`, which are P5-2's job —
bare 501 stubs only, see the bottom of this file).

Every handler is a thin pass-through onto already-built modules:
  * `agent/tools.py` (the ONLY sanctioned way to read agent-layer data, per
    CLAUDE.md) backs `/api/frames`, `/api/alerts`, `/api/entities`,
    `/api/summary`.
  * `data/index.py` is called directly (read-only, or via its own
    `update_alert_status()`) for what `agent/tools.py` doesn't cover yet:
    `/api/logs`, `/api/alerts/{id}/ack`, `/api/alerts/{id}/status`,
    `/api/frames`'s per-frame detections (`get_frame`).
  * `/api/ask` and `/api/rules/from-text` back onto Phase 4 modules
    (`agent/qa.py`, `agent/nl_rules.py`) that are NOT YET BUILT. Per the
    Phase 5 brief: "If a Phase 4 module isn't DONE yet, return a clear `501`
    with `{"detail": "not available yet"}` — never crash." These are clean
    501 stubs; whoever builds P4-4/P4-6 wires the real logic in without
    needing to touch this route's signature.
  * `/api/metrics` reads `eval/results.json` directly (Phase 6 output); 501
    with the same shape if the file doesn't exist yet. Never invents fake
    metrics.

Never calls any LLM/network code directly (CLAUDE.md: "Every LLM call goes
through `agent/llm.py`") — nothing here does any LLM call at all.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from agent.tools import (
    get_summary as _get_summary,
    list_alerts as _list_alerts,
    list_entities as _list_entities,
    search_frames as _search_frames,
)
from data.index import get_frame as _get_frame, list_logs as _list_logs, update_alert_status as _update_alert_status
from shared.models import AlertStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

# eval/results.json — Phase 6 output, may not exist yet.
EVAL_RESULTS_PATH = Path(__file__).resolve().parents[1] / "eval" / "results.json"


def get_conn(request: Request):
    """FastAPI dependency: the single shared `sqlite3.Connection` opened and
    seeded once at app startup (see `api/main.py`'s lifespan handler),
    stashed on `app.state.conn`. Reused across requests rather than opening a
    new connection per call -- there is no concurrent writer in this phase
    (that's P5-2's live replay), so one shared reader/writer connection
    (opened under `PRAGMA journal_mode=WAL` by `data.index.init_db()`) is
    enough."""
    return request.app.state.conn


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
# GET /api/summary
# ---------------------------------------------------------------------------
@router.get("/summary")
def get_summary_endpoint(start: str | None = None, end: str | None = None, conn=Depends(get_conn)):
    """GET /api/summary -> `{"text": str, "source": "live"|"cached"|"fallback"}`.

    Backed by `agent.tools.get_summary()`, itself a documented placeholder
    until P4-3 (`agent/summary.py`) lands and starts writing real
    LLM-authored prose into the `summaries` table -- it already returns
    real, currently-queryable counts (never invented data), just not
    natural-language text yet. This formats those counts into a plain
    sentence. Its own `source="placeholder"` is surfaced here as
    `"fallback"` (the closest of the three contract values -- deterministic,
    no LLM involved) rather than inventing a 4th source value outside the
    contract.
    """
    data = _get_summary(conn, start=start, end=end)
    if "error" in data:
        return {"text": f"summary unavailable: {data['error']}", "source": "fallback"}
    text = (
        f"{data['frame_count']} frame(s), {data['entity_count']} known entit(y/ies), "
        f"{data['alert_count']} alert(s) in range "
        f"(by severity: {data['alert_count_by_severity'] or 'none'}); "
        f"objects seen: {data['detection_object_counts'] or 'none'}."
    )
    return {"text": text, "source": "fallback"}


class AskBody(BaseModel):
    """Body for `POST /api/ask`."""

    question: str


# ---------------------------------------------------------------------------
# POST /api/ask {question} -- 501 STUB, see module docstring.
# ---------------------------------------------------------------------------
@router.post("/ask")
def ask(body: AskBody):
    """POST /api/ask {question} -> `{answer, cited_frames[], source}`.

    STUB: `agent/qa.py` (P4-4) is not built yet. Per the Phase 5 brief,
    returns a clean `501 {"detail": "not available yet"}` rather than
    crashing. Whoever builds P4-4 implements the real tool-calling Q&A logic
    (which must cite real frame IDs, per CLAUDE.md) behind this same route.
    """
    raise HTTPException(status_code=501, detail="not available yet")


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
# POST /api/run, GET /api/stream -- bare 501 stubs.
# Real live-replay + SSE logic is P5-2, explicitly out of scope for P5-1
# ("skip them, or add bare stubs that 501 if you want"). Added here so
# ui/api.js's existing calls to these routes get a clean, documented 501
# instead of a 404 in the meantime, and so P5-3's "every api.js function
# hits an existing route" test has a route to find.
# ---------------------------------------------------------------------------
@router.post("/run")
def run_scenario_stub(scenario: str | None = None, speed: float | None = None):
    """POST /api/run?scenario=&speed= -> 501 stub. Real live-replay + SSE
    wiring is P5-2, not built yet."""
    raise HTTPException(status_code=501, detail="not available yet")


@router.get("/stream")
def stream_stub():
    """GET /api/stream -> 501 stub. Real SSE streaming is P5-2, not built
    yet."""
    raise HTTPException(status_code=501, detail="not available yet")
