# Deploying dockmind

This covers deploying the current skeleton (FastAPI `/health` + static `ui/`
dashboard). Once Phase 3/4 add the real `/api/*` endpoints, no deploy steps
change — it's the same Docker image.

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
3. In the service's **Environment** tab, set the API keys the LLM provider
   chain needs (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`).
   `render.yaml` declares these as `sync: false`, so Render prompts for them
   in the dashboard instead of reading values from the repo — nothing
   secret is committed. All three are optional per ARCHITECTURE.md's
   fallback chain, but set as many as you have to avoid hitting a single
   provider's free-tier quota during review.
4. **Instance type: choose a paid, always-on plan** (e.g. "Starter"), not
   "Free". Free-tier Render web services spin down after a period of
   inactivity and cold-start on the next request (10s+ delay, sometimes
   more) — that breaks the assignment's requirement that the deployed link
   keep working when a reviewer opens it cold, in an incognito window, with
   no warm-up request from you first.
5. Deploy. Once the build finishes, open `https://<your-service>.onrender.com/health`
   and confirm it returns `{"ok": true}`. Then open `https://<your-service>.onrender.com/`
   and confirm the dashboard loads.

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
4. Set the same three API key env vars as **Secrets** in the Space's
   Settings tab (Settings -> Variables and secrets -> New secret) — never
   commit them.
5. Spaces builds and starts the container automatically. Confirm
   `https://<your-space-url>/health` returns `{"ok": true}`.

(Assumption: exact Spaces UI labels/menus can shift over time; the mechanism
— Dockerfile SDK, `app_port` metadata, Secrets for env vars — is the stable
part and is what matters here.)

## Local verification (before deploying either option)

```bash
pip install -r requirements.txt
uvicorn api.main:app --reload
# in another terminal:
curl -s localhost:8000/health        # expect {"ok":true}
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/   # expect 200
```

Or with Docker:

```bash
docker build -t dockmind .
docker run --rm -p 8000:8000 dockmind
curl -s localhost:8000/health
```
