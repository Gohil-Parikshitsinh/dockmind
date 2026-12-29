# Dockmind Glass UI — Design Spec

Owner: `ui-designer`. Branch `ui-glass`. This spec is the single source of truth for `frontend-dev`'s build
(G-3/G-4). It does not invent API fields or endpoints — every data reference below is one of `Alert`,
`Entity`, `Frame`, `Detection`, `LogLine`, `TelemetryPoint` from `SCHEMA.md`, served by the routes in
`ARCHITECTURE.md` §4 / `api/routes.py`.

---

## 0. Principles

- **One glance, then one click.** The night-shift operator must know within seconds whether something needs
  action (P1 list + the map's severity diamonds), then act in one click (Dispatch / Confirm / Dismiss).
- **Glass over terrain, not glass over nothing.** The map is the content, not a decorative background. Panels
  float over it; they never fully occlude it, and they stay legible over the *brightest* tile under them.
- **Evidence beats claims.** Every alert shows the rule, confidence, dwell/occurrences and real frame IDs —
  never a bare adjective.
- **One accent, used for one meaning.** `#FF7A3D` means "interactive / primary / live" (buttons, focus,
  selected nav, the live pulse). Severity and status never borrow the accent — they use danger/warning/
  success/info so a reviewer never confuses "this is orange because it's urgent" with "this is orange because
  it's clickable."
- **No decoration that carries no data.** No gradients, no stock imagery, no icons that don't map to a real
  state. The only "art" in the UI is the SVG drone/beam and the satellite tiles themselves.

---

## 1. User flow map

```
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ ENTRY                                                                                        │
│  • Cold load → GET /api/summary, /api/alerts, /api/entities, /api/logs, /api/metrics         │
│    (Promise.all, same pattern as ui/app.js today) while the map tile layer loads.             │
│  • OR: operator clicks "Replay day" → POST /api/run → GET /api/stream (SSE) starts pushing    │
│    log/alert/frame events into the live workspace below.                                      │
└───────────────────────────────────────────────────────────────────────────────────────────┘
                                        │
                                        ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ PRIMARY WORKSPACE — the Map screen (home)                                                    │
│                                                                                               │
│   Left rail: Drone status · Needs attention (P1 critical/high open, P2 needs_review)          │
│   Map: Esri World Imagery + 45–55% black overlay, zones, dashed drone path, severity          │
│        diamonds, drone marker + detection beam, floating Ask bar top-centre                   │
│   Right rail: Alert detail (whatever is selected) · Event log                                 │
│   Bottom: Incident timeline, Security / Safety lanes                                          │
│                                                                                               │
│   Selecting a "needs attention" item, a severity diamond, or a timeline chip → opens that     │
│   item in the right rail's Alert detail (desktop) or the bottom-sheet Alert tab (phone).       │
│                                                                                               │
│   Top nav (IA): Map (home) · Alerts · Entities · Frames · Metrics                              │
│   Phone IA: map (45dvh) + bottom sheet tabs: Alerts · Ask · Entities · Timeline; Frames and    │
│   Metrics move into the header's ≡ menu.                                                       │
└───────────────────────────────────────────────────────────────────────────────────────────┘
          │                         │                              │
          ▼                         ▼                              ▼
   Alert detail (P1)         Review item (P2)                Ask the agent
   Dispatch drone /          Confirm → open /                 Type or tap a frame
   Acknowledge               Dismiss → false_positive          chip → jumps to Frames
          │                         │                              │
          ▼                         ▼                              ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ COMPLETION                                                                                   │
│  • Dispatch drone → toast "Drone dispatched to {zone}" (success) → item stays visible but     │
│    its primary button becomes "Dispatched · en route" (disabled) until the next ack/status.   │
│  • Acknowledge → POST /api/alerts/{id}/ack → status: ack → item leaves "Needs attention",      │
│    stays in Alerts list, Event log gets a new line, KPI counts in the header/rail update.      │
│  • Confirm → POST /api/alerts/{id}/status {status:"open"} → leaves Review queue, becomes a     │
│    normal P1/alert.                                                                           │
│  • Dismiss → POST /api/alerts/{id}/status {status:"false_positive"} → leaves Review queue,     │
│    greyed out in Alerts (muted, status chip only), KPI "needs_review" count decrements.        │
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

Keyboard/focus order for the whole flow matches the visual order: header → left rail → map →
right rail → bottom timeline (see §6 Accessibility).

---

## 2. Design tokens

Copied exactly from `roles/UI_DESIGNER.md` — do not alter values.

### 2.1 Color
| Token | Value | Usage |
|---|---|---|
| `--canvas` | `#0C0D0B` | Page background, map letterbox |
| `--glass` | `rgba(16,18,16,0.62)` | Panel fill (blurred) |
| `--glass-solid` | `#151714` | Panel fill fallback (no backdrop-filter / reduced transparency) |
| `--border` | `rgba(255,255,255,0.08)` | Panel/control hairlines |
| `--text` | `#ECEDE8` | Primary text |
| `--muted` | `#A3A79C` | Secondary text, captions, placeholders |
| `--accent` | `#FF7A3D` | **One** accent: primary buttons, focus ring, selected nav/tab, live-pulse dot, link hover |
| `--danger` | `#FF5A4E` | critical/high severity, dismiss/destructive, error banners |
| `--warning` | `#F2B33D` | medium severity, low-confidence badges, battery warnings |
| `--success` | `#5BD18B` | success toasts, resolved/confirmed state, authorised entity status |
| `--info` | `#6FB7E0` | info/low severity, known entity status, informational badges |

Color never carries meaning twice: a given hue always means the same thing everywhere (e.g. `--danger` is
always "critical/high or destructive", never also "selected").

### 2.2 Glass material
```css
.glass {
  background: var(--glass);
  backdrop-filter: blur(18px) saturate(140%);
  -webkit-backdrop-filter: blur(18px) saturate(140%);
  border: 1px solid var(--border);
  box-shadow: 0 12px 32px rgba(0,0,0,0.35);
  border-radius: 14px;
}
@supports not (backdrop-filter: blur(1px)) {
  .glass { background: var(--glass-solid); }
}
@media (prefers-reduced-transparency: reduce) {
  .glass { background: var(--glass-solid); backdrop-filter: none; -webkit-backdrop-filter: none; }
}
```
The solid fallback is a **designed state**, not a degraded one: `--glass-solid` (`#151714`) is picked to sit on
`--canvas` at full contrast with no transparency math, so `frontend-dev` must visually check it looks
intentional (flat panel, same border/shadow/radius), not like a broken blur.

### 2.3 Typography
| Role | Font | Size/line | Weight | Case/tracking |
|---|---|---|---|---|
| H1 | Manrope | 22/28 | 600 | normal |
| H2 | Manrope | 16/22 | 600 | normal |
| Body | Manrope | 13/20 | 500 | normal |
| Caption | Manrope | 11/16 | 500 | UPPERCASE, tracking 0.06em |
| Numbers / IDs / telemetry / map labels | JetBrains Mono | inherits size above | 400–500 | `font-variant-numeric: tabular-nums` |

Minimum rendered size anywhere is 11px (caption floor) — never smaller, including chip labels and map scale
bars.

### 2.4 Spacing & radius
- Grid: **4px** base — spacing values are always 4 / 8 / 12 / 16 / 24 / 32.
- Radius: **14px** panels (glass panels, bottom sheet, drawer), **8px** controls (buttons, inputs, rows),
  **4px** chips (severity/status/frame-id chips).
- Touch targets: **≥ 44×44px** for any control below the 1024px breakpoint (buttons, chips that are tappable,
  bottom-sheet tab bar items, close buttons).

---

## 3. Layout per breakpoint

All breakpoints share: full-bleed Leaflet map (Esri World Imagery + 45–55% black `<div>` overlay,
`mix-blend-mode: normal`, plain `rgba(0,0,0,.5)` scrim, **not** a gradient — flat, so it reads as a neutral
dimmer not decoration) as the base layer under everything else; one floating Ask bar; one accent.

### 3.1 ≥ 1440px (reference: 1440×900 and 1920×1080)
```
┌─ header 56px: logo · site name/mission · nav (Map Alerts Entities Frames Metrics) · live chip · clock ─┐
├────────────┬────────────────────────────────────────────────────────┬─────────────────────────────────┤
│ LEFT RAIL  │                      MAP (full bleed)                   │ RIGHT RAIL                      │
│ 320px      │   ┌──────────── Ask bar, 640px, top-centre ─────────┐   │ 380px                           │
│ glass,     │   └──────────────────────────────────────────────────┘   │ glass, full height minus        │
│ full       │   severity diamonds · drone marker + beam · zone      │ header/timeline, scrolls          │
│ height     │   polygons · dashed path · map toolbar (Zones/Path/   │ internally                        │
│ minus      │   Alerts/Entities toggle, top-left) · scale+coords    │                                  │
│ header/    │   (bottom-left)                                       │                                  │
│ timeline   │                                                        │                                  │
├────────────┴────────────────────────────────────────────────────────┴─────────────────────────────────┤
│ BOTTOM TIMELINE 168px: Security / Safety lanes, full width, glass, overlays map bottom edge              │
└───────────────────────────────────────────────────────────────────────────────────────────────────────┘
```
- Left rail (320px): Drone status card (112px) → Needs attention list (flex, scrolls, min 240px) → Tracked
  entities preview (bottom, 1/3 of remaining height, "View all →" to Entities screen).
- Right rail (380px): Alert detail (top, content-sized up to 60% of rail height) → Event log (fills rest,
  scrolls independently).
- Map toolbar top-left: 4 toggle chips (Zones/Path/Alerts/Entities), 32px tall.
- Ask bar: 640px wide, 48px tall, centered over the map's top edge, 16px below the header.
- Bottom timeline: 168px, two lanes (Security/Safety) each 40px tall with its own scroll if a lane has more
  chips than fit; a shared hour ruler (12:00/18:00/00:00/06:00) along the bottom, 20px.

### 3.2 1280–1439px
Same structure as §3.1. Rails resize to **300px (left) / 340px (right)** — the exact reduction absorbs the
narrower viewport without reflowing content; the Needs attention list and Event log both still show at least
3 rows without scrolling at 900px tall. Ask bar narrows to 560px. Bottom timeline stays 168px (it is the one
element that should never feel cramped — incidents are the product).

### 3.3 1024–1279px
```
┌─ header 56px (nav labels may shrink to icons+tooltip if < 1120px) ──────────────────────────┐
├──────┬───────────────────────────────────────────────────────────────┬──────────────────────┤
│ ICON │                         MAP                                   │ RIGHT RAIL (300px)   │
│ RAIL │                                                                │ unchanged from §3.2  │
│ 64px │                                                                │ behaviour             │
├──────┴───────────────────────────────────────────────────────────────┴──────────────────────┤
│ BOTTOM TIMELINE 152px                                                                         │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```
- Left rail collapses to a **64px icon strip**: 3 icon buttons stacked (Drone, Needs attention with a
  numeric badge, Entities), each 48×48px glass button, 8px gap, centered horizontally in the strip.
- Tapping/clicking an icon opens a **slide-over panel** (320px, same internal layout as the full left rail at
  §3.1/§3.2) that slides in from the left over the map (not pushing it), with a scrim
  (`rgba(0,0,0,.35)`) behind it on the map only; closes on scrim click, Escape, or its own close (✕) button
  top-right (44×44px hit area).
- The Needs attention icon's badge (top-right corner of the icon, 18px circle, `--danger` fill when any P1 is
  open, `--warning` when only P2 remains, hidden when empty) is the one place color still needs a non-accent
  meaning at a glance without opening the drawer.
