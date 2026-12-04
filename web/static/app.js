"use strict";
/* Energy dashboard: fills the page from /api/live and keeps it live through /api/events.
   Everything user-provided (device names) goes in as text, never as HTML. */

const SVG = "http://www.w3.org/2000/svg";
const STRINGS = JSON.parse(document.getElementById("strings").textContent);
const LOCALE = STRINGS.locale;
// t("key", {name: value}): the string for key with {name} placeholders filled in
const t = (key, vars = {}) => (STRINGS[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => String(vars[name] ?? ""));
const BILLED_MINIMUM_W = 2500;
const MODES = { zero: t("mode_zero"), to_full: t("mode_to_full"), standby: t("mode_standby") };
// What differs per country (EINK_COUNTRY): the names of the meter's tariffs 1 and 2, and
// the Belgian capacity tariff (the quarter-hour tile)
const COUNTRY = STRINGS.country;
const TARIFF_WORDS = { BE: ["day", "night"], NL: ["low", "normal"] }[COUNTRY];
const TARIFFS = TARIFF_WORDS ? { 1: t(`tariff_${TARIFF_WORDS[0]}`), 2: t(`tariff_${TARIFF_WORDS[1]}`) } : {};
const SPLIT_NAMES = TARIFF_WORDS ? TARIFF_WORDS.map((word) => t(`split_${word}`)) : [t("split_1"), t("split_2")];
const CAPACITY_TARIFF = COUNTRY === "BE";
const split = (t1, t2) => t("today_split", { t1: kwh(t1), t1_name: SPLIT_NAMES[0], t2: kwh(t2 || 0), t2_name: SPLIT_NAMES[1] });
const WIFI_WORDS = [t("wifi_0"), t("wifi_1"), t("wifi_2"), t("wifi_3"), t("wifi_4")];
const WIFI_LIMITS = [-80, -70, -60, -50]; // same as the e-ink panel (wifi.py)
const STALE_FACTOR = 4; // no new state for 4 polls: the display has stopped

const $ = (id) => document.getElementById(id);
let live = null;          // last /api/live payload
let range = "day";
let graphCache = { day: null, week: null, month: null, at: {} };
let todayHours = null;    // [[t, imp, exp], ...] of today, fetched hourly
let editing = null;       // device name being renamed
let showOriginal = false;
let stream = null;

/* ---------- small helpers ---------- */

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "style") node.style.cssText = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function svg(tag, attrs, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  for (const child of children) node.append(child);
  return node;
}

const num = (value, digits = 0) => Number(value).toLocaleString(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits });
const watts = (w) => num(Math.abs(Math.round(w)));
const kw = (w, digits = 1) => num(w / 1000, digits);
const kwh = (value, digits = 1) => num(value, digits);
const clockTime = (t) => new Date(t * 1000).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
const dayName = (t) => new Date(t * 1000).toLocaleDateString(LOCALE, { weekday: "short" }).replace(".", "");
const setText = (id, text) => { const node = $(id); if (node.textContent !== text) node.textContent = text; };
function replace(node, ...children) {
  // Rebuilding unchanged content would only disturb the page (scroll position, hover), so skip it.
  const list = children.flat().filter((c) => c !== null && c !== undefined && c !== false)
    .map((c) => (c instanceof Node ? c : document.createTextNode(String(c))));
  const old = node.childNodes;
  if (list.length === old.length && list.every((child, i) => child.isEqualNode(old[i]))) return;
  node.replaceChildren(...list);
}

function keepScroll(change) {
  // Keep the panel you are looking at where it is while content above it changes size.
  // The browser's own scroll anchoring is off (app.css): it jumps when its anchor is rebuilt,
  // and Safari has none.
  let anchor = null, before = 0;
  for (const tile of document.querySelectorAll("header, .tile")) {
    const rect = tile.getBoundingClientRect();
    if (rect.height && rect.bottom > 0) { anchor = tile; before = rect.top; break; }
  }
  change();
  if (anchor) {
    const shift = anchor.getBoundingClientRect().top - before;
    if (Math.abs(shift) >= 1) window.scrollBy(0, shift);
  }
}
const sameDay = (a, b) => new Date(a * 1000).toDateString() === new Date(b * 1000).toDateString();

function storage(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
  } catch (error) { /* private mode: keep it for this page only */ }
  return null;
}

function since(t) {
  const now = Date.now() / 1000;
  return sameDay(t, now) ? clockTime(t) : new Date(t * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "short" }) + " " + clockTime(t);
}

function duration(seconds) {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  if (days) return t("duration_days", { days, hours });
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? t("duration_hours", { hours, minutes }) : t("duration_minutes", { minutes });
}

function device(name) { return (live?.state?.devices || []).find((d) => d.name === name); }
function meter() { return (live?.state?.devices || []).find((d) => d.role === "meter"); }
function batteries() { return (live?.state?.devices || []).filter((d) => d.role === "battery"); }
function displayName(d) { return d.own || d.label; }

/* ---------- theme ---------- */

const THEME_ICONS = {
  auto: '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor"/></svg>',
  light: '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>',
  dark: '<svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" fill="currentColor"/></svg>',
};
const THEME_NAMES = { auto: t("theme_auto"), light: t("theme_light"), dark: t("theme_dark") };
const THEME_NEXT = { auto: "light", light: "dark", dark: "auto" };
let theme = storage("theme") || "auto";

