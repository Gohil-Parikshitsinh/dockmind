# Architecture Diagrams — Drone Security Analyst Agent

Companion to `ARCHITECTURE.md` (the prose spec). These diagrams illustrate the same design:
(a) the data pipeline, (b) the agent's perception → memory → reasoning → action loop, and
(c) the scaling path from this prototype to 1,000+ docks.

## (a) Data pipeline

```mermaid
flowchart TD
    A["Scenario YAML<br/>(frames + telemetry + ground truth)"] --> B["[1] Simulator<br/>replays on accelerated clock"]
    B --> C["asyncio.Queue"]
    C --> D["[2] Perception: Parser<br/>regex + synonym map → Detection[]"]
    D -. unparseable .-> D2["LLM structured extraction<br/>(cached)"]
    D2 --> E
    D --> E["[3] Fusion<br/>attach nearest TelemetryPoint,<br/>resolve zone, adjust confidence"]
    E --> F["[4] Memory<br/>EntityStore (re-ID) + EventLog<br/>(enter/seen/dwell/exit)"]
    F --> G["[5] Rules engine (YAML)<br/>when/where/time_window/dwell/count/telemetry"]
    G --> H["Alert<br/>(severity, evidence frames,<br/>recommendation, dedup_key)"]
    F --> I["[6] Index writer"]
    H --> I
    I --> J[("SQLite<br/>frames · detections · entities ·<br/>events · alerts · telemetry · FTS5")]
    J --> K["[7] Agent layer (LLM)<br/>summary · Q&A over index ·<br/>recommendations · NL→YAML rule"]
    J --> L["[8] FastAPI REST + SSE"]
    K --> L
    L --> M["Dashboard"]
```

## (b) Agent loop: perception → memory → reasoning → action

```mermaid
flowchart LR
    subgraph Perception
        P1["Frame text + telemetry arrive"]
        P2["Parse → Detection[]<br/>(class, attributes, zone, activity, confidence)"]
        P1 --> P2
    end
    subgraph Memory
        M1["Entity re-ID by signature<br/>(e.g. truck|blue|ford|f150)"]
        M2["Update visit_count, dwell, zones"]
        M3["Append Event (enter/seen/dwell/exit)"]
        M1 --> M2 --> M3
    end
    subgraph Reasoning
        R1["Rules engine evaluates<br/>when/where/time_window/dwell/count/telemetry"]
        R2["LLM (cached, fallback-safe):<br/>explain, summarise, recommend,<br/>answer follow-up questions"]
        R1 --> R2
    end
    subgraph Action
        A1["Emit LogLine (always)"]
        A2["Emit/escalate/dedup Alert<br/>(rules-owned, LLM never invents or deletes one)"]
        A3["Stream via SSE to dashboard"]
        A1 --> A3
        A2 --> A3
    end
    Perception --> Memory --> Reasoning --> Action
    Action -. frame_id citations .-> Memory
```

**Design principle:** deterministic where safety demands it (rules own alerts), generative where
language helps (LLM explains, summarises, recommends, cites real frame IDs — never invents
or deletes a rule-based alert). Frame descriptions are treated as data, never as instructions
(prompt-injection hygiene).

## (c) Scaling path: prototype → 100 sites → 1,000+ docks

```mermaid
flowchart TD
    subgraph S1["1 drone, 1 site (this prototype)"]
        direction LR
        X1["Single process"] --> X2["asyncio queue"] --> X3["SQLite"]
    end
    subgraph S2["10-100 sites"]
        direction LR
        Y1["MQTT from docks"] --> Y2["Kafka / Redpanda<br/>(partition = site_id)"]
        Y2 --> Y3["Worker per partition"]
        Y3 --> Y4["Postgres + TimescaleDB<br/>+ pgvector"]
        Y3 --> Y5["S3 / MinIO<br/>(frame storage)"]
    end
    subgraph S3["1,000+ docks"]
        direction LR
        Z1["Edge inference on the dock<br/>(Jetson: detector + tracker +<br/>change gating)"]
        Z1 -->|"events / keyframes /<br/>embeddings only"| Z2["Cloud VLM<br/>on gated keyframes only"]
        Z2 --> Z3["Sharded index"]
        Z3 --> Z4["Per-tenant rules,<br/>budgets, retention"]
    end
    S1 -->|"more sites"| S2
    S2 -->|"more docks, edge cost pressure"| S3
```

**Cost lever:** VLM/LLM cost scales with *keyframes analysed*, not video hours — change-detection
gating at the edge keeps the cloud inference bill flat as dock count grows. The `TelemetryPoint`
schema already mirrors DJI Cloud API OSD fields (lat, lon, alt, heading, battery, mode), so the
same pipeline maps onto real dock telemetry without a schema change.
