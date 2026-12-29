// ui/app.js — dashboard wiring (Alpine.js component). Owned by sde-fullstack.
//
// UI-1: restyled to match docs/ui_reference/console_v2_mockup.html (the
// approved "console v2" design) while keeping every ui/api.js call and
// response shape exactly as it was. Nothing here calls fetch() directly or
// hardcodes a data path — all data access goes through window.DockmindAPI
// (ui/api.js), so flipping its MOCK flag is still the only thing that would
// ever need to change to point this UI at a different backend.
//
// Documented judgement calls (per the UI-1 brief, "your call, document it"):
//  - Zone layout (ZONE_LAYOUT below) is a fixed, illustrative 0-800 x 0-560
//    pixel plane (matching the mockup's own viewBox), NOT real GPS geometry —
//    shared/site.yaml defines zones by id/kind/restricted only, with no
//    polygon/lat-lon field, so there is no real geometry to draw from. This
//    plane is used for: zone outlines, alert-marker and entity-marker
//    positions (by zone centroid). It is independent of the telemetry-path
//    gap below, so it renders identically whether or not a live telemetry
//    endpoint exists — unlike the drone's live position/path.
//  - getTelemetryPath() is a known, pre-existing, documented gap (see
//    ui/api.js's own doc comment on it): there is no `/api/telemetry`-style
//    route, so it always resolves to `[]` in real mode today. Everything
//    that depends on it (the dashed drone path, the drone's live
//    battery/altitude/heading, the drone marker's live altitude label)
//    degrades gracefully to an explicit "no telemetry" / em-dash state
//    instead of fabricating numbers, exactly like the current UI's existing
//    "No drone telemetry path available in this build" note.
//  - "D-01" (drone id) and "Dock D-01" (header subtitle) are cosmetic
//    labels only — shared/models.py has no drone-id field — used purely as
//    a stable display string, never as a value read back from any API
//    response or treated as real data.
//  - "Tracked today" marker glyphs: ◆ = vehicle classes (car/truck/van/
//    motorcycle/bicycle), ● = person, ▲ = other (animal/fire/smoke/unknown).
//    Trailing detail: entities referenced by an OPEN critical/high alert's
//    entity_id are shown as "on site" in the danger color (the closest real
//    "currently present" signal available without a live-presence field);
//    entities with visit_count > 1 show "N visits"; everyone else shows
//    their real last_seen time.
//  - "Dwell" in the right-rail stat grid is derived from the selected
//    alert's entity's real `total_dwell_s` (Entity.total_dwell_s) — Alert
//    itself has no dwell field. Alerts with no entity_id (e.g. drone/safety
//    alerts) show "—" rather than a fabricated number.
//  - "Dispatch drone" is an intentional UI-only affordance (toast only, no
//    backend call) — there is no dispatch endpoint and the brief explicitly
//    says not to invent one. "Dismiss" is wired for real, via the existing
//    setAlertStatus(id, "false_positive") call.
//  - The live clock (top-right of the header) shows the browser's real
//    wall-clock time, not a simulated scenario clock — the mockup's "23:56"
//    is just that demo scenario's own last-active time, not a literal
//    system-clock requirement.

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

// Fixed illustrative site layout (percent of an 800x560 plane) — see the
// module doc comment above. Not real GPS geometry.
const ZONE_LAYOUT = {
  dock: { x: 4, y: 6, w: 10, h: 12, restricted: false },
  main_gate: { x: 10, y: 66, w: 16, h: 18, restricted: false },
  parking: { x: 4, y: 40, w: 14, h: 18, restricted: false },
  warehouse: { x: 34, y: 10, w: 26, h: 22, restricted: true },
  garage: { x: 66, y: 24, w: 16, h: 20, restricted: false },
  loading_dock: { x: 64, y: 60, w: 20, h: 22, restricted: false },
  storage: { x: 41, y: 66, w: 14, h: 16, restricted: false },
  perimeter_east: { x: 90, y: 5, w: 8, h: 50, restricted: false },
};
const PLANE_W = 800;
const PLANE_H = 560;