function applyTheme() {
  if (theme === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
  const button = $("theme");
  button.innerHTML = THEME_ICONS[theme]; // fixed markup, no user data
  const label = t("theme_button", { current: THEME_NAMES[theme], next: THEME_NAMES[THEME_NEXT[theme]] });
  button.setAttribute("aria-label", label);
  button.title = label;
  // the app's title/status bar follows the chosen theme, not only the system's
  for (const meta of document.querySelectorAll('meta[name="theme-color"]')) {
    meta.dataset.media ??= meta.getAttribute("media") || "";
    const dark = theme === "auto" ? meta.dataset.media.includes("dark") : isDark();
    if (theme === "auto") meta.setAttribute("media", meta.dataset.media); else meta.removeAttribute("media");
    meta.content = dark ? "#0f1318" : "#f3f4f6";
  }
  renderScreen();
}

function isDark() {
  return theme === "dark" || (theme === "auto" && window.matchMedia("(prefers-color-scheme: dark)").matches);
}

/* ---------- header and live status ---------- */

function renderHeader() {
  const now = new Date();
  setText("clock", now.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "long" }).replace(".", "") + " · " +
    now.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }));
  const chip = $("live");
  let dot = "dot idle", text = t("live_connecting");
  const state = live?.state;
  if (state) {
    const age = Math.max(0, Date.now() / 1000 - state.t);
    if (age > STALE_FACTOR * (state.poll_s || 10)) { dot = "dot off"; text = t("live_stale", { since: since(state.t) }); }
    else if (!stream) { dot = "dot idle"; text = t("live_connecting"); }
    else if (stream.readyState !== 1) { dot = "dot idle"; text = t("live_reconnecting"); }
    else { dot = "dot"; text = age < 2 ? t("live_just_now") : t("live_ago", { seconds: Math.round(age) }); }
  } else if (live) {
    dot = "dot off"; text = t("live_no_data");
  }
  replace(chip, el("span", { class: dot }), el("span", {}, text));
  if (state) renderQuarterClock();
}

/* ---------- Nu ---------- */

const ARROWS = {
  right: "M4 10h19M17 4l6 6-6 6",
  left: "M24 10H5M11 4l-6 6 6 6",
  none: "M8 10h12",
};

