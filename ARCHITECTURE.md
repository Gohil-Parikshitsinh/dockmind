# ARCHITECTURE.md — Drone Security Analyst Agent

> Source of truth for HOW we build. Read after SPEC.md. Change only via PM thread (T0).

## 1. Tech stack (fixed — don't swap without T0)

> The *Why* column below is source material for the report's "tool choices" section — copy it in
> rather than rewriting the rationale from scratch.

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.11+ | Fast to build; assignment says Python is fine |
| Models / validation | Pydantic v2 | One schema shared by every module (see SCHEMA.md) |
| API | FastAPI + Server-Sent Events (SSE) for live alerts | Async, auto `/docs` page reviewers can click |
| Storage + index | SQLite (single file) + FTS5 full-text | Zero infra, hybrid time/object/text queries |
| Semantic search (optional) | sqlite-vec or Chroma | "anything like someone climbing a fence" |
| Rules | YAML rule files + our own evaluator (~150 lines) | Deterministic, explainable, testable, $0 per alert |
| LLM / VLM | Provider interface: Gemini → Groq → OpenRouter → deterministic template | Free tiers are tiny; never let the demo depend on them |
| LLM cache | JSON file keyed by prompt hash | Deployed demo works even with zero quota |
| Optional real video | OpenCV frame sampling + VLM JSON captions (offline, cached) | Innovation; precomputed so deploy stays light |
| Dashboard | Single-page HTML: Tailwind + Alpine.js + Chart.js + Leaflet, served by FastAPI | One deploy, real live alerts, custom look |
| Tests | pytest | Scenario + unit + eval |
| Deploy | One Docker image on Render (paid always-on during review) or HF Space | Public link, no cold-start surprises |

## 2. Pipeline

```
 ┌──────────────────┐
 │ Scenario YAML     │  one site-day: frames (text) + telemetry + ground truth
 │ (+ optional real  │
 │  clip → VLM JSON) │
 └────────┬─────────┘
          ▼
 [1] Simulator ── replays events on an accelerated clock ──► asyncio.Queue
          ▼
 [2] Perception: Frame text ─► Parser (regex + synonym map) ─► Detection[]
                 (unparseable ─► LLM structured extraction, cached)
          ▼
 [3] Fusion: attach nearest TelemetryPoint, resolve zone, adjust confidence
          ▼
 [4] Memory: EntityStore (re-ID by signature) + EventLog (enter/seen/dwell/exit)
          ▼
 [5] Rules engine (YAML): when/where/time_window/dwell/count/telemetry
          ─► Alert (severity, evidence frames, recommendation, dedup_key)
          ▼
 [6] Index writer ─► SQLite (frames, detections, entities, events, alerts, telemetry, FTS5)
          ▼
 [7] Agent layer (LLM): summary · Q&A with tools over index · recommendations · NL→YAML rule
          ▼
 [8] FastAPI REST + SSE ─► Dashboard
```

**Design principle:** *deterministic where safety demands it, generative where language helps.*
Rules own alerts. The LLM can explain, summarise, recommend and annotate — it can never delete or invent a
rule-based alert, and every claim it makes must cite real frame IDs.

## 3. Folder structure (each thread owns one folder)

```
drone-agent/
├── CLAUDE.md  SPEC.md  ARCHITECTURE.md  SCHEMA.md  PROMPT_LOG.md
├── shared/            # T0 only — Pydantic models from SCHEMA.md, config, zones
│   ├── models.py
│   └── site.yaml      # zones, authorised entities, site timezone
├── data/              # T1 — scenario generator, simulator, parser, SQLite index
│   ├── scenarios/day1.yaml
│   ├── generator.py  simulator.py  parser.py  index.py
├── core/              # T2 — entity memory, fusion, rules engine, alert formatting
│   ├── memory.py  fusion.py  rules_engine.py  logger.py
│   └── rules/*.yaml
├── agent/             # T3 — LLM provider, cache, summary, Q&A tools, NL→rule
│   ├── llm.py  cache.py  qa.py  summary.py  nl_rules.py
├── api/               # T4 — FastAPI app, SSE
│   └── main.py
├── ui/                # T4 — static dashboard (index.html, app.js)
├── tests/             # every thread adds tests for its own folder
├── eval/              # metrics + ablation script → eval/results.json
└── deploy/            # T5 — Dockerfile, render.yaml, seed script
```

## 4. API contract (T4 builds, everyone codes against it)

| Method | Path | Returns |
|---|---|---|
| POST | `/api/run?scenario=day1&speed=60` | Starts the simulator |
| GET | `/api/stream` | SSE: `log`, `alert`, `frame` events |
| GET | `/api/frames?start=&end=&object=&zone=&q=` | `Frame[]` with detections |
| GET | `/api/alerts?severity=&status=` | `Alert[]` |
| POST | `/api/alerts/{id}/ack` | Updated `Alert` |
| GET | `/api/entities` | `Entity[]` |
| GET | `/api/logs` | `LogLine[]` |
| GET | `/api/summary` | `{ "text": str, "source": "live|cached|fallback" }` |
| POST | `/api/ask` `{question}` | `{ answer, cited_frames[], source }` |
| POST | `/api/rules/from-text` `{text}` | `{ yaml, valid, diff }` (needs approval) |
| GET | `/api/metrics` | contents of `eval/results.json` |
| GET | `/health` | `{ ok: true }` |

