# Phase UI-Glass — experimental Glass UI (branch `ui-glass`)

Runs in PARALLEL with the Console UI work (branch `ui-v2`). Everything happens on branch **`ui-glass`**;
it is merged into `main` only if the human prefers it. Track tasks in `docs/ui_glass/TRACKER.md`
(NOT the main TRACKER.md, which another session is editing).

Team: PM (main session) · `ui-designer` · `frontend-dev` · `team-lead` (review + commit).
Inspiration: Droneview AI, Aerion, Corvane (glass panels over real terrain/satellite imagery, 3D-feeling drone).
Data and copy: same as the Console mockup — 10 alerts (4 critical), 2 needs_review, Blue Ford F150 ×2,
loitering at main gate 23:56, warehouse intrusion 02:10, smoke 03:00.

## Tasks
| ID | Task | Owner | Deps |
|---|---|---|---|
| G-1 | Write `docs/ui_glass/DESIGN_SPEC.md`: tokens, every breakpoint layout, component specs (panels, alert row, alert detail, drone marker + beam, timeline, bottom sheet, drawer, ask bar) | ui-designer | – |
| G-2 | `scripts/screens.py` screenshot + overflow checker (see FRONTEND_DEV.md) | frontend-dev | – |
| G-3 | Build the desktop layout (≥ 1280) in `ui/`, wired to the existing API | frontend-dev | G-1 |
| G-4 | Tablet + phone + landscape layouts (drawer, bottom sheet, icon rail) | frontend-dev | G-3 |
| G-5 | Design review round 1 on all screenshots → fixes → round 2 … until APPROVED (max 3 rounds) | ui-designer ↔ frontend-dev | G-4 |
| G-6 | Team Lead review: scope (only `ui/`, `tests/test_ui_*.py`, `scripts/screens.py`, `docs/ui_glass/`), all tests green, api.js routes valid, commit | team-lead | G-5 |
| G-7 | Write `docs/ui_glass/SUMMARY.md`: before/after screenshots, what changed, known gaps | PM | G-6 |

## Acceptance (all must hold)
- No horizontal page scroll and no overlapping/clipped content at 360, 375, 414, 768, 1024, 1280, 1440, 1920 and 844×390.
- Every feature of the current UI still reachable on every size: alerts (ack/confirm/dismiss), review queue, ask the
  agent with frame chips, frame search, entities, logs, metrics, replay with live stream, draft-a-rule.
- Glass panels readable over the brightest map area (≥ 4.5:1 text contrast); solid fallback works.
- Zero console errors; `pytest -q` green; designer verdict APPROVED.

## Out of scope
Backend, schema, endpoints, `core/`, `agent/`, `data/`, `eval/`, main `TRACKER.md`.