function arrow(node, direction, color) {
  replace(node, svg("path", { d: ARROWS[direction], fill: "none", stroke: color, "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}

function renderNow() {
  const s = live.state.summary;
  const tile = $("tile-now");
  if (!s) { setText("demand", "–"); return; }
  const stale = s.meter_offline_since && Date.now() / 1000 - s.meter_offline_since >= 60;
  tile.classList.toggle("stale", !!stale);
  $("meter-stale").hidden = !stale;
  if (stale) setText("meter-stale", t("meter_stale", { since: since(s.meter_offline_since) }));
  const tariff = TARIFFS[s.tariff];
  $("tariff").hidden = !tariff;
  if (tariff) setText("tariff", tariff);
  // live version of "Zonder net": the grid delivers (next to) nothing right now
  $("grid-free-now").hidden = !!stale || s.grid_w > (live.grid_free?.threshold_w ?? 50);

  const surplus = s.demand_w < 0;
  replace($("demand-label"), (surplus ? t("demand_surplus") : t("demand_demand")) + " ", el("span", {}, t("demand_suffix")));
  $("demand-label").style.color = surplus ? "var(--export)" : "var(--import)";
  replace($("demand"), watts(s.demand_w), el("small", {}, " W"));

  const importing = s.grid_w > 0;
  setText("grid-w", `${watts(s.grid_w)} W`);
  $("grid-w").className = "value " + (importing ? "c-import" : "c-export");
  setText("grid-what", Math.abs(s.grid_w) < 1 ? t("balanced") : importing ? t("word_import") : t("word_export"));
  arrow($("arrow-grid"), Math.abs(s.grid_w) < 1 ? "none" : importing ? "right" : "left", importing ? "var(--import)" : "var(--export)");

  setText("house-w", `${watts(s.demand_w)} W`);
  setText("house-what", surplus ? t("house_surplus") : t("house_usage"));

  const charging = s.battery_w > 30, discharging = s.battery_w < -30;
  setText("bat-w", `${watts(s.battery_w)} W`);
  setText("bat-what", charging ? t("bat_charging") : discharging ? t("bat_discharging") : t("mode_standby"));
  arrow($("arrow-bat"), charging ? "right" : discharging ? "left" : "none", charging || discharging ? "var(--battery)" : "var(--muted)");
}

/* ---------- Kwartier ---------- */

function renderQuarterClock() {
  const left = 900 - Math.floor(Date.now() / 1000) % 900;
  setText("quarter-left", t("quarter_left", { time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` }));
}

function quarterAlert(s) {
  return s && s.room_w !== null && s.room_w !== undefined && s.room_w <= Math.max(s.grid_w, 0);
}

function renderQuarter() {
  const s = live.state.summary;
  if (!s) return;
  const peak = s.peak_w ?? 0;
  const limit = Math.max(peak, BILLED_MINIMUM_W);
  const quarter = s.quarter_w ?? 0;
  const alert = quarterAlert(s);
  const caution = !alert && s.room_w !== null && s.room_w !== undefined && s.room_w < 2 * Math.max(s.grid_w, 0);
  const chip = $("quarter-chip");
  chip.className = "chip " + (alert ? "alert" : caution ? "caution" : "ok");
  setText("quarter-chip", alert ? t("quarter_new_peak_threat") : caution ? t("quarter_caution") : t("quarter_ok"));
  document.title = alert ? t("title_peak_alert") : t("app_short_name");

  replace($("quarter-kw"), kw(quarter, 2), el("small", {}, " kW"));
  const scale = Math.max(limit, quarter) * 1.12;
  const fill = $("quarter-fill");
  fill.style.width = `${Math.min(100, (quarter / scale) * 100)}%`;
  fill.style.background = alert ? "var(--warn)" : "var(--import)";
  const minAt = (BILLED_MINIMUM_W / scale) * 100, peakAt = (peak / scale) * 100;
  const marks = [el("span", { style: "left: 0" }, "0")];
  if (peak < BILLED_MINIMUM_W) {
    marks.push(el("div", { class: "mark peak", style: `left: ${peakAt}%` }));
    marks.push(el("div", { class: "mark", style: `left: ${minAt}%` }));
    marks.push(el("span", { style: `left: ${minAt}%; transform: translateX(-50%); color: var(--text); font-weight: 600` }, t("min_mark", { value: kw(BILLED_MINIMUM_W) })));
  } else {
    marks.push(el("div", { class: "mark", style: `left: ${minAt}%` }));
    marks.push(el("div", { class: "mark peak", style: `left: ${peakAt}%` }));
    if (peakAt - minAt > 18) marks.push(el("span", { style: `left: ${minAt}%; transform: translateX(-50%)` }, t("min_mark", { value: kw(BILLED_MINIMUM_W) })));
    marks.push(el("span", { style: `left: ${peakAt}%; transform: translateX(-50%); color: var(--text); font-weight: 600` }, t("peak_mark", { value: kw(peak) })));
  }
  replace($("quarter-marks"), marks);

  // near the end of a quarter the room grows without limit; beyond 10 kW it means "no risk"
  setText("room", s.room_w === null || s.room_w === undefined ? "–" : s.room_w > 10000 ? t("room_more") : `${kw(s.room_w)} kW`);
  const months = live.peaks?.months || [];
  const current = months[months.length - 1];
  const at = current?.at ? " · " + new Date(current.at).toLocaleString(LOCALE, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
  setText("peak", `${kw(peak)} kW${at}`);

  // last 2 hours per quarter, against the billed limit
  const quarters = (live.state.quarters || []).slice(-9);
  const top = Math.max(limit, ...quarters.map((q) => q[1])) * 1.1;
  const bars = quarters.map((q, i) => el("div", {
    class: "bar" + (i === quarters.length - 1 ? " running" : ""),
    style: `height: ${Math.max(1, (q[1] / top) * 100)}%; ${q[1] > limit ? "background: var(--warn)" : ""}`,
    title: `${clockTime(q[0])}: ${kw(q[1], 2)} kW`,
  }));
  replace($("quarter-bars"), el("div", { class: "limit", style: `bottom: ${(limit / top) * 100}%` }), bars.length ? bars : el("span", { class: "sub" }, t("quarters_filling")));

  // the last 12 monthly peaks
  const avg = live.peaks?.billed_average_w;
  setText("year-avg", avg ? `${kw(avg)} kW` : "–");
  const yearTop = Math.max(BILLED_MINIMUM_W, ...months.map((m) => m.peak_w)) * 1.1;
  replace($("year-bars"),
    el("div", { class: "limit", style: `bottom: ${(BILLED_MINIMUM_W / yearTop) * 100}%` }),
    months.map((m, i) => el("div", {
      class: "bar" + (i === months.length - 1 ? " running" : ""),
      style: `height: ${Math.max(1, (m.peak_w / yearTop) * 100)}%`,
      title: `${m.month}: ${kw(m.peak_w)} kW`,
    })));
  const monthLabel = (m) => new Date(m.month + "-01T12:00").toLocaleDateString(LOCALE, { month: "short" }).replace(".", "");
  replace($("year-labels"), months.length ? [el("span", {}, monthLabel(months[0])), el("span", {}, monthLabel(months[months.length - 1]))] : []);
  setText("year-note", months.length < 12
    ? t("year_note_partial", { count: months.length, min: kw(BILLED_MINIMUM_W) })
    : t("year_note_full", { min: kw(BILLED_MINIMUM_W) }));
}

/* ---------- Batterijen ---------- */

function renderBatteries() {
  const s = live.state.summary;
  const list = batteries();
  $("tile-batteries").hidden = !list.length;
  if (!list.length || !s) return;
  const parts = [];
  if (s.soc !== null && s.soc !== undefined) parts.push(el("b", { style: "color: var(--text)" }, `${num(s.soc)} %`), ` · ${t("bat_summary_kwh", { left: kwh(s.kwh_left), capacity: kwh(s.capacity_kwh) })}`);
  if (s.note) parts.push(" · ", s.note.replace("±", "± "));
  replace($("bat-summary"), parts);

  replace($("bat-cards"), list.map((d) => {
    const r = d.reading || {};
    const today = live.today?.[d.name] || {};
    const power = r.power_w ?? 0;
    const state = power > 30 ? t("bat_state_charging", { watts: watts(power) }) : power < -30 ? t("bat_state_discharging", { watts: watts(power) }) : t("mode_standby");
    const perCycle = r.cycles ? r.energy_export_kwh / r.cycles : null;
    const soc = r.state_of_charge_pct;
    return el("div", { class: "card" + (d.online ? "" : " stale") },
      el("div", { class: "card-head" }, el("b", {}, displayName(d)),
        el("span", { class: d.online ? "sub" : "sub c-warn" }, d.online ? `${d.name.split("-")[1]} · ${t("word_online")}` : t("gone_since", { since: since(d.offline_since) }))),
      el("div", { class: "soc-row" },
        el("div", { class: "mid" }, soc === undefined ? "–" : num(soc), el("small", {}, " %")),
        el("div", { class: "soc-bar" }, el("div", { style: `width: ${Math.max(0, Math.min(100, soc || 0))}%` }))),
      el("div", { class: "row" }, el("span", { class: "c-battery", style: "font-weight: 600; color: var(--battery)" }, state),
        el("span", {}, MODES[live.state.summary.mode] || "")),
      el("div", { class: "stats3 label" },
        el("div", {}, t("today_in"), el("b", {}, `${kwh(today.energy_import_kwh || 0)} kWh`)),
        el("div", {}, t("today_out"), el("b", {}, `${kwh(today.energy_export_kwh || 0)} kWh`)),
        el("div", { title: r.cycles ? t("cycles_title", { cycles: r.cycles, kwh: kwh(r.energy_export_kwh, 0) }) : "" }, t("per_cycle"),
          el("b", {}, perCycle ? `${kwh(perCycle, 2)} kWh` : "–"))));
  }));
}

/* ---------- graphs ---------- */

function attachTooltip(container, count, describe, xOf) {
  const tip = el("div", { class: "tooltip", hidden: true });
  container.append(tip);
  const area = container.querySelector("[data-hit]");
  const cursor = container.querySelector(".cursor");
  const show = (event) => {
    const box = area.getBoundingClientRect();
    const ratio = Math.min(0.9999, Math.max(0, (event.clientX - box.left) / box.width));
    const index = Math.floor(ratio * count);
    const text = describe(index);
    if (!text) { tip.hidden = true; return; }
    tip.textContent = text;
    tip.hidden = false;
    const x = (xOf ? xOf(index) : (index + 0.5) / count) * box.width;
    const left = box.left - container.getBoundingClientRect().left + x;
    tip.style.left = `${Math.min(Math.max(left, tip.offsetWidth / 2), container.clientWidth - tip.offsetWidth / 2)}px`;
    tip.style.top = "-8px";
    if (cursor) { cursor.setAttribute("x1", xOf(index) * 1000); cursor.setAttribute("x2", xOf(index) * 1000); cursor.style.display = ""; }
  };
  const hide = () => { tip.hidden = true; if (cursor) cursor.style.display = "none"; };
  area.addEventListener("pointermove", show);
  area.addEventListener("pointerdown", show);
  area.addEventListener("pointerleave", (event) => { if (event.pointerType === "mouse") hide(); });
}

function scaleStep(value) { return Math.max(500, Math.ceil(value / 500) * 500); }

function drawDayGraph(points) {
  const box = $("graph");
  if (!points || points.length < 2) {
    replace(box, el("div", { class: "empty" }, t("graph_empty_day")));
    return;
  }
  const end = Date.now() / 1000, start = end - 86400;
  const x = (t) => Math.min(1000, Math.max(0, ((t - start) / 86400) * 1000));
  const up = scaleStep(Math.max(0, ...points.map((p) => p[1])));
  const maxDown = Math.max(0, ...points.map((p) => -p[1]));
  const down = maxDown > 0 ? scaleStep(maxDown) : 0;
  const zero = (200 * up) / (up + down);
  const gap = 4;
  let imp = `M${x(points[0][0])} ${zero - gap}`, exp = `M${x(points[0][0])} ${zero + gap}`, soc = "";
  for (const [t, w, charge] of points) {
    const yi = w > 0 ? zero - gap - (w / up) * (zero - gap) : zero - gap;
    const ye = w < 0 && down ? zero + gap + (-w / down) * (200 - zero - gap) : zero + gap;
    imp += ` L${x(t).toFixed(1)} ${yi.toFixed(1)}`;
    exp += ` L${x(t).toFixed(1)} ${ye.toFixed(1)}`;
    if (charge !== null && charge !== undefined) soc += `${x(t).toFixed(1)},${(200 - charge * 2).toFixed(1)} `;
  }
  const last = x(points[points.length - 1][0]);
  imp += ` L${last} ${zero - gap} Z`;
  exp += ` L${last} ${zero + gap} Z`;
  const chart = svg("svg", { viewBox: "0 0 1000 200", preserveAspectRatio: "none", role: "img", "aria-label": t("graph_aria_day"), "data-hit": "" },
    svg("path", { d: imp, fill: "var(--import)" }),
    svg("path", { d: exp, fill: "var(--export)" }),
    svg("line", { x1: 0, x2: 1000, y1: zero, y2: zero, stroke: "var(--text)", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" }),
    svg("polyline", { points: soc.trim(), fill: "none", stroke: "var(--battery)", "stroke-width": 2, "stroke-dasharray": "2 4", "vector-effect": "non-scaling-stroke" }),
    svg("line", { class: "cursor", x1: 0, x2: 0, y1: 0, y2: 200, "vector-effect": "non-scaling-stroke", style: "display: none" }));
  const times = [];
  for (let i = 0; i <= 4; i++) {
    const tick = start + i * 6 * 3600;
    times.push(el("span", {}, i === 4 ? t("graph_now") : i === 0 ? [el("span", { class: "wide" }, t("graph_yesterday") + " "), clockTime(tick)] : clockTime(tick)));
  }
  const axis = el("div", { class: "axis" },
    zero > 22 ? el("span", { style: "top: 0" }, `${kw(up)} kW`) : null,
    el("span", { class: "zero", style: `top: calc(${zero / 2}% - 7px)` }, "0"),
    down && 200 - zero > 22 ? el("span", { style: "bottom: 0" }, `−${kw(down)} kW`) : null);
  const container = el("div", { class: "chart" }, el("div", { class: "chart-main" }, chart, el("div", { class: "times" }, times)), axis);
  replace(box, container);
  const byX = points.map((p) => x(p[0]) / 1000);
  attachTooltip(container, 1000, (index) => {
    const target = start + (index / 1000) * 86400;
    let best = null;
    for (const p of points) if (!best || Math.abs(p[0] - target) < Math.abs(best[0] - target)) best = p;
    if (!best || Math.abs(best[0] - target) > 600) return null;
    const what = best[1] >= 0 ? t("tip_import", { watts: watts(best[1]) }) : t("tip_export", { watts: watts(best[1]) });
    const charge = best[2] === null || best[2] === undefined ? "" : ` · ${t("tip_battery", { pct: num(best[2]) })}`;
    return `${clockTime(best[0])} · ${what}${charge}`;
  }, (index) => {
    const target = start + (index / 1000) * 86400;
    let best = 0;
    points.forEach((p, i) => { if (Math.abs(p[0] - target) < Math.abs(points[best][0] - target)) best = i; });
    return byX[best];
  });
}

function barChart(rows, { height = 220, imp, exp, describe, labels, gapPx = 1, small = false, spread = false }) {
  const maxImp = Math.max(0.001, ...rows.map(imp));
  const maxExp = Math.max(0.001, ...rows.map(exp));
  const total = maxImp + maxExp;
  const zero = (200 * maxImp) / total;
  const gap = 4, n = rows.length, width = 1000 / n;
  const inner = Math.max(0.5, width - gapPx * (1000 / 600));
  const shapes = [];
  rows.forEach((row, i) => {
    const a = imp(row), b = exp(row);
    const x0 = i * width + (width - inner) / 2;
    if (a > 0) { const h = (a / maxImp) * (zero - gap); shapes.push(svg("rect", { x: x0, y: zero - gap - h, width: inner, height: h, fill: "var(--import)" })); }
    if (b > 0) { const h = (b / maxExp) * (200 - zero - gap); shapes.push(svg("rect", { x: x0, y: zero + gap, width: inner, height: h, fill: "var(--export)" })); }
  });
  const chart = svg("svg", { viewBox: "0 0 1000 200", preserveAspectRatio: "none", role: "img", "aria-label": t("graph_aria_bars"), "data-hit": "", style: `height: ${height}px` },
    ...shapes,
    svg("line", { x1: 0, x2: 1000, y1: zero, y2: zero, stroke: "var(--text)", "stroke-width": 1.5, "vector-effect": "non-scaling-stroke" }));
  const container = el("div", { class: "chart" + (small ? " chart-small" : "") }, el("div", { class: "chart-main" }, chart,
    el("div", { class: spread ? "times" : "times even" }, labels.map((label) => el("span", {}, label)))));
  attachTooltip(container, n, (index) => rows[index] ? describe(rows[index]) : null, (index) => (index + 0.5) / n);
  return container;
}

function drawWeek(hours) {
  const box = $("graph");
  if (!hours || !hours.length) {
    replace(box, el("div", { class: "empty" }, t("graph_empty_week")));
    return;
  }
  const end = Math.floor(Date.now() / 3600000) * 3600, start = end - 7 * 24 * 3600;
  const byHour = new Map(hours.map((h) => [h[0], h]));
  const rows = [];
  for (let t = start; t < end; t += 3600) rows.push(byHour.get(t) || [t, 0, 0]);
  const labels = [];
  for (let d = 0; d < 7; d++) labels.push(dayName(start + d * 86400 + 43200));
  replace(box, barChart(rows, {
    imp: (r) => r[1], exp: (r) => r[2], labels, gapPx: 0,
    describe: (r) => t("tip_week", { day: dayName(r[0]), from: clockTime(r[0]), to: clockTime(r[0] + 3600), imp: kwh(r[1], 2), exp: kwh(r[2], 2) }),
  }));
}

function drawMonth(days) {
  const box = $("graph");
  if (!days || !days.length) {
    replace(box, el("div", { class: "empty" }, t("graph_empty_month")));
    return;
  }
  const label = (iso) => new Date(iso + "T12:00").toLocaleDateString(LOCALE, { day: "numeric", month: "short" }).replace(".", "");
  const step = Math.max(1, Math.ceil(days.length / 5));
  const labels = days.map((d, i) => (i % step === 0 ? label(d[0]) : ""));
  replace(box, barChart(days, {
    imp: (r) => r[1], exp: (r) => r[2], labels, gapPx: 4,
    describe: (r) => t("tip_day", { day: label(r[0]), imp: kwh(r[1]), exp: kwh(r[2]) }) + (r[3] ? ` · ${t("tip_gas", { gas: num(r[3], 2) })}` : ""),
  }));
}

async function getJSON(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (response.status === 401) { location.href = "/login"; throw new Error(t("login_required")); }
  if (!response.ok) throw new Error(response.status);
  return response.json();
}

async function renderGraph(force) {
  $("legend-soc").hidden = range !== "day";
  const maxAge = { day: 120, week: 1800, month: 1800 }[range];
  const fresh = graphCache[range] && Date.now() / 1000 - (graphCache.at[range] || 0) < maxAge;
  if (!fresh || force) {
    const url = { day: "/api/graph", week: "/api/hours?days=7", month: "/api/days?days=30" }[range];
    try {
      graphCache[range] = await getJSON(url);
      graphCache.at[range] = Date.now() / 1000;
    } catch (error) {
      if (!graphCache[range]) { replace($("graph"), el("div", { class: "empty" }, t("graph_not_loaded"))); return; }
    }
  }
  keepScroll(() => {
    if (range === "day") drawDayGraph(graphCache.day);
    if (range === "week") drawWeek(graphCache.week);
    if (range === "month") drawMonth(graphCache.month);
  });
}

/* ---------- Vandaag ---------- */

function renderToday() {
  const m = meter();
  const tod = (m && live.today?.[m.name]) || {};
  const imp = tod.energy_import_kwh, exp = tod.energy_export_kwh;
  replace($("t-import"), imp === undefined ? "–" : kwh(imp), el("small", {}, " kWh"));
  replace($("t-export"), exp === undefined ? "–" : kwh(exp), el("small", {}, " kWh"));
  setText("t-import-split", tod.energy_import_t1_kwh !== undefined ? split(tod.energy_import_t1_kwh, tod.energy_import_t2_kwh) : "");
  setText("t-export-split", tod.energy_export_t1_kwh !== undefined ? split(tod.energy_export_t1_kwh, tod.energy_export_t2_kwh) : "");
  const net = imp !== undefined && exp !== undefined ? imp - exp : undefined;
  replace($("t-net"), net === undefined ? "–" : (net < 0 ? "−" : "") + kwh(Math.abs(net)), el("small", {}, net !== undefined && net < 0 ? ` ${t("today_net_back")}` : " kWh"));
  $("t-gas-box").hidden = tod.gas_m3 === undefined;
  if (tod.gas_m3 !== undefined) replace($("t-gas"), num(tod.gas_m3, 2), el("small", {}, " m³"));

  // time without the grid: graph slots (160 s averages) of today that took at most ~50 W
  const free = live.grid_free;
  $("t-free-box").hidden = !free;
  if (free) {
    const h = Math.floor(free.free_s / 3600), min = Math.floor(free.free_s % 3600 / 60);
    replace($("t-free"), h ? t("hours_minutes", { hours: h, minutes: String(min).padStart(2, "0") }) : `${min}`, el("small", {}, h ? "" : ` ${t("unit_min")}`));
    const share = Math.round(100 * free.free_s / free.measured_s);
    const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
    const partly = free.since > midnight.getTime() / 1000 + 900; // the Pi restarted today: say since when
    setText("t-free-share", partly ? t("free_share_since", { share, since: clockTime(free.since) }) : t("free_share", { share }));
  }

  // what the batteries delivered, as a share of everything that did not come straight from the sun
  const batOut = batteries().reduce((sum, d) => sum + (live.today?.[d.name]?.energy_export_kwh || 0), 0);
  const fromBat = batteries().some((d) => live.today?.[d.name]?.energy_export_kwh !== undefined);
  $("t-bat-box").hidden = !fromBat || imp === undefined;
  if (fromBat && imp !== undefined) {
    const total = batOut + imp;
    replace($("t-bat"), total > 0 ? String(Math.round(100 * batOut / total)) : "–", el("small", {}, " %"));
    setText("t-bat-split", t("today_bat_split", { bat: kwh(batOut), grid: kwh(imp) }));
  }

  // hourly bars for today: finished hours from the summaries, the running hour from the live state
  const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  const startT = midnight.getTime() / 1000;
  const rows = [];
  const byHour = new Map((todayHours || []).map((h) => [h[0], h]));
  const running = live.state.hour;
  let runningRow = null;
  if (running && m) {
    const c = running.dev?.[m.name]?.c || {};
    const delta = (f) => (c[f] ? c[f][1] - c[f][0] : 0);
    runningRow = [running.t, delta("energy_import_kwh"), delta("energy_export_kwh")];
  }
  for (let h = 0; h < 24; h++) {
    const hourT = startT + h * 3600;
    if (runningRow && Math.abs(runningRow[0] - hourT) < 1800) rows.push(runningRow);
    else rows.push(byHour.get(hourT) || [hourT, 0, 0]);
  }
  replace($("today-chart"), barChart(rows, {
    height: 90, small: true, imp: (r) => r[1], exp: (r) => r[2], gapPx: 2, labels: ["00", "06", "12", "18", "24"], spread: true,
    describe: (r) => t("tip_hour", { from: clockTime(r[0]), to: clockTime(r[0] + 3600), imp: kwh(r[1], 2), exp: kwh(r[2], 2) }),
  }));
}

async function refreshTodayHours() {
  try { todayHours = await getJSON("/api/hours?days=1"); } catch (error) { /* keep the old ones */ }
  if (live?.state) keepScroll(renderToday);
}

/* ---------- Aansluiting ---------- */

function renderConnection() {
  const m = meter();
  const box = $("connection");
  if (!m) { replace(box, el("div", { class: "sub" }, t("no_p1_meter"))); return; }
  const r = m.reading || {};
  const phases = Object.keys(r).filter((k) => /^voltage_l\d_v$/.test(k)).sort().map((k) => k.match(/l(\d)/)[1]);
  const ranges = live.voltage_today || {};
  setText("phase-count", phases.length === 1 ? t("phase_one") : t("phase_many", { count: phases.length }));
  const band = (volt, range) => {
    const pos = (v) => Math.min(100, Math.max(0, ((v - 207) / 46) * 100));
    return el("div", {},
      el("div", { class: "band" },
        range ? el("div", { class: "range", style: `left: ${pos(range[0])}%; width: ${Math.max(1, pos(range[1]) - pos(range[0]))}%` }) : null,
        el("div", { class: "now", style: `left: ${pos(volt)}%` })),
      el("div", { class: "times", style: "margin-top: 6px" }, el("span", {}, "207 V"), el("span", {}, "230 V"), el("span", {}, "253 V")));
  };
  if (phases.length <= 1) {
    const volt = r.voltage_l1_v;
    const range = ranges.voltage_l1_v;
    const inside = !range || (range[0] >= 207 && range[1] <= 253);
    replace(box,
      el("div", { style: "display: flex; flex-direction: column; gap: 14px" },
        el("div", { class: "mid" }, volt === undefined ? "–" : num(volt, 1), el("small", {}, " V")),
        volt === undefined ? null : band(volt, range),
        range ? el("div", { class: inside ? "sub" : "sub c-warn" },
          t("voltage_range", { low: num(range[0], 1), high: num(range[1], 1), verdict: inside ? t("within_norm") : t("outside_norm") })) : null,
        el("div", { class: "stats" },
          el("div", {}, el("div", { class: "label" }, t("label_current")), el("div", { class: "value" }, r.current_a === undefined ? "–" : `${num(r.current_a, 1)} A`)),
          el("div", {}, el("div", { class: "label" }, t("label_power")), el("div", { class: "value" }, r.power_w === undefined ? "–" : `${watts(r.power_w)} W`)))));
    return;
  }
  const maxCurrent = Math.max(1, ...phases.map((p) => Math.abs(r[`current_l${p}_a`] || 0)));
  replace(box, el("div", { class: "phases" }, phases.map((p) => {
    const current = Math.abs(r[`current_l${p}_a`] || 0);
    return el("div", { class: "phase" }, el("b", {}, `L${p}`),
      el("div", { class: "track" }, el("div", { class: "fill", style: `width: ${(current / maxCurrent) * 100}%; background: var(--battery)` })),
      el("span", {}, `${num(r[`voltage_l${p}_v`] || 0, 1)} V · ${num(current, 1)} A · ${watts(r[`power_l${p}_w`] || 0)} W`));
  })));
}

/* ---------- Systeem ---------- */

function wifiBars(dbm) { return WIFI_LIMITS.filter((limit) => dbm >= limit).length; }

function wifiIcon(bars) {
  return svg("svg", { width: 20, height: 16, viewBox: "0 0 20 16", "aria-hidden": "true" },
    ...[0, 1, 2, 3].map((i) => svg("rect", { x: i * 5.5, y: 11 - i * 3.6 > 0 ? 11 - i * 3.6 : 0, width: 3.5, height: 5 + i * 3.6, rx: 1,
      fill: i < bars ? "var(--text)" : "var(--line)" })));
}

function powerSupply(flags) {
  if (flags === undefined) return ["–", ""];
  if (flags & 0x1) return [t("power_low"), "c-warn"];
  if (flags & 0x10000) return [t("power_was_low"), "c-caution"];
  return [t("power_ok"), "c-export"];
}

function renderSystem() {
  const pi = live.state.pi || {};
  const stat = (label, value, cls) => el("div", {}, el("div", { class: "label" }, label), el("div", { class: "value " + (cls || "") }, value));
  const [supply, supplyClass] = powerSupply(pi.throttled);
  const bars = pi.wifi_dbm === undefined ? null : wifiBars(pi.wifi_dbm);
  const hot = pi.temp_c >= 70;
  replace($("pi-stats"),
    stat(t("sys_temperature"), pi.temp_c === undefined ? "–" : `${num(pi.temp_c)} °C`, hot ? "c-warn" : ""),
    stat(t("sys_cpu"), pi.cpu_pct === undefined ? "–" : `${num(pi.cpu_pct, 1)} %`),
    stat(t("sys_memory"), pi.ram_used_mb === undefined ? "–" : `${pi.ram_used_mb} / ${pi.ram_total_mb} MB`),
    el("div", {}, el("div", { class: "label" }, t("sys_wifi")),
      bars === null ? el("div", { class: "value" }, "–") :
        el("div", { class: "wifi" }, wifiIcon(bars), el("span", { class: "value " + (bars <= 1 ? "c-warn" : "") }, WIFI_WORDS[bars])),
      bars === null ? null : el("div", { class: "sub" }, `${pi.wifi_dbm} dBm`)),
    stat(t("sys_uptime"), pi.uptime_s === undefined ? "–" : duration(pi.uptime_s)),
    stat(t("sys_power_supply"), supply, supplyClass));

  const list = live.state.devices || [];
  const online = list.filter((d) => d.online).length;
  const chip = $("online-chip");
  chip.className = "chip " + (online === list.length ? "ok" : "caution");
  setText("online-chip", t("online_count", { online, total: list.length }));

  if (editing && document.activeElement && document.activeElement.closest?.("#devices")) return; // don't disturb typing
  replace($("devices"), list.map((d) => deviceRow(d)));
}

function deviceRow(d) {
  if (editing === d.name) return el("div", { class: "device" }, nameForm(d, () => { editing = null; renderSystem(); }));
  return el("div", { class: "device" },
    el("span", { class: "dot" + (d.online ? "" : " off") }),
    el("span", { class: "name", title: d.name }, displayName(d)),
    el("span", { class: "seen" }, d.online ? t("word_online") : t("gone_since", { since: since(d.offline_since) })),
    el("button", { type: "button", class: "link-button", "aria-label": t("rename_aria", { name: displayName(d) }), onclick: () => { editing = d.name; renderSystem(); $("devices").querySelector("input")?.focus(); } }, t("rename_button")));
}

function nameForm(d, done) {
  const input = el("input", { type: "text", maxlength: 16, value: d.own || "", placeholder: d.name.split("-")[1], "aria-label": t("name_aria", { name: d.name }) });
  const note = el("div", { class: "form-note" }, t("name_note"));
  const form = el("form", { class: "name-form", onsubmit: async (event) => {
    event.preventDefault();
    note.className = "form-note";
    note.textContent = t("saving");
    try {
      const response = await fetch("/api/name", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ device: d.name, own: input.value }) });
      if (!response.ok) throw new Error(await response.text());
      note.textContent = t("saved");
      d.own = input.value.trim();
      setTimeout(done, 600);
    } catch (error) {
      note.className = "form-note error";
      note.textContent = t("save_failed", { error: error.message });
    }
  } },
  input, el("button", { type: "submit", class: "button" }, t("save_button")),
  el("button", { type: "button", class: "button quiet", onclick: done }, t("cancel_button")), note);
  return form;
}

/* ---------- Koppelen ---------- */

let pairingNamed = new Set();
let pairingAsked = false; // "Start pairing" was pressed; waiting for the display to open the window

// While the window is open: the checklist. After it closed with devices left unpaired:
// those devices and a button that asks the display to open the window again.
function renderPairing() {
  const pairing = live.state.pairing || {};
  const items = pairing.items || [];
  const unpaired = items.filter((item) => !item.paired);
  const fresh = items.filter((item) => item.paired && !item.own && !pairingNamed.has(item.name) && item.name.startsWith("battery-") && pairing.active);
  const show = pairing.active || unpaired.length > 0;
  $("pairing").hidden = !show;
  if (!show) return;
  if (pairing.active) pairingAsked = false;
  $("pairing-left").hidden = !pairing.active;
  setText("pairing-left", t("pairing_left", { minutes: Math.max(1, Math.round(pairing.remaining_s / 60)) }));
  setText("pairing-text", pairing.active ? t("pairing_text") : t("pairing_missed_text"));
  $("pairing-start").hidden = pairing.active;
  const button = $("pairing-start-button");
  button.disabled = pairingAsked;
  button.textContent = pairingAsked ? t("pairing_starting") : t("pairing_start_button");
  if (document.activeElement && document.activeElement.closest?.("#pairing-list")) return;
  replace($("pairing-list"), (pairing.active ? items : unpaired).map((item) => el("div", { class: "check" },
    el("span", { class: "box" + (item.paired ? " done" : "") }, item.paired ? "✓" : ""),
    el("span", { style: "flex: 1; min-width: 0" }, item.own || item.label),
    el("span", { class: "sub" }, item.paired ? t("pairing_paired") : pairing.active ? t("pairing_waiting") : t("pairing_not_paired")),
    fresh.includes(item) ? nameForm({ name: item.name, own: "" }, () => { pairingNamed.add(item.name); renderPairing(); }) : null)));
}

async function startPairing() {
  const note = $("pairing-start-note");
  note.className = "form-note";
  note.textContent = "";
  pairingAsked = true;
  renderPairing();
  try {
    const response = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    if (response.status === 401) { location.href = "/login"; return; }
    if (!response.ok) throw new Error(await response.text());
    // the display looks for the request every poll (10 s); it opens nothing if the device is gone
    setTimeout(() => {
      if (!pairingAsked) return;
      pairingAsked = false;
      note.className = "form-note error";
      note.textContent = t("pairing_start_no_window");
      renderPairing();
    }, 30000);
  } catch (error) {
    pairingAsked = false;
    note.className = "form-note error";
    note.textContent = t("pairing_start_failed", { error: error.message });
    renderPairing();
  }
}

/* ---------- Scherm ---------- */

let frameStamp = null;

function renderScreen() {
  const button = $("eink");
  if (!button) return;
  const dark = isDark();
  button.classList.toggle("original", showOriginal);
  button.setAttribute("aria-label", dark && !showOriginal ? t("show_original_colours") : t("show_dark_adapted"));
  setText("eink-caption", dark
    ? (showOriginal ? t("caption_original") : t("caption_inverted"))
    : t("caption_light"));
  if (live?.state && live.state.t !== frameStamp) {
    frameStamp = live.state.t;
    $("eink-img").src = `/frame.png?t=${Math.round(frameStamp)}`;
  }
}

/* ---------- wiring ---------- */

let lastHour = null;

function render() {
  keepScroll(renderAll);
}

function renderAll() {
  renderHeader();
  if (!live?.state) return;
  renderNow();
  if (CAPACITY_TARIFF) renderQuarter();
  renderBatteries();
  renderToday();
  renderConnection();
  renderSystem();
  renderPairing();
  renderScreen();
  const hour = Math.floor(Date.now() / 3600000);
  if (hour !== lastHour) {
    lastHour = hour;
    refreshTodayHours();
    renderGraph(true);
  } else if (range === "day") {
    renderGraph(false);
  }
}

function connect() {
  if (stream) stream.close();
  stream = new EventSource("/api/events");
  stream.onmessage = (event) => {
    try { live = JSON.parse(event.data); } catch (error) { return; }
    render();
  };
  stream.onerror = () => {
    keepScroll(renderHeader);
    // a refused stream (e.g. logged out elsewhere) is not retried by the browser: find out why
    if (stream && stream.readyState === EventSource.CLOSED) getJSON("/api/live").then(() => setTimeout(connect, 5000)).catch(() => {});
  };
  stream.onopen = () => keepScroll(renderHeader);
}

function disconnect() {
  if (stream) { stream.close(); stream = null; }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) disconnect(); else connect();
});

window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);

document.addEventListener("DOMContentLoaded", () => {
  $("theme").addEventListener("click", () => {
    theme = THEME_NEXT[theme];
    storage("theme", theme === "auto" ? null : theme);
    applyTheme();
  });
  $("eink").addEventListener("click", () => { showOriginal = !showOriginal; renderScreen(); });
  $("pairing-start-button").addEventListener("click", startPairing);
  for (const tab of document.querySelectorAll(".tabs [data-range]")) {
    tab.addEventListener("click", () => {
      range = tab.dataset.range;
      for (const other of document.querySelectorAll(".tabs [data-range]")) other.setAttribute("aria-selected", other === tab ? "true" : "false");
      renderGraph(false);
    });
  }
  applyTheme();
  $("tile-quarter").hidden = !CAPACITY_TARIFF;
  getJSON("/api/live").then((payload) => { live = payload; render(); }).catch(() => renderHeader());
  setTimeout(() => { if (!document.hidden) connect(); }, 2000); // first paint from /api/live, then go live
  setInterval(() => keepScroll(renderHeader), 1000);
});
