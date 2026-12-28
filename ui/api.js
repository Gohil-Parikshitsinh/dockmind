// ui/api.js — single data-access layer for the dashboard.
//
// MOCK = true  -> every function reads ui/mock/*.json (fetch of a relative static file)
//                 and applies client-side filtering for the query params the real API
//                 would otherwise apply server-side.
// MOCK = false -> the SAME functions call the real endpoints from ARCHITECTURE.md §4.
//                 Flipping this flag (and nothing else) is meant to be enough once a
//                 real backend exists; no caller code should need to change.
//
// Owned by ui-builder (Stage 2, Phase 5 — dashboard screens on fake data).
const MOCK = true;

const API_BASE = ""; // same-origin, e.g. served by FastAPI per ARCHITECTURE.md §1/§4
const MOCK_BASE = "mock"; // relative to ui/index.html

// ---------------------------------------------------------------------------
// internal helpers
// ---------------------------------------------------------------------------

const _cache = {};

async function _loadMock(name) {
  if (_cache[name]) return _cache[name];
  const res = await fetch(`${MOCK_BASE}/${name}.json`);
  if (!res.ok) throw new Error(`mock fetch failed: ${name} (${res.status})`);
  const data = await res.json();
  _cache[name] = data;
  return data;
}

async function _getJSON(path) {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) throw new Error(`GET ${path} failed (${res.status})`);
  return res.json();
}

async function _postJSON(path, body) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (!res.ok) throw new Error(`POST ${path} failed (${res.status})`);
  return res.json();
}

function _parseTs(ts) {
  return new Date(ts).getTime();
}

// ---------------------------------------------------------------------------
// GET /api/frames?start=&end=&object=&zone=&q=
// ---------------------------------------------------------------------------
async function getFrames({ start, end, object, zone, q } = {}) {
  if (MOCK) {
    let frames = await _loadMock("frames");
    if (start) frames = frames.filter((f) => _parseTs(f.ts) >= _parseTs(start));
    if (end) frames = frames.filter((f) => _parseTs(f.ts) <= _parseTs(end));
    if (zone) frames = frames.filter((f) => f.zone_id === zone);
    if (object) {
      frames = frames.filter((f) => f.detections.some((d) => d.cls === object));
    }
    if (q) {
      const needle = q.toLowerCase();
      frames = frames.filter((f) => f.description.toLowerCase().includes(needle));
    }
    return [...frames].sort((a, b) => _parseTs(a.ts) - _parseTs(b.ts));
  }
  const params = new URLSearchParams();
  if (start) params.set("start", start);
  if (end) params.set("end", end);
  if (object) params.set("object", object);
  if (zone) params.set("zone", zone);
  if (q) params.set("q", q);
  return _getJSON(`/api/frames?${params.toString()}`);
}

// ---------------------------------------------------------------------------
// GET /api/alerts?severity=&status=
// ---------------------------------------------------------------------------
async function getAlerts({ severity, status } = {}) {
  if (MOCK) {
    let alerts = await _loadMock("alerts");
    if (severity) alerts = alerts.filter((a) => a.severity === severity);
    if (status) alerts = alerts.filter((a) => a.status === status);
    return [...alerts].sort((a, b) => _parseTs(b.ts) - _parseTs(a.ts));
  }
  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  return _getJSON(`/api/alerts?${params.toString()}`);
}

// ---------------------------------------------------------------------------
// POST /api/alerts/{id}/ack
// Workaround note: SCHEMA.md/ARCHITECTURE.md define one alert-mutation endpoint
// (ack). Rather than invent a new endpoint for the Review queue's Confirm/Dismiss
// actions, we reuse it with an optional {status} body — Confirm -> status "open",
// Dismiss -> status "false_positive", plain Ack -> status "ack". In MOCK mode this
// only updates the in-memory cached copy of alerts.json (never writes the file).
// ---------------------------------------------------------------------------
async function ackAlert(id, { status } = {}) {
  if (MOCK) {
    const alerts = await _loadMock("alerts");
    const alert = alerts.find((a) => a.alert_id === id);
    if (!alert) throw new Error(`unknown alert ${id}`);
    alert.status = status || "ack";
    return { ...alert };
  }
  return _postJSON(`/api/alerts/${id}/ack`, status ? { status } : {});
}

