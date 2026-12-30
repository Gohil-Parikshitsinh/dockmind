// ui/api.js — single data-access layer for the dashboard.
//
// MOCK = true  -> every function reads ui/mock/*.json (fetch of a relative static file)
//                 and applies client-side filtering for the query params the real API
//                 would otherwise apply server-side.
// MOCK = false -> the SAME functions call the real endpoints from ARCHITECTURE.md §4.
//                 Flipping this flag (and nothing else) is meant to be enough once a
//                 real backend exists; no caller code should need to change.
//
// P5-3: MOCK is now false (a real backend exists). On top of that, a runtime
// health-check fallback (see "_isMockActive" below) pings /health once per
// page session; if that ping fails (backend down/unreachable), every
// function below falls back to acting as if MOCK were true, so the
// dashboard still shows something instead of a blank/broken page. This is
// the "automatic fallback to mock files" required by the Phase 5 brief.
//
// Owned by sde-fullstack (Phase 5 — wiring the dashboard to the real API).
const MOCK = false;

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

// ---------------------------------------------------------------------------
// Graceful variants for endpoints that are known/expected to still be bare
// 501 stubs on the real backend today (Phase 4 modules / eval results not
// built yet, and P5-2's live replay). Per the Phase 5 brief: "treat every
// API response as potentially a 501/error — the UI must degrade gracefully
// (show a friendly 'not available yet' message), never show a raw
// crash/blank panel." These never throw: on any non-ok response or network
// error they resolve to `{ ...fallback, unavailable: true, detail }` instead
// of rejecting, so callers (and Promise.all in app.js's init()) never crash.
// ---------------------------------------------------------------------------
async function _getJSONGraceful(path, fallback) {
  try {
    const res = await fetch(`${API_BASE}${path}`);
    if (!res.ok) {
      const detail = await _safeDetail(res);
      return { ...fallback, unavailable: true, detail };
    }
    return await res.json();
  } catch (e) {
    return { ...fallback, unavailable: true, detail: e.message };
  }
}

async function _postJSONGraceful(path, body, fallback) {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    if (!res.ok) {
      const detail = await _safeDetail(res);
      return { ...fallback, unavailable: true, detail };
    }
    return await res.json();
  } catch (e) {
    return { ...fallback, unavailable: true, detail: e.message };
  }
}

async function _safeDetail(res) {
  try {
    const j = await res.json();
    if (j && j.detail) return j.detail;
  } catch (_) {
    /* body wasn't JSON (or empty) — fall through to the generic message */
  }
  return `HTTP ${res.status}`;
}

function _parseTs(ts) {
  return new Date(ts).getTime();
}

// ---------------------------------------------------------------------------
// Runtime mock fallback: ping /health once per page load; if it fails, every
// function below behaves as though MOCK were true for the rest of the
// session (the mock/*.json files become the de-facto data source). The
// health check itself never throws — any failure (network error, non-2xx)
// is treated as "backend unreachable".
// ---------------------------------------------------------------------------
let _liveReachable = null; // null = not checked yet; true/false after the first check
let _healthCheckPromise = null;

