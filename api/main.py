"""dockmind API skeleton.

Phase 5 deploy skeleton only: a `/health` endpoint plus a static-files mount
that serves the dashboard built by the ui-builder subagent from `ui/`.

No business logic lives here. Phase 3/4 threads add the real `/api/*`
endpoints described in ARCHITECTURE.md §4 on top of this skeleton.
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="dockmind")


@app.get("/health")
def health():
    return {"ok": True}


# Mounted last and at "/" so it catches everything not matched above, but
# routes registered before a mount still take precedence in FastAPI/Starlette
# routing (verified in tests/test_api_skeleton.py), so /health keeps working.
app.mount("/", StaticFiles(directory="ui", html=True), name="ui")
