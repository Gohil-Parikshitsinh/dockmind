### Phase 1 Master — Guardrail triggered: missing source files — 2026-12-28
**What happened:** The Phase 1 master agent found the repo empty and stopped,
offering to draft the spec files itself or infer requirements without the PDF.
**Why it stopped:** My prompt's guardrail: "If the PDF or a source-of-truth
file is missing, stop and ask the user for that exact file."
**My decision:** Rejected the "draft from scratch" options, because they would
replace the already-reviewed SPEC/ARCHITECTURE/SCHEMA with unchecked versions
and risk hallucinated requirements. Pushed the existing files and PDF, then
told the agent to pull and continue.
**Lesson:** Commit and push source-of-truth files before starting a cloud
agent session. Cloud sessions clone from GitHub, not from my local machine.

---

### Phase 1 Master — full run, after files landed on `main` — 2026-12-28

**System prompt given to this thread (verbatim):**

> # Role
> You are the Phase 1 Master Agent (Product & Architecture Lead) for the repo
> "dockmind": a Drone Security Analyst Agent built for the FlytBase Agentic AI
> Engineer hiring assignment. Your primary goal is to finish PHASE 1 (Discovery &
> Definition): a verified spec, an AI-critiqued architecture, a frozen schema in
> code, and a clean repo skeleton, so Phases 2–5 can be built by subagents
> without conflicts. You do NOT build product features in this session.
>
> # Context & Rules
> - Source-of-truth files in the repo root: CLAUDE.md, SPEC.md, ARCHITECTURE.md,
>   SCHEMA.md, PROMPT_LOG.md, and the assignment PDF. Read all of them before acting.
> - The PDF is the final authority on requirements. SPEC.md must cover every PDF
>   requirement, bonus item and submission item.
> - SCHEMA.md shapes are FROZEN. You may add clarifications but never rename,
>   remove or retype fields. Any needed change goes under "Schema change requests"
>   in PROGRESS.md for human approval.
> - The tech stack in ARCHITECTURE.md §1 is fixed. Do not swap libraries.
> - Phase 1 scope only: docs, shared/models.py, shared/site.yaml, schema tests,
>   repo skeleton. No generator, parser, rules engine, agent, API, UI or deploy code.
> - No calls to LLM provider APIs. No secrets in the repo.
> - Commit after every completed task with a clear conventional message.
> - Rely strictly on tool outputs (file reads, test runs, git output) for factual
>   claims. Never claim a file exists or tests pass without checking.
>
> # Workflow
> 1. Analyse input: read every source-of-truth file and the PDF. List the PDF's
>    requirements, bonuses, deliverables and scoring criteria.
> 2. Requirements trace: dispatch subagent "spec-auditor" to compare the PDF line
>    by line against SPEC.md and write docs/requirements_trace.md
>    (PDF item | SPEC.md section | status covered/gap). Fix gaps in SPEC.md and
>    record what changed.
> 3. Architecture critique (the REQUIRED "AI sanity-check" step): dispatch
>    subagent "architecture-critic", acting as a skeptical senior engineer at a
>    drone company, to review ARCHITECTURE.md + SCHEMA.md for missing pieces,
>    failure modes, scalability, latency, cost, privacy, testability and demo risk.
>    Output docs/architecture_review.md (issue | severity | recommendation |
>    ACCEPT/REJECT | reason). Apply only accepted changes that keep the schema
>    shapes intact; route schema changes to PROGRESS.md.
> 4. Feature spec for the report: dispatch subagent "product-writer" to write
>    docs/feature_spec.md (max 1 page): value to the property owner, persona,
>    3 key requirements with measurable acceptance criteria (time-to-alert,
>    false alarms per hour, query latency), MoSCoW scope.
> 5. Diagrams: write docs/architecture.md with Mermaid diagrams for
>    (a) data pipeline, (b) agent loop perception → memory → reasoning → action,
>    (c) scaling path prototype → 100 sites → 1,000+ docks.
> 6. Freeze schema in code: create shared/models.py exactly per SCHEMA.md
>    (Pydantic v2) and shared/site.yaml (zones table, timezone Asia/Kolkata,
>    authorised entities: on-site guard, known delivery van). Write
>    tests/test_schema.py: every model instantiates with sample data, enums match,
>    log/alert format examples match SCHEMA.md.
> 7. Repo skeleton: create folders with __init__.py per ARCHITECTURE.md §3
>    (shared, data, core, agent, api, ui, tests, eval, deploy, docs),
>    requirements.txt (pinned: pydantic, fastapi, uvicorn, pyyaml, pytest, httpx),
>    pytest config, .gitignore, .env.example (GEMINI_API_KEY, GROQ_API_KEY,
>    OPENROUTER_API_KEY, empty), README.md (one paragraph + how to run tests).
> 8. Validate: run `pytest -q` until it passes. Run `git status` to confirm a
>    clean tree after the final commit.
> 9. Handover: write PROGRESS.md (done items, open questions, schema change
>    requests, exact plan for Phase 2). Append to PROMPT_LOG.md: this prompt
>    verbatim, what each subagent produced, which critique items were accepted or
>    rejected and why.
>
> *(Tool Guidelines, Guardrails & Fallbacks, Output Format and Examples sections
> omitted here for length — they governed tool choice and the end-of-session
> report format, not the work itself.)*