- Right rail stays persistent and unchanged — this breakpoint only trades the left rail for an icon strip,
  per the charter's table.

### 3.4 768–1023px (tablet / phone landscape region)
```
┌─ header 52px: logo · live chip · ☰ menu (Entities/Frames/Metrics tabs move here) ─────────────┐
├──────┬─────────────────────────────────────────────────────────────────────────────────────────┤
│ ICON │                         MAP (full remaining height minus timeline)                        │
│ RAIL │                                                                                            │
│ 64px │                                                                                            │
├──────┴─────────────────────────────────────────────────────────────────────────────────────────┤
│ BOTTOM TIMELINE 140px — lanes become one horizontally-scrollable row per lane (overflow-x:        │
│ auto, momentum scroll, snap-x); the hour ruler scrolls with it                                   │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘
```
- Right rail is no longer persistent: it becomes a **drawer** (same panel, now 360px wide or 85vw whichever
  is smaller, right-anchored, overlay + scrim) triggered by: tapping a severity diamond, a Needs-attention
  item, or a timeline chip. It auto-opens with the relevant Alert detail already scrolled into view.
- Primary nav collapses: Map stays a persistent icon in the header (it's "home"); Alerts/Entities/Frames/
  Metrics move into a **☰ menu** — a glass dropdown anchored under the ☰ button, 240px wide, one row per
  item (48px tall rows, ≥44px targets), opens on click/tap, closes on selection/outside click/Escape.
- Ask bar narrows to the width of the map area minus 16px margins each side, still floating top-centre.

### 3.5 < 768px (phone)
```
┌─ header 52px: logo · live chip (dot + "LIVE"/"REPLAY 60×") · ☰ ──────────────────────────────┐
├───────────────────────────────────────────────────────────────────────────────────────────────┤
│ MAP — top 45dvh. Ask bar floats top-centre, 92vw wide, 48px tall.                               │
│ Map toolbar (Zones/Path/Alerts/Entities) collapses to a single "Layers" icon button (44×44)      │
│ bottom-right of the map area that opens a 4-row glass menu above it.                              │
├───────────────────────────────────────────────────────────────────────────────────────────────┤
│ BOTTOM SHEET — remaining height (55dvh default), drag handle (36×4px) at top-centre, snap       │
│ points: peek (14dvh, just the tab bar + 1 row) / half (55dvh) / full (92dvh, covers the map).     │
│ Tab bar (sticky top of sheet, 52px, 4 tabs, ≥44px targets): Alerts · Ask · Entities · Timeline    │
│  - Alerts tab: Needs attention first (P1 then P2), then the full Alerts list below a divider.      │
│  - Ask tab: Ask bar input + answer panel + chat history (same content as desktop Ask bar/panel).  │
│  - Entities tab: Entity row list (see §4.5).                                                      │
│  - Timeline tab: Security/Safety lanes stacked vertically (not side-scrolling lanes — full width, │
│    one lane per row, chips wrap to multiple lines) since there's no room for a horizontal ruler    │
│    next to a lane label at this width.                                                             │
└───────────────────────────────────────────────────────────────────────────────────────────────────┘
```
- Alert detail, review confirm/dismiss, entity detail etc. open as a **second sheet level** (push the
  existing sheet to "full" snap point and show the detail content in place of the list) rather than a
  separate drawer — there is no room for two floating surfaces at once on a phone.
- Frames (search) and Metrics are reached via the ☰ menu → full-screen glass pages (not sheets — they need
  all the vertical room: filter row + scrollable list).
- All interactive targets ≥ 44×44px, including the drag handle's hit area (full 52px tab-bar height, not
  just the visible 4px bar).

