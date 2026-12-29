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

function fmtTime(ts) {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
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
    replaySpeed: 60,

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
    get entitiesSorted() {
      return this.entities.slice().sort((a, b) => new Date(b.last_seen) - new Date(a.last_seen));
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
    get timelineWindow() {
      const allTs = [
        ...this.alerts.map((a) => a.ts),
        ...this.frames.map((f) => f.ts),
        ...this.telemetryPath.map((p) => p.ts),
      ]
        .map((t) => new Date(t).getTime())
        .filter((n) => Number.isFinite(n));
      if (!allTs.length) {
        const now = Date.now();
        return { start: now - 3600000, end: now };
      }
      return { start: Math.min(...allTs), end: Math.max(...allTs) };
    },
    get timelineTicks() {
      const { start, end } = this.timelineWindow;
      const n = 4;
      const ticks = [];
      for (let i = 0; i <= n; i++) {
        const t = start + ((end - start) * i) / n;
        ticks.push({ pct: (i / n) * 100, label: fmtTime(new Date(t).toISOString()) });
      }
      return ticks;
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

      this.$nextTick(() => {
        this.initMap();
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

      // Dashed drone path for the whole window.
      const path = this.telemetryPath.map((p) => [p.lat, p.lon]);
      if (path.length > 1) {
        L.polyline(path, { color: "#ECEDE8", weight: 2, opacity: 0.45, dashArray: "4 6" }).addTo(this.layers.path);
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
      return Math.max(200, (typeof window !== "undefined" ? window.innerWidth : 1280) - 90 - 32);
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
    laneChips(category, trackPxOverride) {
      const items = this.alerts
        .filter((a) => a.category === category)
        .slice()
        .sort((a, b) => new Date(a.ts) - new Date(b.ts));
      const trackPx = trackPxOverride || this.laneTrackWidthPx;
      const placed = [];
      return items.map((a) => {
        const pct = this.timelinePos(a.ts);
        const widthPx = Math.min(200, 16 + this.chipText(a).length * 6.2);
        const widthPct = (widthPx / trackPx) * 100;
        let row = 0;
        while (placed.some((p) => p.row === row && Math.abs(p.pct - pct) < widthPct)) row++;
        placed.push({ pct, row });
        return { alert: a, pct, row };
      });
    },
    laneHeight(category, trackPxOverride) {
      const rows = this.laneChips(category, trackPxOverride).reduce((m, c) => Math.max(m, c.row), 0);
      return 40 + rows * 18;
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
    timelineChipStyle(chip) {
      const color = this.timelineChipColor(chip.alert);
      const base = `left:${chip.pct}%; top:${2 + chip.row * 18}px; color:${color};`;
      if (chip.alert.status !== "needs_review" && (chip.alert.severity === "critical" || chip.alert.severity === "high")) {
        return `${base} background:${color}24; border-color:${color};`;
      }
      return base;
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
