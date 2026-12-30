// ui/app.js — Glass UI wiring (Alpine.js component). Branch ui-glass / task G-3.
// All data access goes through window.DockmindAPI (ui/api.js) — nothing here calls
// fetch() directly, so flipping api.js's MOCK flag is the only change needed to
// point this UI at a real backend. This file replaces the previous console-style
// app.js; it keeps every call ui/api.js already exposes, just wires it into the
// new glass/map/rail/timeline shell instead of a tabbed console layout.

const ZONE_DISPLAY = {
  main_gate: "main gate",
  garage: "garage",
  parking: "parking lot",
  loading_dock: "loading dock",
  perimeter_east: "east fence",
  warehouse: "warehouse",
  storage: "storage area",
  dock: "drone dock",
};

// Every ts this app reads (Alert/Frame/TelemetryPoint/LogLine) is an ISO-8601
// string with its own fixed UTC offset (the demo scenario is authored and
// server-rendered — e.g. an Alert.message's own "...03:00." — in that one
// fixed offset). `Date#toLocaleTimeString`/`setHours` etc. instead read the
// *browser's* local timezone, which silently disagrees with that offset
// whenever the viewer isn't in it (e.g. this sandboxed screenshot/test
// environment defaults to UTC) — found while building G-11, where it was
// corrupting the timeline's own hour-of-day math (every chip clamped to the
// lane's far edge, stacked into many extra rows) because `timelineWindow`'s
// "06:00" boundary was computed in the wrong timezone entirely. Both fmtTime
// (every HH:MM label in the app) and timelineWindow below read the offset
// embedded in the timestamp string itself instead, so displayed/derived
// times are stable and correct regardless of the viewer's own timezone.
function _isoOffsetMinutes(ts) {
  if (typeof ts !== "string") return 0;
  if (/Z$/.test(ts)) return 0;
  const m = /([+-])(\d{2}):?(\d{2})$/.exec(ts);
  if (!m) return 0;
  const sign = m[1] === "-" ? -1 : 1;
  return sign * (parseInt(m[2], 10) * 60 + parseInt(m[3], 10));
}

