## Design Review — round 7

Verdict: APPROVED

Screens checked: 360x740, 375x812, 414x896, 844x390, 768x1024, 1024x768, 1280x800, 1440x900, 1920x1080,
empty-1440x900, empty-375x812, error-1440x900, error-375x812, frames-1440x900, needs-attention-p2-1440x900
(the task listed 16 names but the `screens/` directory holds 15 distinct files — all 15 present were opened
and reviewed; flagging the count mismatch only for the record, not as a design issue).

Issues (most severe first):
None blocking.

Minor / non-blocking:
1. [all ≥768 widths] The `title` attribute that is supposed to hold the full summary text on hover can't be
   confirmed from static screenshots (no hover state is captured). Markup-only risk, low — recommend
   team-lead do a quick DOM/attribute spot-check before commit, same way touch-target px values got a
   DOM spot-check in round G-15.

Verification detail:
- Strip position: present directly under the header, above the ask bar/map, at 768x1024, 1024x768, 1280x800,
  1440x900, 1920x1080, frames-1440x900, needs-attention-p2-1440x900 and both error/empty 1440 variants — never
  duplicated, never pushed down by other chrome. At `error-1440x900.png` the "API unreachable" banner correctly
  sits *below* the strip, not between header and strip, so the strip is still the first thing under the header.
- Hierarchy: the strip reads as a thin, quiet band — small-caps muted "AI SUMMARY" label, body-weight text, and
  a plain muted-grey "FALLBACK"/"CACHED" badge with no fill or border. It does not compete with the red CRITICAL
  chip, the orange P1 rows, or Dispatch drone, which remain the clear first read on every populated screen
  (1024x768, 1280x800, 1440x900, needs-attention-p2-1440x900 all confirm this).
- Badge styling: confirmed subordinate — plain muted text, not a filled/outlined pill like the P1/P2 severity
  chips or the UNKNOWN/AUTHORISED entity-status chips, so it doesn't misread as an alert signal.
- Truncation: genuinely exercised at 768x1024 ("...restricted wareh…", word cut mid-token), 1024x768 ("...fire or
  smoke detected a…") and 1280x800 ("...raising 10 alerts (4 c…") — real single-line ellipsis, not a lucky fit.
  At 1440x900 and 1920x1080 the same sentence runs to completion with a trailing period and visible right-hand
  margin before the badge at both widths — a legitimate "fits comfortably" case, and the layout (fixed-height
  strip, badge pinned right, text given `flex:1`/`min-width:0` based on how cleanly it clips at the narrower
  widths) looks structurally sound to also truncate correctly if a longer string were substituted; no sign of a
  width that merely happens to avoid overflow by accident.
- Phone/landscape: at 360x740, 375x812 and 844x390 the summary is the first persistent item inside the sheet /
  side-panel content, badge top-right of its own row, text clamped to 2 lines with a trailing ellipsis, no
  overflow into "NEEDS ATTENTION" below it, and the full-width desktop strip is correctly absent (not
  duplicated) at all three. error-375x812 and empty-375x812 show the same sheet item correctly ordered relative
  to the error/empty banners.
- Empty states: empty-1440x900 and empty-375x812 show the strip/sheet-item rendering cleanly above the
  "All clear · last patrol" banner, no overlap, no odd gap.
- No horizontal overflow introduced at any width; no console-visible layout breakage in frames-1440x900 or
  needs-attention-p2-1440x900 (both unrelated screens, checked as part of the full fresh pass — P2 dashed-chip
  styling and dark native look both still correct, no regression from this change).

Looks good: strip hierarchy and muting, genuine truncation behaviour at the three narrower desktop widths,
correct sheet placement and 2-line clamp on phone/landscape, correct absence of the desktop strip on phone,
no overlap with error/empty banners, no regressions elsewhere in the UI.
