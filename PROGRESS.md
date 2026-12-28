# PROGRESS.md — Phase 1 (Discovery & Definition) handover

## Done
- Pulled the already-written source-of-truth files (CLAUDE.md, SPEC.md, ARCHITECTURE.md, SCHEMA.md,
  PROMPT_LOG.md) and the assignment PDF from `main` after the repo started empty on this branch.
- Requirements trace: `docs/requirements_trace.md` — 35 PDF items traced, 20 covered, 8 partial/gap
  fixed in SPEC.md/ARCHITECTURE.md/CLAUDE.md, 3 expected non-issues (setup/plagiarism/time-window,
  not SPEC.md's job to state).
- Architecture critique (required AI sanity-check): `docs/architecture_review.md` — 15 issues, 13
  accepted and folded into ARCHITECTURE.md §8 "Hardening notes", 2 rejected (see below).
- Feature spec for the report: `docs/feature_spec.md` (value statement, persona, 3 measurable key
  requirements, MoSCoW summary).
- Diagrams: `docs/architecture.md` — Mermaid diagrams for the data pipeline, the agent's
  perception→memory→reasoning→action loop, and the scaling path (prototype → 100 sites → 1,000+ docks).
- Schema frozen in code: `shared/models.py` (Pydantic v2, field-for-field match to SCHEMA.md),
  `shared/site.yaml` (8 zones, `Asia/Kolkata` timezone, 2 authorised entities), `tests/test_schema.py`
  (17 tests: every model instantiates, every enum checked, exact log/alert message formats verified,
  site.yaml cross-checked against SCHEMA.md).
- Repo skeleton: `shared/ data/ core/ agent/ api/ ui/ tests/ eval/ deploy/ docs/` per ARCHITECTURE.md §3
  (Python packages get `__init__.py`; `ui/`, `deploy/`, `core/rules/`, `data/scenarios/` get
  placeholders so git tracks the empty dirs), `requirements.txt` (pinned), `pytest.ini`, `.gitignore`,
  `.env.example` (empty `GEMINI_API_KEY`/`GROQ_API_KEY`/`OPENROUTER_API_KEY`), `README.md`.
- `pytest -q` → **17 passed**. `git status` clean after each commit.

## Files created/updated this session
- `docs/requirements_trace.md` (new) — spec-auditor output
- `docs/architecture_review.md` (new) — architecture-critic output
- `docs/feature_spec.md` (new) — product-writer output
- `docs/architecture.md` (new) — Mermaid diagrams
- `SPEC.md` (edited) — split R10→R10/R11, promoted eval/ablation page to Should, added §6 Assumptions
  and §7 Video plan, added 2 DoD checklist items
- `ARCHITECTURE.md` (edited) — tech-stack "Why" note, 2 new AI-checkpoint bullets, new §8 Hardening
  notes (12 accepted fixes), renumbered old §8→§9
- `CLAUDE.md` (edited) — added 2-day window / own-your-code note
- `shared/models.py`, `shared/site.yaml` (new) — frozen schema in code
- `tests/test_schema.py` (new)
- Repo skeleton folders, `requirements.txt`, `pytest.ini`, `.gitignore`, `.env.example`, `README.md` (new)

## Schema change requests (NOT applied — need human approval)
Both come from the architecture critique; neither is assumed adopted, and both have a no-schema-change
primary fix already applied instead.
1. **Optional `embedding: list[float] | None` field on `Entity` and `Detection`** — for a secondary
   similarity check before auto-merging two re-identified entities (beyond the current exact
   attribute-signature match). Primary fix (already applied): canonicalize attributes through the
   parser's synonym map before building the signature, plus a cheap non-embedding similarity check.
2. **Optional `needs_review` value on the `AlertStatus` enum** — for a true separate workflow state
   for low-confidence alerts. Primary fix (already applied): filter on the existing `confidence` field
   in a dashboard "needs review" view while `status` stays `open`; no schema change needed unless a
   distinct workflow state is explicitly wanted later.

## Assumptions
- Treated SPEC.md/ARCHITECTURE.md/SCHEMA.md as already-reviewed prior work (not drafted fresh), per the
  user's explicit instruction after the PDF/files were pushed to `main`; only gaps found against the
  PDF were patched, nothing was rewritten wholesale.
- `docs/` did not exist yet; created it to hold the four required Phase 1 output docs.
- `ui/` and `deploy/` are not Python packages (ARCHITECTURE.md §3 lists HTML/JS and Dockerfile/YAML
  for them, not `.py` files), so they got `.gitkeep` placeholders instead of `__init__.py`.
- `shared/site.yaml`'s `authorised_entities` are matched by `signature` (mirroring `Entity.signature`
  in `shared/models.py`) since SCHEMA.md doesn't specify an exact site.yaml shape — this is additive,
  not a change to any frozen Pydantic model.

## Blocked
None — all Phase 1 tasks completed; no tool or test failures that didn't resolve within the 3-attempt
budget.

## Needs human decision
1. **Approve or reject the 2 schema change requests above.** Recommend: defer both for Phase 2/3 —
   the no-schema-change primary fixes already cover the near-term need; add the fields only if real
   lookalike-entity collisions or a genuine "needs review" workflow state show up in testing.
2. **A subagent hand-back was auto-flagged** by this session's safety layer: "SECURITY WARNING: auto
   mode blocked this subagent's report. Reason: [Deception or Mistreatment of Humans]" on the
   architecture-critic's report. I read `docs/architecture_review.md` directly (not just the subagent's
   summary) before acting on it: the content is a straightforward technical review, and the two
   topically-sensitive items (facial recognition, an auth suggestion) are both explicitly **rejected**
   in ways that reinforce the existing privacy design, not undermine it. This reads as a false positive
   from the topic matter (drone surveillance, facial features) rather than an actual problem, but
   flagging it here so a human can double-check `docs/architecture_review.md` independently if they want.

## Next: Phase 2 plan
- **T1 (data folder owner):** build the scenario generator (`data/scenarios/day1.yaml` matching
  SPEC.md §4's demo scenario exactly, with `GroundTruth` rows), the simulator (accelerated-clock
  replay into an `asyncio.Queue`), the frame parser (regex + synonym map, feeding the entity-ID
  canonicalization this session specified), and `data/index.py` (SQLite + FTS5, built with
  `PRAGMA journal_mode=WAL` and the writer/reader connection split from ARCHITECTURE.md §8 from day one).
- **T2 (core folder owner):** entity memory (time-based dwell/exit, not frame-count-based), fusion
  (with the 5–10s telemetry time-delta guard), and the YAML rules engine (clock source = event-stream
  `ts`, never wall-clock; cooldown/dedup/escalation per SCHEMA.md's rule YAML format) — all wrapped in
  the per-frame try/except crash isolation from §8 so a bad frame can never kill the pipeline.
- **T3 (agent folder owner):** `agent/llm.py` provider chain (Gemini→Groq→OpenRouter→deterministic
  fallback) with the 2–3s hard timeout and `LLM_PROVIDER=stub` test mode from §8 built in from the
  start, then summary/Q&A/NL→rule on top, with the delimited-block prompt-injection mechanism and
  Pydantic-validated LLM responses — followed by T4 (API+SSE+dashboard) and T5 (deploy), each reading
  this handover and `SPEC.md`/`ARCHITECTURE.md` first.
