# Deploying dockmind

The API and dashboard are both served by one container: FastAPI (`api/main.py`
+ `api/routes.py`) serves the real `/api/*` endpoints from
ARCHITECTURE.md §4, and mounts the static `ui/` dashboard at `/`. On startup,
if the DB is empty, the app seeds itself with the `day1` demo scenario
(`core.pipeline.run_scenario()`, offline/deterministic, sub-second) so a
reviewer opening the deployed link sees real alerts/frames/entities
immediately -- no manual "run scenario" step needed.

## Option A: Render (primary)

1. Push this repo to GitHub (the branch the reviewer will see).
2. In the Render dashboard: **New +** -> **Blueprint**, select this repo.
   Render detects `deploy/render.yaml` and proposes a single `dockmind` web
   service built from the repo's `Dockerfile`.
   - If Render doesn't auto-detect the blueprint (e.g. it isn't in the repo
     root path it expects), create the service manually instead: **New +**
     -> **Web Service** -> connect the repo -> **Environment: Docker** ->
     leave the Dockerfile path as `./Dockerfile` -> set **Health Check Path**
     to `/health`.
3. **Instance type: choose a paid, always-on plan** (e.g. "Starter"), not
   "Free". Free-tier Render web services spin down after a period of
   inactivity and cold-start on the next request (10s+ delay, sometimes
   more) -- that breaks the assignment's requirement that the deployed link
   keep working when a reviewer opens it cold, in an incognito window, with
   no warm-up request from you first. `render.yaml` already sets
   `plan: starter` for this reason; if Render rejects that exact plan name,
   pick the smallest PAID plan it offers instead -- never "free".
4. Environment variables (see the "Env vars" section below for the full
   list). `DOCKMIND_LLM_MODE=offline` and `DOCKMIND_DB_PATH=/tmp/dockmind.db`
   are already set as plain values in `render.yaml`, so the demo works with
   **zero API keys configured**. Only set `GEMINI_API_KEY` / `GROQ_API_KEY` /
   `OPENROUTER_API_KEY` (in the service's **Environment** tab -- `render.yaml`
   declares these `sync: false`, so Render prompts for them there instead of
   reading values from the repo; nothing secret is committed) and flip
   `DOCKMIND_LLM_MODE` to `live` if/when you want real LLM calls for the Q&A
   and summary features. All three keys are optional per ARCHITECTURE.md's
   fallback chain (Gemini -> Groq -> OpenRouter); set as many as you have to
   avoid hitting a single provider's free-tier quota during review.
5. Deploy. Once the build finishes, run the post-deploy smoke checklist
   below against `https://<your-service>.onrender.com`.

## Option B: Hugging Face Spaces (backup)

Spaces supports a Dockerfile-based Space using the same `Dockerfile` in this
repo, no changes needed beyond what's below.

1. Create a new Space at huggingface.co -> **New Space** -> SDK: **Docker**.
2. Push this repo's contents to the Space's git remote (Spaces are git
   repos; `git remote add space <space-git-url>` then `git push space <branch>:main`).
3. In the Space's `README.md` front matter (or Space settings), Spaces reads
   `app_port` to know which container port to route traffic to. If your
   Space's generated README doesn't already set it, add to the YAML front
   matter:
   ```yaml
   app_port: 8000
   ```
   This matches the Dockerfile's `EXPOSE 8000` / default `$PORT`.
4. In the Space's Settings -> **Variables and secrets**: add `DOCKMIND_LLM_MODE`
   as a plain **Variable** set to `offline` (works with zero keys). Only add
   `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` as **Secrets** (never
   as plain variables, never committed) if/when you want live mode.
5. Spaces builds and starts the container automatically. Spaces free tier can
   also sleep after inactivity -- if the demo link must stay always-on for
   review, use a persistent/paid Space hardware tier, or prefer Option A.
6. Run the same post-deploy smoke checklist below against
   `https://<your-space-url>`.

