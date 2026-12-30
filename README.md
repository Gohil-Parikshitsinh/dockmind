# dockmind — Drone Security Analyst Agent

A prototype agent that watches a fixed property through a docked drone: it fuses simulated
telemetry and video-frame descriptions, re-identifies people/vehicles with memory, raises
security/safety alerts from explainable YAML rules, answers natural-language questions with cited
evidence, and serves it all through a live dashboard. Built for the FlytBase Agentic AI Engineer
hiring assignment.

**Live demo:** https://dockmind-atgr.onrender.com/ (free plan: the first visit may take ~1 minute to wake up)

**Report:** [docs/REPORT.md](docs/REPORT.md) · [PDF](docs/report/Dockmind_Report.pdf)

**API docs:** https://dockmind-atgr.onrender.com/docs

**Video walkthrough:** https://youtu.be/6d2DePjcbgk

## Run it locally

```bash
pip install -r requirements.txt
uvicorn api.main:app --reload
# open http://localhost:8000 — the dashboard loads with the day1 demo scenario auto-seeded
# open http://localhost:8000/docs — FastAPI's interactive API docs
```

`DOCKMIND_LLM_MODE` defaults to `offline` (no API keys needed, no network calls — every feature has
a deterministic fallback). To try live LLM mode, copy `.env.example` to `.env`, add one of
`GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY`, and set `DOCKMIND_LLM_MODE=live`.

## Run the tests and eval

```bash
pytest -q                      # full test suite
python -m eval.run_eval         # writes eval/results.json (detection/alert/re-ID/time-to-alert metrics)
python -m eval.ablation         # writes eval/ablation.json + eval/ablation.md (4-config ablation study)
python -m eval.qa_eval          # merges Q&A groundedness/exact-match numbers into eval/results.json
bash deploy/smoke_test.sh http://localhost:8000   # post-deploy smoke check
```

## Repo map

| Path | Owner | What's there |
|---|---|---|
| `shared/` | schema | Frozen Pydantic models (`models.py`) and site config (`site.yaml`) — see `SCHEMA.md` |
| `data/` | core | Scenario generator, simulator, text-frame parser, SQLite + FTS5 index |
| `core/` | core | Telemetry fusion, entity memory (re-ID/visits/dwell), YAML rules engine, logger, pipeline |
| `agent/` | agent | LLM provider chain + cache, agent tools, summaries, Q&A, recommendations |
| `api/` | fullstack | FastAPI app: REST endpoints, SSE live replay |
| `ui/` | fullstack | Static dashboard (Tailwind + Alpine.js + Chart.js + Leaflet) |
| `eval/` | eval | Metrics harness, ablation study, Q&A groundedness eval |
| `deploy/` | fullstack | Dockerfile, Render config, deploy docs, smoke test |
| `tests/` | all | Unit, scenario, API, E2E and eval tests (see `pytest -q` for the current count) |
| `docs/` | PM | Requirements trace, architecture critique, feature spec, Mermaid diagrams |

See `SPEC.md` for the product spec, `ARCHITECTURE.md` for the design (incl. the scaling story), and
`SCHEMA.md` for the frozen data contract. Process records: `TRACKER.md` (task board), `PROGRESS.md`
(phase-by-phase handover log), `PROMPT_LOG.md` (AI tool usage, including the required AI-generated
rules-engine component), `reviews/REVIEW_LOG.md` (every Team Lead review verdict).

## Report

Full write-up: `docs/report_draft.md` (problem, approach, results, scalability, AI tool usage, next
steps — every number traceable to a real `eval/*.json` file or command output).
