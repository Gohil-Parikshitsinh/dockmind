"""core/rules_engine.py — the rules engine (P3-3).

**This is the one and only place in the codebase that creates `Alert` objects**
(CLAUDE.md: "Rules own alerts"). No LLM call of any kind belongs here; Phase 4's
agent layer may only explain/recommend/annotate an `Alert` already created here,
never create or delete one.

Design summary
---------------
* `RuleSpec` (Pydantic) validates the YAML "Rule format" in SCHEMA.md. Two
  intentional, additive type/field choices beyond the single `loitering_night`
  example SCHEMA.md shows (documented here rather than silently assumed, since
  SCHEMA.md's YAML section is otherwise treated as frozen like the rest of the
  file):
    1. `when.cls` and `when.activity` accept either a single value or a list
       (`ObjectClass | list[ObjectClass] | None`, `str | list[str] | None`) so
       one rule can say "any vehicle class" (`repeat_vehicle`,
       `unknown_vehicle_night`) without inventing a new YAML key.
    2. `when.activity` is a new, optional `when` sub-key (SCHEMA.md's own
       example only shows `cls`/`status_not`). It is required to express
       `person_down` (activity `lying`) and `perimeter_climbing` (activity
       `climbing`) at all — the brief for this task names those two
       activity-gated conditions explicitly, so this is treated as an
       anticipated extension of the rule DSL (owned entirely by this file),
       not a change to `shared/models.py` or the frozen Pydantic schema.
       Logged in the SDE handoff's "Requests" section for visibility.
    3. `telemetry.gap_gt_s` is a new, optional `telemetry` sub-key, used only
       by `telemetry_loss`. SCHEMA.md's own comment on this field — `telemetry:
       null  # e.g. { battery_pct_lt: 20, mode_not: [docked] }` — flags its
       example as non-exhaustive ("e.g."), so this one is a lower-risk addition
       than (2) above.
* `load_rules()` reads every `*.yaml` file under `core/rules/`, parses each as
  a YAML list of rule dicts, and validates each with `RuleSpec` (fails fast —
  a malformed rule raises at startup rather than being silently dropped).
* `RulesEngine` is a small stateful class (same pattern as `core/memory.py`'s
  `EntityStore`) rather than one pure function, because cooldown/dedup/
  escalation/`alert_id` generation all require remembering prior alerts across
  calls — a single `evaluate(...)` call has no way to "remember" anything by
  itself. One `RulesEngine` instance is built once per simulation run (same
  lifetime as the `EntityStore` the P3-5 pipeline will also build once) and
  called once per detection (plus, optionally, once per frame with
  `detection=None`/`entity=None` to catch frame/telemetry-only rules — see
  `RulesEngine.evaluate`'s docstring for the exact calling contract).
* Clock source: every time computation in this module (`time_in_window`,
  cooldown, dwell/count comparisons via the already-time-based `Entity` the
  caller passes in, telemetry-gap) uses the `now`/`ts` values passed in by the
  caller — which are always a frame's own simulation-clock `ts` — and NEVER
  `datetime.now()`. This file contains no wall-clock call anywhere
  (ARCHITECTURE.md §8 "Clock source" hardening note).
* Frame text is never read by this file. All matching happens against already
  -parsed `Detection`/`Entity`/`TelemetryPoint` structured fields, so
  prompt-injection text in a frame's `description` cannot influence which
  rules fire (CLAUDE.md prompt-injection hygiene).

Return / cooldown contract for the P3-5 pipeline builder
---------------------------------------------------------
`RulesEngine.evaluate(...)` returns a `list[Alert]` — zero or more alerts that
fired on *this* call. Each returned `Alert` is one of:
  * a brand-new `Alert` (fresh `alert_id`, `occurrences == 1`) the pipeline
    should INSERT, or
  * the *same* `Alert` object (same `alert_id`) as a previous call returned,
    mutated in place (`occurrences` incremented, `ts`/`confidence`/
    `evidence_frames`/`explanation` refreshed, `severity` possibly escalated)
    — the pipeline should UPSERT/UPDATE that existing row by `alert_id`.
A simple, foolproof way for the pipeline to tell the two apart without
tracking anything itself: keep a `seen_ids: set[str]` of every `alert_id` it
has already written; any returned `Alert.alert_id` not yet in `seen_ids` is an
INSERT, otherwise it's an UPDATE. `RulesEngine.open_alerts` (a
`dict[dedup_key, Alert]`) also always reflects final current state if the
pipeline would rather just upsert-by-`alert_id` unconditionally after each
call (an `INSERT OR REPLACE`-style write is idempotent either way).

Cooldown dedup key: `dedup_key = f"{rule_id}|{entity_id}|{zone_id}"` (matches
SCHEMA.md's `Alert.dedup_key` doc-comment, with `entity_id`/`zone_id`
stringified as literal `None` when absent), with ONE documented exception:
for a "drone-level"/telemetry-only rule (`rule.when is None` — the exact same
predicate `core/pipeline.py`'s `frame_only_rule_ids` already uses to identify
`low_battery_away_from_dock`/`telemetry_loss`), the zone component is replaced
with a fixed `"drone"` literal instead of the real (constantly-changing)
`zone_id` the drone happens to be flying over at the moment it matches. Such
a rule describes a condition of the drone itself, not a per-location event,
so as the drone crosses multiple zones while e.g. its battery stays low, all
matches must collapse into ONE escalating alert rather than spawning a new
alert per zone crossed. Every other (detection/entity-gated, `rule.when is
not None`) rule is unaffected and keeps the real `zone_id` in its dedup_key —
e.g. the same vehicle class triggering `unknown_vehicle_night` in two
different zones on the same night still correctly produces two alerts.
"""
from __future__ import annotations

