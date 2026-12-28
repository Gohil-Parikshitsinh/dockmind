# shared/models.py — FROZEN data contract. See SCHEMA.md. Do not rename, remove or retype fields here.
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class ObjectClass(str, Enum):
    person = "person"
    car = "car"
    truck = "truck"
    van = "van"
    motorcycle = "motorcycle"
    bicycle = "bicycle"
    animal = "animal"
    fire = "fire"
    smoke = "smoke"
    unknown = "unknown"


class Severity(str, Enum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class AlertStatus(str, Enum):
    open = "open"
    ack = "ack"
    resolved = "resolved"
    false_positive = "false_positive"
    needs_review = "needs_review"  # confidence below shared/site.yaml review_threshold; no live push


class EntityStatus(str, Enum):
    authorised = "authorised"
    known = "known"
    unknown = "unknown"
    watchlist = "watchlist"


class FrameSource(str, Enum):
    simulated = "simulated"
    vlm = "vlm"
    detector = "detector"


class TelemetryPoint(BaseModel):  # mirrors DJI Cloud API OSD fields
    telemetry_id: str  # "T-000001"
    mission_id: str
    ts: datetime
    lat: float
    lon: float
    alt_m: float
    heading_deg: float
    battery_pct: float
    zone_id: str | None  # zone under the drone
    mode: str = "patrol"  # patrol | return_to_dock | docked | investigate


class RawFrame(BaseModel):  # what the simulator emits
    frame_id: str  # "F-000001"
    seq: int
    ts: datetime
    mission_id: str
    description: str  # "blue Ford F150 pickup parked at garage"
    source: FrameSource = FrameSource.simulated
    image_uri: str | None = None


class Detection(BaseModel):  # what the parser emits (0..n per frame)
    frame_id: str
    cls: ObjectClass
    attributes: dict[str, str] = {}  # {"color":"blue","make":"ford","model":"f150","lights":"off"}
    zone_id: str | None
    activity: str | None = None  # standing | walking | parked | entering | exiting | climbing | lying
    confidence: float = Field(ge=0, le=1)
    entity_id: str | None = None  # filled by memory


class Frame(BaseModel):  # indexed frame = raw + fusion + detections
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
    entity_id: str  # "VEH-001"
    cls: ObjectClass
    signature: str  # "truck|blue|ford|f150"  (canonical, sorted rules in memory.py)
    display_name: str  # "Blue Ford F150"
    status: EntityStatus = EntityStatus.unknown
    first_seen: datetime
    last_seen: datetime
    visit_count: int = 1  # new visit if gap > VISIT_GAP_MIN (default 30 min)
    zones: list[str] = []
    total_dwell_s: float = 0


class EventType(str, Enum):
    seen = "seen"
    enter = "enter"
    exit = "exit"
    dwell = "dwell"


class Event(BaseModel):
    event_id: int | None = None
    ts: datetime
    entity_id: str
    type: EventType
    zone_id: str | None
    frame_id: str
    payload: dict = {}  # {"dwell_s": 600}


class Alert(BaseModel):
    alert_id: str  # "A-0001"
    ts: datetime
    rule_id: str
    severity: Severity
    category: str  # security | safety
    entity_id: str | None
    zone_id: str | None
    message: str  # EXACT format: "Person loitering at main gate, 00:01."
    explanation: str  # why it fired, in plain words
    recommendation: str  # "Dispatch drone to main gate at 40 m; notify guard."
    evidence_frames: list[str]  # ["F-000231","F-000232"]
    telemetry_id: str | None
    confidence: float
    dedup_key: str  # f"{rule_id}|{entity_id}|{zone_id}"
    occurrences: int = 1  # escalation counter instead of duplicates
    status: AlertStatus = AlertStatus.open


class LogLine(BaseModel):
    ts: datetime
    frame_id: str
    entity_id: str | None
    message: str  # EXACT format: "Blue Ford F150 spotted at garage, 12:00."


class GroundTruth(BaseModel):  # in scenario YAML, used only by tests/eval
    frame_id: str
    expected_classes: list[ObjectClass]
    expected_alert_rule: str | None = None
    expected_entity: str | None = None  # e.g. "VEH-001"
