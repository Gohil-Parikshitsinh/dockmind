# SCHEMA.md — FROZEN data contract

> Every module reads and writes exactly these shapes. **Do not change in a worker thread.**
> Need a change? Stop, bring it to the PM thread (T0), T0 updates this file + `shared/models.py`.

## Schema change log
- **Stage 2 (approved):** added `needs_review` to `AlertStatus`. A rule match with confidence below
  `shared/site.yaml`'s `review_threshold` (default `0.6`) gets `status=needs_review` — logged, no
  live SSE push, surfaced in a dashboard Review queue; an operator moves it to `open` or
  `false_positive`. Confidence at or above the threshold gets `status=open` as before. The
  `embedding` field on `Entity`/`Detection` proposed in Phase 1 remains **deferred**, not added.

## Conventions
- Timestamps: ISO 8601 with offset, site timezone `Asia/Kolkata`, e.g. `2026-12-28T12:00:00+05:30`
- Display time in logs/alerts: `HH:MM` (24h)
- IDs: `F-000123` frame · `T-000123` telemetry · `VEH-001` / `PER-001` entity · `A-0001` alert · `M-01` mission
- Enums are lowercase snake_case strings

## Zones (`shared/site.yaml`)
| zone_id | Display name | kind | restricted |
|---|---|---|---|
| `main_gate` | main gate | gate | no |
| `garage` | garage | parking | no |
| `parking` | parking lot | parking | no |
| `loading_dock` | loading dock | loading | no |
| `perimeter_east` | east fence | perimeter | no |
| `warehouse` | warehouse | building | **yes** |
| `storage` | storage area | building | no |
| `dock` | drone dock | dock | no |

## Pydantic models (`shared/models.py`)

```python
from datetime import datetime
from enum import Enum
from pydantic import BaseModel, Field

class ObjectClass(str, Enum):
    person = "person"; car = "car"; truck = "truck"; van = "van"
    motorcycle = "motorcycle"; bicycle = "bicycle"; animal = "animal"
    fire = "fire"; smoke = "smoke"; unknown = "unknown"

class Severity(str, Enum):
    info = "info"; low = "low"; medium = "medium"; high = "high"; critical = "critical"

class AlertStatus(str, Enum):
    open = "open"; ack = "ack"; resolved = "resolved"; false_positive = "false_positive"
    needs_review = "needs_review"  # confidence < site.yaml review_threshold; logged, no live push

class EntityStatus(str, Enum):
    authorised = "authorised"; known = "known"; unknown = "unknown"; watchlist = "watchlist"

class FrameSource(str, Enum):
    simulated = "simulated"; vlm = "vlm"; detector = "detector"

class TelemetryPoint(BaseModel):          # mirrors DJI Cloud API OSD fields
    telemetry_id: str                     # "T-000001"
    mission_id: str
    ts: datetime
    lat: float
    lon: float
    alt_m: float
    heading_deg: float
    battery_pct: float
    zone_id: str | None                   # zone under the drone
    mode: str = "patrol"                  # patrol | return_to_dock | docked | investigate

class RawFrame(BaseModel):                # what the simulator emits
    frame_id: str                         # "F-000001"
    seq: int
    ts: datetime
    mission_id: str
    description: str                      # "blue Ford F150 pickup parked at garage"
    source: FrameSource = FrameSource.simulated
    image_uri: str | None = None

class Detection(BaseModel):               # what the parser emits (0..n per frame)
    frame_id: str
    cls: ObjectClass
    attributes: dict[str, str] = {}       # {"color":"blue","make":"ford","model":"f150","lights":"off"}
    zone_id: str | None
    activity: str | None = None           # standing | walking | parked | entering | exiting | climbing | lying
    confidence: float = Field(ge=0, le=1)
    entity_id: str | None = None          # filled by memory

class Frame(BaseModel):                   # indexed frame = raw + fusion + detections
    frame_id: str
    seq: int
    ts: datetime
    mission_id: str
    description: str
    source: FrameSource
    zone_id: str | None
    telemetry_id: str | None
    detections: list[Detection] = []

class Entity(BaseModel):
    entity_id: str                        # "VEH-001"
    cls: ObjectClass
    signature: str                        # "truck|blue|ford|f150"  (canonical, sorted rules in memory.py)
    display_name: str                     # "Blue Ford F150"
    status: EntityStatus = EntityStatus.unknown
    first_seen: datetime
    last_seen: datetime
    visit_count: int = 1                  # new visit if gap > VISIT_GAP_MIN (default 30 min)
    zones: list[str] = []
    total_dwell_s: float = 0

class EventType(str, Enum):
    seen = "seen"; enter = "enter"; exit = "exit"; dwell = "dwell"

class Event(BaseModel):
    event_id: int | None = None
    ts: datetime
    entity_id: str
    type: EventType
    zone_id: str | None
    frame_id: str
    payload: dict = {}                    # {"dwell_s": 600}

class Alert(BaseModel):
    alert_id: str                         # "A-0001"
    ts: datetime
    rule_id: str
    severity: Severity
    category: str                         # security | safety
    entity_id: str | None
    zone_id: str | None
    message: str                          # EXACT format: "Person loitering at main gate, 00:01."
    explanation: str                      # why it fired, in plain words
    recommendation: str                   # "Dispatch drone to main gate at 40 m; notify guard."
    evidence_frames: list[str]            # ["F-000231","F-000232"]
    telemetry_id: str | None
    confidence: float
    dedup_key: str                        # f"{rule_id}|{entity_id}|{zone_id}"
    occurrences: int = 1                  # escalation counter instead of duplicates
    status: AlertStatus = AlertStatus.open

class LogLine(BaseModel):
    ts: datetime
    frame_id: str
    entity_id: str | None
    message: str                          # EXACT format: "Blue Ford F150 spotted at garage, 12:00."

class GroundTruth(BaseModel):             # in scenario YAML, used only by tests/eval
    frame_id: str
    expected_classes: list[ObjectClass]
    expected_alert_rule: str | None = None
    expected_entity: str | None = None    # e.g. "VEH-001"
```