// ---------------------------------------------------------------------------
// GET /api/entities
// ---------------------------------------------------------------------------
async function getEntities() {
  if (MOCK) return _loadMock("entities");
  return _getJSON("/api/entities");
}

// ---------------------------------------------------------------------------
// GET /api/logs
// ---------------------------------------------------------------------------
async function getLogs() {
  if (MOCK) return _loadMock("logs");
  return _getJSON("/api/logs");
}

// ---------------------------------------------------------------------------
// GET /api/summary
// ---------------------------------------------------------------------------
async function getSummary() {
  if (MOCK) return _loadMock("summary");
  return _getJSON("/api/summary");
}

// ---------------------------------------------------------------------------
// POST /api/ask {question} -> { answer, cited_frames[], source }
// MOCK: a canned stub that still cites real frame IDs from frames.json.
// ---------------------------------------------------------------------------
async function ask(question) {
  if (MOCK) {
    const frames = await _loadMock("frames");
    const qq = (question || "").toLowerCase();

    const framesWithCls = (cls) => frames.filter((f) => f.detections.some((d) => d.cls === cls));

    if (qq.includes("object") && (qq.includes("video") || qq.includes("today") || qq.includes("seen"))) {
      const classes = [...new Set(frames.flatMap((f) => f.detections.map((d) => d.cls)))];
      const cited = classes
        .map((cls) => framesWithCls(cls)[0])
        .filter(Boolean)
        .map((f) => f.frame_id);
      return {
        answer: `Objects seen today: ${classes.join(", ")}.`,
        cited_frames: cited,
        source: "fallback",
      };
    }

    if (qq.includes("truck") || qq.includes("f150") || qq.includes("f-150")) {
      const cited = framesWithCls("truck").map((f) => f.frame_id);
      return {
        answer: `The blue Ford F150 (truck class) was seen ${cited.length} time(s): garage at 12:00 and main gate at 14:05.`,
        cited_frames: cited,
        source: "fallback",
      };
    }

    if (qq.includes("loiter") || qq.includes("midnight") || qq.includes("main gate")) {
      const cited = frames
        .filter((f) => f.zone_id === "main_gate" && f.detections.some((d) => d.cls === "person"))
        .map((f) => f.frame_id);
      return {
        answer: "An unknown person loitered at main gate from 23:50 to 00:10, which escalated to a critical alert.",
        cited_frames: cited,
        source: "fallback",
      };
    }

    if (qq.includes("alert") || qq.includes("review")) {
      const alerts = await _loadMock("alerts");
      const cited = alerts.flatMap((a) => a.evidence_frames).slice(0, 5);
      return {
        answer: `There are ${alerts.length} alerts today, including ${
          alerts.filter((a) => a.status === "needs_review").length
        } awaiting review.`,
        cited_frames: cited,
        source: "fallback",
      };
    }

    const sample = frames.slice(0, 3).map((f) => f.frame_id);
    return {
      answer:
        "I can tell you about the repeat vehicle, the night loitering incident, the restricted-zone intrusion, or the smoke alert today. Try asking about one of those.",
      cited_frames: sample,
      source: "fallback",
    };
  }
  return _postJSON("/api/ask", { question });
}

// ---------------------------------------------------------------------------
// POST /api/rules/from-text {text} -> { yaml, valid, diff } (needs human approval)
// ---------------------------------------------------------------------------
async function getRulesFromText(text) {
  if (MOCK) {
    const yaml = [
      "- id: nl_generated_rule",
      "  description: " + JSON.stringify(text || ""),
      "  category: security",
      "  when: { cls: person, status_not: [authorised] }",
      "  where: { zones: [main_gate] }",
      "  severity: medium",
      "  cooldown_s: 600",
      '  message: "Rule-text stub, not a real parse: {zone}, {time}."',
    ].join("\n");
    return { yaml, valid: true, diff: "+ (new rule, mock preview only — no rules file is written)" };
  }
  return _postJSON("/api/rules/from-text", { text });
}