async function _checkBackendOnce() {
  if (MOCK) {
    _liveReachable = false;
    return false;
  }
  if (_healthCheckPromise) return _healthCheckPromise;
  _healthCheckPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/health`);
      _liveReachable = res.ok;
    } catch (e) {
      _liveReachable = false;
    }
    return _liveReachable;
  })();
  return _healthCheckPromise;
}

// Every exported function calls this first. Returns true if the function
// should take the MOCK/*.json path: either MOCK is hardcoded true, or the
// one-time /health ping failed.
async function _isMockActive() {
  await _checkBackendOnce();
  return MOCK || _liveReachable === false;
}

// ---------------------------------------------------------------------------
// GET /api/frames?start=&end=&object=&zone=&q=
// ---------------------------------------------------------------------------
async function getFrames({ start, end, object, zone, q } = {}) {
  if (await _isMockActive()) {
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
  if (await _isMockActive()) {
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
// Plain acknowledge only (status -> "ack"). The Review queue's Confirm/
// Dismiss actions use the dedicated `setAlertStatus()` below instead (the
// approved `/api/alerts/{id}/status` addition), per the Phase 5 brief.
// ---------------------------------------------------------------------------
async function ackAlert(id, { status } = {}) {
  if (await _isMockActive()) {
    const alerts = await _loadMock("alerts");
    const alert = alerts.find((a) => a.alert_id === id);
    if (!alert) throw new Error(`unknown alert ${id}`);
    alert.status = status || "ack";
    return { ...alert };
  }
  return _postJSON(`/api/alerts/${id}/ack`, status ? { status } : {});
}

// ---------------------------------------------------------------------------
// POST /api/alerts/{id}/status {"status": "open"|"false_positive"|"ack"|"resolved"}
// Approved Phase 5 addition (ARCHITECTURE.md §4 / phases/PHASE_5...md P5-1).
// Backs the Review queue: Confirm -> "open", Dismiss -> "false_positive".
// ---------------------------------------------------------------------------
async function setAlertStatus(id, status) {
  if (await _isMockActive()) {
    const alerts = await _loadMock("alerts");
    const alert = alerts.find((a) => a.alert_id === id);
    if (!alert) throw new Error(`unknown alert ${id}`);
    alert.status = status;
    return { ...alert };
  }
  return _postJSON(`/api/alerts/${id}/status`, { status });
}

// ---------------------------------------------------------------------------
// GET /api/entities
// ---------------------------------------------------------------------------
async function getEntities() {
  if (await _isMockActive()) return _loadMock("entities");
  return _getJSON("/api/entities");
}

// ---------------------------------------------------------------------------
// GET /api/logs
// ---------------------------------------------------------------------------
async function getLogs() {
  if (await _isMockActive()) return _loadMock("logs");
  return _getJSON("/api/logs");
}

// ---------------------------------------------------------------------------
// GET /api/summary -> { text, source: "live"|"cached"|"fallback" }
// The AI-source badge in the header reads whatever `source` the real
// endpoint returns as-is (today that's always "fallback" until P4-3 lands;
// this needs no UI change when it starts returning "live"/"cached").
// ---------------------------------------------------------------------------
async function getSummary() {
  if (await _isMockActive()) return _loadMock("summary");
  return _getJSON("/api/summary");
}

// ---------------------------------------------------------------------------
// POST /api/ask {question} -> { answer, cited_frames[], source }
// MOCK: a canned stub that still cites real frame IDs from frames.json.
// REAL: graceful — `agent/qa.py` (P4-4) is not built yet, so the real
// endpoint currently returns a bare 501; this resolves to a friendly
// "not available yet" answer (source "fallback") instead of throwing, so
// Ask-the-agent degrades gracefully rather than crashing the chat panel.
// ---------------------------------------------------------------------------
async function ask(question) {
  if (await _isMockActive()) {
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
  return _postJSONGraceful(
    "/api/ask",
    { question },
    {
      answer: "Ask-the-agent isn't available yet (the Q&A module, P4-4, hasn't been built).",
      cited_frames: [],
      source: "fallback",
    }
  );
}

// ---------------------------------------------------------------------------
// POST /api/rules/from-text {text} -> { yaml, valid, diff } (needs human approval)
// REAL: graceful — `agent/nl_rules.py` (P4-6) is not built yet, so the real
// endpoint currently returns a bare 501; resolves to a friendly placeholder
// instead of throwing.
// ---------------------------------------------------------------------------
async function getRulesFromText(text) {
  if (await _isMockActive()) {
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
  return _postJSONGraceful(
    "/api/rules/from-text",
    { text },
    {
      yaml: "",
      valid: false,
      diff: "Rule drafting isn't available yet (the NL→rules module, P4-6, hasn't been built).",
    }
  );
}

// ---------------------------------------------------------------------------
// GET /api/metrics -> contents of eval/results.json
// REAL: graceful — `eval/results.json` doesn't exist yet, so the real
// endpoint currently returns a bare 501; resolves to `{ unavailable: true }`
// instead of throwing, so app.js's init() Promise.all never rejects over
// this one still-missing panel.
// ---------------------------------------------------------------------------
async function getMetrics() {
  if (await _isMockActive()) return _loadMock("metrics");
  return _getJSONGraceful("/api/metrics", {});
}

// ---------------------------------------------------------------------------
// GET /api/telemetry?start=&end= — G-8, approved backend exception (see
// docs/ui_glass/TRACKER.md). MOCK mode still serves telemetry_path.json
// unchanged (never touched by this change). Real mode now calls the real,
// read-only `GET /api/telemetry` route added to `api/routes.py` for this
// round, which returns `TelemetryPoint[]` ordered by `ts` — this is what
// drives the Drone Status panel (battery/altitude/heading/zone/mode) and the
// map's dashed drone path + live marker once a live/real backend has
// telemetry rows. Hand-rolled (not `_getJSONGraceful`) because that helper's
// `{...fallback}` object-spread would turn an array fallback into a plain
// object on failure (breaking every `.map()`/array call site here) — on any
// non-ok response, network error, or a response that isn't actually a JSON
// array, this resolves to a real `[]` instead, so the Map/Drone-status panels
// degrade to their existing "not available" empty states exactly as before.
// ---------------------------------------------------------------------------
async function getTelemetryPath({ start, end } = {}) {
  if (await _isMockActive()) return _loadMock("telemetry_path");
  const params = new URLSearchParams();
  if (start) params.set("start", start);
  if (end) params.set("end", end);
  try {
    const res = await fetch(`${API_BASE}/api/telemetry?${params.toString()}`);
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : [];
  } catch (e) {
    return [];
  }
}

// GET /health
async function getHealth() {
  if (MOCK) return { ok: true };
  try {
    return await _getJSON("/health");
  } catch (e) {
    return { ok: false };
  }
}

// POST /api/run?scenario=day1&speed=60
// REAL: graceful — P5-2 (live replay + SSE) isn't built yet, so the real
// endpoint currently returns a bare 501; resolves to a friendly status
// object instead of throwing, so the "Replay day" button degrades
// gracefully rather than crashing the page.
async function runScenario({ scenario = "day1", speed = 60 } = {}) {
  if (await _isMockActive()) return { ok: true, scenario, speed, started: true };
  const params = new URLSearchParams({ scenario, speed: String(speed) });
  return _postJSONGraceful(`/api/run?${params.toString()}`, {}, { ok: false, started: false });
}

// ---------------------------------------------------------------------------
// GET /api/stream — SSE: log, alert, frame events.
// Returns a small controller object: { onLog(cb), onAlert(cb), onFrame(cb), start(), stop() }.
// MOCK: replays logs.json / alerts.json / frames.json on a timer, in time order,
// to simulate a live feed. Real mode opens an actual EventSource.
// REAL: P5-2 isn't built yet, so `/api/stream` currently 501s immediately.
// A plain EventSource would otherwise retry forever (browser default
// behaviour) and spam the console; `onerror` here closes the connection
// after the first failure instead, so there's no reconnect loop — the live
// feed panel just stays empty (already handled gracefully by the template's
// "No live alerts." empty state) rather than erroring.
// ---------------------------------------------------------------------------
function createStream() {
  const handlers = { log: [], alert: [], frame: [] };
  let timer = null;
  let es = null;

  function on(kind, cb) {
    handlers[kind].push(cb);
  }

  async function start({ speed = 30 } = {}) {
    if (await _isMockActive()) {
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
    stop();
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
    es.onerror = () => {
      // /api/stream isn't built yet (P5-2) -> 501 -> immediate error.
      // Close rather than let the browser retry forever.
      stop();
    };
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
  setAlertStatus,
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
