# Feature Spec — Drone Security Analyst Agent (dockmind)

## Value to the property owner

If you own or manage a site — a warehouse, campus, or estate — with a dock drone, you can't watch hours
of footage every night to catch the one thing that matters. dockmind turns your dock drone into a 24/7
security analyst: it watches every frame as it arrives, remembers every vehicle and person it has seen
before, and only interrupts you when something actually breaks your rules or your site's normal pattern —
with the evidence frames and a recommended action attached. Ask it "show me all truck events" or "what
happened at the loading dock last night" in plain English and get an answer in seconds, instead of
scrubbing through video yourself.

## Persona

**Priya, a security/facilities manager** responsible for a single fixed site (e.g. a warehouse yard) with one
docked drone that flies a fixed daily patrol. She is not an engineer: she needs alerts she can trust at a
glance, a searchable log she can hand to a client or investigator as evidence, and confidence that the
system won't cry wolf on the guard's routine 7:30am patrol or a known delivery van.

## Key requirements

**R1 — Fast, evidence-backed alerts.** A security- or safety-relevant event (e.g. a person loitering at the
gate, battery critical while away from dock) must surface as a visible alert — naming the triggering rule,
the evidence frame(s), the telemetry, and a recommended action — **within 2 seconds of the triggering
frame being ingested**, streamed live over SSE so the dashboard never needs to be refreshed or polled.
*Acceptance test:* for every alert row in the demo scenario (e.g. loitering at 00:01, smoke at 03:00), the
alert event appears on the `/api/stream` feed within 2s of the corresponding frame's timestamp being
processed.

**R2 — Low false-alarm rate.** Authorised entities (e.g. the recognised guard) and ordinary daytime
activity must not generate alerts; borderline/low-confidence detections are routed to "needs review"
instead of a hard alert. *Acceptance test:* across one full simulated site-day (sample scenario with 10
labelled events, 5 of them alert-worthy), the system produces **fewer than 1 false alarm per hour** of
simulated footage, and 0 false alarms on the 3 explicitly-authorised/noise rows in the demo scenario
(guard patrol, synonym text, out-of-order/missing frame).

**R3 — Fast, flexible index queries.** Every analysed frame is logged to a queryable SQLite index (by
time, object/entity, zone, or free text) immediately on ingestion, and both structured filters and
natural-language questions ("show all truck events today") must return an answer. *Acceptance test:*
a structured index query (time/object/zone filter) returns in **under 200ms**; a cached or
rule-matched natural-language query returns in **under 2 seconds**, and an uncached LLM-backed query
falls back to a deterministic cached/rules-based answer rather than blocking or erroring if the LLM
provider is unavailable.

## Scope (MoSCoW)

- **Must:** simulated telemetry + frame generator with ground truth; frame parser → structured
  detections; entity memory (re-ID, visit count, dwell); YAML rules engine (severity, cooldown, dedup);
  SQLite frame index; logs/alerts in the exact required formats; pytest suite incl. emergency scenarios;
  a deployed link.
- **Should:** a presentable dashboard (alerts, timeline, frame search, entities, chat); one-sentence video
  summary and cited Q&A; cached LLM outputs with deterministic fallback so the demo never breaks.
- **Could:** natural-language → YAML rule authoring with human approval; pattern-of-life anomaly
  baselines; a real-video path (sampled frames → VLM captions); telemetry-vision confidence fusion;
  a precision/recall/ablation evaluation page; a map of the drone's path.
- **Won't (next steps):** live RTSP/MQTT ingest, multi-tenant auth, edge deployment, a fine-tuned aerial
  detector, and licence-plate reading.