from datetime import datetime, time as dt_time
from pathlib import Path

import yaml
from pydantic import BaseModel, model_validator

from shared.models import (
    Alert,
    AlertStatus,
    Detection,
    Entity,
    EntityStatus,
    Event,
    Frame,
    ObjectClass,
    Severity,
    TelemetryPoint,
)

_SITE_YAML_DEFAULT = Path(__file__).resolve().parents[1] / "shared" / "site.yaml"
_RULES_DIR_DEFAULT = Path(__file__).resolve().parent / "rules"
_DEFAULT_REVIEW_THRESHOLD = 0.6


# ---------------------------------------------------------------------------
# RuleSpec — validates core/rules/*.yaml against SCHEMA.md's Rule YAML format.
# ---------------------------------------------------------------------------
class WhenSpec(BaseModel):
    """`when` sub-object: what the detection/entity must look like.

    `cls`/`activity` accept a single value or a list (see module docstring,
    extension 1). `status_not` excludes entities whose `EntityStatus` is in
    the list (e.g. `[authorised]` so the on-site guard never fires a security
    rule). All fields are optional/nullable: an absent field means "no
    constraint from that field"."""

    cls: ObjectClass | list[ObjectClass] | None = None
    status_not: list[EntityStatus] | None = None
    activity: str | list[str] | None = None

    def classes(self) -> list[ObjectClass] | None:
        if self.cls is None:
            return None
        return self.cls if isinstance(self.cls, list) else [self.cls]

    def activities(self) -> list[str] | None:
        if self.activity is None:
            return None
        return self.activity if isinstance(self.activity, list) else [self.activity]


class WhereSpec(BaseModel):
    """`where` sub-object. `zones=None` (or `where` itself `None`) means "any
    zone"."""

    zones: list[str] | None = None


class TimeWindowSpec(BaseModel):
    """`time_window` sub-object: `start`/`end` are "HH:MM" 24h strings. May
    cross midnight (`end` < `start`, e.g. `22:00`-`05:00`) — see
    `time_in_window()`."""

    start: str
    end: str


class TelemetrySpec(BaseModel):
    """`telemetry` sub-object. `battery_pct_lt`/`mode_not` are SCHEMA.md's own
    example fields; `gap_gt_s` is this engine's addition for `telemetry_loss`
    (see module docstring, extension 3). All fields optional; every field
    present must be satisfied for the telemetry condition to pass (AND)."""

    battery_pct_lt: float | None = None
    mode_not: list[str] | None = None
    gap_gt_s: float | None = None


