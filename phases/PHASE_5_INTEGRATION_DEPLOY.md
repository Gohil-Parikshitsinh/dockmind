# Phase 5 — Integration & Deploy (owner: sde-fullstack)

Goal: real endpoints behind the existing dashboard, live streaming, and a deploy-ready container.
Reviewers open the deployed link — it must load fast, show data immediately, and never depend on an LLM quota.

---

## P5-1 — REST endpoints (`api/`) · Must · deps: P3-5 (+ P4-2..P4-4 when DONE)
Implement ARCHITECTURE.md §4 on top of the skeleton:
`/api/frames`, `/api/alerts`, `/api/alerts/{id}/ack`, `/api/entities`, `/api/logs`, `/api/summary`,
`/api/ask`, `/api/rules/from-text`, `/api/metrics`, `/health`.
**Approved addition:** `POST /api/alerts/{id}/status` with body `{"status": "open"|"false_positive"|"ack"|"resolved"}`
(Review queue Confirm → `open`, Dismiss → `false_positive`).
- **Startup seed:** on app start, if the DB is empty, run `run_scenario("day1")` (fast) so the dashboard has data instantly.
- If a Phase 4 module isn't DONE yet, return a clear `501` with `{"detail": "not available yet"}` — never crash.
**Acceptance:** TestClient test per endpoint; status endpoint changes a `needs_review` alert to `open` and
`false_positive`; app starts on an empty DB and seeds itself.

## P5-2 — Live replay + SSE (`api/`) · Should · deps: P5-1
- `POST /api/run?scenario=day1&speed=60` resets a demo DB and replays through the pipeline in the background.
- `GET /api/stream` (SSE) emits `frame`, `log`, `alert` events as they happen.
**Acceptance:** test reads ≥ 1 `alert` event from the stream during a fast replay; concurrent `/api/frames`
reads don't hit "database is locked".

## P5-3 — Wire the dashboard (`ui/`) · Must · deps: P5-1
- Set `MOCK = false` in `ui/api.js`; keep the mock files as an automatic fallback if `/health` fails.
- Every panel works with real data: summary banner, alert feed (ack), Review queue (Confirm/Dismiss via
  the status endpoint), timeline + search (time/object/zone/text), entities, logs, metrics, map,
  Ask-the-agent chat (shows cited frame IDs as clickable chips that open the frame), "Replay day" button
  (calls `/api/run`, then listens to `/api/stream`), "Draft a rule" box (`/api/rules/from-text`, shows
  YAML + "requires approval").
- Show an AI-source badge on summary/answers: live / cached / fallback.
- Keep the existing visual design — wire, don't redesign.
**Acceptance:** `node --check` on JS; a test that every `api.js` function hits an existing route (compare to
FastAPI's route table); manual-check list written in the handoff for the human to verify visually.

## P5-4 — Deploy readiness (`deploy/`, `Dockerfile`) · Must · deps: P5-1
- Container serves API + UI on `$PORT`; DB at `/tmp/dockmind.db` (seeded at startup); health check `/health`.
- `deploy/DEPLOY.md`: Render steps (always-on note), HF Spaces fallback, env vars (`DOCKMIND_LLM_MODE`, keys),
  and a post-deploy smoke checklist (open `/`, `/docs`, ask a question, replay day).
- `deploy/smoke_test.sh <base_url>`: curls `/health`, `/api/alerts`, `/api/summary`, `/api/ask`.
**Acceptance:** `uvicorn` local run passes `smoke_test.sh http://localhost:8000`; `docker build` if available
(else documented as "verify on Render").

### Phase 5 exit criteria
P5-1, P5-3, P5-4 DONE · smoke test passes locally · `pytest -q` green.
