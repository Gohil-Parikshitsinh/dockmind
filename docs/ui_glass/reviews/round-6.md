## Design Review — round 6
Verdict: APPROVED
Screens checked: 360x740, 375x812, 414x896, 844x390, 768x1024, 1024x768, 1280x800, 1440x900, 1920x1080, empty-1440x900, empty-375x812, error-1440x900, error-375x812, frames-1440x900, needs-attention-p2-1440x900

The round-5 regression is fixed, narrowly and correctly, with no new damage anywhere else. Verified directly against the screenshots.

**1024x768 (the regression site).** Security now packs into exactly 3 rows — row 1: `14:05 Repeat` / `22:10 Unknown` / `01:30 Unknown` / `04:20 Perimeter`; row 2: `22:35 Unknown` / `02:10 Restricted`; row 3: `00:08 Loitering` / `02:10 Perimeter` — all 8 chips fit, so there is no internal-scroll indicator inside Security's own box at this width (none needed; nothing is cut off). Directly beneath it, the Safety lane is fully visible by default with its label and both chips, `20:10 Low` and `03:00 Fire`, no scrolling required. Below that, the complete 5-tick hour ruler (`06:00 12:00 18:00 00:00 06:00`) renders with no clipping. This matches the round-3/round-4 sign-off for this breakpoint and resolves round 5's finding exactly as scoped — Safety is no longer hidden.

**1280x800 / 1440x900 / 1920x1080 — unaffected, re-confirmed.** 1280 and 1440 both still show Security in 3 rows (same chip set and row-break points as 1024, consistent with the dev's "narrowly scoped to the 1024–1279 band" claim — at 1280 the packing happens to land on 3 rows too, just with more breathing room per row), Safety fully visible with its 2 chips, and the full ruler, all with zero scrolling. 1920x1080 needs only 2 Security rows (row 1: `14:05 Repeat` / `22:10 Unknown` / `00:08 Loitering` / `02:10 Restricted` / `04:20 Perimeter`; row 2: `22:35 Unknown` / `01:30 Unknown` / `02:10 Perimeter`), Safety and the ruler both visible with room to spare. No regression traceable to the 1024-only CSS change at any of these three widths.

**768x1024 tablet — untouched, re-confirmed.** Still centered on the night-time incident cluster (`22:10 Unknown`, `22:35 Unknown`, `00:08 Loitering`, `02:10 Restricted`, with `04:20 Perimeter` trailing off the lane's own right edge, expected at this width), and the thin light-gray scrollbar thumb cue is still present on the lane's right edge. Behavior matches round 5 exactly; the dev's claim that this band was left alone holds up.

**Drone path ring color.** Now confirmed via DOM query to be `--text` (`#ECEDE8`) at varying opacity, not `--warning` — this resolves the specific concern raised in round 5 (a path marker accidentally borrowing a severity token). Visually, in `empty-1440x900.png` the rings do still read with a warm gold/amber cast from alpha-blending over the dark satellite tiles, and the product's own timeline chips use a visually similar gold/dashed style for `Unknown`-class events — so there's a faint family resemblance between "recently visited zone" (map) and "unclassified alert" (timeline). In practice this is not confusing in any screenshot: the two live in physically separate regions of the layout (map vs. bottom timeline), the rings are circular outlines with no text while the chips are solid rectangular pills with timestamps and labels, and on populated screens the rings mostly sit under solid alert diamonds anyway. Verdict: reads fine as shipped. No code change requested — leaving this as a style note only, not an action item: if there's spare polish budget later, a slightly cooler/neutral stroke (e.g. nudging opacity down or toward `--muted` rather than `--text`) would make the "this is not a severity cue" read a little more immediate at a glance, but it is not worth a round-7 cycle for.

Full fresh pass, everything else:
- All four phone widths (360x740, 375x812, 414x896) and landscape (844x390): map/rail/bottom-sheet tab layout intact, Needs-attention P1 ordering (fire → warehouse → loitering → battery) consistent with desktop, no horizontal scroll, no clipped text, touch targets read ≥44px.
- `empty-1440x900.png` / `empty-375x812.png`: "All clear · last patrol" + Replay day CTA present, path rings visible and legible with 0 diamonds to compete with, Security/Safety lanes correctly empty with ruler intact.
- `error-1440x900.png` / `error-375x812.png`: "API unreachable — showing mock data." banner with Retry, mock alert/entity/event-log data populated correctly, path rings present under mock data too.
- `frames-1440x900.png`: dark native selects readable, frame table populated, no lorem ipsum.
- `needs-attention-p2-1440x900.png`: P2 dashed chip on map, "NEEDS REVIEW — CONFIDENCE 0.55" meta line, ghost Confirm/Dismiss pair, all correct and unchanged.
- One accent discipline (`#FF7A3D` for primary actions/active states only), mono tabular numerals for IDs/timestamps/telemetry, glass panels readable over the brightest tile areas, and 4px-grid spacing all hold up across every screen checked.
- No overflow, overlap, clipping, truncation-that-hides-meaning, or stray horizontal scroll found anywhere in the 15 screenshots.

Issues (most severe first):
None. This closes out the G-8..G-13 feature set — all blocking issues from rounds 3–5 are genuinely resolved, and the round-5 regression's fix is itself clean.

Looks good:
- 1024x768 regression fully fixed: Security capped at 3 rows, Safety visible by default, full ruler visible, matching the originally-signed-off behavior.
- 1280x800, 1440x900, 1920x1080 unaffected by the fix, exactly as previously approved.
- 768x1024 tablet scroll-target fix untouched and still correct.
- Drone path ring color confirmed as `--text`, not a misused severity token; reads fine as-is.
- Entire phone/landscape/empty/error/frames/P2 set re-confirmed with no new issues.