### 3.6 Landscape phone ≤ 500px tall (e.g. 844×390, 896×414 rotated)
```
┌─ header 44px (compact: logo mark only, live chip, ☰) ──────────────────────────────────────────┐
├───────────────────────────────┬───────────────────────────────────────────────────────────────┤
│ MAP — left 55% of width,       │ SHEET — right 45% of width, full height below header, NOT a    │
│ full height below header       │ bottom sheet here — a persistent side panel (no drag handle,    │
│ (no 45dvh split — height is    │ same 4-tab bar: Alerts · Ask · Entities · Timeline, tabs now    │
│ the scarce axis here, not      │ stacked as a vertical icon rail, 44px wide, on the panel's      │
│ width)                         │ left edge, since there's no height for a horizontal tab bar     │
│                                 │ plus content)                                                   │
└───────────────────────────────┴───────────────────────────────────────────────────────────────┘
```
- Ask bar moves from "floating over the map" to pinned at the top of the side panel (not the map) — at
  ≤500px tall, a floating bar over an already-short map would collide with the map toolbar.
- Timeline tab's lanes stack vertically same as §3.5, scrollable within the panel.

---

## 4. Component specs

### 4.1 Glass panel (base)
- Fill `var(--glass)`, 1px border `var(--border)`, radius 14px, shadow `0 12px 32px rgba(0,0,0,.35)`,
  `backdrop-filter: blur(18px) saturate(140%)`.