const MARKER_GLYPH = {
  car: "\u25C6",
  truck: "\u25C6",
  van: "\u25C6",
  motorcycle: "\u25C6",
  bicycle: "\u25C6",
  person: "\u25CF",
  animal: "\u25B2",
  fire: "\u25B2",
  smoke: "\u25B2",
  unknown: "\u25B2",
};

const RULE_LABELS = {
  loitering_night: "Loitering",
  restricted_zone_intrusion: "Intrusion",
  smoke_detected: "Smoke",
  battery_low_away: "Battery low",
  repeat_vehicle_info: "Repeat vehicle",
  unknown_vehicle_no_lights: "Unknown vehicle",
};

const STATUS_LABELS = {
  open: "Open",
  ack: "Acknowledged",
  resolved: "Resolved",
  false_positive: "Dismissed",
  needs_review: "Needs review",
};

const PALETTE = {
  bg: "#121411",
  panel: "#262A24",
  border: "#2E322B",
  text: "#E6E8E1",
  muted: "#9AA196",
  accent: "#C8E64A",
  danger: "#E5694F",
  warning: "#E8B44A",
};

function fmtTime(ts) {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
}

function fmtZone(zoneId) {
  if (!zoneId) return "-";
  return ZONE_DISPLAY[zoneId] || zoneId;
}