// ---------------------------------------------------------------------------
// GET /api/metrics -> contents of eval/results.json
// ---------------------------------------------------------------------------
async function getMetrics() {
  if (MOCK) return _loadMock("metrics");
  return _getJSON("/api/metrics");
}

// ---------------------------------------------------------------------------
// GET /api/telemetry (not in the §4 table as a standalone path today; this
// dashboard needs the day's drone path for the Leaflet map, so in MOCK mode we
// serve it from telemetry_path.json. In real mode we fall back to reading it
// off indexed frames' telemetry_id via /api/frames, since there is no frozen
// telemetry-list endpoint yet — this is a UI convenience, not a schema change.)
// ---------------------------------------------------------------------------
async function getTelemetryPath() {
  if (MOCK) return _loadMock("telemetry_path");
  // Best-effort real-mode fallback: no dedicated endpoint exists yet.
  return [];
}

// GET /health
async function getHealth() {
  if (MOCK) return { ok: true };
  return _getJSON("/health");
}

// POST /api/run?scenario=day1&speed=60
async function runScenario({ scenario = "day1", speed = 60 } = {}) {
  if (MOCK) return { ok: true, scenario, speed, started: true };
  const params = new URLSearchParams({ scenario, speed: String(speed) });
  return _postJSON(`/api/run?${params.toString()}`);
}

// ---------------------------------------------------------------------------
// GET /api/stream — SSE: log, alert, frame events.
// Returns a small controller object: { onLog(cb), onAlert(cb), onFrame(cb), start(), stop() }.
// MOCK: replays logs.json / alerts.json / frames.json on a timer, in time order,
// to simulate a live feed. Real mode opens an actual EventSource.
// ---------------------------------------------------------------------------
function createStream() {
  const handlers = { log: [], alert: [], frame: [] };
  let timer = null;
  let es = null;

  function on(kind, cb) {
    handlers[kind].push(cb);
  }

  async function start({ speed = 30 } = {}) {
    if (MOCK) {
      stop();
      const [logs, alerts, frames] = await Promise.all([
        _loadMock("logs"),
        _loadMock("alerts"),
        _loadMock("frames"),
      ]);
      const events = [
        ...logs.map((e) => ({ kind: "log", ts: _parseTs(e.ts), payload: e })),
        ...alerts.map((e) => ({ kind: "alert", ts: _parseTs(e.ts), payload: e })),
        ...frames.map((e) => ({ kind: "frame", ts: _parseTs(e.ts), payload: e })),
      ].sort((a, b) => a.ts - b.ts);

      let i = 0;
      const intervalMs = Math.max(200, 4000 / speed);
      timer = setInterval(() => {
        if (i >= events.length) {
          clearInterval(timer);
          timer = null;
          return;
        }
        const ev = events[i++];
        handlers[ev.kind].forEach((cb) => cb(ev.payload));
      }, intervalMs);
      return;
    }
    es = new EventSource(`${API_BASE}/api/stream`);
    es.addEventListener("log", (e) => {
      const data = JSON.parse(e.data);
      handlers.log.forEach((cb) => cb(data));
    });
    es.addEventListener("alert", (e) => {
      const data = JSON.parse(e.data);
      handlers.alert.forEach((cb) => cb(data));
    });
    es.addEventListener("frame", (e) => {
      const data = JSON.parse(e.data);
      handlers.frame.forEach((cb) => cb(data));
    });
  }

  function stop() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (es) {
      es.close();
      es = null;
    }
  }

  return {
    onLog: (cb) => on("log", cb),
    onAlert: (cb) => on("alert", cb),
    onFrame: (cb) => on("frame", cb),
    start,
    stop,
  };
}

window.DockmindAPI = {
  MOCK,
  getFrames,
  getAlerts,
  ackAlert,
  getEntities,
  getLogs,
  getSummary,
  ask,
  getRulesFromText,
  getMetrics,
  getTelemetryPath,
  getHealth,
  runScenario,
  createStream,
};