function fmtTime(ts) {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts);
  const local = new Date(d.getTime() + _isoOffsetMinutes(ts) * 60000);
  const hh = String(local.getUTCHours()).padStart(2, "0");
  const mm = String(local.getUTCMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

function fmtZone(zoneId) {
  if (!zoneId) return "\u2014";
  return ZONE_DISPLAY[zoneId] || zoneId;
}

function fmtElapsed(ts) {
  const ms = Date.now() - new Date(ts).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "0 min";
  const mins = Math.floor(ms / 60000);
  if (mins < 60) return `${mins} min`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return `${hrs} h ${rem} min`;
}

// Drone silhouette + detection beam + mode ring + battery arc, drawn in code
// (DESIGN_SPEC.md §4.7). Returns an HTML string for a Leaflet divIcon — no
// stock art, no emoji; every visual trait maps to a real TelemetryPoint field.
function droneMarkerHtml(point) {
  const heading = point ? point.heading_deg : 0;
  const mode = point ? point.mode : "patrol";
  const battery = point ? point.battery_pct : 100;
  const altM = point ? Math.round(point.alt_m) : 0;

  const modeColor =
    { patrol: "rgba(236,237,232,0.6)", investigate: "#FF7A3D", return_to_dock: "#F2B33D", docked: "#A3A79C" }[mode] ||
    "rgba(236,237,232,0.6)";
  const battColor = battery < 20 ? "#FF5A4E" : battery < 50 ? "#F2B33D" : "#5BD18B";
  const beamHidden = mode === "docked";
  const pulseClass = mode === "investigate" ? "pulse-once" : "";

  const r = 20;
  const circ = 2 * Math.PI * r;
  const arcMax = circ * 0.75; // 270 degrees
  const arcLen = arcMax * Math.max(0, Math.min(1, battery / 100));

  const beam = beamHidden
    ? ""
    : `<path d="M24,24 L12.17,1.68 A28,28 0 0,1 35.83,1.68 Z" fill="url(#beamGrad)" transform="translate(0,22.32)"></path>`;

  return `
    <div style="position:relative;width:48px;height:48px;">
      <svg viewBox="0 0 48 48" width="48" height="48" aria-hidden="true" style="overflow:visible;">
        <defs>
          <linearGradient id="beamGrad" x1="0.5" y1="1" x2="0.5" y2="0">
            <stop offset="0%" stop-color="rgba(255,122,61,0.35)"></stop>
            <stop offset="100%" stop-color="rgba(255,122,61,0)"></stop>
          </linearGradient>
        </defs>
        <g transform="rotate(${heading} 24 24)">
          ${beam}
          <circle cx="24" cy="24" r="${r}" fill="none" stroke="${modeColor}" stroke-width="1.5" class="${pulseClass}"></circle>
          <circle cx="24" cy="24" r="${r - 4}" fill="none" stroke="${battColor}" stroke-width="2"
            stroke-dasharray="${arcLen.toFixed(1)} ${circ.toFixed(1)}" stroke-linecap="round"
            transform="rotate(-225 24 24)"></circle>
          <rect x="21" y="21" width="6" height="6" rx="1.5" fill="#ECEDE8"></rect>
          <line x1="24" y1="24" x2="13" y2="13" stroke="#ECEDE8" stroke-width="1.5"></line>
          <line x1="24" y1="24" x2="35" y2="13" stroke="#ECEDE8" stroke-width="1.5"></line>
          <line x1="24" y1="24" x2="13" y2="35" stroke="#ECEDE8" stroke-width="1.5"></line>
          <line x1="24" y1="24" x2="35" y2="35" stroke="#ECEDE8" stroke-width="1.5"></line>
          <circle cx="13" cy="13" r="3" fill="none" stroke="#ECEDE8" stroke-width="1.5"></circle>
          <circle cx="35" cy="13" r="3" fill="none" stroke="#ECEDE8" stroke-width="1.5"></circle>
          <circle cx="13" cy="35" r="3" fill="none" stroke="#ECEDE8" stroke-width="1.5"></circle>
          <circle cx="35" cy="35" r="3" fill="none" stroke="#ECEDE8" stroke-width="1.5"></circle>
        </g>
      </svg>
      <div class="mono" style="position:absolute;left:50px;top:28px;font-size:11px;background:rgba(16,18,16,0.78);
        border:1px solid rgba(255,255,255,0.08);border-radius:4px;padding:2px 6px;color:#ECEDE8;white-space:nowrap;">
        D-01 &middot; ${altM} m
      </div>
    </div>`;
}

function diamondMarkerHtml() {
  return `<div class="diamond-enter" style="width:14px;height:14px;background:#FF5A4E;
    transform:rotate(45deg);border:1px solid rgba(0,0,0,0.5);box-shadow:0 0 0 2px rgba(0,0,0,0.25);"></div>`;
}

// Static zone centroids (lat/lon), keyed by zone_id — the same geometry
// source the mock-data fallback's telemetry_path.json already carries one
// point per zone for. shared/site.yaml defines the zones themselves but
// deliberately carries no lat/lon (display names + kind/restricted only,
// per SCHEMA.md); this is that same set of 8 zone_ids paired with the one
// real lat/lon reading mock/telemetry_path.json has for each of them, so
// zone markers / severity diamonds / entity dots can be plotted from a
// live Alert/Entity's bare `zone_id` whether or not *this session's* drone
// actually has any telemetry (ui/api.js's getTelemetryPath() returns `[]`
// in real/live mode today — see its doc comment — which must never mean
// "the map has nothing to show").
const ZONE_CENTROIDS = {
  dock: { lat: 12.9716, lon: 77.5946 },
  perimeter_east: { lat: 12.9716, lon: 77.5953 },
  main_gate: { lat: 12.9718, lon: 77.5944 },
  parking: { lat: 12.9713, lon: 77.5945 },
  loading_dock: { lat: 12.9717, lon: 77.595 },
  garage: { lat: 12.9715, lon: 77.5948 },
  storage: { lat: 12.9711, lon: 77.5947 },
  warehouse: { lat: 12.9712, lon: 77.595 },
};

const ENTITY_DOT = {
  authorised: "#5BD18B",
  known: "#6FB7E0",
  unknown: "#F2B33D",
  watchlist: "#FF5A4E",
};

// Leading glyph by entity class (DESIGN_SPEC.md §4.5) — inline SVG, 12px,
// never emoji. Keyed off a closed ObjectClass enum, never raw text, so
// x-html-ing this computed string is safe.
function entityGlyphSvg(cls) {
  const common = 'width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false"';
  if (cls === "car" || cls === "truck" || cls === "van") {
    return `<svg ${common}><rect x="2" y="2" width="8" height="8" fill="#A3A79C" transform="rotate(45 6 6)"></rect></svg>`;
  }
  if (cls === "person") {
    return `<svg ${common}><circle cx="6" cy="6" r="4" fill="#A3A79C"></circle></svg>`;
  }
  if (cls === "animal" || cls === "bicycle" || cls === "motorcycle") {
    return `<svg ${common}><polygon points="6,2 10,10 2,10" fill="#A3A79C"></polygon></svg>`;
  }
  if (cls === "fire" || cls === "smoke") {
    return `<svg ${common}><path d="M6 1 C4 4 8 5 6 8 C9 7 9 11 6 11 C2 11 2 7 4 5 C5 4 5 2 6 1 Z" fill="#A3A79C"></path></svg>`;
  }
  return `<svg ${common}><circle cx="6" cy="6" r="4" fill="none" stroke="#A3A79C" stroke-width="1.2" stroke-dasharray="2 2"></circle></svg>`;
}

function dockmindApp() {
  return {
    // ---- core data ----
    siteName: "Demo Property",
    summary: { text: "", source: "cached" },
    frames: [],
    alerts: [],
    entities: [],
    logs: [],
    metrics: null,
    telemetryPath: [],

    // ---- app chrome state ----
    loading: true,
    apiUnreachable: false,
    activeTab: "map", // map | alerts | entities | frames | metrics | logs
    clockText: "",
    liveAnnouncement: "",
    _pulseFlag: false, // one-shot pulse on the "needs attention" count when a new critical alert arrives
    menuOpen: false, // header ☰ dropdown, < 1024 (G-4)
    layersMenuOpen: false, // mobile map-toolbar "Layers" menu, < 768 (G-4)
    logFilter: "key", // event log toggle (G-13): "key" (default) | "all"
    _autoSelectedOnLoad: false, // G-10: auto-select the top P1 only once, on initial load

    // ---- responsive chrome (G-4: tablet/phone/landscape-phone layouts) ----
    leftDrawerOpen: false, // 768-1279: left-rail slide-over, opened by the icon rail
    rightDrawerOpen: false, // 768-1023: right-rail drawer, opened by a selection
    sheetTab: "alerts", // phone bottom sheet: alerts | ask | entities | timeline
    sheetSnap: "half", // phone bottom sheet snap point: peek | half | full
    mobileDetailOpen: false, // phone sheet "second level": showing selectedAlert/selectedEntity in place of the list
    _sheetDragStartY: null,
    _sheetDragStartPx: null,
    _sheetDragCurrentPx: null,
    _sheetDragMoved: false,
    _liveSheetHeightPx: null,

    // ---- selection (drives the right rail) ----
    selection: { kind: null, id: null }, // kind: 'alert' | 'entity'

    // ---- map ----
    map: null,
    layers: { zones: null, path: null, alerts: null, entities: null },
    mapToggles: { zones: true, path: true, alerts: true, entities: true },
    droneMarker: null,
    telemetryIdx: 0,
    telemetryTimer: null,

    // ---- in-flight / per-action state ----
    inFlight: {}, // key -> bool, e.g. "ack:A-0001"
    dispatched: {}, // alert_id -> true once dispatched (until next status change)

    // ---- toasts ----
    toasts: [],
    _toastSeq: 0,

    // ---- frame search (Frames tab) ----
    search: { start: "", end: "", object: "", zone: "", q: "" },
    searching: false,
    highlightedFrame: null,

    // ---- ask the agent ----
    chatInput: "",
    chatLog: [], // {role:'user'|'agent', text, cited, source}
    asking: false,

    // ---- draft a rule (reachable from the Alerts screen) ----
    ruleText: "",
    ruleDraft: null,
    drafting: false,

    // ---- replay / live stream ----
    stream: null,
    replayActive: false,
    replaySpeed: 1800,

    charts: { severity: null, ablation: null },

    // -------------------------------------------------------------
    // computed
    // -------------------------------------------------------------
    get zoneOptions() {
      return Object.entries(ZONE_DISPLAY);
    },
    get objectOptions() {
      return [...new Set(this.frames.flatMap((f) => f.detections.map((d) => d.cls)))].sort();
    },
    get dronePoint() {
      return this.telemetryPath[this.telemetryIdx] || null;
    },
    get needsAttentionP1() {
      const rank = (s) => (s === "critical" ? 0 : 1);
      return this.alerts
        .filter((a) => (a.severity === "critical" || a.severity === "high") && a.status === "open")
        .slice()
        .sort((a, b) => rank(a.severity) - rank(b.severity) || new Date(b.ts) - new Date(a.ts));
    },
    get needsAttentionP2() {
      return this.alerts
        .filter((a) => a.status === "needs_review")
        .slice()
        .sort((a, b) => new Date(b.ts) - new Date(a.ts));
    },
    get needsAttentionCount() {
      return this.needsAttentionP1.length + this.needsAttentionP2.length;
    },
    get allAlertsSorted() {
      return this.alerts.slice().sort((a, b) => new Date(b.ts) - new Date(a.ts));
    },
    // G-12: Tracked Entities list (rail preview, full Entities screen, phone
    // sheet Entities tab all read this one getter) shows only person +
    // vehicle classes — fire/smoke/animal/unknown are excluded entirely here
    // (they still surface as hazards via the Needs-attention alerts list,
    // unrelated to this getter). Sorted by visit_count desc, then last_seen
    // desc, so a repeat visitor (e.g. "Blue Ford F150", ×2) sorts first.
    get entitiesSorted() {
      const TRACKED_CLASSES = new Set(["person", "car", "truck", "van", "motorcycle", "bicycle"]);
      return this.entities
        .filter((e) => TRACKED_CLASSES.has(e.cls))
        .slice()
        .sort((a, b) => b.visit_count - a.visit_count || new Date(b.last_seen) - new Date(a.last_seen));
    },
    // -------------------------------------------------------------
    // G-13: Event log filter — "Key events" (default) vs "All".
    // "All" is today's existing, unfiltered behaviour (every LogLine `GET
    // /api/logs` returned). "Key events" is a UI-only merge/filter over data
    // already on the page (no new endpoint, no invented field):
    //   - entity *first*-sighting lines only: `core/logger.py` already only
    //     ever writes one LogLine per new-entity-or-new-visit boundary (never
    //     one per frame), so the earliest log line per entity_id in `logs` IS
    //     that entity's first sighting of the day; later lines for the same
    //     entity_id are revisits and are dropped here.
    //   - alert-derived lines: one per `Alert`, reusing the LogLine shape
    //     (ts/frame_id/message) the event-log row template already expects,
    //     sourced from the alert's own ts/evidence_frames[0]/message — never
    //     a new field, never persisted, display-only.
    // -------------------------------------------------------------
    get entityFirstSightingLogs() {
      const seen = new Set();
      const out = [];
      const ordered = this.logs.slice().sort((a, b) => new Date(a.ts) - new Date(b.ts));
      for (const log of ordered) {
        if (log.entity_id) {
          if (seen.has(log.entity_id)) continue;
          seen.add(log.entity_id);
        }
        out.push(log);
      }
      return out;
    },
    get alertDerivedLogLines() {
      return this.alerts.map((a) => ({
        ts: a.ts,
        frame_id: (a.evidence_frames && a.evidence_frames[0]) || "",
        entity_id: a.entity_id || null,
        message: a.message,
      }));
    },
    get keyEventLogs() {
      return [...this.entityFirstSightingLogs, ...this.alertDerivedLogLines].sort(
        (a, b) => new Date(a.ts) - new Date(b.ts)
      );
    },
    get displayLogs() {
      return this.logFilter === "all" ? this.logs : this.keyEventLogs;
    },
    // Severity diamonds: one per open/needs_review alert with a zone, per
    // DESIGN_SPEC.md round-2 review — independent of telemetry (zonePoint()
    // below falls back to the static ZONE_CENTROIDS so this never depends on
    // the drone actually having a telemetry reading today).
    get mapAlerts() {
      return this.alerts.filter((a) => (a.status === "open" || a.status === "needs_review") && a.zone_id);
    },
    get selectedAlert() {
      if (this.selection.kind !== "alert") return null;
      return this.alerts.find((a) => a.alert_id === this.selection.id) || null;
    },
    get selectedEntity() {
      if (this.selection.kind !== "entity") return null;
      return this.entities.find((e) => e.entity_id === this.selection.id) || null;
    },
    get filteredFrames() {
      let fr = this.frames;
      if (this.search.zone) fr = fr.filter((f) => f.zone_id === this.search.zone);
      if (this.search.object) fr = fr.filter((f) => f.detections.some((d) => d.cls === this.search.object));
      if (this.search.q) {
        const needle = this.search.q.toLowerCase();
        fr = fr.filter((f) => f.description.toLowerCase().includes(needle));
      }
      if (this.search.start) fr = fr.filter((f) => new Date(f.ts) >= new Date(this.search.start));
      if (this.search.end) fr = fr.filter((f) => new Date(f.ts) <= new Date(this.search.end));
      return fr.slice().sort((a, b) => new Date(a.ts) - new Date(b.ts));
    },
    // G-11: fixed 24h window anchored to 06:00 on the data's own day (not a
    // dynamic min/max of whatever timestamps happen to be loaded) — round-hour
    // ticks at 06:00/12:00/18:00/00:00/06:00 only make sense against a window
    // that actually starts and ends on the hour. The anchor day is whichever
    // calendar day the earliest loaded timestamp (alert/frame/telemetry) falls
    // on; if that timestamp is before that day's 06:00 (e.g. a 02:10 alert),
    // the window is the *previous* day's 06:00 through this day's 06:00, so a
    // night-patrol scenario's small-hours events still land inside it.
    get timelineWindow() {
      const rawTs = [...this.alerts.map((a) => a.ts), ...this.frames.map((f) => f.ts), ...this.telemetryPath.map((p) => p.ts)];
      const DAY_MS = 86400000;
      const SIX_AM_MS = 6 * 3600000;
      let anchorMs = Date.now();
      let offsetMs = _isoOffsetMinutes(new Date().toISOString()) * 60000; // 0 (UTC) if no data loaded yet
      let minMs = Infinity;
      for (const raw of rawTs) {
        const ms = new Date(raw).getTime();
        if (Number.isFinite(ms) && ms < minMs) {
          minMs = ms;
          anchorMs = ms;
          offsetMs = _isoOffsetMinutes(raw) * 60000;
        }
      }
      // Do the "which 06:00 boundary" arithmetic entirely in the data's own
      // fixed offset (never the browser's local timezone — see fmtTime's doc
      // comment above): shift the anchor instant into that offset's clock
      // reading, find the most recent 06:00-of-day in that reading, then
      // shift back to a real UTC instant for `start`.
      const localAnchor = anchorMs + offsetMs;
      const localDayStart = Math.floor((localAnchor - SIX_AM_MS) / DAY_MS) * DAY_MS + SIX_AM_MS;
      const start = localDayStart - offsetMs;
      const end = start + DAY_MS;
      return { start, end };
    },
    // Round-hour ticks at a fixed day window (G-11): 06:00/12:00/18:00/00:00/
    // 06:00, evenly spaced over the 24h `timelineWindow` above — the labels
    // are the literal clock hours, not derived from whatever data happens to
    // be loaded, so they never read e.g. "06:17".
    get timelineTicks() {
      return [
        { pct: 0, label: "06:00" },
        { pct: 25, label: "12:00" },
        { pct: 50, label: "18:00" },
        { pct: 75, label: "00:00" },
        { pct: 100, label: "06:00" },
      ];
    },
    // Keeps a tick's own label from clipping at the lane's left/right edge
    // (the same "never clip" principle G-11 requires for chips): the first
    // tick (0%) anchors its left edge to the track's left edge instead of
    // centering on it, the last tick (100%) anchors its right edge to the
    // track's right edge, and every tick in between stays centered.
    tickStyle(tick) {
      const align = tick.pct === 0 ? "translateX(0)" : tick.pct === 100 ? "translateX(-100%)" : "translateX(-50%)";
      return `font-size:10px; transform:${align}; left:${tick.pct}%;`;
    },

    fmtTime,
    fmtZone,
    fmtElapsed,
    entityGlyphSvg,

    // -------------------------------------------------------------
    // init
    // -------------------------------------------------------------
    async init() {
      const api = window.DockmindAPI;
      this.loading = true;

      const health = await api.getHealth().catch(() => ({ ok: false }));
      this.apiUnreachable = !health || health.ok !== true;

      try {
        const [summary, frames, alerts, entities, logs, metrics, telemetryPath] = await Promise.all([
          api.getSummary(),
          api.getFrames(),
          api.getAlerts(),
          api.getEntities(),
          api.getLogs(),
          api.getMetrics(),
          api.getTelemetryPath(),
        ]);
        this.summary = summary;
        this.frames = frames;
        this.alerts = alerts;
        this.entities = entities;
        this.logs = logs;
        this.metrics = metrics;
        this.telemetryPath = telemetryPath;
      } catch (e) {
        console.error("dockmindApp.init: failed to load initial data:", e);
      }
      this.loading = false;

      // G-10: auto-select the top open P1 (critical before high, newest
      // first — same ordering as needsAttentionP1) on initial load only, so
      // the detail panel shows its full detail immediately instead of
      // "Select an alert to see details". `_autoSelectedOnLoad` makes this a
      // one-time thing even if init() runs again later (retryHealth() calls
      // init() after recovering from an unreachable backend) — and it never
      // overrides a selection the operator already made by then. Sets
      // `selection` directly rather than calling `selectAlert()`, so it does
      // not also force-open a tablet/phone drawer or sheet on a plain page
      // load — the operator can still click any alert/entity afterward to
      // change the selection normally, same as any other click.
      if (!this._autoSelectedOnLoad) {
        this._autoSelectedOnLoad = true;
        if (this.selection.kind === null) {
          const topP1 = this.needsAttentionP1[0];
          if (topP1) this.selection = { kind: "alert", id: topP1.alert_id };
        }
      }

      this.$nextTick(() => {
        this.initMap();
        this.scrollTabletLanesIntoView();
        this.refreshLaneVScrollThumbs();
      });

      // The Metrics tab's canvases sit inside an `x-show="activeTab !==
      // 'map'"` container, so they are `display:none` (zero-size) at init
      // time (default tab is 'map'). Chart.js bakes in whatever size a
      // canvas has *when the chart is created* and does not reliably
      // recover from being created at 0x0, so charts are (re)created only
      // once the Metrics tab is actually visible, not eagerly at load.
      this.$watch("activeTab", (tab) => {
        if (tab === "metrics") this.$nextTick(() => this.renderMetricsChart());
      });

      this._clockTimer = setInterval(() => {
        this.clockText = new Date().toLocaleTimeString("en-GB", { hour12: false });
      }, 1000);
      this.clockText = new Date().toLocaleTimeString("en-GB", { hour12: false });

      if (this.telemetryPath.length > 1) {
        this.telemetryTimer = setInterval(() => {
          this.telemetryIdx = (this.telemetryIdx + 1) % this.telemetryPath.length;
          this.updateDroneMarker();
        }, 2000);
      }

      window.addEventListener("resize", () => {
        if (this.map) this.map.invalidateSize();
        // Round-3 review item 1a: re-run the tablet lane scroll-into-view
        // fix on resize into/within 768-1023 — e.g. rotating a tablet or
        // resizing a window across the breakpoint — since the function
        // itself is a no-op outside that range.
        this.scrollTabletLanesIntoView();
        this.refreshLaneVScrollThumbs();
      });
      window.addEventListener("orientationchange", () => this._invalidateMapSizeSoon());

      // map.invalidateSize() whenever a drawer/sheet opens, closes or changes
      // snap point — each of these resizes the map's own box (or covers part
      // of it), per roles/FRONTEND_DEV.md's responsive requirements.
      this.$watch("leftDrawerOpen", () => this._invalidateMapSizeSoon());
      this.$watch("rightDrawerOpen", () => this._invalidateMapSizeSoon());
      this.$watch("sheetSnap", () => this._invalidateMapSizeSoon());
      this.$watch("mobileDetailOpen", () => this._invalidateMapSizeSoon());

      // Live feed (simulated SSE replay in MOCK mode; real EventSource once
      // P5-2 is live). Preserves the existing app's auto-start behaviour.
      this.stream = api.createStream();
      this.stream.onLog((log) => {
        this.logs = [log, ...this.logs].slice(0, 200);
      });
      this.stream.onAlert((alert) => {
        const existingIdx = this.alerts.findIndex((a) => a.alert_id === alert.alert_id);
        const isNew = existingIdx === -1;
        if (isNew) this.alerts = [alert, ...this.alerts];
        else this.alerts.splice(existingIdx, 1, alert);
        if (isNew && alert.severity === "critical") {
          this.liveAnnouncement = `New critical alert: ${alert.message}`;
          this.pulseCritical();
        }
      });
      this.stream.onFrame((frame) => {
        const idx = this.frames.findIndex((f) => f.frame_id === frame.frame_id);
        if (idx === -1) this.frames = [...this.frames, frame];
        else this.frames.splice(idx, 1, frame);
      });
      this.stream.start({ speed: 120 });
    },

    async retryHealth() {
      const api = window.DockmindAPI;
      const health = await api.getHealth().catch(() => ({ ok: false }));
      this.apiUnreachable = !health || health.ok !== true;
      if (!this.apiUnreachable) await this.init();
    },

    pulseCritical() {
      this._pulseFlag = true;
      this.$nextTick(() => {
        setTimeout(() => {
          this._pulseFlag = false;
        }, 1200);
      });
    },

    // -------------------------------------------------------------
    // responsive breakpoint helpers (G-4). Read at the moment of a discrete
    // action (click/tap), not watched continuously — a mid-session resize
    // changing which surface (drawer vs. sheet) a later selection opens is
    // an acceptable approximation; nothing about reachability depends on it.
    // -------------------------------------------------------------
    isPhoneWidth() {
      // Landscape phone (e.g. 844x390, spec §3.6) is width->tablet-range but
      // height-short; it reuses the phone sheet (CSS-repositioned into a
      // side panel), so it counts as "phone" here too.
      return window.innerWidth < 768 || window.innerHeight <= 500;
    },
    isTabletWidth() {
      return !this.isPhoneWidth() && window.innerWidth < 1024;
    },
    _invalidateMapSizeSoon() {
      this.$nextTick(() => {
        if (this.map) this.map.invalidateSize();
        setTimeout(() => {
          if (this.map) this.map.invalidateSize();
        }, 260); // after the 220ms drawer/sheet transition settles
      });
    },

    // -------------------------------------------------------------
    // selection / navigation
    // -------------------------------------------------------------
    selectAlert(alert) {
      this.selection = { kind: "alert", id: alert.alert_id };
      if (this.isPhoneWidth()) {
        this.sheetTab = "alerts";
        this.mobileDetailOpen = true;
        this.sheetSnap = "full";
      } else if (this.isTabletWidth()) {
        this.leftDrawerOpen = false;
        this.rightDrawerOpen = true;
      }
    },
    selectEntity(entity) {
      this.selection = { kind: "entity", id: entity.entity_id };
      if (this.isPhoneWidth()) {
        this.sheetTab = "alerts"; // same "second sheet level" detail view, spec §3.5
        this.mobileDetailOpen = true;
        this.sheetSnap = "full";
      } else if (this.isTabletWidth()) {
        this.leftDrawerOpen = false;
        this.rightDrawerOpen = true;
      }
    },
    goTab(tab) {
      this.activeTab = tab;
      this.leftDrawerOpen = false;
      this.rightDrawerOpen = false;
    },
    jumpToFrame(frameId) {
      this.activeTab = "frames";
      // Frames is a full-screen page at every width (spec §3.5): close
      // whatever tablet/phone surface was open so it isn't left stranded
      // underneath the overlay page.
      this.leftDrawerOpen = false;
      this.rightDrawerOpen = false;
      this.mobileDetailOpen = false;
      this.highlightedFrame = frameId;
      this.$nextTick(() => {
        const el = document.getElementById(`frame-${frameId}`);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      setTimeout(() => {
        if (this.highlightedFrame === frameId) this.highlightedFrame = null;
      }, 2500);
    },

    // -------------------------------------------------------------
    // alert actions
    // -------------------------------------------------------------
    isInFlight(key) {
      return !!this.inFlight[key];
    },
    async ackAlert(alert) {
      const key = `ack:${alert.alert_id}`;
      this.inFlight[key] = true;
      try {
        const updated = await window.DockmindAPI.ackAlert(alert.alert_id, { status: "ack" });
        Object.assign(alert, updated);
        this.liveAnnouncement = `Acknowledged: ${alert.message}`;
      } catch (e) {
        this.toast("error", "Acknowledge failed — Retry", { retry: () => this.ackAlert(alert) });
      } finally {
        this.inFlight[key] = false;
      }
    },
    async confirmReview(alert) {
      const key = `status:${alert.alert_id}`;
      this.inFlight[key] = true;
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "open");
        Object.assign(alert, updated);
      } catch (e) {
        this.toast("error", "Confirm failed — Retry", { retry: () => this.confirmReview(alert) });
      } finally {
        this.inFlight[key] = false;
      }
    },
    async dismissReview(alert) {
      const key = `status:${alert.alert_id}`;
      this.inFlight[key] = true;
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "false_positive");
        Object.assign(alert, updated);
      } catch (e) {
        this.toast("error", "Dismiss failed — Retry", { retry: () => this.dismissReview(alert) });
      } finally {
        this.inFlight[key] = false;
      }
    },
    // Dispatch has no dedicated API endpoint (not in ARCHITECTURE.md §4) — a
    // client-side action per DESIGN_SPEC.md §4.3/"Completion" flow: toast +
    // the button becomes "Dispatched · en route" until the next ack/status.
    dispatchInfo(alert) {
      const key = `dispatch:${alert.alert_id}`;
      if (this.inFlight[key]) return { disabled: true, reason: "Dispatching\u2026" };
      if (this.dispatched[alert.alert_id]) return { disabled: true, reason: "Dispatched \u00b7 en route" };
      if (alert.status === "needs_review") return { disabled: true, reason: "Confirm this item before dispatching" };
      const batt = this.dronePoint ? this.dronePoint.battery_pct : 100;
      if (batt < 20) return { disabled: true, reason: `Battery ${Math.round(batt)}% \u2014 return to dock first` };
      return { disabled: false, reason: "" };
    },
    async dispatch(alert) {
      const info = this.dispatchInfo(alert);
      if (info.disabled) return;
      const key = `dispatch:${alert.alert_id}`;
      this.inFlight[key] = true;
      await new Promise((r) => setTimeout(r, 450));
      this.inFlight[key] = false;
      this.dispatched[alert.alert_id] = true;
      this.toast("success", `Drone dispatched to ${fmtZone(alert.zone_id)}`);
      this.liveAnnouncement = `Drone dispatched to ${fmtZone(alert.zone_id)}`;
    },
    statusCaption(alert) {
      switch (alert.status) {
        case "open":
          return `Open \u00b7 ${fmtElapsed(alert.ts)}`;
        case "ack":
          return "Acknowledged";
        case "resolved":
          return "Resolved";
        case "false_positive":
          return "False positive";
        case "needs_review":
          return `Needs review \u00b7 confidence ${Number(alert.confidence).toFixed(2)}`;
        default:
          return alert.status;
      }
    },

    // -------------------------------------------------------------
    // map
    // -------------------------------------------------------------
    // Prefers an actual telemetry reading for that zone (today's real
    // lat/lon/alt/battery) when one exists, but always falls back to the
    // static ZONE_CENTROIDS so zone markers / severity diamonds / entity
    // dots still plot when telemetryPath is empty (real/live mode has no
    // telemetry-list endpoint yet — see api.js's getTelemetryPath()).
    zonePoint(zoneId) {
      if (!zoneId) return null;
      const live = this.telemetryPath.find((p) => p.zone_id === zoneId);
      if (live) return live;
      return ZONE_CENTROIDS[zoneId] || null;
    },
    initMap() {
      if (typeof L === "undefined") return;
      const el = document.getElementById("glassMap");
      if (!el) return;
      L.Browser.any3d = false;

      const first = this.telemetryPath[0] || { lat: 12.9716, lon: 77.5946 };
      // zoomControl is moved to bottom-right: the map toolbar (Zones/Path/
      // Alerts/Entities, spec §3.1) owns top-left, and Leaflet's default
      // zoom buttons would otherwise render on top of it at the same corner.
      this.map = L.map("glassMap", { attributionControl: true, zoomControl: false }).setView(
        [first.lat, first.lon],
        17
      );
      L.control.zoom({ position: "bottomright" }).addTo(this.map);

      L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        {
          maxZoom: 19,
          attribution:
            "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
        }
      ).addTo(this.map);

      L.control.scale({ position: "bottomleft", metric: true, imperial: false }).addTo(this.map);

      // Dark scrim: a flat rgba(0,0,0,.5) dimmer (not a gradient) between the
      // tile pane (z200) and the overlay/marker panes (z400/z600), per
      // DESIGN_SPEC.md §3 — "under everything else" means under the glass
      // panels/markers, not under the imagery. A dedicated Leaflet pane keeps
      // it correctly sandwiched instead of a plain DOM sibling, which would
      // sit either fully above (dimming markers too) or fully below (dimming
      // nothing) the whole map stack.
      const scrimPane = this.map.createPane("scrim");
      scrimPane.style.zIndex = 2;
      scrimPane.style.pointerEvents = "none";
      const scrimEl = document.createElement("div");
      scrimEl.className = "map-scrim";
      Object.assign(scrimEl.style, { position: "absolute", left: "-200%", top: "-200%", width: "500%", height: "500%" });
      scrimPane.appendChild(scrimEl);

      this.mountMapOverlays();

      this.layers.zones = L.layerGroup();
      this.layers.path = L.layerGroup();
      this.layers.alerts = L.layerGroup();
      this.layers.entities = L.layerGroup();

      // Zones: outlined markers at every known zone's centroid (not just the
      // ones today's telemetry happened to visit — the zones themselves are
      // static site geometry, per DESIGN_SPEC.md round-2 review, so they must
      // render regardless of whether this session has any telemetry at all).
      Object.keys(ZONE_CENTROIDS).forEach((zoneId) => {
        const pt = this.zonePoint(zoneId);
        if (!pt) return;
        L.circleMarker([pt.lat, pt.lon], {
          radius: 7,
          color: "rgba(255,255,255,0.45)",
          weight: 1,
          fillOpacity: 0,
        })
          .bindTooltip(fmtZone(zoneId))
          .addTo(this.layers.zones);
      });

      // Recently-visited-zone marks (round-4 review item 2b — replaces the
      // literal connect-the-dots polyline tried in rounds 1-3).
      //
      // Round-3's contrast fix (dark casing line underneath, brighter line on
      // top) made the path visible, but round-4 confirmed what rounds 1 and 2
      // already predicted: `ZONE_CENTROIDS` packs every zone within ~50-80m
      // of its neighbours, so a literal 20-26 point polyline with this demo's
      // repetitive patrol (lots of revisits to the same handful of zones)
      // reads as a dense illegible tangle/web radiating from the drone
      // marker, not a path an operator can follow at a glance. Per the
      // review's own suggested fallback (now asked for twice): stop
      // connecting points as one line and instead mark each *distinct*
      // visited zone centroid once, sized/faded by how recently it was last
      // visited — this stays legible regardless of how many times the same
      // few zones repeat, and still reads as "here's where the drone's been"
      // rather than a literal, unreadable flight track.
      //
      // `visited` keeps the *last* index telemetryPath has for each zone_id
      // (telemetryPath is chronological), so ranking zones by that index
      // ranks them by recency of last visit. The dark-casing-then-bright-
      // stroke contrast technique from round 3 is kept (it's still what
      // makes these marks legible over a bright tile), applied per ring
      // instead of per polyline segment. Drawn oldest-to-newest so the
      // most-recent (biggest, brightest, most important) ring ends up
      // painted on top of any older ring it happens to overlap.
      const path = this.telemetryPath.map((p) => [p.lat, p.lon]);
      if (this.telemetryPath.length) {
        const lastIndexByZone = {};
        this.telemetryPath.forEach((p, i) => {
          lastIndexByZone[p.zone_id] = i;
        });
        const zonesByRecency = Object.keys(lastIndexByZone).sort(
          (a, b) => lastIndexByZone[b] - lastIndexByZone[a]
        );
        const n = zonesByRecency.length;
        zonesByRecency
          .map((zoneId, rank) => ({ zoneId, rank }))
          .reverse() // oldest first: paints the most-recent ring last (on top)
          .forEach(({ zoneId, rank }) => {
            const pt = this.zonePoint(zoneId);
            if (!pt) return;
            const recency = n > 1 ? rank / (n - 1) : 0; // 0 = most recent, 1 = oldest
            const radius = 14 - recency * 7; // 14px (most recent) down to 7px (oldest)
            const opacity = 0.9 - recency * 0.65; // 0.9 down to 0.25
            L.circleMarker([pt.lat, pt.lon], {
              radius: radius + 1.5,
              color: "rgba(0,0,0,.55)",
              weight: 3,
              fill: false,
              opacity: 1,
            }).addTo(this.layers.path);
            L.circleMarker([pt.lat, pt.lon], {
              radius,
              color: "#ECEDE8",
              weight: 2,
              fill: false,
              opacity,
            }).addTo(this.layers.path);
          });
      }

      // Severity diamonds at every open/needs_review alert's zone.
      this.mapAlerts.forEach((alert) => {
        const pt = this.zonePoint(alert.zone_id);
        if (!pt) return;
        const marker = L.marker([pt.lat, pt.lon], {
          icon: L.divIcon({ html: diamondMarkerHtml(), className: "", iconSize: [14, 14], iconAnchor: [7, 7] }),
          keyboard: true,
          alt: `${alert.severity} alert: ${alert.message}`,
        });
        marker.on("click", () => this.selectAlert(alert));
        marker.addTo(this.layers.alerts);
      });

      // Entity markers at their last-known zone (Entity has no lat/lon in
      // SCHEMA.md — this is a zone-level approximation, not a live position).
      this.entities.forEach((entity) => {
        const zoneId = entity.zones && entity.zones[0];
        const pt = zoneId ? this.zonePoint(zoneId) : null;
        if (!pt) return;
        const color = ENTITY_DOT[entity.status] || "#A3A79C";
        const marker = L.circleMarker([pt.lat, pt.lon], {
          radius: 5,
          color,
          weight: 1.5,
          fillColor: color,
          fillOpacity: entity.status === "watchlist" ? 0.9 : 0.25,
        });
        marker.bindTooltip(entity.display_name);
        marker.on("click", () => this.selectEntity(entity));
        marker.addTo(this.layers.entities);
      });

      this.syncLayers();

      if (this.telemetryPath.length) {
        this.droneMarker = L.marker(path[0], {
          icon: L.divIcon({ html: droneMarkerHtml(this.dronePoint), className: "", iconSize: [48, 48], iconAnchor: [24, 24] }),
          zIndexOffset: 1000,
        }).addTo(this.map);
      }
    },
    // Every floating glass element over the map (toolbar, ask bar, coords,
    // the Alerts/Entities/Frames/Metrics "pages") is mounted as a descendant
    // of one of Leaflet's own pre-existing corner divs (`.leaflet-top.
    // leaflet-left`), not as a plain sibling of #glassMap. In the sandboxed,
    // GPU-less headless Chromium that scripts/screens.py runs in, any
    // sibling of the tile layer — regardless of z-index, stacking context,
    // or position — silently fails to paint above the tile images (a
    // software-compositor quirk specific to that environment); content
    // nested inside a real Leaflet corner element composites correctly,
    // which is also why its own zoom/scale controls were never affected.
    // Each element already carries its own explicit `position:absolute`
    // placement, so nesting it here doesn't change *where* it's drawn.
    mountMapOverlays() {
      const corner = this.map.getContainer().querySelector(".leaflet-top.leaflet-left");
      if (!corner) return;
      ["mapToolbar", "mapAskBar", "mapCoords", "mapOverlayPages"].forEach((id) => {
        const node = document.getElementById(id);
        if (!node) return;
        corner.appendChild(node);
        L.DomEvent.disableClickPropagation(node);
        L.DomEvent.disableScrollPropagation(node);
      });
      // Mobile "Layers" button (<768, spec §3.5) shares the same rendering
      // quirk; it lives bottom-right (alongside Leaflet's own zoom control,
      // which already anchors that corner) rather than top-left so it never
      // collides with the toolbar/ask bar's corner.
      const cornerBR = this.map.getContainer().querySelector(".leaflet-bottom.leaflet-right");
      if (cornerBR) {
        const layersBtn = document.getElementById("mapLayersBtn");
        if (layersBtn) {
          cornerBR.appendChild(layersBtn);
          L.DomEvent.disableClickPropagation(layersBtn);
          L.DomEvent.disableScrollPropagation(layersBtn);
        }
      }
      // Header ☰ nav menu dropdown (< 1024): a plain fixed-position body-level
      // sibling of <header> hit-tests correctly (confirmed via
      // elementFromPoint) but still doesn't *paint* in this sandboxed
      // renderer once it extends below the header into the map's screen
      // area — a hit-test-vs-paint-order divergence, the same family of bug
      // as mountMapOverlays' main doc comment, just manifesting as "visible
      // to clicks, invisible to screenshots" instead of "invisible to both".
      // Mounting it here (it sits at top:56px, i.e. below <header>'s own
      // 0-56px box, so it never fights <header> for that territory the way
      // an earlier attempt at relocating the whole button+dropdown did).
      const cornerTR = this.map.getContainer().querySelector(".leaflet-top.leaflet-right");
      if (cornerTR) {
        const dropdown = document.getElementById("headerMenuDropdown");
        if (dropdown) {
          cornerTR.appendChild(dropdown);
          L.DomEvent.disableClickPropagation(dropdown);
          L.DomEvent.disableScrollPropagation(dropdown);
        }
        // Right-rail drawer (768-1023, spec §3.4) — see its doc comment in
        // index.html for why this one specifically needs the corner-mount
        // fix (empirically right-anchored, not just "overlaps the map").
        const rightDrawer = document.getElementById("rightDrawerPanel");
        if (rightDrawer) {
          cornerTR.appendChild(rightDrawer);
          L.DomEvent.disableClickPropagation(rightDrawer);
          L.DomEvent.disableScrollPropagation(rightDrawer);
        }
      }
      // The corner div itself has no normal-flow content of its own (every
      // child is position:absolute), so it never acquires a real width —
      // percentage-based placement (ask bar centering) and both-edges-set
      // insets (the full-bleed overlay pages) can't resolve against it.
      // Both are recomputed here in real pixels instead, off the map
      // container's actual size, and kept in sync on resize/invalidateSize.
      this._positionMapOverlays = () => {
        const mapEl = this.map.getContainer();
        const w = mapEl.clientWidth;
        const h = mapEl.clientHeight;
        const bar = document.getElementById("mapAskBar");
        const toolbar = document.getElementById("mapToolbar");
        if (bar) {
          const centered = (w - bar.offsetWidth) / 2;
          // Clamp so the ask bar never slides left of the toolbar + a 16px
          // gap — true centering (spec §3.1) and the toolbar's own 16px left
          // offset both want the same narrow strip of a ~700px map column at
          // 1440-1439px (320+380px rails leave little room), so this favours
          // "never overlap" over "perfectly centered" at that width.
          const minLeft = toolbar ? toolbar.offsetLeft + toolbar.offsetWidth + 16 : 16;
          bar.style.left = `${Math.max(16, minLeft, centered)}px`;
        }
        const pages = document.getElementById("mapOverlayPages");
        if (pages) {
          pages.style.width = `${w}px`;
          pages.style.height = `${h}px`;
        }
      };
      this._positionMapOverlays();
      window.addEventListener("resize", this._positionMapOverlays);
    },
    syncLayers() {
      if (!this.map) return;
      Object.entries(this.mapToggles).forEach(([name, on]) => {
        const layer = this.layers[name];
        if (!layer) return;
        if (on && !this.map.hasLayer(layer)) layer.addTo(this.map);
        if (!on && this.map.hasLayer(layer)) this.map.removeLayer(layer);
      });
    },
    toggleLayer(name) {
      this.mapToggles[name] = !this.mapToggles[name];
      this.syncLayers();
    },
    updateDroneMarker() {
      if (!this.droneMarker) return;
      const p = this.dronePoint;
      if (!p) return;
      this.droneMarker.setLatLng([p.lat, p.lon]);
      this.droneMarker.setIcon(
        L.divIcon({ html: droneMarkerHtml(p), className: "", iconSize: [48, 48], iconAnchor: [24, 24] })
      );
    },

    // -------------------------------------------------------------
    // timeline
    // -------------------------------------------------------------
    timelinePos(ts) {
      const { start, end } = this.timelineWindow;
      const span = Math.max(1, end - start);
      const pct = ((new Date(ts).getTime() - start) / span) * 100;
      return Math.max(0, Math.min(100, pct));
    },
    // Short chip label (spec §4.6: "HH:MM {short label}", e.g. "23:56
    // Loitering") derived from the real `rule_id` field rather than
    // truncating the full alert message, so it's both short and grounded.
    shortLabel(alert) {
      const word = (alert.rule_id || alert.category || "").split("_")[0];
      return word ? word.charAt(0).toUpperCase() + word.slice(1) : "Alert";
    },
    chipText(alert) {
      return `${fmtTime(alert.ts)} ${this.shortLabel(alert)}`;
    },
    // Lane track pixel width is approximated from the viewport (the 90px
    // label column + the timeline's own margins are the only other fixed
    // consumers of that row's width) so collision-avoidance can reason in
    // pixels, not just raw timestamp-percent, and actually stop chips with
    // long rendered text from overlapping (spec §4.6: "never hide a chip").
    get laneTrackWidthPx() {
      // #bottomTimelineBlock consumes 16px (m-2 left+right) + 24px (p-3
      // left+right) of chrome before its own content starts, then the 90px
      // label column — 130px total before the track itself begins.
      return Math.max(200, (typeof window !== "undefined" ? window.innerWidth : 1280) - 130);
    },
    // Fixed virtual width for the 768-1023 horizontally-scrollable timeline
    // variant (spec §3.4) — collision math below MUST use the exact same
    // pixel width as the DOM track it's laid out against (tabletTimelineBlock
    // sets its track to this same width via `tabletLaneTrackStyle`), or the
    // chips' assumed vs. actual on-screen width disagree and they overlap.
    TABLET_LANE_TRACK_PX: 1100,
    get tabletLaneTrackStyle() {
      return `width:${this.TABLET_LANE_TRACK_PX}px;`;
    },
    // G-11: positions are computed in real pixels (not left-% + transform)
    // so a chip near either edge of the lane can be *nudged* inward to stay
    // fully visible, rather than letting translateX(-50%) push half of it
    // past the track's own edge. `leftPx` is each chip's clamped center;
    // collision/stacking math (below) also reasons in the same px units.
    laneChips(category, trackPxOverride) {
      const items = this.alerts
        .filter((a) => a.category === category)
        .slice()
        .sort((a, b) => new Date(a.ts) - new Date(b.ts));
      const trackPx = trackPxOverride || this.laneTrackWidthPx;
      const placed = [];
      return items.map((a) => {
        // Calibrated against the real rendered box (JetBrains Mono 11px,
        // 2px/6px chip padding, 1px border): measured width = 14 + 7.0px per
        // character, exactly, across a range of real chip label lengths —
        // the previous 16 + 6.2px/char estimate under-measured by enough
        // that the clamp below let several chips' real right edge overshoot
        // the track and get clipped by `.timeline-lane-track`'s overflow.
        const widthPx = Math.min(200, 14 + this.chipText(a).length * 7.0);
        const half = widthPx / 2;
        const centerPx = (this.timelinePos(a.ts) / 100) * trackPx;
        // Never clip at the lane's left/right edge (G-11): clamp the chip's
        // own center so its full rendered width stays inside [0, trackPx].
        const leftPx = Math.max(half, Math.min(trackPx - half, centerPx));
        let row = 0;
        while (placed.some((p) => p.row === row && Math.abs(p.leftPx - leftPx) < p.half + half)) row++;
        placed.push({ leftPx, half, row });
        return { alert: a, leftPx, row };
      });
    },
    // Lane grows by one 18px row per extra colliding row (G-11: "never hide a
    // chip") — base 40px always, regardless of breakpoint, so the lane's own
    // box (not the page) is what grows to fit stacked chips.
    laneHeight(category, trackPxOverride) {
      const rows = this.laneChips(category, trackPxOverride).reduce((m, c) => Math.max(m, c.row), 0);
      return 40 + rows * 18;
    },
    // -------------------------------------------------------------
    // Round-3 review item 1a — tablet (768-1023) timeline lane scroll.
    // The three horizontally-scrollable tracks inside #tabletTimelineBlock
    // (security lane, safety lane, hour-ruler ticks) are each their own
    // `overflow-x:auto` box (so a single lane's own scroll-snap works
    // independently of the others), but spec §3.4 says "the hour ruler
    // scrolls with it" — so keep them in sync with one shared scrollLeft
    // instead of three independently-scrolling boxes that can drift apart.
    // -------------------------------------------------------------
    syncTabletLaneScrollFrom(sourceEl) {
      const block = document.getElementById("tabletTimelineBlock");
      if (!block) return;
      const left = sourceEl.scrollLeft;
      block.querySelectorAll(".tablet-lane-scroll").forEach((el) => {
        if (el !== sourceEl) el.scrollLeft = left;
      });
    },
    // Round-4 review item 1a: round-2's fix centered on the chronologically
    // *earliest* chip in the window, which on this demo's real data is a
    // lone daytime low-severity "14:05 Repeat" revisit sitting by itself —
    // centering there pushed the entire night-time P1/P2 incident cluster
    // (00:08 Loitering, 02:10 Restricted, 04:20 Perimeter, etc. — the stuff
    // that actually matters) off-screen. Pick the target by severity first,
    // timestamp second instead: a lane's earliest *open P1* (severity
    // critical/high, status open — DESIGN_SPEC.md §4.4's "P1"), falling back
    // to its earliest open *P2* (status needs_review), falling back to the
    // earliest chip only if the lane has neither — so a lane with any live
    // incident defaults to showing it, not whatever happens to be
    // chronologically first.
    priorityTimelineChip(chips) {
      if (!chips.length) return null;
      // `chips` is already chronological (laneChips sorts by ts before
      // mapping), so the first `.find()` match is also the earliest one.
      const p1 = chips.find(
        (c) => c.alert.status === "open" && (c.alert.severity === "critical" || c.alert.severity === "high")
      );
      if (p1) return p1;
      const p2 = chips.find((c) => c.alert.status === "needs_review");
      if (p2) return p2;
      return chips[0];
    },
    // The default scrollLeft:0 is a dead zone on this demo day — nearly
    // every chip's timestamp sits from the afternoon onward in the
    // 06:00->06:00 window, so leaving the browser default of 0 shows zero
    // (or one sliced-off) chips with no cue there's more to scroll to.
    // Each lane picks its own priorityTimelineChip() target (Security and
    // Safety can genuinely differ — on this demo's real data, Security's
    // earliest open P1 is 00:08 Loitering and Safety's is the 20:10 low-
    // battery alert, several hours apart). The hour ruler and both lanes
    // share one synchronized scrollLeft (spec §3.4: "the hour ruler scrolls
    // with it", see syncTabletLaneScrollFrom above), so a single lane's
    // target can't be centered in isolation — instead this scrolls to the
    // *midpoint* of the two lanes' own targets (not just the leftmost one,
    // which would risk leaving the other lane's priority incident off the
    // opposite edge): with this demo's real spacing that puts both lanes'
    // P1s, plus most of the rest of the night cluster, inside the same
    // 768-1023 viewport without any further scrolling. Called once chips
    // exist in the DOM (nextTick after loading flips to false / the tablet
    // block's own x-init) and again on any resize that lands in the
    // 768-1023 range, the only range where #tabletTimelineBlock renders at
    // all.
    scrollTabletLanesIntoView() {
      if (window.innerWidth < 768 || window.innerWidth >= 1024) return;
      const block = document.getElementById("tabletTimelineBlock");
      if (!block) return;
      const tracks = Array.from(block.querySelectorAll(".tablet-lane-scroll"));
      if (!tracks.length) return;
      const targets = ["security", "safety"]
        .map((cat) => this.priorityTimelineChip(this.laneChips(cat, this.TABLET_LANE_TRACK_PX)))
        .filter(Boolean);
      if (!targets.length) return; // no chips at all — nothing to bring into view
      const targetLeftPx = targets.reduce((sum, t) => sum + t.leftPx, 0) / targets.length;
      const trackClientWidth = tracks[0].clientWidth;
      if (!trackClientWidth) return; // block is display:none at this width (not this breakpoint)
      const scrollLeft = Math.max(0, targetLeftPx - trackClientWidth / 2);
      tracks.forEach((t) => {
        t.scrollLeft = scrollLeft;
      });
    },
    // Round-4 review item 1b: the timeline lanes' own vertical scroll region
    // (`.timeline-lanes-scroll`, shared by #bottomTimelineBlock and
    // #tabletTimelineBlock) really is scrollable when this demo's real
    // alert density pushes it past its height budget — confirmed with real
    // `scrollHeight`/`clientHeight` measurements, not just reasoning about
    // the CSS — but the review found zero on-screen cue that it's
    // scrollable at all: no native scrollbar paints at rest in the
    // sandboxed, GPU-less headless renderer `scripts/screens.py` runs in
    // (same family of compositor quirk already documented on
    // `mountMapOverlays`), and the existing bottom mask-image fade is too
    // subtle to read as "there's a whole lane below" on its own. This draws
    // a plain, always-painted (not browser-UA-dependent) thin scrollbar: a
    // `.lane-vscroll-track` + `.lane-vscroll-thumb` pair of absolutely
    // positioned `<div>`s (markup in index.html, sized/positioned here),
    // hidden entirely when the content doesn't actually overflow.
    updateLaneVScrollThumb(scrollEl) {
      if (!scrollEl) return;
      const wrap = scrollEl.parentElement;
      const track = wrap && wrap.querySelector(":scope > .lane-vscroll-track");
      const thumb = track && track.querySelector(".lane-vscroll-thumb");
      if (!track || !thumb) return;
      const overflow = scrollEl.scrollHeight - scrollEl.clientHeight;
      if (overflow <= 1) {
        track.style.display = "none";
        return;
      }
      track.style.display = "block";
      const heightPct = Math.max(12, (scrollEl.clientHeight / scrollEl.scrollHeight) * 100);
      const topPct = (scrollEl.scrollTop / overflow) * (100 - heightPct);
      thumb.style.height = `${heightPct}%`;
      thumb.style.top = `${topPct}%`;
    },
    // Re-measures every `.timeline-lanes-scroll` currently in the DOM (both
    // the >=1024 persistent bar and the 768-1023 block exist in the DOM at
    // once — only one is actually laid out/non-zero-height at a given
    // breakpoint, and a zero-height one is harmless to measure, it just
    // reports no overflow). Called once chips exist after load and again on
    // every window resize (lane heights/viewport budget both change then).
    refreshLaneVScrollThumbs() {
      document.querySelectorAll(".timeline-lanes-scroll").forEach((el) => this.updateLaneVScrollThumb(el));
    },
    timelineChipColor(alert) {
      return (
        { critical: "#FF5A4E", high: "#FF5A4E", medium: "#F2B33D", low: "#6FB7E0", info: "#6FB7E0" }[alert.severity] ||
        "#A3A79C"
      );
    },
    timelineChipKindClass(alert) {
      if (alert.status === "needs_review") return "timeline-chip timeline-chip-dashed";
      if (alert.severity === "critical" || alert.severity === "high") return "timeline-chip timeline-chip-filled";
      return "timeline-chip timeline-chip-plain";
    },
    // Color/fill/border only (no position) — the single shared source for a
    // chip's look (G-11: "exact same chip style" everywhere), reused as-is by
    // the absolutely-positioned desktop/tablet lanes (timelineChipStyle below
    // adds position on top of this) and directly by the phone sheet's
    // flow-layout Timeline tab (index.html), which has no position to add.
    chipAppearanceStyle(alert) {
      const color = this.timelineChipColor(alert);
      if (alert.status !== "needs_review" && (alert.severity === "critical" || alert.severity === "high")) {
        return `color:${color}; background:${color}24; border-color:${color};`;
      }
      return `color:${color};`;
    },
    timelineChipStyle(chip) {
      const pos = `left:${chip.leftPx}px; transform:translateX(-50%); top:${2 + chip.row * 18}px;`;
      return `${pos} ${this.chipAppearanceStyle(chip.alert)}`;
    },

    // -------------------------------------------------------------
    // phone bottom sheet (<768, spec §3.5/§4.10) — snap points peek (14dvh) /
    // half (55dvh, default) / full (92dvh). Also reused, CSS-repositioned
    // only, as the landscape-phone (<=500px tall) side panel (spec §3.6); its
    // own height math is irrelevant there since glass.css forces height:100%
    // !important at that breakpoint, but leaving it running is harmless.
    // -------------------------------------------------------------
    sheetHeights() {
      const vh = window.innerHeight;
      return { peek: vh * 0.14, half: vh * 0.55, full: vh * 0.92 };
    },
    sheetHeightPx(snap) {
      const h = this.sheetHeights();
      return h[snap] != null ? h[snap] : h.half;
    },
    get sheetHeightStyle() {
      const px = this._liveSheetHeightPx != null ? this._liveSheetHeightPx : this.sheetHeightPx(this.sheetSnap);
      return `height:${Math.round(px)}px;`;
    },
    // Tap on the handle cycles peek -> half -> full -> half (spec §4.10).
    cycleSheet() {
      if (this.sheetSnap === "peek") this.sheetSnap = "half";
      else if (this.sheetSnap === "half") this.sheetSnap = "full";
      else this.sheetSnap = "half";
    },
    onSheetDragStart(e) {
      this._sheetDragStartY = e.clientY;
      this._sheetDragStartPx = this.sheetHeightPx(this.sheetSnap);
      this._sheetDragCurrentPx = this._sheetDragStartPx;
      this._sheetDragMoved = false;
    },
    onSheetDragMove(e) {
      if (this._sheetDragStartY == null) return;
      const dy = this._sheetDragStartY - e.clientY; // dragging up (finger moves up) grows the sheet
      if (Math.abs(dy) > 6) this._sheetDragMoved = true;
      this._sheetDragCurrentPx = Math.max(40, Math.min(window.innerHeight * 0.96, this._sheetDragStartPx + dy));
      this._liveSheetHeightPx = this._sheetDragCurrentPx;
    },
    onSheetDragEnd() {
      if (this._sheetDragStartY == null) return;
      if (!this._sheetDragMoved) {
        this.cycleSheet();
      } else {
        const heights = this.sheetHeights();
        const px = this._sheetDragCurrentPx;
        const ranked = Object.entries(heights).sort((a, b) => Math.abs(px - a[1]) - Math.abs(px - b[1]));
        this.sheetSnap = ranked[0][0];
      }
      this._liveSheetHeightPx = null;
      this._sheetDragStartY = null;
    },

    // -------------------------------------------------------------
    // frame search
    // -------------------------------------------------------------
    async runSearch() {
      this.searching = true;
      try {
        this.frames = await window.DockmindAPI.getFrames({
          start: this.search.start || undefined,
          end: this.search.end || undefined,
          object: this.search.object || undefined,
          zone: this.search.zone || undefined,
          q: this.search.q || undefined,
        });
      } finally {
        this.searching = false;
      }
    },
    async resetSearch() {
      this.search = { start: "", end: "", object: "", zone: "", q: "" };
      await this.runSearch();
    },

    // -------------------------------------------------------------
    // ask the agent
    // -------------------------------------------------------------
    async sendChat() {
      const question = this.chatInput.trim();
      if (!question || this.asking) return;
      this.chatLog.push({ role: "user", text: question });
      this.chatInput = "";
      this.asking = true;
      try {
        const res = await window.DockmindAPI.ask(question);
        this.chatLog.push({
          role: "agent",
          text: res.answer,
          cited: res.cited_frames || [],
          source: res.source || "fallback",
        });
        this.chatLog = this.chatLog.slice(-10); // last 5 exchanges (user+agent pairs)
      } finally {
        this.asking = false;
        this.$nextTick(() => {
          const box = document.getElementById("ask-history");
          if (box) box.scrollTop = box.scrollHeight;
        });
      }
    },
    advancedSearch() {
      this.search.q = this.chatInput.trim();
      this.activeTab = "frames";
    },

    // -------------------------------------------------------------
    // draft a rule
    // -------------------------------------------------------------
    async draftRule() {
      const text = this.ruleText.trim();
      if (!text || this.drafting) return;
      this.drafting = true;
      try {
        this.ruleDraft = await window.DockmindAPI.getRulesFromText(text);
      } finally {
        this.drafting = false;
      }
    },

    // -------------------------------------------------------------
    // replay / live
    // -------------------------------------------------------------
    async replayDay() {
      this.replayActive = true;
      const res = await window.DockmindAPI.runScenario({ scenario: "day1", speed: this.replaySpeed });
      if (res.unavailable || res.started === false) {
        this.toast("error", "Replay day isn't available yet (live replay/SSE hasn't been built).");
        this.replayActive = false;
        return;
      }
      this.toast("success", "Replay started.");
      if (this.stream) this.stream.start({ speed: 120 });
    },

    // -------------------------------------------------------------
    // toasts
    // -------------------------------------------------------------
    toast(kind, text, opts = {}) {
      const id = ++this._toastSeq;
      const t = { id, kind, text, retry: opts.retry || null };
      this.toasts.push(t);
      if (this.toasts.length > 2) this.toasts.shift();
      this._scheduleToastDismiss(t);
      this.liveAnnouncement = text;
    },
    _scheduleToastDismiss(t) {
      const ms = t.kind === "error" ? 6000 : 4000;
      t._timer = setTimeout(() => this.dismissToast(t.id), ms);
    },
    pauseToast(t) {
      clearTimeout(t._timer);
    },
    resumeToast(t) {
      this._scheduleToastDismiss(t);
    },
    dismissToast(id) {
      this.toasts = this.toasts.filter((t) => t.id !== id);
    },
    retryToast(t) {
      if (t.retry) t.retry();
      this.dismissToast(t.id);
    },

    // -------------------------------------------------------------
    // metrics
    // -------------------------------------------------------------
    renderMetricsChart() {
      if (!this.metrics || this.metrics.unavailable || typeof Chart === "undefined") return;

      // Known bug fixed: destroy any previous Chart instance bound to a
      // canvas before creating a new one (Chart.js throws "Canvas is already
      // in use" otherwise — see task brief / docs/ui_glass reviews).
      if (this.charts.severity) {
        this.charts.severity.destroy();
        this.charts.severity = null;
      }
      if (this.charts.ablation) {
        this.charts.ablation.destroy();
        this.charts.ablation = null;
      }

      const bySeverity =
        (this.metrics.counts && this.metrics.counts.alerts_by_severity) || this.metrics.counts_by_severity || {};
      const ctx1 = document.getElementById("severityChart");
      if (ctx1) {
        this.charts.severity = new Chart(ctx1, {
          type: "bar",
          data: {
            labels: Object.keys(bySeverity),
            datasets: [
              {
                label: "Alerts by severity",
                data: Object.values(bySeverity),
                backgroundColor: ["#6FB7E0", "#5BD18B", "#F2B33D", "#FF5A4E", "#FF5A4E"],
              },
            ],
          },
          options: {
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: "#A3A79C" }, grid: { color: "rgba(255,255,255,0.08)" } },
              y: { ticks: { color: "#A3A79C" }, grid: { color: "rgba(255,255,255,0.08)" } },
            },
          },
        });
      }

      const ctx2 = document.getElementById("ablationChart");
      if (ctx2) {
        const ablation = this.metrics.ablation || [];
        this.charts.ablation = new Chart(ctx2, {
          type: "bar",
          data: {
            labels: ablation.map((a) => a.mode),
            datasets: [
              { label: "precision", data: ablation.map((a) => a.precision), backgroundColor: "#6FB7E0" },
              { label: "recall", data: ablation.map((a) => a.recall), backgroundColor: "#5BD18B" },
              { label: "false_alarm_rate", data: ablation.map((a) => a.false_alarm_rate), backgroundColor: "#FF5A4E" },
            ],
          },
          options: {
            plugins: { legend: { labels: { color: "#A3A79C" } } },
            scales: {
              x: { ticks: { color: "#A3A79C" }, grid: { color: "rgba(255,255,255,0.08)" } },
              y: { ticks: { color: "#A3A79C" }, grid: { color: "rgba(255,255,255,0.08)" }, beginAtZero: true, max: 1 },
            },
          },
        });
      }
    },
  };
}
