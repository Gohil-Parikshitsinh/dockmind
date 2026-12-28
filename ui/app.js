// ui/app.js — dashboard wiring (Alpine.js component). Owned by ui-builder.
// All data access goes through window.DockmindAPI (ui/api.js) — nothing here calls
// fetch() directly or hardcodes a data path, so flipping api.js's MOCK flag is the
// only change needed to point this UI at a real backend later.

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

const SEVERITY_COLOR = {
  info: "bg-sky-500/20 text-sky-300 border-sky-500/40",
  low: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  medium: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  high: "bg-orange-500/20 text-orange-300 border-orange-500/40",
  critical: "bg-red-500/20 text-red-300 border-red-500/40",
};

const STATUS_COLOR = {
  authorised: "bg-emerald-500/20 text-emerald-300",
  known: "bg-sky-500/20 text-sky-300",
  unknown: "bg-amber-500/20 text-amber-300",
  watchlist: "bg-red-500/20 text-red-300",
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

function dockmindApp() {
  return {
    // ---- state ----
    siteName: "Demo Property",
    summary: { text: "Loading summary...", source: "cached" },
    frames: [],
    alerts: [],
    entities: [],
    logs: [],
    metrics: null,
    telemetryPath: [],

    activeTab: "overview",
    liveFeed: [], // merged log/alert feed entries, newest first
    highlightedFrame: null,

    // frame search filters
    search: { start: "", end: "", object: "", zone: "", q: "" },

    // chat
    chatInput: "",
    chatLog: [], // {role: 'user'|'agent', text, cited, source}

    // draft-a-rule (NL -> YAML, needs human approval; /api/rules/from-text)
    ruleText: "",
    ruleDraft: null, // { yaml, valid, diff, unavailable? }

    // "Replay day" button (/api/run, then listens to /api/stream)
    replayStatus: "",

    // map
    map: null,
    mapMarker: null,
    mapSliderIdx: 0,
    zonePolylines: [],

    stream: null,

    get zoneOptions() {
      return Object.entries(ZONE_DISPLAY);
    },

    get objectOptions() {
      return [...new Set(this.frames.flatMap((f) => f.detections.map((d) => d.cls)))].sort();
    },

    get reviewAlerts() {
      return this.alerts.filter((a) => a.status === "needs_review");
    },

    get liveAlerts() {
      return this.alerts
        .filter((a) => a.status !== "needs_review")
        .slice()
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

    fmtTime,
    fmtZone,
    severityClass(sev) {
      return SEVERITY_COLOR[sev] || "bg-slate-500/20 text-slate-300 border-slate-500/40";
    },
    statusClass(st) {
      return STATUS_COLOR[st] || "bg-slate-500/20 text-slate-300";
    },

    async init() {
      const api = window.DockmindAPI;
      // Every call below is designed to never reject (ui/api.js's graceful
      // 501 handling + the /health fallback to mock data), but this is
      // wrapped anyway as defense-in-depth: a genuine network failure here
      // should leave the dashboard shell visible with its loading-state
      // defaults rather than throwing inside an Alpine x-init and leaving
      // the page half-rendered.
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

      this.$nextTick(() => {
        this.renderMetricsChart();
        this.initMap();
      });

      // Live feed simulation via the SSE stub.
      this.stream = api.createStream();
      this.stream.onLog((log) => {
        this.liveFeed.unshift({ type: "log", ts: log.ts, text: log.message, frame_id: log.frame_id });
        this.liveFeed = this.liveFeed.slice(0, 30);
      });
      this.stream.onAlert((alert) => {
        this.liveFeed.unshift({ type: "alert", ts: alert.ts, text: alert.message, severity: alert.severity });
        this.liveFeed = this.liveFeed.slice(0, 30);
      });
      this.stream.onFrame(() => {
        /* timeline already has all frames in MOCK mode; real mode would append here */
      });
      this.stream.start({ speed: 120 });
    },

    async ackAlert(alert) {
      try {
        const updated = await window.DockmindAPI.ackAlert(alert.alert_id, { status: "ack" });
        Object.assign(alert, updated);
      } catch (e) {
        console.error("ackAlert failed:", e);
      }
    },

    // Review queue Confirm -> "open" / Dismiss -> "false_positive", via the
    // approved `POST /api/alerts/{id}/status` addition (not /ack).
    async confirmReview(alert) {
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "open");
        Object.assign(alert, updated);
      } catch (e) {
        console.error("confirmReview failed:", e);
      }
    },

    async dismissReview(alert) {
      try {
        const updated = await window.DockmindAPI.setAlertStatus(alert.alert_id, "false_positive");
        Object.assign(alert, updated);
      } catch (e) {
        console.error("dismissReview failed:", e);
      }
    },

    jumpToFrame(frameId) {
      this.activeTab = "timeline";
      this.highlightedFrame = frameId;
      this.$nextTick(() => {
        const el = document.getElementById(`frame-${frameId}`);
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
        }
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

    async sendChat() {
      const question = this.chatInput.trim();
      if (!question) return;
      this.chatLog.push({ role: "user", text: question });
      this.chatInput = "";
      // ask() never throws (see ui/api.js) -- on a 501 (Q&A not built yet)
      // it resolves to a friendly "not available yet" answer instead.
      const res = await window.DockmindAPI.ask(question);
      this.chatLog.push({
        role: "agent",
        text: res.answer,
        cited: res.cited_frames || [],
        source: res.source || "fallback",
      });
      this.$nextTick(() => {
        const box = document.getElementById("chat-scroll");
        if (box) box.scrollTop = box.scrollHeight;
      });
    },

    // "Replay day" button -> POST /api/run, then (re)starts the SSE listener
    // so any new events show up in the live feed. Degrades gracefully: P5-2
    // (live replay + SSE) isn't built yet, so this currently always reports
    // "not available yet" rather than crashing.
    async replayDay() {
      this.replayStatus = "Starting replay...";
      const res = await window.DockmindAPI.runScenario({ scenario: "day1", speed: 60 });
      if (res.unavailable || res.started === false) {
        this.replayStatus = "Replay day isn't available yet (live replay/SSE, P5-2, hasn't been built).";
        return;
      }
      this.replayStatus = "Replay started.";
      if (this.stream) this.stream.start({ speed: 120 });
    },

    // "Draft a rule" box -> POST /api/rules/from-text. Always shows the
    // returned YAML/diff and an explicit "requires human approval" note;
    // never writes a rules file itself (no apply action exists here).
    async draftRule() {
      const text = this.ruleText.trim();
      if (!text) return;
      this.ruleDraft = await window.DockmindAPI.getRulesFromText(text);
    },

    renderMetricsChart() {
      // metrics is `{ unavailable: true, ... }` when /api/metrics 501s
      // (eval/results.json not built yet, Phase 6) -- skip chart rendering
      // and let the template show a "not yet available" placeholder instead.
      if (!this.metrics || this.metrics.unavailable || typeof Chart === "undefined") return;
      // Real `/api/metrics` (eval/results.json, Phase 6) nests this under
      // `counts.alerts_by_severity`; the mock file has it at the top level
      // as `counts_by_severity`. Accept either shape rather than crashing.
      const bySeverity =
        (this.metrics.counts && this.metrics.counts.alerts_by_severity) ||
        this.metrics.counts_by_severity ||
        {};
      const ctx1 = document.getElementById("severityChart");
      if (ctx1) {
        new Chart(ctx1, {
          type: "bar",
          data: {
            labels: Object.keys(bySeverity),
            datasets: [
              {
                label: "Alerts by severity",
                data: Object.values(bySeverity),
                backgroundColor: ["#38bdf8", "#34d399", "#fbbf24", "#fb923c", "#f87171"],
              },
            ],
          },
          options: {
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: "#cbd5e1" }, grid: { color: "#334155" } },
              y: { ticks: { color: "#cbd5e1" }, grid: { color: "#334155" } },
            },
          },
        });
      }
      const ctx2 = document.getElementById("ablationChart");
      if (ctx2) {
        const ablation = this.metrics.ablation || [];
        new Chart(ctx2, {
          type: "bar",
          data: {
            labels: ablation.map((a) => a.mode),
            datasets: [
              { label: "precision", data: ablation.map((a) => a.precision), backgroundColor: "#38bdf8" },
              { label: "recall", data: ablation.map((a) => a.recall), backgroundColor: "#34d399" },
              { label: "false_alarm_rate", data: ablation.map((a) => a.false_alarm_rate), backgroundColor: "#f87171" },
            ],
          },
          options: {
            plugins: { legend: { labels: { color: "#cbd5e1" } } },
            scales: {
              x: { ticks: { color: "#cbd5e1" }, grid: { color: "#334155" } },
              y: { ticks: { color: "#cbd5e1" }, grid: { color: "#334155" }, beginAtZero: true, max: 1 },
            },
          },
        });
      }
    },

    initMap() {
      if (typeof L === "undefined") return;
      const el = document.getElementById("siteMap");
      if (!el || this.telemetryPath.length === 0) return;

      const first = this.telemetryPath[0];
      this.map = L.map("siteMap", { attributionControl: false }).setView([first.lat, first.lon], 17);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
      }).addTo(this.map);

      // Illustrative site polygon (convex hull-ish box around the zone points).
      const zonePoints = Object.entries(ZONE_DISPLAY).map(([zid]) => {
        const pt = this.telemetryPath.find((p) => p.zone_id === zid);
        return pt ? [pt.lat, pt.lon] : null;
      }).filter(Boolean);
      if (zonePoints.length > 2) {
        L.polygon(zonePoints, { color: "#64748b", weight: 1, fillOpacity: 0.05 }).addTo(this.map);
      }

      // Zone markers.
      const seenZones = new Set();
      this.telemetryPath.forEach((p) => {
        if (!p.zone_id || seenZones.has(p.zone_id)) return;
        seenZones.add(p.zone_id);
        L.circleMarker([p.lat, p.lon], { radius: 6, color: "#f59e0b", fillOpacity: 0.8 })
          .addTo(this.map)
          .bindTooltip(fmtZone(p.zone_id));
      });

      // Drone path for the whole day.
      const path = this.telemetryPath.map((p) => [p.lat, p.lon]);
      L.polyline(path, { color: "#38bdf8", weight: 2, opacity: 0.8 }).addTo(this.map);

      this.mapMarker = L.marker(path[0]).addTo(this.map);
      this.mapSliderIdx = 0;
      this.updateMapMarker();
    },

    updateMapMarker() {
      if (!this.mapMarker || this.telemetryPath.length === 0) return;
      const p = this.telemetryPath[this.mapSliderIdx];
      this.mapMarker.setLatLng([p.lat, p.lon]);
      this.mapMarker.bindPopup(
        `${fmtTime(p.ts)} — ${fmtZone(p.zone_id)} — alt ${p.alt_m}m, battery ${p.battery_pct}%, mode ${p.mode}`
      );
      if (this.map) this.map.panTo([p.lat, p.lon]);
    },

    get mapPoint() {
      return this.telemetryPath[this.mapSliderIdx] || null;
    },
  };
}