- Internal padding 16px (24px for a panel whose only content is a headline + 1–2 stats, e.g. empty states).
- Section dividers inside a panel: 1px `var(--border)`, full bleed to the panel's padding edges, 16px margin
  above/below.
- Header row (when a panel has a title, e.g. "Needs attention"): Caption-style label (`var(--muted)`, 11px
  uppercase) left, a JetBrains Mono count badge right, 8px gap, bottom 8px margin before content.
- States: default (as above); **loading** → see §4.11 skeleton; **error** → see §4.13; a panel is never fully
  opaque-black — if content is empty it still shows the glass fill so the map/terrain stays visible through it.

### 4.2 Alert row (list item — Alerts screen / Needs attention / Review queue)
Row height: 72px populated / 56px compact (timeline-adjacent lists at ≤1023px use compact).
```
┌───────────────────────────────────────────────────────────────────────────┐
│ [P1/P2 chip] Message text (body, 1 line, ellipsis)            [HH:MM mono]│
│ Muted meta line: entity/dwell/occurrences or "confidence 0.41"            │
│ [status dot] status label         [evidence frame chips →]      [action] │
└───────────────────────────────────────────────────────────────────────────┘
```
- Severity chip: 4px radius, 10px JetBrains Mono uppercase, 2px/6px padding, fill = severity color at 100%,
  text = `--canvas` (dark-on-light chip) for `critical`/`high`/`medium`; `info`/`low` chip is fill
  `rgba(111,183,224,.16)` text `--info` (outline style, since info/low are not urgent — don't compete
  visually with P1).
- Left 3px accent-colored rule only on the **selected** row (keyboard/click), using `--accent` — this is the
  one place a row uses the accent, and only for "this is the one currently open in the detail panel", never
  for severity.
- Row background: transparent by default; `rgba(255,255,255,.04)` on hover; `rgba(255,122,61,.08)` +
  1px `var(--border)` →  on selected (plus the left accent rule above); `rgba(255,255,255,.02)` for a
  `false_positive`/`resolved` row (muted text, 60% opacity on the message, chip desaturated).
- Evidence frame chip: 4px radius, JetBrains Mono 11px, `rgba(255,255,255,.06)` fill, `--info` text on
  hover/focus (affords "this jumps somewhere"); click → Frames screen, that frame scrolled into view and
  outlined (reuses the existing highlight pattern from `ui/index.html`'s `.frame-highlight`, recolored to
  `--accent` outline instead of sky-blue).
- Review-queue variant swaps the trailing action for two buttons: **Confirm** (`--success` fill, dark text) /
  **Dismiss** (ghost button, `--danger` text, `var(--border)` outline) — see §4.4.

### 4.3 Alert detail (right rail panel / drawer / sheet-full content)
Fixed internal structure, ~420px content height at ≥1280px (scrolls if explanation + evidence overflow):
1. **Header row**: severity chip (14px text, bigger than the list chip) + `Open · {elapsed}` / `Acknowledged`
   / `Resolved` / `False positive` / `Needs review · confidence {x.xx}` caption, right-aligned.