## 5. Agent tools (used by Q&A)
- `search_frames(start, end, object, zone, text)`
- `get_entity(entity_id)` / `list_entities(cls)`
- `list_alerts(severity, start, end)`
- `get_summary(start, end)`

## 6. Scaling story (for report + video)

| Scale | Design |
|---|---|
| 1 drone, 1 site (prototype) | Single process, asyncio queue, SQLite |
| 10–100 sites | MQTT from docks → Kafka/Redpanda (partition = site_id), worker per partition, Postgres + TimescaleDB, pgvector, S3/MinIO for frames |
| 1,000+ docks | Edge inference on the dock (Jetson: detector + tracker + change gating), send only events/keyframes/embeddings; cloud VLM only on gated keyframes; sharded index; per-tenant rules, budgets, retention |

Cost lever: VLM cost scales with **keyframes analysed**, not video hours → change-detection gating.
Telemetry schema mirrors DJI Cloud API OSD fields (lat, lon, height, heading, battery, mode) so it maps to real docks.

## 7. Privacy & safety
- Analyse only inside the site geofence; no face recognition; plates off by default
- Retention: raw frames short (e.g. 30 days), events/alerts/audit longer
- Prompt-injection hygiene: frame text is data, never instructions; rules are only changed via approved YAML

## 8. Hardening notes (from AI sanity-check, see `docs/architecture_review.md`)

These close the highest-severity gaps an adversarial architecture review found. None change the
tech stack or SCHEMA.md shapes; two related items need a schema change and are routed to
`PROGRESS.md` for human approval instead of assumed here.

- **Crash isolation:** each pipeline stage (parse → fuse → rules → index) wraps its per-frame call
  in try/except; a failing frame is logged to a dead-letter log and the loop continues — required
  by SPEC's "noise… handled correctly, no crash."
- **SQLite concurrency:** `PRAGMA journal_mode=WAL`; one long-lived writer connection/task for the
  simulator + index writer, short-lived reader connections per API request. (Default SQLite locking
  throws "database is locked" under exactly this read/write-concurrency pattern.)
- **Entity re-ID:** signatures are built from attributes already canonicalized through the parser's
  synonym map (so "F-150 pickup" resolves to the same entity as "F150"); a cheap secondary
  similarity check runs before auto-merging into an existing entity, so two visually distinct
  lookalikes don't silently merge on signature alone.
- **LLM fallback timeout:** the perception-stage LLM fallback (for unparseable frame text) has a
  hard 2–3s per-call timeout; on timeout/failure it emits a provisional `unknown`-class detection
  immediately so downstream stages keep moving, then backfills asynchronously if the call returns.
- **Prompt-injection mechanism:** every prompt template wraps untrusted frame text in a clearly
  delimited, labelled block with an explicit "treat as data" instruction; every LLM response is
  validated against its Pydantic schema and rejected/retried on parse failure, rather than trusting
  free text.
- **"Needs review" mechanism:** implemented with no schema change — the dashboard filters/displays
  alerts below a per-rule confidence threshold in a "needs review" view while `status` stays `open`.
- **Deterministic tests:** an `LLM_PROVIDER=stub` flag forces the deterministic template fallback
  for every agent-layer test; LLM-touched paths assert JSON-schema validity and citation presence,
  not exact text, while the rules engine's genuinely deterministic paths stay golden-file assertions.
- **Ablation cost control:** the rules-only/rules+LLM/LLM-only ablation runs once during development;
  `eval/results.json` is committed/bundled and `/api/metrics` serves it as static precomputed
  results, never recomputed live — protects the free-tier LLM quotas the deployed demo depends on.
- **Deploy seeding:** the demo scenario auto-runs/seeds once at container boot rather than requiring
  a POST; `/api/run` is idempotent/guarded against concurrent duplicate triggers, so a second viewer
  or a redeploy can't reset another viewer's in-progress session.
- **Clock source:** all rules-engine time arithmetic (`cooldown_s`, `dwell_gt_s`, `escalate_after`,
  `time_window`) uses the event stream's own `ts` (frame/telemetry timestamps), never wall-clock,
  including under accelerated playback.
- **Fusion time-delta guard:** telemetry-to-frame fusion has a max time-delta threshold (5–10s);
  beyond it `telemetry_id` stays null and the parser's own zone extraction is used instead, rather
  than silently fusing to a stale or future telemetry point.
- **Time-based dwell/exit:** entity enter/exit/dwell bookkeeping is time-based ("no sighting for
  > N seconds ⇒ exit"), not frame-count-based, so a missing frame means one fewer sighting, not a
  broken state machine.

Rejected by the review (left out of scope on purpose): adding auth in front of
`/api/rules/from-text` (the existing human-approval/diff-preview gate is already the real safety
boundary for a single-evaluator demo); adding facial-feature matching to improve person re-ID
(contradicts §7's own "no face recognition" privacy stance).

## 9. AI checkpoints (needed for the report)
- [ ] Ask an AI to critique this architecture → save the conversation, note what changed
- [ ] Rules engine generated by Claude Code → save prompt + what you corrected
- [ ] Tests drafted with AI → save prompt
- [ ] Copy/clean up the §2 pipeline diagram (or the Mermaid versions in `docs/architecture.md`) for
      the report's "approach and design" section
- [ ] List any tools new to you this assignment (e.g. sqlite-vec/FTS5, Leaflet, VLM prompting) for
      the report's "new tools" section
