# Glass UI — Summary (branch `ui-glass`)

Experimental, fully responsive "glass over satellite map" UI for the Drone Security Analyst
Agent, built in parallel with (and independent of) the Console UI work on branch `ui-v2`.
Commit: `521f456` — `feat(ui-glass): build responsive glass-over-satellite console UI [G-1..G-6]`.

## Before → after

**Before** (`main`'s current `ui/`, read directly from `ui/index.html` before any change): a
light-on-dark tab console — `Overview / Timeline / Entities / Logs / Metrics / Map / Ask` text
tabs, a sky-blue (`#38bdf8`-family) accent, plain Tailwind slate cards in a two-column grid, a
360px Leaflet map tucked into one tab rather than the primary surface. Functional, not a
"one-glance" ops console. (No screenshot of this state survives on disk — `scripts/screens.py`'s
output files were overwritten in place by each later round; the description above is from the
pre-change file itself.)

**After** (`docs/ui_glass/screens/*.png`, all 13 current): the map is the whole canvas —
full-bleed Esri World Imagery under a dark scrim, inline-SVG drone marker with a detection beam,
red severity diamonds plotted from each open/needs_review alert's zone. Glass panels
(`rgba(16,18,16,0.62)`, blurred, one accent `#FF7A3D` used only for interactive/live meaning)
float over it: left rail (drone status, needs-attention P1/P2 queue, tracked entities), right
rail (alert/entity detail, event log), a floating ask bar, and a bottom Security/Safety timeline.
Below 1280px the same information reflows into an icon-rail + slide-over (1024–1279), a drawer
(768–1023), and a bottom sheet with Alerts · Ask · Entities · Timeline tabs plus a compact header
(<768), with a dedicated side-panel variant for landscape phones (≤500px tall, e.g. 844×390).

Representative screens: `docs/ui_glass/screens/1440x900.png` (desktop), `768x1024.png` (tablet),
`375x812.png` (phone), `844x390.png` (landscape phone), `empty-1440x900.png` (empty state),
`error-1440x900.png` (API-unreachable / mock-fallback state).

## What changed
- New `ui/glass.css`: full design-token system (canvas/glass/accent/danger/warning/success/info,
  Manrope + JetBrains Mono tabular-nums, 4px grid, 14/8/4px radii), `.glass` material with a
  `@supports not (backdrop-filter...)` and `prefers-reduced-transparency` solid fallback, motion
  budget fully gated behind `prefers-reduced-motion`.
- Rebuilt `ui/index.html` and `ui/app.js`: the map-first glass shell above, severity diamonds
  driven by `Alert.zone_id` independent of drone telemetry, dispatch/ack/confirm/dismiss with
  in-flight disabled states, Dispatch disabled below 20% battery, loading skeletons, a global
  API-unreachable banner with retry, toasts, keyboard/`aria-live` support. `ui/api.js` is
  **untouched** — every existing call and its mock fallback is reused as-is; no new endpoints, no
  invented fields.
- New `scripts/screens.py`: starts the app offline against a throwaway DB, screenshots all 9
  required viewports (360×740, 375×812, 414×896, 844×390, 768×1024, 1024×768, 1280×800,
  1440×900, 1920×1080) plus empty- and error-state captures at 1440/375, asserts no horizontal
  overflow, and collects console errors.
- `docs/ui_glass/DESIGN_SPEC.md`: full flow map, token table, per-breakpoint layout spec, and
  annotated component specs (panel, alert row/detail, drone marker + beam, timeline, bottom
  sheet, drawer, ask bar, toast, skeleton, empty/error banners).

## Process
G-1 (design spec) and G-2 (screenshot script) ran in parallel, then G-3 (desktop ≥1280) and G-4
(tablet/phone/landscape) built on each other. The G-5 review loop ran 2 of its max-3 rounds:
- **Round 1 — CHANGES_REQUESTED** (8 issues): the empty-state capture was accidentally hitting
  the old pre-Glass UI; the live map rendered no severity diamonds at all (only the mock-fallback
  path did); the ask bar clipped at 1024–1280px; a detached, unstyled "SECURITY"/"SAFETY" box sat
  over the tablet (768×1024) map; no floating ask bar existed on phone portrait; the icon-rail's
  needs-attention badge and Entities glyph didn't match spec; a few touch targets were under 44px
  below 1024px; P2/needs_review row styling needed confirming.
- **Round 2 — APPROVED**. All 8 issues re-verified fixed against fresh screenshots (not just
  developer prose). One new non-blocking finding surfaced and is recorded below as a known gap.

## Test results
`pytest -q` → **413 passed** at every checkpoint (baseline, after G-3, after G-4, after both G-5
rounds, and in the Team Lead's own run before commit) — zero regressions introduced by this
branch. `node --check ui/*.js` → OK throughout.

## Known gaps
- **Zone polygons and the dashed drone path never render**, at any breakpoint. Root cause:
  `shared/site.yaml` carries no polygon/path geometry today — only the severity-diamond fix (zone
  centroids) was derivable from existing data. A real fix needs either new geometry in
  `shared/site.yaml` (a data addition, not a schema change) or a decision to drop these two visual
  elements from the spec. Flagged by the designer in round 2 as non-blocking (doesn't violate the
  phase's overflow/clipping/missing-state/contrast/touch-target/hierarchy criteria) but is a real
  visual gap against `DESIGN_SPEC.md`.
- **P2/`needs_review` row styling was never independently visible** in any of the 13 required
  screenshots — the team's own handoff and the Team Lead's commit both report it renders
  correctly further down the Needs-attention list (confirmed by scrolling, not by a screenshot),
  but no screenshot in the fixed set proves it. A future round could add a 14th "scrolled to P2"
  capture to close this out definitively.
- Dropped nothing: every existing feature (alerts ack/confirm/dismiss, review queue, ask with
  frame chips, frame search, entities, logs, metrics, replay + live stream, draft-a-rule) is
  reachable at all 9 widths, via the rails/timeline at ≥1280px and via the icon-rail/drawer/sheet
  below it — verified by frontend-dev, cross-checked by the designer's review and the Team Lead's
  own screenshot inspection.
- "Draft a rule" has no slot in the fixed 5-item header IA (Map/Alerts/Entities/Frames/Metrics)
  per the charter; it lives at the bottom of the Alerts screen (desktop) and the Alerts sheet tab
  (phone) instead — a documented interpretation, ruled acceptable by the designer.

## How to view
```bash
git checkout ui-glass
# run the app per ARCHITECTURE.md / README.md, e.g.:
DOCKMIND_LLM_MODE=offline uvicorn api.main:app --reload
```
Then open http://localhost:8000. To regenerate the full screenshot set:
```bash
python scripts/screens.py
```