class RuleSpec(BaseModel):
    """One validated rule from `core/rules/*.yaml`, matching SCHEMA.md's "Rule
    YAML format" section field-for-field (plus the documented extensions
    above). `escalate_to`/`escalate_after` default to "never escalates"
    (`escalate_to = severity`, `escalate_after = 10**9`) if omitted, so a
    future minimal rule need not always spell them out."""

    id: str
    description: str
    category: str  # "security" | "safety"
    when: WhenSpec | None = None
    where: WhereSpec | None = None
    time_window: TimeWindowSpec | None = None
    dwell_gt_s: float | None = None
    count_gt: int | None = None
    telemetry: TelemetrySpec | None = None
    severity: Severity
    escalate_to: Severity | None = None
    escalate_after: int | None = None
    cooldown_s: float
    message: str
    recommendation: str

    @model_validator(mode="after")
    def _default_escalation(self) -> "RuleSpec":
        if self.escalate_to is None:
            self.escalate_to = self.severity
        if self.escalate_after is None:
            self.escalate_after = 10**9
        return self


def load_rules(rules_dir: str | Path | None = None) -> list[RuleSpec]:
    """Load and validate every `*.yaml` file under `core/rules/` (or
    `rules_dir`) into a `list[RuleSpec]`, in sorted filename order. Each file
    is a YAML list of rule dicts (SCHEMA.md format). Raises
    `pydantic.ValidationError` if any single rule fails validation, and
    `ValueError` if the same rule `id` appears twice — both fail fast at
    startup rather than silently dropping/shadowing a bad or duplicate rule.
    """
    d = Path(rules_dir) if rules_dir else _RULES_DIR_DEFAULT
    rules: list[RuleSpec] = []
    seen_ids: set[str] = set()
    for path in sorted(d.glob("*.yaml")):
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or []
        for entry in raw:
            rule = RuleSpec(**entry)
            if rule.id in seen_ids:
                raise ValueError(f"duplicate rule id {rule.id!r} found in {path}")
            seen_ids.add(rule.id)
            rules.append(rule)
    return rules


# ---------------------------------------------------------------------------
# Time-window helper (public: exercised directly by the midnight-crossing test).
# ---------------------------------------------------------------------------
def _parse_hhmm(s: str) -> dt_time:
    hh, mm = s.split(":")
    return dt_time(int(hh), int(mm))


def time_in_window(window: TimeWindowSpec, ts: datetime) -> bool:
    """True when `ts`'s own time-of-day (`ts.time()` — `ts` is always a
    simulation-clock timestamp already in the site's local offset, never
    wall-clock) falls inside `window`. Both boundaries are inclusive. Handles
    windows that cross midnight (`end < start`, e.g. `22:00`-`05:00`): instead
    of the usual `start <= t <= end`, membership becomes `t >= start or
    t <= end` — e.g. with `start=22:00, end=05:00`, both `23:50` and `00:05`
    are inside the window, `12:00` is not."""
    t = ts.time()
    start = _parse_hhmm(window.start)
    end = _parse_hhmm(window.end)
    if start <= end:
        return start <= t <= end
    return t >= start or t <= end


