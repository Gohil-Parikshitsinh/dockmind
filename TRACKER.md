# TRACKER.md — Task board (owned by PM)

Status values: `TODO` · `IN_PROGRESS` · `IN_REVIEW` · `DONE` · `BLOCKED`
Rule: a task is READY when it is `TODO` and all its deps are `DONE`. Max 3 parallel tasks, non-overlapping paths.

## Done (Phases 1–2)
| ID | Task | Commit |
|---|---|---|
| P1 | Spec, critique, schema in code, skeleton | see git log |
| P2 | Generator, simulator, parser, SQLite index | b899a53 |
| P5-0a | Dashboard screens on mock data | bf11434 |
| P5-0b | Deploy skeleton (/health, Dockerfile) | 59dd19b |

## Board
| ID | Task | Owner | Priority | Deps | Status | Commit / note |
|---|---|---|---|---|---|---|
| P3-1 | Telemetry fusion | sde-core | Must | – | DONE | f7539e0 |
| P3-2 | Entity memory | sde-core | Must | – | DONE | 5256c60 |
| P3-3 | Rules engine + rules (AI-generated component) | sde-core | Must | P3-2 | DONE | 0114ea9 |
| P3-4 | Logger | sde-core | Must | P3-2 | DONE | 08041bb |
| P3-5 | Pipeline + persistence | sde-core | Must | P3-1, P3-3, P3-4 | DONE | fb7d646 (round 2; round 1 CHANGES_REQUESTED) |
| FIX-1 | Person re-ID bug: guard-then-unknown merge defeats loitering/restricted-zone alerts | sde-core | Must | P3-5 | DONE | a187931 |
| FIX-2 | Pipeline writes `detections.entity_id` before memory backfills it (always NULL) | sde-core | Must | P3-5 | DONE | 066b86f |
| P3-6 | Core scenario tests | sde-core | Must | P3-5, FIX-1 | DONE | 5f5737b |
| P4-1 | LLM provider chain + cache + fallback | sde-agent | Should | – | DONE | 799c862 |
| P4-2 | Agent tools | sde-agent | Should | P3-5 | DONE | f875bd4 |
| P4-3 | Summaries (one-sentence + hourly) | sde-agent | Should | P4-1, P4-2 | DONE | 7077482 |
| WIRE-2 | Wire `agent/tools.py::get_summary()` to call the real `agent.summary.one_sentence_summary()` (currently a placeholder synthesizing text from raw counts) + simplify `api/routes.py`'s now-redundant reshaping | sde-agent + sde-fullstack | Could | P4-3 | DONE | 2cd45d0 (coordinated 2-part task) |
| EVALSYNC-1 | Regenerate eval/results.json + eval/ablation.json/.md after FIX-3/FIX-4/FIX-6; fix ablation.py's stale "no review routing is a null result" hardcoded prose | sde-eval | Must | FIX-3, FIX-4, FIX-6 | DONE | 0e23698 |
| FIX-8 | `agent/qa.py`'s `_frames_for_entity()` cites the wrong entity's frame for "when did X leave" questions — matches by description-keyword overlap across ALL entities sharing class+status, not by real `entity_id`; exposed by FIX-4's new frames (Q&A groundedness 100%→91.67%) | sde-agent | Must | FIX-4 | DONE | d5cea6a — groundedness restored to 100% (12/12) |
| P4-4 | Follow-up Q&A with citations | sde-agent | Should | P4-1, P4-2 | DONE | dc6e138 |
| P4-5 | Recommendations | sde-agent | Should | P3-3 | DONE | e593a69 |
| P4-6 | NL → YAML rule drafts | sde-agent | Could | P3-3, P4-1 | DONE | 2afe7b1 |
| P4-7 | LLM extraction hook | sde-agent | Could | P4-1 | DONE | 08d74af |
| P4-8 | Pattern-of-life baseline | sde-agent | Could | P3-5 | DONE | 27fdf70 |
| P5-1 | REST endpoints + status endpoint + startup seed | sde-fullstack | Must | P3-5 | DONE | fdf7a38 |
| P5-2 | Live replay + SSE | sde-fullstack | Should | P5-1 | DONE | 6f442c3 |
| P5-3 | Wire dashboard to real API | sde-fullstack | Must | P5-1 | DONE | 1bbb7e1 |
| P5-4 | Deploy readiness + smoke test | sde-fullstack | Must | P5-1 | DONE | c1b40e4 |
| P6-1 | Metrics harness | sde-eval | Must | P3-5 | DONE | f01d965 |
| DATA-1 | Backfill `expected_alert_rule` in day1.yaml ground_truth (currently all null, makes alert precision=0.0 misleading) | sde-core | Must | P6-1 | DONE | de9d5ef |
| TESTFIX-1 | `test_cli_writes_valid_json_and_markdown` overwrites tracked `eval/ablation.json`/`.md` on every test run (spurious dirty working tree) | sde-eval | Should | P6-2 | DONE | 50f3de9 |
| P6-2 | Ablation study | sde-eval | Should | P6-1 | DONE | f5418a2 |
| P6-3 | E2E + Q&A eval | sde-eval | Should | P4-4, P5-1 | DONE | 8f83872 |
| WIRE-1 | Wire `POST /api/ask` (still 501 stub) to call the now-built `agent.qa.ask()` | sde-fullstack | Should | P4-4, P5-2 | DONE | 8c8d9ed |
| P6-4 | Report draft | PM | Should | P6-1 | DONE | docs/report_draft.md written, every number traced to eval/*.json |
| P6-5 | Video script | PM | Should | P6-4 | DONE | docs/video_script.md written, timestamps + on-screen actions, TL rejection example included |
| P6-6 | README | PM | Must | P5-4 | DONE | README.md rewritten |
| UI-1 | Rewrite ui/ in place to match docs/ui_reference/console_v2_mockup.html (map-first console, dark palette, IBM Plex fonts); keep every existing ui/api.js call, no new endpoints | sde-fullstack | Must | P5-3 | DONE | a3a9063 |
| UI-1b | Add the one-sentence AI summary back: full-width line under header, "AI SUMMARY" accent label, /api/summary text (truncated + tooltip), muted live/cached/fallback badge; keep 1440x900 no-scroll (take height from map) | sde-fullstack | Must | UI-1 | IN_PROGRESS | human-requested, ui/ only |

| FIX-3 | Drone-level rules (low_battery_away_from_dock, telemetry_loss) dedup on rule_id+drone only, not per-zone; battery_pct_lt strict (<20) verified+tested | sde-core | Must | – | DONE | 2467534 |
| FIX-4 | 2 new low-confidence day1.yaml frames routing to needs_review; re-verify eval+ablation show a real no-review-routing effect | sde-core | Must | FIX-3 | DONE | 9ed7ae9 |
| FIX-5 | One-sentence summary ranks critical security/safety events (intrusion, smoke, loitering) above telemetry events; clean grammar | sde-agent | Must | – | DONE | 82d64c7 |
| FIX-6 | `repeat_vehicle` message names the entity + visit ordinal | sde-core | Must | FIX-3 | DONE | 8ab26b5 |
| FIX-7 | Replace dev footer with "Dockmind · FlytBase assignment prototype" | sde-fullstack | Must | – | DONE | 90e6b51 |

## Suggested waves (PM may adapt by deps)
1. P3-1 ‖ P3-2 ‖ P4-1
2. P3-3 ‖ P3-4
3. P3-5 → P3-6
4. P4-2 ‖ P5-1 ‖ P6-1 ‖ P4-5
5. P4-3 ‖ P4-4 ‖ P5-3 ‖ P6-2
6. P5-2 ‖ P5-4 ‖ P6-3 ‖ P4-6
7. P4-8 ‖ P4-7 → P6-6, P6-4, P6-5

## Ideas (not scheduled)
-

## Human decisions waiting
- Visual review of the dashboard (human, morning)
- Deploy to Render + add API keys (human)
