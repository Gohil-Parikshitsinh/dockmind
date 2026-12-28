# Phase 6 — Evaluation, Report & Video Drafts

Owners: **sde-eval** (P6-1..P6-3) · **PM** (P6-4..P6-6).
Goal: evidence for the "Experimentation & innovation" (30%) and "Documentation & process" (20%) scores.
Every number must come from a real run.

---

## P6-1 — Metrics harness (`eval/metrics.py`, `eval/run_eval.py`) · Must · deps: P3-5
Using `GroundTruth` in `day1.yaml`, compute and write `eval/results.json`:
- Detection precision / recall per class
- Alert precision / recall vs expected alerts; false alarms per simulated hour
- Entity re-ID accuracy (expected entity ids vs assigned)
- Simulated time-to-alert (frame ts → alert ts) p50 / p95, plus wall-clock processing ms per frame
- Counts: frames, entities, alerts by severity, needs_review count
**Acceptance:** `python -m eval.run_eval` writes valid JSON; tests check the metrics math on a tiny fixture.

## P6-2 — Ablation study (`eval/ablation.py`) · Should (innovation) · deps: P6-1
Run the same day1 scenario under configurations and record the metrics for each:
1. **Full system** (memory + cooldown/dedup + review routing)
2. **No entity memory** (every frame is a new entity) → expect repeat-vehicle missed, loitering missed/duplicated
3. **No cooldown/dedup** → expect duplicate alert spam
4. **No review routing** (threshold 0) → low-confidence items become hard alerts
Write `eval/ablation.json` + `eval/ablation.md` (table + 3-sentence interpretation per config).
**Acceptance:** all 4 configs run; table generated from real numbers.

## P6-3 — End-to-end + Q&A eval (`tests/test_e2e_*.py`, `eval/qa_eval.py`) · Should · deps: P4-4
- E2E test: fresh DB → `run_scenario("day1")` → every SPEC.md §4 expected outcome via the API (TestClient).
- Golden Q&A set (≥ 10 questions): exact-match on counts/times; groundedness = % answers whose cited frame
  IDs exist and contain the claimed object. Add to `eval/results.json`.
- Emergency scenarios covered: fire/smoke, person down, restricted intrusion, low battery, telemetry loss.
**Acceptance:** e2e green; qa_eval writes groundedness %.

## P6-4 — Report draft (`docs/report_draft.md`) · Should · PM · deps: P6-1 (P6-2 if DONE)
Sections (the PDF's suggested directions): Problem & user · Feature spec (link docs/feature_spec.md) ·
Approach & architecture (Mermaid from docs/architecture.md) · Assumptions (simulated text frames, dataset,
models) · Tool choices & why (rules vs LLM, SQLite FTS5 vs vector DB, VLM vs CLIP vs BLIP, no multi-agent
runtime) · Agent design (memory, rules, review routing, grounding guard) · Testing (unit, scenario,
emergency, injection, e2e) · Results (real metrics + ablation table + example logs/alerts/answers copied
from actual output) · Scalability (1 → 100 → 1,000+ docks, edge vs cloud, cost gating) · Privacy & safety ·
AI tool usage (from PROMPT_LOG.md: PM/TL/SDE agent team, the rules-engine generation prompt, what was
corrected) · New tools learned · Next steps · Leave `[SCREENSHOT: …]` placeholders.
**Acceptance:** every number traceable to `eval/*.json` or a command output.

## P6-5 — Video script (`docs/video_script.md`) · Should · PM · deps: P6-4
5–8 min, own voice. ~80% demo (open deployed link → replay day → F150 2nd visit → midnight loitering alert
with evidence → review queue → "show all truck events" → Ask the agent → draft a rule → metrics/ablation →
scaling slide). ~20% process (what I did before prompting, first prompt, PM/TL/SDE agent setup, a TL
rejection example from REVIEW_LOG.md). Include timestamps and on-screen actions.

## P6-6 — README (`README.md`) · Must · PM · deps: P5-4
What it is (2 lines) · live link placeholder · screenshot placeholder · how to run locally · how to run tests
and eval · repo map · link to report.
