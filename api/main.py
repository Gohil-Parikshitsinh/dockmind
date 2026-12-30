"""dockmind API (P5-1): health + static mount (unchanged skeleton behaviour)
plus the real `/api/*` endpoints from ARCHITECTURE.md §4, implemented in
`api/routes.py` and included below.

Startup seed (phase file's "critical" acceptance criterion): on app startup,
if the index DB has zero frames, run the `day1` scenario synchronously
(`core.pipeline.run_scenario()`, offline/deterministic, well under a second
-- see that module's own docstring) so a reviewer opening the deployed link
sees real data immediately, with no `/api/run` call needed. DB path comes
from `DOCKMIND_DB_PATH` (default `/tmp/dockmind.db` -- a path that exists in
any container, unlike a path under the repo), read fresh on every startup so
tests can point each app lifecycle at its own throwaway db_path via
monkeypatch/env var.
"""
import os
import sqlite3

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from core.pipeline import run_scenario
from data.index import init_db

DEFAULT_DB_PATH = "/tmp/dockmind.db"


def _is_db_empty(conn: sqlite3.Connection) -> bool:
    """True if the `frames` table has zero rows -- the "seed if empty"
    signal the lifespan handler below checks on every startup."""
    cur = conn.execute("SELECT COUNT(*) FROM frames")
    return cur.fetchone()[0] == 0


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan: open (creating if needed) the index DB at
    `DOCKMIND_DB_PATH`, seed it with the `day1` scenario if it's empty, then
    stash the open connection on `app.state.conn` for `api/routes.py`'s
    `get_conn()` dependency to hand out to every request. Closes the
    connection on shutdown."""
    db_path = os.environ.get("DOCKMIND_DB_PATH", DEFAULT_DB_PATH)
    conn = init_db(db_path)
    if _is_db_empty(conn):
        # run_scenario() opens/writes through its own connection to the same
        # db_path; close ours first so there's only one writer at a time,
        # then reopen for request-serving once seeding is done.
        conn.close()
        run_scenario("day1", db_path=db_path)
        conn = init_db(db_path)
    app.state.db_path = db_path
    app.state.conn = conn
    try:
        yield
    finally:
        conn.close()


app = FastAPI(title="dockmind", lifespan=lifespan)


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    # HEAD is accepted too: uptime monitors (e.g. UptimeRobot) probe with HEAD, which otherwise
    # fell through to the "/" static mount and returned 404.
    return {"ok": True}


@app.get("/health/llm")
def llm_status_endpoint():
    """Non-secret LLM diagnostics (mode, model, keys present, last provider error, keys redacted)."""
    from agent.llm import llm_status
    return llm_status()


# Registered before the "/" static mount (same ordering rule as /health, see
# tests/test_api_skeleton.py) so /api/* routes aren't shadowed by it.
from api.routes import router as api_router  # noqa: E402

app.include_router(api_router)

# Mounted last and at "/" so it catches everything not matched above, but
# routes registered before a mount still take precedence in FastAPI/Starlette
# routing (verified in tests/test_api_skeleton.py), so /health keeps working.
app.mount("/", StaticFiles(directory="ui", html=True), name="ui")
