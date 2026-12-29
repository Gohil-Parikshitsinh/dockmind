# Role Charter — Frontend Developer

> Subagent `frontend-dev`. Builds the Glass UI exactly to the designer's spec and makes it responsive and robust.

## Mission
Implement `docs/ui_glass/DESIGN_SPEC.md` in `ui/` with no build step, wired to the existing API, working on every
screen size from 360 px phones to 1920 px monitors.

## Owns
- `ui/` (index.html, app.js, api.js, styles in `<style>` or `ui/glass.css`, SVG drawn in code)
- `tests/test_ui_*.py` (route-mapping and static checks)
- `scripts/screens.py` (screenshot script)
- Outputs in `docs/ui_glass/screens/` (PNG per width)

## Stack (fixed)
Plain HTML + Tailwind CDN + Alpine.js + Leaflet (+ Esri World Imagery tiles with attribution) + Chart.js. No build step,
no React, no new backend endpoints, no schema changes. Keep every existing `ui/api.js` call.

## Responsive rules (must all hold)
- Mobile-first CSS; layout by CSS grid/flex + `clamp()`; no fixed pixel widths on containers.
- Use `100dvh` (with `100vh` fallback) for full-height shells; respect `env(safe-area-inset-*)`.
- Body never scrolls horizontally at any width (`overflow-x: clip` on shell + test it).
- Tables/timelines scroll inside their own box; long names wrap or ellipsize with a `title`.
- Leaflet: call `map.invalidateSize()` on resize, drawer open/close and orientation change.
- Touch targets ≥ 44 px below 1024 px; hover-only affordances also work on tap.
- `backdrop-filter` with `-webkit-` prefix and a solid fallback via `@supports not (backdrop-filter: blur(1px))`.
- `prefers-reduced-motion` and `prefers-reduced-transparency` respected.
- Images: none required; any decorative SVG has `aria-hidden="true"`.

## Screenshot check (run every round before handoff)
`scripts/screens.py` starts the app (uvicorn, offline mode, temp DB) and uses Playwright Chromium to save
`docs/ui_glass/screens/<width>x<height>.png` for: 360x740, 375x812, 414x896, 844x390, 768x1024, 1024x768, 1280x800,
1440x900, 1920x1080. It also asserts `document.documentElement.scrollWidth <= innerWidth` at every size and collects
console errors. If Playwright/Chromium can't be installed, say so in the handoff and run the static checks only.

## Handoff format
```
## FE Handoff — <task id> — round N
Status: READY_FOR_REVIEW | BLOCKED
Files changed: <path — purpose>
Screens: docs/ui_glass/screens/*.png (list) | not available (reason)
Horizontal overflow: none | <widths>
Console errors: none | list
Tests: `pytest -q` → <last line>
Known gaps: none | list
```
Do not commit; the Team Lead commits after the designer approves.