## Message formats (exact)
```
LOG:   "{Display name} spotted at {zone display name}, {HH:MM}."
ALERT: "{Subject} {verb phrase} at {zone display name}, {HH:MM}."
       e.g. "Person loitering at main gate, 00:01."
            "Person inside restricted warehouse, 02:10."
            "Drone battery low (18%) away from dock, 19:40."
```

## Rule YAML format (`core/rules/*.yaml`)
```yaml
- id: loitering_night
  description: Person stays at the same zone at night
  category: security
  when: { cls: person, status_not: [authorised] }
  where: { zones: [main_gate, perimeter_east, loading_dock] }
  time_window: { start: "22:00", end: "05:00" }     # may cross midnight
  dwell_gt_s: 300
  count_gt: null                                     # visits per day
  telemetry: null                                    # e.g. { battery_pct_lt: 20, mode_not: [docked] }
  severity: high
  escalate_to: critical                              # after escalate_after occurrences
  escalate_after: 3
  cooldown_s: 600
  message: "Person loitering at {zone}, {time}."
  recommendation: "Dispatch drone to {zone} at 40 m for a closer look; notify on-site guard."
```

## SQLite tables (`data/index.py`)
```sql
CREATE TABLE telemetry (telemetry_id TEXT PRIMARY KEY, mission_id TEXT, ts TEXT, lat REAL, lon REAL,
  alt_m REAL, heading_deg REAL, battery_pct REAL, zone_id TEXT, mode TEXT);
CREATE TABLE frames (frame_id TEXT PRIMARY KEY, seq INTEGER, ts TEXT, mission_id TEXT, description TEXT,
  source TEXT, zone_id TEXT, telemetry_id TEXT, image_uri TEXT);
CREATE TABLE detections (det_id INTEGER PRIMARY KEY, frame_id TEXT, cls TEXT, attributes_json TEXT,
  zone_id TEXT, activity TEXT, confidence REAL, entity_id TEXT);
CREATE TABLE entities (entity_id TEXT PRIMARY KEY, cls TEXT, signature TEXT, display_name TEXT, status TEXT,
  first_seen TEXT, last_seen TEXT, visit_count INTEGER, zones_json TEXT, total_dwell_s REAL);
CREATE TABLE events (event_id INTEGER PRIMARY KEY, ts TEXT, entity_id TEXT, type TEXT, zone_id TEXT,
  frame_id TEXT, payload_json TEXT);
CREATE TABLE alerts (alert_id TEXT PRIMARY KEY, ts TEXT, rule_id TEXT, severity TEXT, category TEXT,
  entity_id TEXT, zone_id TEXT, message TEXT, explanation TEXT, recommendation TEXT,
  evidence_frames_json TEXT, telemetry_id TEXT, confidence REAL, dedup_key TEXT, occurrences INTEGER, status TEXT);
CREATE TABLE logs (id INTEGER PRIMARY KEY, ts TEXT, frame_id TEXT, entity_id TEXT, message TEXT);
CREATE TABLE summaries (id INTEGER PRIMARY KEY, scope TEXT, start_ts TEXT, end_ts TEXT, text TEXT, source TEXT);
CREATE VIRTUAL TABLE frames_fts USING fts5(frame_id UNINDEXED, description);
CREATE INDEX idx_frames_ts ON frames(ts);
CREATE INDEX idx_det_cls ON detections(cls);
CREATE INDEX idx_det_entity ON detections(entity_id);
CREATE INDEX idx_alerts_ts ON alerts(ts);
```

## Must-work queries
| Question | Query |
|---|---|
| "show all truck events" | `detections.cls='truck'` ⨝ frames, order by ts |
| "what happened at the gate after 23:00" | `frames.zone_id='main_gate' AND ts >= ...` |
| "how many times did the F150 visit" | `entities.visit_count` + events as evidence |
| "anything near the fence" (text) | `frames_fts MATCH 'fence'` |