# ---------------------------------------------------------------------------
# shared/site.yaml lookups (zone display names, review_threshold). Defensive,
# like core/memory.py's _load_authorised_entities: a broken/missing config
# falls back to sane defaults rather than crashing the pipeline.
# ---------------------------------------------------------------------------
def _load_zone_display_names(path: str | Path | None = None) -> dict[str, str]:
    try:
        p = Path(path) if path else _SITE_YAML_DEFAULT
        with open(p, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        out: dict[str, str] = {}
        for z in raw.get("zones", []) or []:
            zid = z.get("zone_id")
            if zid:
                out[zid] = z.get("display_name", zid)
        return out
    except Exception:
        return {}


def _load_review_threshold(path: str | Path | None = None) -> float:
    try:
        p = Path(path) if path else _SITE_YAML_DEFAULT
        with open(p, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return float(raw.get("review_threshold", _DEFAULT_REVIEW_THRESHOLD))
    except Exception:
        return _DEFAULT_REVIEW_THRESHOLD


def _ordinal(n: int) -> str:
    """Standard English ordinal-suffix string for a positive integer, e.g.
    `1 -> "1st"`, `2 -> "2nd"`, `11 -> "11th"`, `21 -> "21st"`. The 11/12/13
    "teen" exception beats the usual last-digit rule (so 11th/12th/13th, not
    11st/12nd/13rd), which is why this checks `n % 100` before `n % 10`."""
    if 10 <= (n % 100) <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _render(
    template: str,
    *,
    zone: str,
    ts: datetime,
    battery_pct: float | None,
    entity: Entity | None = None,
) -> str:
    """Render a `message`/`recommendation` template. Supported placeholders:
    `{zone}` (a zone's `shared/site.yaml` display name, not the raw zone_id),
    `{time}` (`HH:MM` 24h, from the triggering `ts`), `{battery_pct}`
    (rounded to the nearest whole percent — only present/needed for
    `low_battery_away_from_dock`, e.g. "Drone battery low (18%) away from
    dock, 19:40."), and — only when an `entity` is passed (currently just
    `repeat_vehicle`) — `{entity}` (the triggering `Entity.display_name`, e.g.
    "Blue Ford F150") and `{visit_ordinal}` (`Entity.visit_count` rendered as
    an English ordinal via `_ordinal()`, e.g. "2nd"). A template referencing a
    placeholder that isn't available is returned unrendered rather than
    raising (defensive; should not happen for the 9 shipped rules)."""
    ctx: dict[str, object] = {"zone": zone, "time": ts.strftime("%H:%M")}
    if battery_pct is not None:
        ctx["battery_pct"] = int(round(battery_pct))
    if entity is not None:
        ctx["entity"] = entity.display_name
        ctx["visit_ordinal"] = _ordinal(entity.visit_count)
    try:
        return template.format(**ctx)
    except (KeyError, IndexError):
        return template


# ---------------------------------------------------------------------------
# RulesEngine — the stateful evaluator (see module docstring for the class-
# vs-function rationale and the exact return/cooldown contract).
# ---------------------------------------------------------------------------
class RulesEngine:
    """Loads `RuleSpec`s once and evaluates them frame-by-frame, owning all
    `Alert` creation, cooldown/dedup/escalation and `alert_id` assignment for
    one simulation run. See the module docstring for the full design."""

    def __init__(self, rules: list[RuleSpec] | None = None, site_yaml_path: str | Path | None = None):
        self.rules: list[RuleSpec] = rules if rules is not None else load_rules()
        self._open_alerts: dict[str, Alert] = {}
        self._counter = 0
        self._zone_display = _load_zone_display_names(site_yaml_path)
        self._review_threshold = _load_review_threshold(site_yaml_path)

    @property
    def open_alerts(self) -> dict[str, Alert]:
        """`{dedup_key: Alert}` for every alert this engine has created so
        far (including ones later escalated), keyed exactly as
        `Alert.dedup_key`. Read-only view for callers/tests."""
        return self._open_alerts

    def _next_alert_id(self) -> str:
        self._counter += 1
        return f"A-{self._counter:04d}"

    # -- public API ------------------------------------------------------
    def evaluate(
        self,
        frame: Frame,
        detection: Detection | None = None,
        entity: Entity | None = None,
        events: list[Event] | None = None,
        now: datetime | None = None,
        telemetry: TelemetryPoint | None = None,
    ) -> list[Alert]:
        """Evaluate every loaded rule against one observation and return the
        `Alert`s that fired (see module docstring for the full return/
        cooldown contract). Parameters:

        * `frame` — the fused `Frame` this observation came from (used for
          `frame.frame_id` evidence and as a zone/telemetry fallback).
        * `detection`/`entity` — the `Detection` + its resolved `Entity` from
          `core/memory.py`'s `EntityStore.observe()` for ONE detection in this
          frame. Pass both as `None` to evaluate only frame/telemetry-level
          rules (`low_battery_away_from_dock`, `telemetry_loss`) when a frame
          has no detections at all, or once more per frame in addition to the
          per-detection calls — detection/entity-gated rules (`rule.when is
          not None`) simply never match when `detection`/`entity` is `None`.
        * `events` — accepted for interface symmetry with
          `EntityStore.observe()`'s return shape; not currently read by this
          engine (dwell/visit state is read directly off `entity`, see module
          docstring "Known limitations"), but kept so the pipeline can pass
          exactly what `observe()` gave it without translation.
        * `now` — the simulation-clock timestamp driving ALL time logic
          (cooldown, dwell/count comparisons, telemetry gap, time_window).
          Defaults to `frame.ts` if not given. Never wall-clock.
        * `telemetry` — the nearest known `TelemetryPoint` as of `now`
          (independent of `core/fusion.py`'s own stricter 10 s fusion-match
          gap — pass it even if `Frame.telemetry_id is None`, so
          `telemetry_loss` can measure the real gap itself). `None` means "no
          telemetry data at all", which makes `telemetry_loss` fire
          immediately and any `battery_pct_lt`/`mode_not` condition fail.
        """
        if now is None:
            now = frame.ts
        fired: list[Alert] = []
        for rule in self.rules:
            if not self._matches(rule, frame, detection, entity, telemetry, now):
                continue
            fired.append(self._fire(rule, frame, detection, entity, telemetry, now))
        return fired

    # -- matching ----------------------------------------------------------
    def _resolve_zone(self, frame: Frame, detection: Detection | None, telemetry: TelemetryPoint | None) -> str | None:
        if detection is not None and detection.zone_id is not None:
            return detection.zone_id
        if telemetry is not None and telemetry.zone_id is not None:
            return telemetry.zone_id
        return frame.zone_id

    def _matches(self, rule: RuleSpec, frame: Frame, detection, entity, telemetry, now: datetime) -> bool:
        if not self._matches_when(rule.when, detection, entity):
            return False
        zone_id = self._resolve_zone(frame, detection, telemetry)
        if rule.where is not None and rule.where.zones is not None:
            if zone_id not in rule.where.zones:
                return False
        if rule.time_window is not None and not time_in_window(rule.time_window, now):
            return False
        if rule.dwell_gt_s is not None:
            if entity is None or not (entity.total_dwell_s > rule.dwell_gt_s):
                return False
        if rule.count_gt is not None:
            if entity is None or not (entity.visit_count > rule.count_gt):
                return False
        if not self._matches_telemetry(rule.telemetry, telemetry, now):
            return False
        return True

    def _matches_when(self, when: WhenSpec | None, detection: Detection | None, entity: Entity | None) -> bool:
        if when is None:
            return True
        classes = when.classes()
        activities = when.activities()
        if (classes is not None or activities is not None) and detection is None:
            return False
        if classes is not None and detection.cls not in classes:
            return False
        if activities is not None and detection.activity not in activities:
            return False
        if when.status_not is not None:
            if entity is None or entity.status in when.status_not:
                return False
        return True

    def _matches_telemetry(self, spec: TelemetrySpec | None, telemetry: TelemetryPoint | None, now: datetime) -> bool:
        if spec is None:
            return True
        if spec.battery_pct_lt is not None:
            if telemetry is None or not (telemetry.battery_pct < spec.battery_pct_lt):
                return False
        if spec.mode_not is not None:
            if telemetry is None or telemetry.mode in spec.mode_not:
                return False
        if spec.gap_gt_s is not None:
            if telemetry is not None:
                gap = abs((now - telemetry.ts).total_seconds())
                if gap <= spec.gap_gt_s:
                    return False
            # telemetry is None: treated as an infinite gap -> condition satisfied.
        return True

    # -- firing / alert creation --------------------------------------------
    def _fire(self, rule: RuleSpec, frame: Frame, detection, entity, telemetry, now: datetime) -> Alert:
        entity_id = entity.entity_id if entity is not None else None
        zone_id = self._resolve_zone(frame, detection, telemetry)
        # Drone-level / telemetry-only rules (`rule.when is None` — the SAME
        # predicate core/pipeline.py's `frame_only_rule_ids` already uses)
        # describe a condition of the drone itself, not a per-zone event: the
        # drone can fly through several zones while its battery stays low, or
        # while telemetry stays stale, and that must escalate ONE alert, not
        # spawn a new one per zone crossed. So these rules dedup on
        # `rule_id|entity_id` with a fixed "drone" literal in place of the
        # real (constantly-changing) zone_id. Every other rule (`rule.when is
        # not None`, i.e. genuinely detection/entity-gated) is completely
        # unaffected and keeps the real zone_id in its dedup_key.
        if rule.when is None:
            dedup_key = f"{rule.id}|{entity_id}|drone"
        else:
            dedup_key = f"{rule.id}|{entity_id}|{zone_id}"
        confidence = detection.confidence if detection is not None else 1.0

        existing = self._open_alerts.get(dedup_key)
        if existing is not None and (now - existing.ts).total_seconds() <= rule.cooldown_s:
            existing.occurrences += 1
            existing.ts = now
            existing.confidence = confidence
            if frame.frame_id not in existing.evidence_frames:
                existing.evidence_frames = existing.evidence_frames + [frame.frame_id]
            if existing.occurrences >= rule.escalate_after:
                existing.severity = rule.escalate_to
            existing.explanation = self._explain(rule, entity, detection, frame, telemetry, existing.occurrences)
            return existing

        zone_display = self._zone_display.get(zone_id, zone_id or "")
        battery_pct = telemetry.battery_pct if telemetry is not None else None
        message = _render(rule.message, zone=zone_display, ts=now, battery_pct=battery_pct, entity=entity)
        recommendation = _render(rule.recommendation, zone=zone_display, ts=now, battery_pct=battery_pct, entity=entity)
        status = AlertStatus.needs_review if confidence < self._review_threshold else AlertStatus.open
        telemetry_id = None
        if telemetry is not None:
            telemetry_id = telemetry.telemetry_id
        elif frame.telemetry_id is not None:
            telemetry_id = frame.telemetry_id

        alert = Alert(
            alert_id=self._next_alert_id(),
            ts=now,
            rule_id=rule.id,
            severity=rule.severity,
            category=rule.category,
            entity_id=entity_id,
            zone_id=zone_id,
            message=message,
            explanation=self._explain(rule, entity, detection, frame, telemetry, 1),
            recommendation=recommendation,
            evidence_frames=[frame.frame_id],
            telemetry_id=telemetry_id,
            confidence=confidence,
            dedup_key=dedup_key,
            occurrences=1,
            status=status,
        )
        self._open_alerts[dedup_key] = alert
        return alert

    def _explain(self, rule: RuleSpec, entity, detection, frame: Frame, telemetry, occurrences: int) -> str:
        """Plain-words explanation: names the rule, the entity, the dwell/
        count/telemetry value that mattered, and the evidence frame."""
        who = entity.display_name if entity is not None else "the drone"
        parts = [f"Rule '{rule.id}' fired for {who}"]
        if rule.dwell_gt_s is not None and entity is not None:
            parts.append(f"dwell {int(entity.total_dwell_s)}s exceeds the {int(rule.dwell_gt_s)}s threshold")
        if rule.count_gt is not None and entity is not None:
            parts.append(f"visit_count {entity.visit_count} exceeds {rule.count_gt}")
        if detection is not None and detection.activity:
            parts.append(f"activity={detection.activity}")
        if rule.telemetry is not None:
            if telemetry is None:
                parts.append("no telemetry received")
            else:
                bits = []
                if rule.telemetry.battery_pct_lt is not None:
                    bits.append(f"battery {telemetry.battery_pct}% < {rule.telemetry.battery_pct_lt}%")
                if rule.telemetry.mode_not is not None:
                    bits.append(f"mode={telemetry.mode}")
                if rule.telemetry.gap_gt_s is not None:
                    gap = abs((frame.ts - telemetry.ts).total_seconds())
                    bits.append(f"telemetry gap {int(gap)}s > {int(rule.telemetry.gap_gt_s)}s")
                if bits:
                    parts.append("; ".join(bits))
        parts.append(f"occurrence {occurrences}")
        parts.append(f"evidence frame {frame.frame_id}")
        return "; ".join(parts) + "."