(Assumption: exact Spaces UI labels/menus can shift over time; the mechanism
-- Dockerfile SDK, `app_port` metadata, Secrets/Variables for env vars -- is
the stable part and is what matters here.)

## Env vars that matter

| Var | Default | Notes |
|---|---|---|
| `DOCKMIND_LLM_MODE` | `offline` (if unset) | `offline` = deterministic, no network LLM calls, works with zero keys (agent/llm.py's documented default, "a forgotten env var never makes a network call"). Set to `live` to enable the Gemini -> Groq -> OpenRouter fallback chain. |
| `GEMINI_API_KEY` | unset | Optional. Only used when `DOCKMIND_LLM_MODE=live`. |
| `GROQ_API_KEY` | unset | Optional. Only used when `DOCKMIND_LLM_MODE=live`. |
| `OPENROUTER_API_KEY` | unset | Optional. Only used when `DOCKMIND_LLM_MODE=live`. |
| `DOCKMIND_DB_PATH` | `/tmp/dockmind.db` | Where the sqlite index DB lives and gets seeded on first startup (api/main.py's `DEFAULT_DB_PATH`). `/tmp` is writable in any container without extra volume config; data does not persist across redeploys/restarts by design -- each boot reseeds the `day1` scenario if the DB is empty. |
| `PORT` | `8000` | Set automatically by Render/Spaces; the Dockerfile's shell-form `CMD` expands `${PORT:-8000}` at container start. |

## Local verification (before deploying either option)

```bash
pip install -r requirements.txt
export DOCKMIND_LLM_MODE=offline
uvicorn api.main:app --reload
# in another terminal:
bash deploy/smoke_test.sh http://localhost:8000
```

Or with Docker:

```bash
docker build -t dockmind .
docker run --rm -p 8000:8000 -e DOCKMIND_LLM_MODE=offline dockmind
bash deploy/smoke_test.sh http://localhost:8000
```

(Note: in the sandbox this task was built in, the Docker CLI is present but
the daemon isn't reachable -- `docker build` fails with "failed to connect
to the docker API ... no such file or directory". `docker build .` was not
actually runnable here; the steps above are documented, not verified in this
environment. The `Dockerfile` itself was reviewed for correctness (non-root
`appuser`, shell-form `CMD` so `${PORT:-8000}` expands at container start,
`EXPOSE 8000`) and the equivalent `uvicorn` local run was verified instead,
per the Phase 5 acceptance criteria. Verify `docker build .` once on Render's
own build (or any machine with a working Docker daemon) before relying on it.)

## Post-deploy smoke checklist

Run the automated check first, then eyeball the two interactive flows:

```bash
bash deploy/smoke_test.sh https://<your-deployed-url>
```

This curls `/health`, `/`, `/api/alerts`, `/api/summary`, and `POST /api/ask`,
printing PASS/FAIL per endpoint (a `501` on `/api/ask` is a PASS -- it means
"reachable, Phase 4's Q&A module isn't wired in yet", not a failure; a
connection failure or `5xx` is a hard failure and the script exits non-zero).

Then manually, in a browser:

1. Open `https://<your-deployed-url>/` -- the dashboard should load with the
   seeded `day1` scenario's alerts/frames/entities already visible (no
   manual "run scenario" step required).
2. Open `https://<your-deployed-url>/docs` -- FastAPI's auto-generated
   OpenAPI docs page, per ARCHITECTURE.md's own stated design intent that
   reviewers can click through the live API contract here.
3. Ask a question via the dashboard's Q&A box. Until Phase 4's `agent/qa.py`
   lands, this will surface the `501 not available yet` response from
   `POST /api/ask` -- expected, not a bug, as long as the UI shows it
   gracefully rather than crashing.
4. Use the dashboard's replay-day control to step/scrub through the seeded
   day's timeline and confirm frames/alerts render as expected.
