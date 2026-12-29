# Glass UI Tracker (branch `ui-glass`)

Task board for the experimental Glass UI. Mirrors the table in `phases/PHASE_UI_GLASS.md`.
This is NOT the main `TRACKER.md` (owned by the parallel `ui-v2` session) — do not touch that file.

| ID | Task | Owner | Deps | Status | Notes |
|---|---|---|---|---|---|
| G-1 | `docs/ui_glass/DESIGN_SPEC.md`: tokens, breakpoint layouts, component specs | ui-designer | – | TODO | |
| G-2 | `scripts/screens.py` screenshot + overflow checker | frontend-dev | – | TODO | |
| G-3 | Desktop layout (≥ 1280) in `ui/`, wired to existing API | frontend-dev | G-1 | TODO | |
| G-4 | Tablet + phone + landscape layouts (drawer, bottom sheet, icon rail) | frontend-dev | G-3 | TODO | |
| G-5 | Design review loop (round 1..3) | ui-designer ↔ frontend-dev | G-4 | TODO | |
| G-6 | Team Lead review (scope, tests, routes) + commit | team-lead | G-5 | TODO | |
| G-7 | `docs/ui_glass/SUMMARY.md` (before/after, gaps) | PM | G-6 | TODO | |

## Baseline
- `pytest -q` before any change: **413 passed** (2026-12-29, on `ui-glass` branched from `origin/main` @ 5921240).

## Log
- Branch `ui-glass` created from `origin/main`.
