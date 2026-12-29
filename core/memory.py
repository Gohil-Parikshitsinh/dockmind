"""core/memory.py — entity memory: re-identifies detections across frames into
persistent `Entity` records and emits `Event`s (enter/seen/dwell/exit) as a
side effect of `EntityStore.observe()`.

Design notes (ARCHITECTURE.md §8 hardening + phases/PHASE_3_CORE.md P3-2):

* Canonical signature — `cls|color|make|model` for vehicles, built straight
  from `detection.attributes` (already synonym-canonicalized by
  `data/parser.py`, e.g. "F-150"/"F150"/"f 150" -> `f150`). Missing fields are
  left blank (`"truck|blue||f150"` is valid when `make` wasn't mentioned in a
  given sighting) rather than refusing to build a signature.
* Vehicle re-ID / secondary similarity check (ARCHITECTURE.md §8 "two
  visually-distinct lookalikes don't silently merge on signature alone"):
  because Detection carries no biometric/plate-level identifier (the
  `embedding` field is deferred per SCHEMA.md), exact 4-part signature
  equality is too strict (one sighting may omit `make` that another
  mentions) AND too loose (two different plain "grey sedan"s would collide
  on color alone). The fix used here: compare only the attribute keys
  present in *both* the new detection and a candidate entity's stored
  attributes among {color, make, model}. Any disagreement on a shared key
  is an immediate rejection (no merge); a candidate is only accepted as a
  match if at least `VEHICLE_MIN_SHARED_FIELDS` (2) of those keys are
  present in both and agree. This lets "blue Ford F150" and "blue F150"
  (make omitted) merge on {color, model}, while two unrelated "grey sedan"
  sightings (only {color} shared) correctly stay separate entities.
* People have no make/model. They match first on identity-bearing
  attributes (`clothing`/`color`) if the parser extracted any, using the
  same shared-key-agreement rule as vehicles (any disagreement on a shared
  key rejects the match); otherwise they link to the most recently seen
  person entity in the *same zone* within `PERSON_ZONE_LINK_WINDOW_MIN`
  minutes of simulation time (by `ts`, never wall-clock), per spec; failing
  both, a new entity is created. This is a coarse, privacy-respecting
  heuristic (ARCHITECTURE.md §7 explicitly rules out face recognition), so
  the same physical person reappearing much later or in a different zone
  may legitimately become a new `PER-xxx` entity — acceptable here because
  `shared/site.yaml`'s authorised/known status lookup (below) is re-derived
  from attributes on every sighting, not tied to a specific entity_id.
* Visits — a gap since the entity's `last_seen` greater than
  `VISIT_GAP_MIN` (30 min, simulation time) starts a new visit
  (`visit_count += 1`).
* Dwell/zone bookkeeping is entirely time-based, never frame-count-based
  (ARCHITECTURE.md §8 "time-based dwell/exit"): consecutive sightings of an
  entity in the same zone accumulate `dwell_s` using the `ts` delta between
  them; no sighting in that zone for more than `ZONE_EXIT_GAP_S` (15 min —
  chosen to comfortably exceed this site's normal ~3-9 minute patrol
  cadence between repeat passes of the same zone, so routine sweeps never
  look like a departure, while a real absence is still caught well before
  the next patrol lap) implies the entity left, emitting `exit` then
  `enter` again for a fresh stay. A `dwell` event is emitted every time the
  current stay's accumulated dwell crosses a new `DWELL_EVENT_INTERVAL_S`
  (5 min) boundary.
* Status — `shared/site.yaml`'s `authorised_entities` are matched by exact
  signature. Its two frozen entries don't fit the general attribute-driven
  signature formulas above (a guard has no color/make/model; "delivery" is
  never an attribute the parser emits), so those two specific conventions
  ("person|guard|on-site" for the on-site guard, "van|known|delivery" for
  the known delivery van) are intentionally hardcoded in
  `canonical_signature()` as the one site-specific mapping this demo ships
  with — documented here rather than silently assumed. Anything else
  described as generically "known" (parser attribute `status=known`) still
  gets `EntityStatus.known` as a softer fallback; everything else stays
  `unknown`.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import yaml

from shared.models import Detection, Entity, EntityStatus, Event, EventType, ObjectClass

# ---------------------------------------------------------------------------
# Module constants (all simulation-time based; see class docstring above).
# ---------------------------------------------------------------------------
VISIT_GAP_MIN = 30  # minutes; gap since entity.last_seen beyond this -> new visit
ZONE_EXIT_GAP_S = 900  # seconds (15 min); no sighting in a zone this long -> exit
DWELL_EVENT_INTERVAL_S = 300  # seconds (5 min); cadence of periodic 'dwell' events
PERSON_ZONE_LINK_WINDOW_MIN = 10  # minutes; re-ID window for attribute-less people
VEHICLE_MIN_SHARED_FIELDS = 2  # of {color, make, model} present in both that must agree

VEHICLE_CLASSES = {
    ObjectClass.car,
    ObjectClass.truck,
    ObjectClass.van,
    ObjectClass.motorcycle,
    ObjectClass.bicycle,
}
PERSON_IDENTITY_KEYS = ("clothing", "color")  # attrs specific enough to re-ID a person

# FIX-1 (see module docstring "People" bullet): `data/parser.py` also emits a
# `role`/`status` pair of identity *signals* that PERSON_IDENTITY_KEYS doesn't
# cover (they aren't a physical descriptor like clothing/color, but they ARE
# evidence of who the detection is/isn't). A sighting is a "positive" signal
# ("this is the known/authorised person") when it carries `role="guard"` or
# `status="known"`; it's a "negative" signal ("this is explicitly NOT a known
# person") when it carries `status="unknown"` (parser's marker for
# "unidentified"/"unmarked"/"unknown" wording). These are used only to VETO a
# `_match_person_by_zone()` fallback merge when they actively disagree --
# never to force a merge by themselves (so two unrelated guard sightings
# still only merge via the normal zone+time window, exactly as before).

_SITE_YAML_DEFAULT = Path(__file__).resolve().parents[1] / "shared" / "site.yaml"


def _entity_prefix(cls: ObjectClass) -> str:
    """Return the `Entity.entity_id` prefix for an object class: `PER` for
    people, `VEH` for any vehicle class, `ENT` for anything else (animal,
    fire, smoke, unknown) — the spec only defines re-ID rules for people and
    vehicles, so other classes just get fresh, un-prefixed-by-spec IDs."""
    if cls == ObjectClass.person:
        return "PER"
    if cls in VEHICLE_CLASSES:
        return "VEH"
    return "ENT"


def canonical_signature(cls: ObjectClass, attributes: dict[str, str] | None) -> str:
    """Build the canonical `Entity.signature` string for a detection's class
    and (already synonym-canonicalized, per data/parser.py) attributes.

    Vehicles: `"{cls}|{color}|{make}|{model}"`, blank for any missing part —
    except a van explicitly described as `status=known` (the parser's
    marker for wording like "Known delivery van"), which maps to the fixed
    `"van|known|delivery"` signature matching `shared/site.yaml`.
    People: `"person|guard|on-site"` for the parser's `role=guard` marker
    (matching `shared/site.yaml`'s on-site guard entry); otherwise
    `"person|{clothing-or-color attrs}"` when present, else `"person|unknown"`.
    Anything else: `"{cls}|unspecified"`.

    Never raises: defensively treats a missing/odd `attributes` as `{}`.
    """
    try:
        attrs = dict(attributes or {})
    except Exception:
        attrs = {}

    if cls in VEHICLE_CLASSES:
        if cls == ObjectClass.van and attrs.get("status") == "known":
            return "van|known|delivery"
        return f"{cls.value}|{attrs.get('color', '')}|{attrs.get('make', '')}|{attrs.get('model', '')}"

    if cls == ObjectClass.person:
        if attrs.get("role") == "guard":
            return "person|guard|on-site"
        parts = [attrs[k] for k in PERSON_IDENTITY_KEYS if attrs.get(k)]
        if parts:
            return "person|" + "|".join(parts)
        return "person|unknown"

    return f"{cls.value}|unspecified"


def _person_identity_signal_conflict(
    new_attrs: dict[str, str], cand_attrs: dict[str, str], cand_status: EntityStatus
) -> bool:
    """True iff this sighting's `new_attrs` should veto a zone+time-fallback
    merge into a candidate entity with stored attrs `cand_attrs` and current
    `cand_status`. Two rules (see `PERSON_IDENTITY_KEYS`'s FIX-1 comment
    above for exactly what counts as "positive"/"negative"):

    * Rule A (symmetric, explicit contradiction) -- `new_attrs` and
      `cand_attrs` make opposite explicit identity claims (one says
      role=guard/status=known, the other says status=unknown): e.g. an
      "unidentified person" sighting must never merge with a guard entity,
      and a guard sighting must never merge with an "unidentified person"
      entity.
    * Rule B (asymmetric, absorption guard) -- `cand_status` is already
      `authorised`/`known` (a strong, previously-established identity) but
      `new_attrs` carries no matching positive signal at all (not even a
      neutral "no info" sighting, e.g. a plain "a person climbs through a
      gap..." with zero attrs) -- this sighting must not silently extend
      that already-established identity. The reverse is intentionally
      allowed (a positive sighting zone-linking onto a plain, not-yet-
      identified entity still promotes it, via `_assign_status()`, exactly
      as documented in this module's docstring) -- only an entity that
      ALREADY carries a strong identity is protected from absorbing weaker
      evidence.

    Two sightings carrying the *same* signal (e.g. two "unidentified
    person" sightings, or two guard sightings) never conflict under either
    rule, so the existing loitering-person re-ID case is unaffected. Never
    raises on odd input."""
    try:
        new_attrs = dict(new_attrs or {})
        cand_attrs = dict(cand_attrs or {})
    except Exception:
        return False

    def _positive(a: dict[str, str]) -> bool:
        return a.get("role") == "guard" or a.get("status") == "known"

    def _negative(a: dict[str, str]) -> bool:
        return a.get("status") == "unknown"

    if (_positive(new_attrs) and _negative(cand_attrs)) or (_negative(new_attrs) and _positive(cand_attrs)):
        return True
    if cand_status in (EntityStatus.authorised, EntityStatus.known) and not _positive(new_attrs):
        return True
    return False


def display_name(cls: ObjectClass, attributes: dict[str, str] | None) -> str:
    """Human-readable display name for a class + attributes, e.g.
    "Blue Ford F150", "On-site guard", "Person", "Unknown van" — falls back
    sensibly as attributes get sparser. Never raises."""
    try:
        attrs = dict(attributes or {})
    except Exception:
        attrs = {}

    if cls == ObjectClass.van and attrs.get("status") == "known":
        return "Known delivery van"

    if cls in VEHICLE_CLASSES:
        color = attrs.get("color")
        make = attrs.get("make")
        model = attrs.get("model")
        model_word = None
        if model:
            model_word = model.upper() if any(c.isdigit() for c in model) else model.capitalize()
        parts = [p for p in (color.capitalize() if color else None, make.capitalize() if make else None, model_word) if p]
        if not parts:
            return f"Unknown {cls.value}"
        if model_word is None:
            parts.append(cls.value.capitalize())
        return " ".join(parts)

    if cls == ObjectClass.person:
        if attrs.get("role") == "guard":
            return "On-site guard"
        clothing = attrs.get("clothing")
        color = attrs.get("color")
        descr = " ".join(p for p in (color, clothing) if p)
        return f"Person ({descr})" if descr else "Person"

    return cls.value.capitalize()


def _load_authorised_entities(path: str | Path | None = None) -> dict[str, tuple[EntityStatus, str]]:
    """Load `shared/site.yaml`'s `authorised_entities` into a
    `{signature: (EntityStatus, display_name)}` map. Defensive: any read or
    parse failure (missing file, malformed YAML, unknown status value)
    yields an empty map rather than raising, so a broken config can never
    crash the pipeline — every entity simply stays `unknown`."""
    try:
        p = Path(path) if path else _SITE_YAML_DEFAULT
        with open(p, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        out: dict[str, tuple[EntityStatus, str]] = {}
        for entry in raw.get("authorised_entities", []) or []:
            sig = entry.get("signature")
            if not sig:
                continue
            status = EntityStatus(entry.get("status", "known"))
            out[sig] = (status, entry.get("display_name", sig))
        return out
    except Exception:
        return {}


class EntityStore:
    """In-memory entity re-identification + dwell/visit bookkeeping for one
    simulation run. See module docstring for the matching/dwell/status
    design. Not persisted itself — `core/pipeline.py` (P3-5) is expected to
    write the `Entity`/`Event` objects `observe()` returns into
    `data/index.py`.
    """

    def __init__(self, site_yaml_path: str | Path | None = None):
        self._entities: dict[str, Entity] = {}
        self._attrs: dict[str, dict[str, str]] = {}
        self._zone_state: dict[str, dict] = {}
        self._counters: dict[str, int] = {}
        self._authorised = _load_authorised_entities(site_yaml_path)

    # -- public API ----------------------------------------------------

    def observe(self, detection: Detection, ts: datetime, frame_id: str) -> tuple[Entity, list[Event]]:
        """Resolve `detection` to an `Entity` (matching an existing one or
        creating a new one), update its visit/dwell/zone bookkeeping and
        status, and return `(entity, events)` — `events` is 0..n `Event`s
        (`enter`/`seen`/`dwell`/`exit`) generated by this single
        observation. Also back-fills `detection.entity_id`.

        `ts` and `frame_id` are the frame's own timestamp/id (simulation
        time), never wall-clock — all dwell/visit/exit arithmetic is based
        on deltas between successive `ts` values.
        """
        try:
            cls = detection.cls
            attrs = dict(detection.attributes or {})
        except Exception:
            cls = ObjectClass.unknown
            attrs = {}
        zone_id = getattr(detection, "zone_id", None)

        entity, is_new = self._resolve_entity(cls, attrs, zone_id, ts)

        if not is_new:
            gap_s = (ts - entity.last_seen).total_seconds()
            if gap_s > VISIT_GAP_MIN * 60:
                entity.visit_count += 1

        events = self._update_zone_state(entity, zone_id, ts, frame_id, is_new)

        entity.last_seen = ts
        self._assign_status(entity, cls, attrs)

        try:
            detection.entity_id = entity.entity_id
        except Exception:
            pass

        return entity, events

    # -- entity resolution ----------------------------------------------

    def _resolve_entity(self, cls: ObjectClass, attrs: dict[str, str], zone_id: str | None, ts: datetime) -> tuple[Entity, bool]:
        if cls in VEHICLE_CLASSES:
            return self._resolve_vehicle(cls, attrs, ts)
        if cls == ObjectClass.person:
            return self._resolve_person(cls, attrs, zone_id, ts)
        return self._create_entity(cls, attrs, ts), True

    def _resolve_vehicle(self, cls: ObjectClass, attrs: dict[str, str], ts: datetime) -> tuple[Entity, bool]:
        match_id = self._match_vehicle(cls, attrs)
        if match_id:
            # enrich stored attrs with any newly-seen fields (e.g. a later
            # sighting mentions "ford" that an earlier one omitted) so
            # future matches have more to go on.
            cand = self._attrs.setdefault(match_id, {})
            for k, v in attrs.items():
                cand.setdefault(k, v)
            return self._entities[match_id], False
        return self._create_entity(cls, attrs, ts), True

    def _match_vehicle(self, cls: ObjectClass, attrs: dict[str, str]) -> str | None:
        """Secondary-similarity vehicle match: see module docstring. Returns
        the best (most shared agreeing fields, ties broken by most recent
        `last_seen`) matching existing entity_id, or None."""
        best_id = None
        best_shared = -1
        best_last_seen: datetime | None = None
        for eid, ent in self._entities.items():
            if ent.cls != cls:
                continue
            cand = self._attrs.get(eid, {})
            shared = 0
            conflict = False
            for key in ("color", "make", "model"):
                a, b = attrs.get(key), cand.get(key)
                if a and b:
                    if a != b:
                        conflict = True
                        break
                    shared += 1
            if conflict or shared < VEHICLE_MIN_SHARED_FIELDS:
                continue
            if shared > best_shared or (shared == best_shared and (best_last_seen is None or ent.last_seen > best_last_seen)):
                best_id, best_shared, best_last_seen = eid, shared, ent.last_seen
        return best_id

    def _resolve_person(self, cls: ObjectClass, attrs: dict[str, str], zone_id: str | None, ts: datetime) -> tuple[Entity, bool]:
        ident = {k: attrs[k] for k in PERSON_IDENTITY_KEYS if attrs.get(k)}
        if ident:
            match_id = self._match_person_by_attrs(ident)
            if match_id:
                self._enrich_person_attrs(match_id, attrs)
                return self._entities[match_id], False
        match_id = self._match_person_by_zone(zone_id, ts, attrs)
        if match_id:
            self._enrich_person_attrs(match_id, attrs)
            return self._entities[match_id], False
        return self._create_entity(cls, attrs, ts), True

    def _enrich_person_attrs(self, entity_id: str, attrs: dict[str, str]) -> None:
        """Merge newly-seen attribute keys (e.g. a `role`/`status` signal a
        prior sighting of this same entity didn't carry) into the entity's
        stored attrs, same spirit as `_resolve_vehicle()`'s enrichment --
        existing keys are never overwritten (`setdefault`), so a later
        sighting can't quietly erase an earlier identity signal."""
        cand = self._attrs.setdefault(entity_id, {})
        for k, v in attrs.items():
            cand.setdefault(k, v)

    def _match_person_by_attrs(self, ident: dict[str, str]) -> str | None:
        best_id = None
        best_last_seen: datetime | None = None
        for eid, ent in self._entities.items():
            if ent.cls != ObjectClass.person:
                continue
            cand = self._attrs.get(eid, {})
            conflict = any(cand.get(k) is not None and cand.get(k) != v for k, v in ident.items())
            matched_any = any(cand.get(k) == v for k, v in ident.items())
            if conflict or not matched_any:
                continue
            if best_id is None or ent.last_seen > best_last_seen:
                best_id, best_last_seen = eid, ent.last_seen
        return best_id

    def _match_person_by_zone(self, zone_id: str | None, ts: datetime, attrs: dict[str, str] | None = None) -> str | None:
        """Time+zone re-ID fallback for attribute-less (or non-matching)
        person sightings. FIX-1: also rejects any candidate whose stored
        attrs actively *contradict* this sighting's `role`/`status` identity
        signal (see `_person_identity_signal_conflict()`) -- e.g. a
        `status="unknown"` sighting must never be merged into a candidate
        entity established as the guard (`role="guard"`), or vice versa --
        so this coarse zone+time heuristic only ever links sightings that
        don't actively disagree about who they are."""
        if zone_id is None:
            return None
        attrs = attrs or {}
        window = timedelta(minutes=PERSON_ZONE_LINK_WINDOW_MIN)
        best_id = None
        best_last_seen: datetime | None = None
        for eid, ent in self._entities.items():
            if ent.cls != ObjectClass.person:
                continue
            state = self._zone_state.get(eid)
            if not state or state["zone"] != zone_id:
                continue
            delta = ts - state["last_ts"]
            if delta < timedelta(0) or delta > window:
                continue
            if _person_identity_signal_conflict(attrs, self._attrs.get(eid, {}), ent.status):
                continue
            if best_id is None or state["last_ts"] > best_last_seen:
                best_id, best_last_seen = eid, state["last_ts"]
        return best_id

    def _create_entity(self, cls: ObjectClass, attrs: dict[str, str], ts: datetime) -> Entity:
        prefix = _entity_prefix(cls)
        n = self._counters.get(prefix, 0) + 1
        self._counters[prefix] = n
        entity_id = f"{prefix}-{n:03d}"
        entity = Entity(
            entity_id=entity_id,
            cls=cls,
            signature=canonical_signature(cls, attrs),
            display_name=display_name(cls, attrs),
            first_seen=ts,
            last_seen=ts,
            visit_count=1,
            zones=[],
            total_dwell_s=0,
        )
        self._entities[entity_id] = entity
        self._attrs[entity_id] = dict(attrs)
        return entity

    # -- zone / dwell bookkeeping -----------------------------------------

    def _enter_zone(self, entity: Entity, zone_id: str, ts: datetime) -> None:
        self._zone_state[entity.entity_id] = {"zone": zone_id, "entered_ts": ts, "last_ts": ts, "stay_dwell_s": 0.0}
        if zone_id not in entity.zones:
            entity.zones.append(zone_id)

    def _make_event(self, ts: datetime, entity_id: str, type_: EventType, zone_id: str | None, frame_id: str, payload: dict | None = None) -> Event:
        return Event(ts=ts, entity_id=entity_id, type=type_, zone_id=zone_id, frame_id=frame_id, payload=payload or {})

    def _update_zone_state(self, entity: Entity, zone_id: str | None, ts: datetime, frame_id: str, is_new: bool) -> list[Event]:
        """Time-based enter/seen/dwell/exit bookkeeping (never frame-count
        based — see module docstring). Returns the events generated."""
        events: list[Event] = []
        if zone_id is None:
            # No zone on this detection: nothing to attribute dwell/exit to.
            return events

        eid = entity.entity_id
        state = self._zone_state.get(eid)

        if is_new or state is None:
            self._enter_zone(entity, zone_id, ts)
            events.append(self._make_event(ts, eid, EventType.enter, zone_id, frame_id))
            return events

        gap_s = (ts - state["last_ts"]).total_seconds()
        if zone_id != state["zone"] or gap_s > ZONE_EXIT_GAP_S:
            events.append(self._make_event(ts, eid, EventType.exit, state["zone"], frame_id, {"dwell_s": state["stay_dwell_s"]}))
            self._enter_zone(entity, zone_id, ts)
            events.append(self._make_event(ts, eid, EventType.enter, zone_id, frame_id))
            return events

        # Same zone, within the exit-gap threshold: accumulate dwell.
        prev_stay_dwell = state["stay_dwell_s"]
        state["stay_dwell_s"] = prev_stay_dwell + gap_s
        state["last_ts"] = ts
        entity.total_dwell_s += gap_s
        events.append(self._make_event(ts, eid, EventType.seen, zone_id, frame_id))

        prev_bucket = int(prev_stay_dwell // DWELL_EVENT_INTERVAL_S)
        new_bucket = int(state["stay_dwell_s"] // DWELL_EVENT_INTERVAL_S)
        if new_bucket > prev_bucket:
            events.append(self._make_event(ts, eid, EventType.dwell, zone_id, frame_id, {"dwell_s": state["stay_dwell_s"]}))
        return events

    # -- status -------------------------------------------------------

    def _assign_status(self, entity: Entity, cls: ObjectClass, attrs: dict[str, str]) -> None:
        """Set `entity.status` from this sighting's own attributes (not just
        however the entity was first created), so e.g. a guard-role
        sighting that happens to get zone-linked onto an older, previously
        "unknown" person entity still promotes it to `authorised`. See
        module docstring for why the two `shared/site.yaml` signatures are
        hardcoded conventions rather than general formulas."""
        detected_sig = canonical_signature(cls, attrs)
        mapped = self._authorised.get(detected_sig)
        if mapped:
            status, _display = mapped
            entity.status = status
            entity.signature = detected_sig
            return
        if attrs.get("status") == "known" and entity.status == EntityStatus.unknown:
            entity.status = EntityStatus.known