function ruleShortLabel(ruleId) {
  if (!ruleId) return "Alert";
  if (RULE_LABELS[ruleId]) return RULE_LABELS[ruleId];
  // Generic fallback so rules added later (e.g. low_battery_away_from_dock,
  // telemetry_loss) still get a readable short title without a code change.
  return ruleId
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

function isP1(alert) {
  return (alert.severity === "critical" || alert.severity === "high") && alert.status === "open";
}

function isP2(alert) {
  return alert.status === "needs_review";
}

// Small deterministic pixel offset so markers that share a zone centroid
// don't render exactly on top of each other. Not randomness (same id always
// yields the same offset), just a spread.
function hashOffset(id, spread) {
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const dx = ((h % 1000) / 1000) * spread * 2 - spread;
  const dy = (((h >> 3) % 1000) / 1000) * spread * 2 - spread;
  return { dx, dy };
}

function dockmindApp() {
  return {
    // ---- core data (unchanged shapes, straight from ui/api.js) ----
    siteName: "Demo Property",
    summary: { text: "Loading summary...", source: "cached" },
    frames: [],
    alerts: [],
    entities: [],
    logs: [],
    metrics: null,
    telemetryPath: [],

    // ---- nav ----
    activeTab: "map", // map | alerts | entities | frames | metrics
    tabs: ["map", "alerts", "entities", "frames", "metrics"],

    // ---- live clock (real wall-clock time; see module doc comment) ----
    clockNow: new Date(),

    // ---- selection / highlighting ----
    selectedAlertId: null,
    highlightedFrame: null,

    // ---- frame search filters (Frames tab) ----
    search: { start: "", end: "", object: "", zone: "", q: "" },

    // ---- ask-the-agent bar (over the map) ----
    askQuestion: "",
    askAnswer: null, // { answer, cited_frames, source }
    askLoading: false,

    // ---- draft-a-rule (NL -> YAML, needs human approval; Alerts tab) ----
    ruleText: "",
    ruleDraft: null,

    // ---- replay chip (/api/run, then /api/stream) ----
    replayStatus: "",

    // ---- alerts tab filter ----
    alertsStatusFilter: "",

    // ---- map layer toggles ----
    layers: { zones: true, path: true, alerts: true, entities: true },

    // ---- toast (Dispatch-drone / replay feedback) ----
    toast: null,
    _toastTimer: null,

    // ---- map internals ----
    map: null,
    _layerGroups: null,
    _droneMarker: null,
    charts: {},

    stream: null,
    _clockTimer: null,

    // ======================= computed getters =======================

    get zoneOptions() {
      return Object.entries(ZONE_DISPLAY);
    },

    get objectOptions() {
      return [...new Set(this.frames.flatMap((f) => f.detections.map((d) => d.cls)))].sort();
    },

    get p1Alerts() {
      return this.alerts.filter(isP1).sort((a, b) => new Date(b.ts) - new Date(a.ts));
    },

    get p2Alerts() {
      return this.alerts.filter(isP2).sort((a, b) => new Date(b.ts) - new Date(a.ts));
    },

    get needsAttentionCount() {
      return this.p1Alerts.length + this.p2Alerts.length;
    },

    get onSiteEntityIds() {
      return new Set(this.p1Alerts.map((a) => a.entity_id).filter(Boolean));
    },

    get trackedEntities() {
      return this.entities
        .slice()
        .sort((a, b) => new Date(b.last_seen) - new Date(a.last_seen));
    },

    get filteredAlerts() {
      if (!this.alertsStatusFilter) return this.alerts.slice().sort((a, b) => new Date(b.ts) - new Date(a.ts));
      return this.alerts
        .filter((a) => a.status === this.alertsStatusFilter)
        .sort((a, b) => new Date(b.ts) - new Date(a.ts));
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

    get selectedAlert() {
      return this.alerts.find((a) => a.alert_id === this.selectedAlertId) || null;
    },

    get selectedAlertFrame() {
      const a = this.selectedAlert;
      if (!a || !a.evidence_frames || a.evidence_frames.length === 0) return null;
      return this.frames.find((f) => f.frame_id === a.evidence_frames[0]) || null;
    },

    get selectedAlertTelemetry() {
      const f = this.selectedAlertFrame;
      if (!f || !f.telemetry_id) return null;
      return this.telemetryPath.find((p) => p.telemetry_id === f.telemetry_id) || null;
    },

    get selectedAlertEntity() {
      const a = this.selectedAlert;
      if (!a || !a.entity_id) return null;
      return this.entities.find((e) => e.entity_id === a.entity_id) || null;
    },

    get selectedAlertDwellLabel() {
      const e = this.selectedAlertEntity;
      if (!e || !e.total_dwell_s) return "\u2014";
      return `${Math.round(e.total_dwell_s / 60)} min`;
    },

    get selectedAlertAgeMinutes() {
      const a = this.selectedAlert;
      if (!a) return 0;
      const mins = Math.max(0, Math.round((this.clockNow.getTime() - new Date(a.ts).getTime()) / 60000));
      return mins;
    },

    get latestTelemetry() {
      if (this.telemetryPath.length === 0) return null;
      return this.telemetryPath[this.telemetryPath.length - 1];
    },

    get droneStatusLabel() {
      const t = this.latestTelemetry;
      if (!t) return "\u2014";
      const modes = { patrol: "PATROLLING", investigate: "INVESTIGATING", return_to_dock: "RETURNING", docked: "DOCKED" };
      return modes[t.mode] || t.mode.toUpperCase();
    },

    get timeDomain() {
      const stamps = [
        ...this.alerts.map((a) => new Date(a.ts).getTime()),
        ...this.frames.map((f) => new Date(f.ts).getTime()),
      ].filter((n) => !Number.isNaN(n));
      if (stamps.length === 0) {
        const now = Date.now();
        return [now - 3600_000, now];
      }
      return [Math.min(...stamps), Math.max(...stamps)];
    },

    get timelineAxisLabels() {
      const [min, max] = this.timeDomain;
      const steps = 4;
      const labels = [];
      for (let i = 0; i < steps; i++) {
        labels.push(fmtTime(new Date(min + ((max - min) * i) / (steps - 1))));
      }
      return labels;
    },

    get replayRangeLabel() {
      if (this.frames.length === 0) return "\u2014";
      const first = this.frames[0];
      const last = this.frames[this.frames.length - 1];
      return `${fmtTime(first.ts)} \u2192 ${fmtTime(last.ts)}`;
    },

    // ======================= helpers used in the template =======================

    fmtTime,
    fmtZone,
    ruleShortLabel,

    markerGlyph(cls) {
      return MARKER_GLYPH[cls] || "\u25B2";
    },

    statusLabel(status) {
      return STATUS_LABELS[status] || status;
    },

    severityChipStyle(sev) {
      if (sev === "critical" || sev === "high") return `background:${PALETTE.danger};color:${PALETTE.bg}`;
      if (sev === "medium") return `background:${PALETTE.warning};color:${PALETTE.bg}`;
      return `background:${PALETTE.panel};color:${PALETTE.muted}`;
    },

    alertTitle(alert) {
      return `${ruleShortLabel(alert.rule_id)} \u00B7 ${fmtZone(alert.zone_id)}`;
    },

    alertSubtitle(alert) {
      const entity = this.entities.find((e) => e.entity_id === alert.entity_id);
      const who = entity ? entity.display_name : "Unknown";
      const age = Math.max(0, Math.round((this.clockNow.getTime() - new Date(alert.ts).getTime()) / 60000));
      let s = `${who}, ${age} min`;
      if (alert.occurrences > 1) s += `, \u00D7${alert.occurrences}`;
      return s;
    },

    entityTrailingLabel(e) {
      if (this.onSiteEntityIds.has(e.entity_id)) return "on site";
      if (e.visit_count > 1) return `${e.visit_count} visits`;
      return fmtTime(e.last_seen);
    },

    entityTrailingStyle(e) {
      if (this.onSiteEntityIds.has(e.entity_id)) return `color:${PALETTE.danger}`;
      return `color:${PALETTE.muted}`;
    },

    severityClass(sev) {
      // Used for the Alerts tab list borders.
      if (sev === "critical" || sev === "high") return "border-[#4A2A22]";
      if (sev === "medium") return "border-[#3A3420]";
      return "border-[#2E322B]";
    },

    // ======================= lifecycle =======================

    async init() {
      const api = window.DockmindAPI;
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

        const defaultAlert = this.p1Alerts[0] || this.alerts[0] || null;
        this.selectedAlertId = defaultAlert ? defaultAlert.alert_id : null;
      } catch (e) {
        console.error("dockmindApp.init: failed to load initial data:", e);
      }

      this._clockTimer = setInterval(() => {
        this.clockNow = new Date();
      }, 1000);

      this.$nextTick(() => {
        this.initMap();
        this.renderMetricsChart();
      });

      this.$watch("activeTab", (tab) => {
        if (tab === "map") {
          this.$nextTick(() => this.map && this.map.invalidateSize());
        }
        if (tab === "metrics") {
          this.$nextTick(() => this.renderMetricsChart());
        }
      });

      // Leaflet doesn't auto-handle browser window resizes; re-measure so
      // zone/alert/entity markers stay correctly positioned if the window
      // is resized (e.g. 1440px -> 1280px) after the map has already
      // initialized.
      window.addEventListener("resize", () => {
        if (this.map) this.map.invalidateSize();
      });

      // Live feed: keeps logs/alerts current if a replay is running.
      this.stream = api.createStream();
      this.stream.onLog((log) => {
        this.logs = [...this.logs, log];
      });
      this.stream.onAlert((alert) => {
        const idx = this.alerts.findIndex((a) => a.alert_id === alert.alert_id);
        if (idx >= 0) this.alerts[idx] = alert;
        else this.alerts = [...this.alerts, alert];
        this.updateMapLayers();
      });
      this.stream.onFrame((frame) => {
        if (!this.frames.some((f) => f.frame_id === frame.frame_id)) {
          this.frames = [...this.frames, frame];
        }
      });
      this.stream.start({ speed: 120 });
    },

    // ======================= actions =======================

    showToast(text, ms = 2600) {
      this.toast = text;
      if (this._toastTimer) clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => {
        this.toast = null;
      }, ms);
    },

    selectAlert(alert) {
      this.selectedAlertId = alert.alert_id;
      this.activeTab = "map";
    },

    dispatchDrone(alert) {
      // Intentional UI-only affordance — no backend call (no dispatch
      // endpoint exists, and none should be invented per the UI-1 brief).
      this.showToast(`Drone dispatched to ${fmtZone(alert ? alert.zone_id : null)} (demo action — no backend call).`);
    },

    async dismissAlert(alert) {
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "false_positive");
        Object.assign(alert, updated);
        this.updateMapLayers();
      } catch (e) {
        console.error("dismissAlert failed:", e);
      }
    },

    async confirmAlert(alert) {
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "open");
        Object.assign(alert, updated);
        this.updateMapLayers();
      } catch (e) {
        console.error("confirmAlert failed:", e);
      }
    },

    async ackAlert(alert) {
      try {
        const updated = await window.DockmindAPI.ackAlert(alert.alert_id, { status: "ack" });
        Object.assign(alert, updated);
        this.updateMapLayers();
      } catch (e) {
        console.error("ackAlert failed:", e);
      }
    },

    goReview() {
      this.alertsStatusFilter = "needs_review";
      this.activeTab = "alerts";
    },

    jumpToFrame(frameId) {
      this.activeTab = "frames";
      this.highlightedFrame = frameId;
      this.$nextTick(() => {
        const el = document.getElementById(`frame-${frameId}`);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
      });
      setTimeout(() => {
        if (this.highlightedFrame === frameId) this.highlightedFrame = null;
      }, 2500);
    },

    async runSearch() {
      this.frames = await window.DockmindAPI.getFrames({
        start: this.search.start || undefined,
        end: this.search.end || undefined,
        object: this.search.object || undefined,
        zone: this.search.zone || undefined,
        q: this.search.q || undefined,
      });
    },

    async resetSearch() {
      this.search = { start: "", end: "", object: "", zone: "", q: "" };
      this.frames = await window.DockmindAPI.getFrames();
    },

    async askSubmit() {
      const question = this.askQuestion.trim();
      if (!question) return;
      this.askLoading = true;
      try {
        this.askAnswer = await window.DockmindAPI.ask(question);
      } finally {
        this.askLoading = false;
      }
    },

    async draftRule() {
      const text = this.ruleText.trim();
      if (!text) return;
      this.ruleDraft = await window.DockmindAPI.getRulesFromText(text);
    },

    async replayDay() {
      this.replayStatus = "starting";
      const res = await window.DockmindAPI.runScenario({ scenario: "day1", speed: 60 });
      if (res.unavailable || res.started === false) {
        const msg =
          res.detail === "replay already in progress"
            ? "Replay already in progress."
            : "Replay day isn't available yet.";
        this.showToast(msg);
        this.replayStatus = "";
        return;
      }
      this.showToast("Replay started.");
      this.replayStatus = "running";
      if (this.stream) this.stream.start({ speed: 120 });
    },

    toggleLayer(name) {
      this.layers[name] = !this.layers[name];
      this.updateMapLayers();
    },

    // ======================= map (Leaflet, CRS.Simple illustrative plane) =======================

    _toPoint(xPct, yPct) {
      const px = (xPct / 100) * PLANE_W;
      const py = (yPct / 100) * PLANE_H;
      return [-py, px]; // [lat, lng] in CRS.Simple
    },

    zoneCentroidLatLng(zoneId) {
      const z = ZONE_LAYOUT[zoneId] || ZONE_LAYOUT.dock;
      return this._toPoint(z.x + z.w / 2, z.y + z.h / 2);
    },

    initMap() {
      if (typeof L === "undefined") return;
      const el = document.getElementById("siteMap");
      if (!el || this.map) return;

      this.map = L.map(el, {
        crs: L.CRS.Simple,
        attributionControl: false,
        zoomControl: false,
        minZoom: -2,
        maxZoom: 2,
      });
      const bounds = [this._toPoint(0, 100), this._toPoint(100, 0)];
      this.map.fitBounds(bounds);
      this.map.setMaxBounds([this._toPoint(-20, 120), this._toPoint(120, -20)]);

      this._layerGroups = {
        zones: L.layerGroup().addTo(this.map),
        path: L.layerGroup().addTo(this.map),
        alerts: L.layerGroup().addTo(this.map),
        entities: L.layerGroup().addTo(this.map),
        drone: L.layerGroup().addTo(this.map),
      };

      this.drawZones();
      this.updateMapLayers();
    },

    drawZones() {
      const group = this._layerGroups.zones;
      group.clearLayers();
      Object.entries(ZONE_LAYOUT).forEach(([zoneId, z]) => {
        const sw = this._toPoint(z.x, z.y + z.h);
        const ne = this._toPoint(z.x + z.w, z.y);
        const restricted = z.restricted;
        L.rectangle([sw, ne], {
          color: restricted ? "#7A3A2C" : "#4A5240",
          weight: 1,
          fillColor: restricted ? "#E5694F" : "#C8E64A",
          fillOpacity: restricted ? 0.07 : 0.03,
        }).addTo(group);
        const labelPos = this._toPoint(z.x + 1, z.y + 3);
        L.marker(labelPos, {
          icon: L.divIcon({
            className: "",
            html: `<div class="m" style="font-size:11px;color:${restricted ? "#E9907C" : "#B4BAAF"};white-space:nowrap">${fmtZone(zoneId).toUpperCase()}${restricted ? " \u00B7 RESTRICTED" : ""}</div>`,
            iconSize: [0, 0],
          }),
          interactive: false,
        }).addTo(group);
      });
    },

    updateMapLayers() {
      if (!this.map || !this._layerGroups) return;
      const g = this._layerGroups;

      const setVisible = (name, grp) => {
        if (this.layers[name]) {
          if (!this.map.hasLayer(grp)) this.map.addLayer(grp);
        } else if (this.map.hasLayer(grp)) {
          this.map.removeLayer(grp);
        }
      };
      setVisible("zones", g.zones);
      setVisible("path", g.path);
      setVisible("alerts", g.alerts);
      setVisible("entities", g.entities);

      // Alerts layer (severity diamonds).
      g.alerts.clearLayers();
      this.alerts
        .filter((a) => ["critical", "high", "medium"].includes(a.severity) || a.status === "needs_review")
        .forEach((a) => {
          const base = this.zoneCentroidLatLng(a.zone_id);
          const { dx, dy } = hashOffset(a.alert_id, 12);
          const pos = [base[0] + dy, base[1] + dx];
          const danger = a.severity === "critical" || a.severity === "high";
          const color = danger ? PALETTE.danger : PALETTE.warning;
          const size = danger ? 14 : 12;
          const marker = L.marker(pos, {
            icon: L.divIcon({
              className: "",
              html: `<div style="width:${size}px;height:${size}px;background:${color};transform:rotate(45deg)"></div>`,
              iconSize: [size, size],
            }),
          });
          marker.bindTooltip(a.message);
          marker.on("click", () => this.selectAlert(a));
          marker.addTo(g.alerts);
        });

      // Entities layer (marker glyphs).
      g.entities.clearLayers();
      this.entities.forEach((e) => {
        const zoneId = e.zones[e.zones.length - 1] || e.zones[0];
        if (!zoneId) return;
        const base = this.zoneCentroidLatLng(zoneId);
        const { dx, dy } = hashOffset(e.entity_id, 16);
        const pos = [base[0] + dy, base[1] + dx];
        const glyph = this.markerGlyph(e.cls);
        const color =
          e.status === "watchlist" ? PALETTE.danger : e.status === "unknown" ? PALETTE.warning : PALETTE.muted;
        const marker = L.marker(pos, {
          icon: L.divIcon({
            className: "",
            html: `<div style="color:${color};font-size:14px;line-height:1">${glyph}</div>`,
            iconSize: [14, 14],
          }),
        });
        marker.bindTooltip(e.display_name);
        marker.addTo(g.entities);
      });

      // Drone path + live drone marker (telemetry-dependent — see module doc
      // comment: always [] in real mode today, so these stay gracefully
      // absent/degraded there).
      g.path.clearLayers();
      g.drone.clearLayers();
      if (this.telemetryPath.length > 1) {
        const pts = this.telemetryPath.map((p) => this.zoneCentroidLatLng(p.zone_id));
        L.polyline(pts, { color: PALETTE.text, weight: 1.2, opacity: 0.55, dashArray: "3 4" }).addTo(g.path);
      }
      const last = this.latestTelemetry;
      const dronePos = last ? this.zoneCentroidLatLng(last.zone_id) : this.zoneCentroidLatLng("dock");
      const altLabel = last ? `${last.alt_m} m` : "no telemetry";
      const droneIcon = L.divIcon({
        className: "",
        html:
          `<div style="width:26px;height:26px;border:1.5px solid ${PALETTE.text};border-radius:13px;display:flex;align-items:center;justify-content:center;background:${PALETTE.bg}">` +
          `<div style="width:6px;height:6px;border-radius:3px;background:${PALETTE.text}"></div></div>`,
        iconSize: [26, 26],
        iconAnchor: [13, 13],
      });
      L.marker(dronePos, { icon: droneIcon, interactive: false }).addTo(g.drone);
      L.marker(dronePos, {
        icon: L.divIcon({
          className: "",
          html: `<div class="m" style="font-size:11px;background:${PALETTE.bg};border:1px solid #3A4033;padding:2px 6px;border-radius:4px;white-space:nowrap;margin-left:20px">D-01 \u00B7 ${altLabel}</div>`,
          iconSize: [0, 0],
          iconAnchor: [-6, 6],
        }),
        interactive: false,
      }).addTo(g.drone);
      g.drone.addTo(this.map);
    },

    // ======================= metrics charts =======================

    renderMetricsChart() {
      if (!this.metrics || this.metrics.unavailable || typeof Chart === "undefined") return;
      const bySeverity =
        (this.metrics.counts && this.metrics.counts.alerts_by_severity) ||
        this.metrics.counts_by_severity ||
        {};

      if (this.charts.severity) this.charts.severity.destroy();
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
                backgroundColor: [PALETTE.muted, PALETTE.accent, PALETTE.warning, "#E9907C", PALETTE.danger],
              },
            ],
          },
          options: {
            animation: false,
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: PALETTE.muted }, grid: { color: PALETTE.border } },
              y: { ticks: { color: PALETTE.muted }, grid: { color: PALETTE.border } },
            },
          },
        });
      }

      if (this.charts.ablation) this.charts.ablation.destroy();
      const ctx2 = document.getElementById("ablationChart");
      if (ctx2) {
        const ablation = this.metrics.ablation || [];
        this.charts.ablation = new Chart(ctx2, {
          type: "bar",
          data: {
            labels: ablation.map((a) => a.mode),
            datasets: [
              { label: "precision", data: ablation.map((a) => a.precision), backgroundColor: PALETTE.accent },
              { label: "recall", data: ablation.map((a) => a.recall), backgroundColor: PALETTE.warning },
              { label: "false_alarm_rate", data: ablation.map((a) => a.false_alarm_rate), backgroundColor: PALETTE.danger },
            ],
          },
          options: {
            animation: false,
            plugins: { legend: { labels: { color: PALETTE.muted } } },
            scales: {
              x: { ticks: { color: PALETTE.muted }, grid: { color: PALETTE.border } },
              y: { ticks: { color: PALETTE.muted }, grid: { color: PALETTE.border }, beginAtZero: true, max: 1 },
            },
          },
        });
      }
    },
  };
}