2. **Message** — H2, the exact `Alert.message` string (e.g. "Person loitering at main gate, 23:56.").
3. **Frame preview with HUD** — 100%×144px panel, `--canvas` background, 1px border:
   - top-left: `frame_id` (mono, 11px, `--muted`)
   - top-right: `ALT {alt_m} m · BAT {battery_pct}%` from the fused `telemetry_id`'s point (mono, 11px)
   - a 1.5px `--danger` (or severity color) bounding box roughly over the described subject — drawn as a
     plain `<div>`/SVG rect at a fixed illustrative position (this is a HUD motif, not a real detector output,
     and must never be presented as if it were — see §7 Content reference for the "no lorem ipsum, no fake
     precision" rule)
   - bottom: the frame's `description` in quotes, 11px, `--text` at 90% — **labelled as data**: this text is
     rendered read-only, never interpreted as markup/instructions in the UI layer (prompt-injection hygiene
     is a backend concern, but the UI must never `innerHTML` this string — always a text node)
4. **Stat grid** — 2×2, each cell: Caption label + Mono value. Occurrences (`Alert.occurrences`),
   Confidence (`Alert.confidence.toFixed(2)`), Rule (`Alert.rule_id`), Category (`Alert.category`).
5. **Explanation** — body text, `Alert.explanation`, 1.45 line-height.
6. **Evidence** — "Evidence" caption + mono frame-id chips from `Alert.evidence_frames` (§4.2 chip style).
7. **Recommendation** — body text, `Alert.recommendation`, prefixed with a small `--info` dot (recommendation
   is LLM-authored language per ARCHITECTURE.md §2 step 7 — it explains/recommends, never alters the alert
   itself).
8. **Action row** (sticky to the bottom of the panel):
   - Primary: **Dispatch drone to {zone}** — accent fill, `--canvas` text, 44px tall, flex-grow. Disabled
     (50% opacity, `cursor: not-allowed`, no hover) when: a request is in flight for this alert, OR the
     drone's `battery_pct < 20`, OR `status === "needs_review"` (must be confirmed first). Disabled state
     always pairs with a tooltip/inline caption explaining why (`"Battery 18% — return to dock first"` /
     `"Confirm this item before dispatching"`), shown on hover (desktop) and as a permanent caption under the
     button (≤1023px, since there's no hover).
   - Secondary: **Acknowledge** (ghost, `var(--border)` outline) when `status === "open"`; becomes
     **Dispatched · en route** (disabled, accent-outline ghost) immediately after a successful dispatch click,
     until the next status change arrives.
   - `needs_review` status replaces the whole action row with the Confirm/Dismiss pair from §4.4 instead.

### 4.4 P1 / P2 "Needs attention" queue item
Two visual tiers inside the same list, both using the row shape from §4.2 at 72px:
- **P1** (severity critical or high, status `open`): `--danger` left 3px rule (independent of selection — P1
  always shows this, it's the item telling you "look here"), `P1` mono chip, primary inline action
  **Dispatch drone →** (text-button, accent color, appears only on the top-ranked P1 item per rail real
  estate — others show just the row, full detail is one click away).
- **P2** (status `needs_review`): `--warning` left 3px rule, `P2` mono chip, meta line states the confidence
  reason (e.g. "Low confidence: rain, blur — 0.41"), inline **Confirm** / **Dismiss** buttons (36px tall,
  ghost style, success/danger text respectively) replace the single CTA.
- Ordering: all open P1 first (critical before high, newest first), then all P2, max 2 lines of meta text
  before truncation (never truncate the message line itself — zoom the row to 2 lines if needed rather than
  hide the sentence, per the charter's "no truncation that hides meaning").
- Empty: see §5.

### 4.5 Entity row (Entities screen / tracked-entities rail preview)
Row height 48px (rail preview) / 56px (full Entities screen, adds Zones + Last seen columns).
```
◆/●/▲ {display_name}                          [status chip]      {visits}×   {last_seen HH:MM}
```
- Leading glyph by `cls` (drawn as inline SVG, 12px, not emoji): vehicle classes (`car`/`truck`/`van`) → a
  diamond ◆; `person` → a filled circle ●; `animal`/`bicycle`/`motorcycle` → a triangle ▲; `fire`/`smoke` → a
  flame glyph (simple triangle-with-waves path); `unknown` → a dashed-outline circle.
- Status chip (`EntityStatus`): `authorised` → success outline; `known` → info outline; `unknown` →
  warning outline; `watchlist` → danger **solid** (the one filled chip in this list — watchlist is the one
  status that should visually interrupt).
- Row is a real `<button>` (or link) — clicking opens the entity's detail (visit history, zones visited,
  linked evidence frames) in the same panel pattern as Alert detail, reusing the frame-chip component.
- On-site indicator: a small live dot (accent, 6px, with the §4.9 pulse) next to `last_seen` when
  `now - last_seen_ts < 60s` during a live replay, so "this entity is currently in view" reads at a glance.

### 4.6 Timeline lane + chip
- Lane row: 90px label column (Caption, `--muted`, right-aligned) + a relative-positioned track, 40px tall
  (desktop) with a bottom 1px `var(--border)` hairline; horizontal position = `(ts - window_start) /
  window_duration`.
- Chip (alert on the lane): mono 11px, `HH:MM {short label}` (e.g. "23:56 Loitering"). Plain text (no chip
  background) for `low`/`info`/`medium` severity so the lane doesn't look noisy; a filled rounded chip
  (severity color at 14% opacity fill, full-opacity text, 1px solid border same color) for `critical`/`high`
  so the two real incidents (loitering, warehouse intrusion) visually pop off the lane. `needs_review` items
  render as a dashed-outline chip with no fill, signalling "not yet a confirmed incident."
- Overlap handling: if two chips would collide horizontally, stack them 18px apart vertically within the
  lane's 40px band (max 2 stacked before the lane auto-grows by 18px per extra row — never hide a chip).
- Hour ruler: 20px row under both lanes, mono 10px `--muted`, ticks at 12:00/18:00/00:00/06:00 (the
  scenario's 22:00→06:00 night-patrol window, per the console v2 reference's replay label) evenly spaced.
- Click/tap a chip → opens that alert in the detail panel/drawer/sheet, same as §4.2's row.

### 4.7 Drone marker + detection beam (SVG, drawn in code)
A single inline `<svg viewBox="0 0 48 48">` symbol, reused for the map marker and (smaller, 20px) anywhere
else a "this is the drone" glyph is needed:
- Body: a rounded rect (6×6, centered) + 4 thin arms (1.5px stroke) to 4 rotor circles (3px radius, stroke
  only, no fill) — reads as a quadcopter silhouette at small sizes without needing a bitmap.
- Heading: the whole marker `<g>` is rotated by `telemetry.heading_deg` around its center.
- Detection beam/cone: a separate `<path>` — a wedge (~50° arc, radius scaled to zoom level, e.g. 60px at
  z17) with a linear gradient from `rgba(255,122,61,.35)` (near the drone) to `rgba(255,122,61,0)` (far edge),
  drawn **behind** the body, rotated with heading, so it always points where the drone is looking. This is
  the one place the accent color is allowed to be "ambient" rather than on a control — it is still meaningful
  (it shows sensor direction), not decorative.
- Mode ring: a 1.5px stroke ring just outside the body, color by `telemetry.mode`: `patrol` → `--text` at
  60% opacity (neutral); `investigate` → `--accent`, with the §4.9 pulse; `return_to_dock` → `--warning`;
  `docked` → `--muted`, beam hidden (a docked drone has no active detection cone).
- Battery indicator: a thin arc (270° max) traced just inside the mode ring, `--success` ≥50%, `--warning`
  20–49%, `--danger` <20% — this is the one map element that should make a low-battery drone visually loud
  without any text.
- A label chip floats 8px to the marker's lower-right: mono 11px, `D-01 · {alt_m} m`, same chip style as
  §4.2's evidence chip but non-interactive.

### 4.8 Ask bar + answer panel
- Bar: 48px tall, glass panel radius 8px (controls radius, not the 14px panel radius — it reads as one big
  input, not a card), full-width input (placeholder: `Ask the agent or search frames — "show all truck
  events"`) + a 32px send icon-button (accent fill circle) inline at the right, 8px inset.
- Submitting (`POST /api/ask {question}`) shows a 3-dot typing indicator (accent dots, staggered opacity
  pulse, respects reduced-motion → replaced by a static "Thinking…" caption) in place of the send icon for the
  duration of the request.
- Answer panel: appears as a glass panel anchored under the bar (desktop: max 420px wide, max-height 50vh,
  own scroll; phone: full width of the Ask tab). Structure per answer:
  - the question, right-aligned, muted background chip (reusing the existing chat-bubble pattern from
    `ui/index.html`, restyled);
  - the answer, left-aligned, body text;
  - a row of evidence frame chips (`cited_frames`, §4.2 style) if any;
  - a caption footer: `source: live|cached|fallback` (mono, muted) — always shown, even on fallback, so the
    operator knows whether this came from the LLM or the deterministic path;
  - a short history (last 5 exchanges) scrolls above the newest, newest always at the bottom/visible without
    scrolling.
- Frame search affordance: typing a query that matches the free-text search pattern vs. a question is not
  disambiguated by the UI — the same bar does both (`/api/ask` handles natural questions; a separate, smaller
  "Advanced search" link inside the answer panel's empty state opens the full Frames screen with the typed
  text pre-filled into its `q` filter, for operators who want the structured `start/end/object/zone/q`
  filters from `ui/index.html`'s existing Frame search).

### 4.9 Live indicator & pulse (shared by header chip, drone mode ring, critical count)
- Chip: `● LIVE` or `● REPLAY {speed}×` — a 6px accent dot + mono 11px label, `var(--border)` outline pill.
- Pulse keyframe: `box-shadow` ring expanding from 0 to 8px and fading opacity 0.6→0, 1.1s, ease-out, one-shot
  on new-item entrance (not looping continuously — a looping pulse on every critical item would be visual
  noise at night). The **critical count** in the left rail pulses once (same keyframe, applied to the number
  itself via a brief scale 1→1.15→1 plus the ring) exactly when a new critical alert arrives over SSE.
- `prefers-reduced-motion: reduce` → no animation; the one-shot pulse is replaced by a 400ms flat color
  flash (background briefly `rgba(255,122,61,.18)`, no movement, no scale) so the "something changed" signal
  still exists without motion.

### 4.10 Bottom sheet (phone, < 768px)
- Surface: glass panel, but only radius on the top two corners (14px), full width, drag handle 36×4px
  `rgba(255,255,255,.24)` pill centered 8px from the top edge.
- Snap points: peek (14dvh — tab bar + first row visible) / half (55dvh, default) / full (92dvh). Dragging
  past the half-way point to the nearest snap commits to it (standard sheet physics); a tap on the handle
  cycles peek → half → full → half.
- Scrim: none at peek/half (map stays fully interactive); a light scrim (`rgba(0,0,0,.25)`) fades in only at
  full (map is covered, so dim what's hidden behind for consistency, not for contrast).
- Tab bar: 52px, 4 equal-width tabs, active tab gets a 2px accent underline + accent text; inactive tabs
  `--muted` text. Each tab is a real `<button role="tab">`.

### 4.11 Drawer (1024–1023px wait — see note)
*(This heading intentionally matches §3.3/§3.4's "slide-over" behaviour — one component, two trigger
contexts.)*
- Surface: glass panel, full-height, radius only on the inward edge (left rail's slide-over: right corners;
  right rail's drawer: left corners), width per §3.3 (320px) / §3.4 (360px or 85vw).
- Entrance: slides from its anchored edge, 220ms ease-out (`transform: translateX`), paired with a scrim
  (`rgba(0,0,0,.35)`) fade-in over the map only, 180ms.
- Close targets: scrim click, Escape key, and an explicit 44×44px ✕ button top-corner (never rely on
  swipe-to-dismiss alone — it must be discoverable and keyboard-operable).
- `prefers-reduced-motion` → cross-fade (opacity only, 120ms) instead of the slide/translate.

### 4.12 Toast
- Position: bottom-centre, 24px above the viewport edge (above the bottom sheet's peek height on phone, so
  it never hides behind it).
- Shape: glass panel, radius 8px, max-width 360px, one line + optional caption, auto-dismiss 4s (success) /
  6s (error, gives time to read + retry), pauses its dismiss timer on hover/focus.
- Variants: success (`--success` left 3px rule + check glyph), error (`--danger` left 3px rule + alert glyph,
  includes a **Retry** text-button when the action is retryable, e.g. "Dispatch failed — Retry").
- Stacking: max 2 visible, older pushed up 8px behind, a 3rd+ replaces the oldest immediately rather than
  queuing indefinitely.

### 4.13 Skeleton (loading)
- Shape: same bounding box as the real content (row height, panel padding) filled with a flat
  `rgba(255,255,255,.06)` block, radius matching the real element (8px rows, 4px chips).
- Motion: a soft left-to-right shimmer, `background: linear-gradient(90deg, rgba(255,255,255,.04),
  rgba(255,255,255,.10), rgba(255,255,255,.04))`, 1.6s linear infinite, background-position animated.
  `prefers-reduced-motion` → static `rgba(255,255,255,.07)` fill, no shimmer.
- Applied to: left rail (drone stat skeleton = 3 blocks; needs-attention skeleton = 3 row-shaped blocks),
  right rail (alert detail skeleton = header bar + 144px frame-preview block + 2×2 grid + 3 text lines),
  timeline (two empty lane tracks, no chips, label columns skeletoned too), map (tile layer shows the
  `--canvas` color until Leaflet's `tileload` fires — no fake map skeleton, a blank canvas-colored rect is
  honest here).

### 4.14 Empty / error banners
- Empty banner: inline within the panel it belongs to (not a popup) — icon-free (per charter, no decorative
  icons), a single body-text line + a muted caption + one CTA when relevant. Example (Needs attention, no
  alerts): **"All clear · last patrol 06:00"** + **Replay day** button (accent ghost, 36px).
- Error banner: `--danger` 1px top border on the panel (not the whole border, to avoid looking like a
  critical-severity item), body text (e.g. "Can't reach the agent — showing cached data" or "API
  unreachable — showing mock data" for the `/health` fallback case from `ui/api.js`), a **Retry** text-button
  (accent text, underline on hover) right-aligned on the same line when retry is meaningful (ask failed,
  status update failed); for the whole-app API-unreachable case the banner is global (under the header, full
  width, persistent — not dismissible — until `/health` succeeds again), matching the behaviour already
  documented in `ui/api.js`'s `_isMockActive()` fallback.

---

## 5. Required states per screen

Every screen below must be designed/built for all six states. "Populated" always uses this demo data
(never lorem ipsum) — see §7 for the full reference table.

| Screen | Populated | Empty | Loading | Error | Disabled/permission | Live |
|---|---|---|---|---|---|---|
| Map (home) | Zones, dashed path, 4 severity diamonds (match the 4 critical alerts' zones), drone marker mid-patrol | Map still renders (zones/terrain are not "empty"); only the Needs-attention rail and timeline show empty state | Canvas-colored tile area + rail/timeline skeletons (§4.13) while tiles + first API batch load | Global error banner "API unreachable — showing mock data", map still renders from `ui/mock/*.json`-equivalent static data | Dispatch disabled on any alert with drone battery <20% or `needs_review` status, with inline reason | New severity diamond entrance: 160ms fade+scale-in from 0.8→1; drone marker interpolates position smoothly between telemetry points |
| Needs attention (rail/drawer/sheet) | 2 P1 (loitering 23:56, warehouse intrusion 02:10) + 2 P2 (the two `needs_review` items) | "All clear · last patrol 06:00" + Replay day CTA (§4.14) | 3 skeleton rows | Error banner inline, cached list still shown greyed 70% opacity if any was previously loaded | Confirm/Dismiss buttons disabled + spinner while their request is in flight | New P1 arriving via SSE: row slides down from above the list (120ms), critical count pulses once (§4.9) |
| Alerts (full list) | All 10 (4 critical, incl. 2 needs_review, rest high/medium/low per §7) | "No alerts yet today" + Replay day CTA | Full-row skeleton × 6 | Inline retry banner at top of list | Status-change buttons disabled mid-request | New alert appends at top with the same slide-in as above |
| Alert detail | Full §4.3 content for the selected alert | "Select an alert to see details" placeholder (muted caption, centered, no card chrome) in the right rail/drawer when nothing is selected | Skeleton per §4.13 | "Couldn't load this alert — Retry" banner replacing the content area | Dispatch/Ack/Confirm/Dismiss individually disabled with reason per §4.3 | Elapsed-time caption ("Open · 12 min") ticks live; status flips update the header row without a full re-render jump |
| Entities | 7 rows incl. Blue Ford F150 (×2 visits), PER-004 unknown (on site, live dot), dark van, guard (authorised), delivery van (known) | "No entities tracked yet" | 5 skeleton rows | Inline retry banner | — (entities screen has no destructive actions) | On-site live dot appears/disappears as `last_seen` updates |
| Frames (search) | Full frame list, search filters per `ui/app.js`'s existing `start/end/object/zone/q` | "No frames match these filters" + a **Reset filters** button | Filter row renders immediately (static controls); result list shows 8 skeleton rows | Inline retry banner above the list | Search button disabled while a request is in flight | Highlighted/jumped-to frame row gets the accent outline pulse once (§4.9's flash under reduced-motion) |
| Ask the agent | Chat history + answer panel per §4.8 | "Try: what objects were seen today? / anything near the fence?" placeholder (reuses the existing suggestion copy from `ui/index.html`) | Typing-indicator dots in place of the send icon | Inline answer bubble: "Ask the agent isn't available right now — Retry" (mirrors `ui/api.js`'s graceful 501 fallback text) | Send button disabled while awaiting a response | New SSE-driven alert doesn't interrupt an in-progress chat; it only updates the Needs-attention rail |
| Draft a rule | Textarea + Draft button + resulting YAML/diff preview, always captioned "Requires approval — not written automatically" | Empty textarea, no preview shown yet | Draft button shows a spinner label ("Drafting…") | "Rule drafting isn't available yet" inline note (matches `ui/api.js`'s 501 fallback copy) | Draft button disabled while a request is in flight | n/a (not a live-updated panel) |
| Metrics | Severity bar chart + ablation chart + counts line, from `/api/metrics` | n/a — metrics panel either has data or shows the next state | Chart containers show skeleton blocks (§4.13) sized to the chart area | "Metrics not yet available (eval/results.json hasn't been generated yet)" banner, same copy as current `ui/index.html` | — | n/a (static per load; no SSE push) |
| Timeline (bottom bar / sheet tab) | Chips per §7's alert list across Security/Safety lanes | Both lanes render empty tracks with just the hour ruler, no "no alerts" message needed (the ruler itself is informative) | Lane skeleton (§4.13) | Inline retry caption under the timeline header | — | New chip enters with a 120ms fade+slide-up at its timestamp position |

---

## 6. Accessibility

- **Contrast:** all text ≥ 4.5:1, all control boundaries/icons ≥ 3:1, measured against the **brightest**
  sampled area of the satellite tile currently behind the panel (not an assumed-dark average) — when a
  reviewer finds a panel over bright imagery (e.g. a sunlit rooftop tile) fails this, the fix is to **raise
  glass opacity** for that panel (e.g. `rgba(16,18,16,0.78)` instead of `.62`), never to lighten/darken text
  color as a one-off patch, so contrast stays systematic.
- **Focus:** every interactive element gets a visible 2px `--accent` outline, `outline-offset: 2px`, on
  `:focus-visible` (not plain `:focus`, so mouse clicks don't show a ring the operator didn't ask for).
  Focus is never suppressed (no `outline: none` without a replacement).
- **Semantics:** every clickable control is a real `<button>` (or `<a>` for navigation) with a visible or
  `aria-label` text label — no `<div onclick>`. Form inputs (Ask bar, Frame search fields, rule textarea) have
  associated `<label>`s (visually hidden where the placeholder already communicates purpose, matching the
  existing `for="q"` pattern in `console_v2_mockup.html`).
- **Keyboard order:** header → left rail (top to bottom) → map (toolbar → markers, tab-reachable in a fixed
  z-order, not mouse-position-dependent) → right rail → bottom timeline, left to right. On phone: header →
  map toolbar → bottom sheet tab bar → active tab's content. Drawers/sheets trap focus while open and return
  it to the triggering element on close.
- **Live regions:** the toast (§4.12) and the SSE-driven "Needs attention" count use `aria-live="polite"` so
  a screen-reader user hears "Drone dispatched to main gate" or "New critical alert: Person inside restricted
  warehouse" without needing to poll the screen.
- **Motion:** every animation referenced in §4 (pulse, slide-in, shimmer, drawer/sheet transitions, severity
  diamond entrance) has a stated `prefers-reduced-motion: reduce` replacement above — none are purely
  decorative, so none are simply "turned off" without a static substitute that still conveys the change.
- **Color independence:** severity is never color-only — every severity chip carries its own text label
  (`CRITICAL`/`HIGH`/`MEDIUM`/`LOW`/`INFO`), entity status chips carry their label text, and the P1/P2 left
  rule is paired with the `P1`/`P2` mono chip, so a color-blind or grayscale-display operator loses no
  information.
- **Text sizing:** nothing renders below 11px; the layout must not break if the browser's base font size is
  increased up to 150% (test at 1280px: rails must not clip; if a row would overflow, it wraps to a second
  line rather than clipping/ellipsis-ing the message text specifically — ellipsis is only acceptable on
  secondary/meta text, never on the alert message or recommendation sentence).

---

## 7. Content reference (demo data used for "Populated" states)

Matches `phases/PHASE_UI_GLASS.md` and the real `Alert`/`Entity`/`LogLine` shapes in `SCHEMA.md`. This is
design-reference content for screenshots and review, not a schema addition — the real demo data at build time
comes from the actual seeded scenario via the live API/`/health` fallback described in `ui/api.js`.

**Alerts (10 total, 4 critical, 2 needs_review):**
| # | Severity | Category | Status | Message | Notes |
|---|---|---|---|---|---|
| 1 | critical | security | open | "Person loitering at main gate, 23:56." | dwell 18 min, ×5 occurrences, confidence 0.80, rule `loitering_night` — the top P1 |
| 2 | critical | security | open | "Person inside restricted warehouse, 02:10." | confidence 0.91, rule `restricted_zone_entry` |
| 3 | critical | safety | open | "Smoke detected at storage, 03:00." | confidence 0.88, rule `smoke_detect` |
| 4 | critical | security | ack | "Person climbing east fence, 04:12." | confidence 0.76, rule `perimeter_climb` |
| 5 | high | security | open | "Unknown vehicle at main gate, 22:35." | confidence 0.68 |
| 6 | medium | safety | ack | "Drone battery low (18%) away from dock, 19:40." | confidence 0.99 |
| 7 | medium | security | resolved | "Dark van parked at loading dock, 01:30." | confidence 0.72 |
| 8 | low | security | resolved | "Blue Ford F150 revisit at garage, 14:05." | ×2 visits, confidence 0.95 |
| 9 | medium | security | needs_review | "Vehicle at east fence in rain, 22:10." | confidence 0.41 — P2 |
| 10 | medium | security | needs_review | "Person near storage, blurred frame, 02:45." | confidence 0.52 — P2 |

**Entities (7 tracked):** Blue Ford F150 (VEH-001, known/authorised, 2 visits, zones garage + main_gate) ·
PER-004 unknown (on site, loitering entity above) · Dark van (VEH-002, unknown, 01:30) · Guard (PER-001,
authorised, 07:30) · Delivery van (VEH-003, known, 09:15) · PER-006 unknown (warehouse intrusion entity) ·
PER-008 unknown (fence-climb entity).

**Zones** (`shared/site.yaml`, display names only — do not restate kinds/restricted flags, those are backend
truth): main gate · garage · parking lot · loading dock · east fence · warehouse (restricted) · storage area ·
drone dock.
