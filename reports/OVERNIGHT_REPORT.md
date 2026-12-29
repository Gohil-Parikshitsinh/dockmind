## Overnight Report

**Status:** COMPLETE

**Tasks:** DONE 30 / BLOCKED 0 / TODO 0

| ID | Task | Status | Commit | Note |
|---|---|---|---|---|
| P3-1 | Telemetry fusion | DONE | f7539e0 | |
| P3-2 | Entity memory | DONE | 5256c60 | |
| P3-3 | Rules engine + rules (**AI-generated component**) | DONE | 0114ea9 | prompt logged verbatim in PROMPT_LOG.md |
| P3-4 | Logger | DONE | 08041bb | |
| P3-5 | Pipeline + persistence | DONE | fb7d646 | round 2; round 1 CHANGES_REQUESTED (duplicate telemetry alerts) |
| FIX-1 | Person re-ID bug fix | DONE | a187931 | found by PM during manual verification; both SPEC §4 headline alerts now fire |
| FIX-2 | Pipeline `detections.entity_id` always-NULL fix | DONE | 066b86f | found by TL during FIX-1 review |
| P3-6 | Core scenario tests | DONE | 5f5737b | Phase 3 complete |
| P4-1 | LLM provider chain + cache + fallback | DONE | 799c862 | |
| P4-2 | Agent tools | DONE | f875bd4 | |
| P4-3 | Summaries (one-sentence + hourly) | DONE | 7077482 | |
| P4-4 | Follow-up Q&A with citations | DONE | dc6e138 | |
| P4-5 | Recommendations | DONE | e593a69 | |
| P4-6 | NL → YAML rule drafts | DONE | 2afe7b1 | |
| P4-7 | LLM extraction hook | DONE | 08d74af | |
| P4-8 | Pattern-of-life baseline | DONE | 27fdf70 | |
| P5-1 | REST endpoints + status endpoint + startup seed | DONE | fdf7a38 | |
| P5-2 | Live replay + SSE | DONE | 6f442c3 | |
| P5-3 | Wire dashboard to real API | DONE | 1bbb7e1 | Phase 5 complete |
| P5-4 | Deploy readiness + smoke test | DONE | c1b40e4 | |
| P6-1 | Metrics harness | DONE | f01d965 | |
| DATA-1 | Backfill ground-truth `expected_alert_rule` | DONE | de9d5ef | found during P6-1 review; alert precision 0%→92.3% |
| TESTFIX-1 | Ablation CLI test was dirtying tracked files | DONE | 50f3de9 | found during P4-4 review |
| P6-2 | Ablation study | DONE | f5418a2 | |
| P6-3 | E2E + Q&A eval | DONE | 8f83872 | |
| WIRE-1 | Wire `POST /api/ask` to `agent.qa.ask()` | DONE | 8c8d9ed | found during P6-3 review; demo-critical |
| WIRE-2 | Wire real one-sentence summary end to end | DONE | 2cd45d0 | found during P4-3 review; coordinated 2-SDE fix |
| P6-4 | Report draft | DONE | docs/report_draft.md | |
| P6-5 | Video script | DONE | docs/video_script.md | |
| P6-6 | README | DONE | README.md | |

**Tests:** `pytest -q` → `391 passed, 2 warnings in 24.05s`

**Eval (from `eval/results.json`, regenerated fresh via `python -m eval.run_eval && python -m eval.qa_eval`):**
- Alert precision/recall: **92.3% / 100.0%** (12/13; the sub-100% is a ground-truth schema artifact, not a pipeline defect — see Schema change requests)
- False alarms/hr: **0.051**
- Entity re-ID accuracy: **100.0%** (1/1 groups consistent, 0 merge errors)
- Q&A groundedness: **100.0%** (12/12 answers; 79/79 individual citations independently content-verified)
- Detection precision/recall (overall): 100.0% / 100.0%

**Ablation (`eval/ablation.md`, regenerated fresh via `python -m eval.ablation`):**
- No entity memory → alert recall 100%→64.7%, entity re-ID accuracy 100%→0% (repeat-vehicle/loitering lose their dwell/visit signal)
- No cooldown/dedup → alert count 13→18, cooldown-merges 5→0 (duplicate alert spam, as designed-against)
- No review routing → genuine null result on this dataset (every real alert confidence is already ≥0.8, above the 0.6 threshold); mechanism itself independently proven correct via a dedicated synthetic-confidence test

**Required AI component:** P3-3 prompt logged in PROMPT_LOG.md: **yes**

**TL rejections:** 1 total — P3-5 (pipeline), round 1: duplicate `low_battery_away_from_dock`/`telemetry_loss` alerts (evaluated once per frame, once per detection); fixed generically (`{rule.id for rule in rules if rule.when is None}`), re-verified clean on round 2.

**Schema change requests:**
1. `GroundTruth.expected_alert_rule` is a single `str | None`, but one real frame (F-000145) has two genuinely co-firing rules (`restricted_zone_intrusion` + `perimeter_climbing`) — only one can be labeled, capping measured alert precision at 92.3% instead of a true 100%. **Recommendation: not worth pursuing** — `GroundTruth` is explicitly eval/test-only per SCHEMA.md's own comment, the gap is small/fully understood/documented, logged for the human to override if they disagree.

**Assumptions:**
- All demo data is simulated text-frame scenario YAML, not real video (per SPEC.md §6).
- Alert `message` reflects first-fire time; `ts`/`occurrences`/severity reflect latest state on escalation — a deliberate choice (preserves "when did this first become suspicious"), not a bug.
- Ran entirely under `DOCKMIND_LLM_MODE=offline`, zero API keys, zero network calls all night, exactly as instructed.

**Blocked:** none

**Needs human (morning):**
- Visual review of the dashboard (cannot be done headlessly in this sandbox — JS syntax-checked and route-coverage tested instead).
- Deploy to Render (always-on plan) and fill in the `README.md`/`docs/report_draft.md` live-link placeholders.
- API keys for live LLM mode (optional — offline mode is fully functional and is what's demonstrated tonight).
- Decide on the one schema change request above (recommend: decline).

**Branch / last push:** `claude/fervent-lamport-xrotjn` @ `357c8e4`