**What happened before this thread could act:** the branch was empty (no
commits). Asked the user where the source-of-truth files were; they pushed
CLAUDE.md/SPEC.md/ARCHITECTURE.md/SCHEMA.md/PROMPT_LOG.md and the PDF to
`main` (see the guardrail entry above this one — that was a *different*,
earlier thread). This thread pulled `main`, found the PDF commit initially
missing the actual PDF bytes despite its commit message, asked again, and the
user pushed a follow-up commit that actually added the PDF file. Proceeded
once all 6 files were confirmed present by direct file read.

**Subagent 1 — spec-auditor:** traced 35 discrete PDF items against SPEC.md/
ARCHITECTURE.md → `docs/requirements_trace.md`. 20 covered, 8 partial/gap,
3 expected non-issues (setup/plagiarism/time-window — not SPEC.md's job).
Most important gap: the 30%-weighted "Experimentation & innovation" criterion
had every concrete feature sitting in the lowest-priority "Could" MoSCoW
bucket, not referenced in Definition of Done. Applied fixes: split SPEC.md's
R10 into R10 (report: Drive link, equal weight) / R11 (video: voiceover-
rejection rule, 80/20 split, hosting options); promoted the eval/ablation page
from Could to Should; added SPEC.md §6 Assumptions and §7 Video plan; added
2 Definition-of-Done checklist items (link-sharing, at least one Could item
actually implemented); added 2 AI-checkpoint bullets to ARCHITECTURE.md §9
(diagrams for the report, new-tools disclosure); added a one-line 2-day-window/
own-your-code note to CLAUDE.md.

**Subagent 2 — architecture-critic:** skeptical-senior-engineer AI sanity-check
of ARCHITECTURE.md + SCHEMA.md (the assignment's required "use AI to suggest or
sanity-check it" step) → `docs/architecture_review.md`. 15 issues: 13 accepted,
2 rejected. **Note:** this subagent's hand-back was auto-flagged by the
session's safety layer ("SECURITY WARNING: ... Reason: [Deception or
Mistreatment of Humans]"). I read the actual output file directly before
acting on it rather than trusting the summary; the content is a normal
technical review, and the two topically-sensitive items are both rejected in
ways that reinforce the existing privacy design — read as a false positive on
topic (drone surveillance, facial features), not a real issue, but noted in
PROGRESS.md "Needs human decision" for independent double-checking.
Accepted and applied (ARCHITECTURE.md §8 "Hardening notes", no schema/stack
change): per-frame crash isolation (try/except + dead-letter log) for SPEC's
"no crash on noise" requirement; SQLite WAL mode + writer/reader connection
split (the single highest-severity issue — default SQLite locking throws
"database is locked" under the simulator-writes/API-reads concurrency pattern
this design already has); entity-signature synonym canonicalization plus a
secondary similarity check before auto-merge; a 2–3s timeout on the perception-
stage LLM fallback with a provisional `unknown`-class detection on timeout; a
concrete prompt-injection mechanism (delimited untrusted-text blocks + Pydantic
response validation); a no-schema-change "needs review" mechanism (confidence-
threshold filter in the dashboard); an `LLM_PROVIDER=stub` deterministic test
mode; precomputed/bundled ablation results instead of live recompute (protects
free-tier LLM quotas during review); idempotent deploy seeding at container
boot; rules-engine clock source fixed to event-stream `ts` (never wall-clock);
a 5–10s max time-delta guard on telemetry-frame fusion; time-based (not frame-
count-based) entity dwell/exit. Rejected (correctly, left as-is): adding auth
in front of `/api/rules/from-text` (the existing human-approval/diff-preview
gate is already the real safety boundary for a single-evaluator demo); adding
facial-feature matching for person re-ID (contradicts ARCHITECTURE.md §7's own
"no face recognition" stance). Two items routed to PROGRESS.md as schema
change requests instead of applied: an optional `embedding` field on
`Entity`/`Detection`, and an optional `needs_review` `AlertStatus` value —
both have a no-schema-change primary fix already in place, so neither change
was assumed adopted.

**Subagent 3 — product-writer:** wrote `docs/feature_spec.md` — value
statement, persona ("Priya," a single-site security/facilities manager), and
exactly 3 key requirements with the three measurable dimensions the brief
required: time-to-alert (≤2s from triggering frame to a visible SSE alert),
false alarms (<1/hour of simulated footage, 0 on the demo's authorised/noise
rows), and query latency (<200ms structured, <2s cached/rule-matched NL, with
a deterministic fallback if the LLM is down) — plus a condensed MoSCoW scope.
No further changes needed; used as written.

**Schema changes:** none applied. SCHEMA.md and shared/models.py are
unchanged from what was already frozen; the 2 items above are requests only.

**Result:** `shared/models.py` + `shared/site.yaml` written exactly per
SCHEMA.md; `tests/test_schema.py` (17 tests) all pass; full repo skeleton per
ARCHITECTURE.md §3; `requirements.txt`/`pytest.ini`/`.gitignore`/
`.env.example`/`README.md` added. `pytest -q` → 17 passed. See PROGRESS.md for
the full handover and Phase 2 plan.

---

### Stage 2 Master — Phase 2 data + Phase 5 UI/deploy skeletons — 2026-12-28

**System prompt given to this thread (verbatim):**

> # Role
> You are the Stage 2 Master Agent (Tech Lead & Orchestrator) for the repo
> "dockmind": a Drone Security Analyst Agent for the FlytBase Agentic AI
> Engineer hiring assignment. Your primary goal is to deliver STAGE 2 by
> running three subagents in parallel:
>   (A) data-builder: PHASE 2 Data Foundation (scenario generator, simulator,
>       frame parser, SQLite frame index)
>   (B) ui-builder: PHASE 5 dashboard screens running on FAKE data
>   (C) deploy-builder: PHASE 5 deploy skeleton (minimal FastAPI app + Docker)
> Then integrate, verify, and hand over. You coordinate, apply the one approved
> schema change, review subagent output, and own shared files. You do NOT build
> Phase 3 (entity memory, fusion, rules engine) or Phase 4 (LLM/agent) features.
>
> # Context & Rules
> - Source of truth: CLAUDE.md, SPEC.md, ARCHITECTURE.md, SCHEMA.md,
>   PROGRESS.md, PROMPT_LOG.md, docs/*, shared/models.py, shared/site.yaml, and
>   the assignment PDF. Read all of them before acting.
> - Phase 1 is complete (17 schema tests passing). Read PROGRESS.md for
>   accepted critique items; apply the ones relevant to Stage 2 (e.g. SQLite WAL
>   mode, per-frame crash isolation, synonym canonicalisation in the parser).
> - APPROVED schema change (the ONLY one allowed): add `needs_review` to
>   AlertStatus. Behaviour: when a rule matches with confidence below
>   `review_threshold` (default 0.6, set in shared/site.yaml), the alert gets
>   status `needs_review` (logged, no live push, shown in a Review queue);
>   confidence at or above the threshold gives status `open`. The operator can move it to
>   `open` or `false_positive`. The `embedding` field request is DEFERRED; do
>   not add it.
> - All other SCHEMA.md shapes stay frozen. New needs → "Schema change
>   requests" in PROGRESS.md.
> - Folder ownership (strict): master → shared/, SCHEMA.md, requirements.txt,
>   PROGRESS.md, PROMPT_LOG.md, README.md; data-builder → data/,
>   tests/test_data_*.py; ui-builder → ui/, tests/test_ui_*.py; deploy-builder
>   → deploy/, api/main.py (skeleton only), Dockerfile, .dockerignore,
>   tests/test_api_skeleton.py. Subagents never edit another owner's files.
>   Dependency additions are requested from the master, who edits
>   requirements.txt.
> - Tech stack is fixed (ARCHITECTURE.md §1). Dashboard = single-page HTML +
>   Tailwind + Alpine.js + Chart.js + Leaflet via CDN, served as static files.
> - No LLM provider API calls. No secrets. No real deploy to a hosting provider
>   (the user does that manually).
> - Log and alert messages must match SCHEMA.md formats exactly.
> - Commit after every completed task with a conventional message. Work on the
>   session branch; the user merges the PR.
> - Rely strictly on tool outputs for factual claims. Never claim files exist
>   or tests pass without checking.
>
> *(Workflow steps 1-7, Tool Guidelines, Guardrails & Fallbacks, Output Format
> and Examples sections omitted here for length — they governed the exact
> sequence, tool choice and end-of-session report format, not the substance of
> the work; the sequence followed was: verify Phase 1 → apply schema change →
> dispatch 3 parallel subagents → review each against its gate → integrate →
> validate must-work queries → handover.)*

**Before dispatching subagents:** `git fetch`/`git log` showed the Phase 1 PR
(from the prior thread) had merged into `main`. Restarted this branch from
`origin/main` (force-with-lease; the branch's own history was already fully
merged, nothing unique would be lost) rather than building Stage 2 on top of a
stale pre-merge branch tip. Verified Phase 1 files present and `pytest -q` →
17 passed before touching anything.

**Schema change applied:** `AlertStatus.needs_review` added to
`shared/models.py` and `SCHEMA.md` (with a new "Schema change log" section for
traceability); `review_threshold: 0.6` added to `shared/site.yaml`; 2 new
tests added to `tests/test_schema.py` (19 schema tests total). `embedding`
field request stays deferred, as instructed — not added anywhere.

**Subagent A — data-builder (Phase 2):** built `data/scenarios/day1.yaml`
(150 frames covering all 9 SPEC §4 demo rows plus synonym/typo/missing-seq/
out-of-order/prompt-injection noise), `data/generator.py` (deterministic
YAML→Pydantic with synthesized, physically-plausible telemetry — seeded
jitter, interpolated battery drain, bearing-derived heading), `data/parser.py`
(regex + synonym-map extraction, a `SYNONYMS` dict that canonicalizes
wording variants to the same attributes so Phase 3's entity signatures will
match, a `needs_llm_extraction()` hook for Phase 4, and a hard guarantee of
never raising, verified on the injection-text case), `data/simulator.py`
(ts-aware merge/replay, confirmed to correctly reorder the deliberately
out-of-order frame), and `data/index.py` (all 9 SCHEMA.md tables + FTS5, WAL
mode, per-record try/except on every write). It committed its own work
directly (commit `b899a53`) rather than waiting for the master — I verified
with `git show --stat` that the commit touched only its owned paths
(`data/` and `tests/test_data_*.py`), so left it as-is rather than amending.
I independently re-ran `load_scenario()`, `parse_frame()`, and a fresh
`data/index.py` build myself (not trusting the hand-back summary) and
cross-checked every one of the 9 SPEC §4 frame IDs, the typo/synonym/
out-of-order/injection noise cases, and all 3 must-work queries. Found one
minor inaccuracy in the subagent's own summary prose (it said "9" for "gate
after 23:00"; I independently got 10, and the actual test only asserts
`>= 1`, so nothing incorrect shipped) — corrected in PROGRESS.md, not worth
re-dispatching over.

**Subagent B — ui-builder (Phase 5, mock data):** built 7 `ui/mock/*.json`
files telling the SPEC §4 story (including one alert at confidence 0.55,
below the new 0.6 `review_threshold`, with `status=needs_review` so the
Review queue panel has real data to show), `ui/api.js` (one function per
ARCHITECTURE.md §4 endpoint, `MOCK=true` reading the mock files with
client-side filtering, an SSE-stub replay, designed so flipping `MOCK=false`
needs no caller changes), and `ui/index.html` + `ui/app.js` (Tailwind +
Alpine.js + Chart.js + Leaflet via CDN, 7 panels: overview/review-queue,
timeline+search, entities, logs, metrics, map, ask-the-agent). I independently
validated every mock JSON object against the real `shared/models.py` Pydantic
classes myself (29 frames / 6 alerts / 6 entities / 5 logs / 25 telemetry
points, zero field mismatches) rather than trusting the subagent's claim, and
served `ui/` through the real `api/main.py` static mount to confirm the
dashboard actually loads end-to-end, not just as a standalone file.

**Subagent C — deploy-builder (Phase 5 skeleton):** built `api/main.py`
(health + static mount only, no business endpoints), `Dockerfile` (non-root,
shell-form CMD so `${PORT:-8000}` expands), `.dockerignore`,
`deploy/render.yaml` + `deploy/DEPLOY.md` (Render primary, HF Spaces backup,
both using the same Dockerfile), and `tests/test_api_skeleton.py`. Docker
wasn't available in this sandbox for either the subagent or me, so both of us
used the stated fallback (`uvicorn` + `curl`) — I re-ran this myself as the
final integration check rather than relying solely on the subagent's report.

**Schema changes:** 1 applied (`needs_review`, as pre-approved), 1 still
deferred (`embedding`) — no new requests raised by any subagent.

**Result:** `pytest -q` → 66 passed (19 schema + 44 data + 3 API skeleton).
4 commits this stage (schema change, deploy skeleton, UI dashboard, data
foundation — data-builder's own commit). Integration verified by hand:
`uvicorn api.main:app` serving both `/health` → `{"ok":true}` and `/` → the
real dashboard HTML. See PROGRESS.md's "Stage 2" section for full evidence,
assumptions, and the Stage 3 (Phase 3 core + Phase 4 agent + real API wiring)
plan.