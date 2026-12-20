// Same origin by default. Use ?api=https://... to host these files elsewhere.
const API = (new URLSearchParams(location.search).get("api") || new URL(".", location.href).href).replace(/\/+$/, "");
const POLL_MS = 10000;
const CALM = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = id => document.getElementById(id);
const form = $("form"), home = $("home"), tripView = $("trip");
const STATES = { SAFE: "Safe", AT_RISK: "At risk", MISSED: "Missed" };
const HINDI = { NDLS: "नई दिल्ली", CNB: "कानपुर सेंट्रल", LKO: "लखनऊ", DDU: "पं. दीन दयाल उपाध्याय जं.", PNBE: "पटना जं.", AGC: "आगरा छावनी", UMB: "अम्बाला छावनी" };
let timer = null, current = null, shown = null, lastShown = null, scene = null;

/* ---------- 3D scene: an enhancement, never a requirement ---------- */

const ready = (async () => {
  try {
    const [{ createScene }] = await Promise.all([import("./scene.js"), document.fonts.load("700 20px Archivo").catch(() => {})]);
    scene = createScene($("scene"), { calm: CALM });
    $("scene").classList.add("on");
    scene.onFrame(placeTags);
    window.fogScene = scene;
    syncScene();
  } catch (err) { console.warn("3D scene unavailable, continuing without it.", err); }
})();

function syncScene() {
  if (!scene) return;
  if (shown) {
    scene.setBoard(HINDI[shown.transfer_station], shown.transfer_station_name);
    scene.trip(liveTrip);
  } else {
    const s = form.elements.station, name = s.selectedOptions[0]?.text.replace(/ \(.*/, "") || "Kanpur Central";
    scene.setBoard(HINDI[s.value || "CNB"], name);
    scene.home(storyPosition());
  }
}
form.elements.station.addEventListener("change", syncScene);

/* Which beat of the story is on screen, as a decimal. */
function storyPosition() {
  const beats = [...document.querySelectorAll(".beat")], y = scrollY;
  for (let i = 0; i < beats.length - 1; i++) {
    const a = beats[i].offsetTop, b = beats[i + 1].offsetTop - (i === beats.length - 2 ? innerHeight * .15 : 0);
    if (y < b) return i + Math.max(0, (y - a) / (b - a));
  }
  return beats.length - 1;
}
const copies = [...document.querySelectorAll(".copy")];
function onScroll() {
  if (!home.hidden) {
    const p = storyPosition(); scene?.home(p);
    if (!CALM) copies.forEach((el, i) => {            // copy lifts out of the fog, then sinks back
      const near = Math.max(0, 1 - Math.max(0, Math.abs(p - (i + 1.08)) - .2) * 2.7);
      el.style.opacity = near; el.style.filter = near < 1 ? `blur(${((1 - near) * 18).toFixed(1)}px)` : "none";
    });
  } else scene?.sheet(Math.min(1, scrollY / innerHeight));
}
addEventListener("scroll", onScroll, { passive: true });

/* The trip's own clock keeps running between polls, so the trains glide. */
function liveTrip() {
  const t = shown || lastShown, created = Date.parse(t.created_at), checked = Date.parse(t.checked_at);
  const clock = t.active ? Math.max(checked, created + (Date.now() - created) * t.speed) : checked;
  return { minutes: t.arrived ? 0 : Math.max(.4, (Date.parse(t.est_arrival) - clock) / 60000),
    departed: clock >= Date.parse(t.leg2.departure), state: t.state, confidence: t.confidence };
}
function placeTags(a, b) {
  const floor = document.querySelector(".verdict").getBoundingClientRect().top, show = scrollY < innerHeight * .25;
  const put = (tag, p, min, max) => {
    const w = tag.offsetWidth, x = Math.max(min, Math.min(max - w, p.x)), y = Math.max(74, Math.min(floor - 62, p.y - (innerWidth < 820 ? 170 : 84)));
    tag.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`; tag.style.opacity = show ? 1 : 0;
  };
  const mid = innerWidth * .52;
  put($("tag1"), a, 20, mid - 10); put($("tag2"), b, mid, innerWidth - 16);
}

/* ---------- helpers ---------- */

async function api(path, options) {
  const res = await fetch(API + path, { signal: AbortSignal.timeout(9000), ...options });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error("HTTP " + res.status),
    { status: res.status, errors: data.errors || ["The server had a problem. Try again in a moment."] });
  return data;
}
const pad = n => String(n).padStart(2, "0");
const hhmm = v => { const d = new Date(v); return pad(d.getHours()) + ":" + pad(d.getMinutes()); };
const inputTime = min => { const d = new Date(Date.now() + min * 60000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${hhmm(d)}`; };
const withOffset = value => { const d = new Date(value), o = -d.getTimezoneOffset(), a = Math.abs(o);
  return `${value}:00${o < 0 ? "-" : "+"}${pad(Math.floor(a / 60))}:${pad(a % 60)}`; };
const el = (tag, text) => { const e = document.createElement(tag); if (text != null) e.textContent = text; return e; };

/* Letters that surface one by one. innerText still reads as the whole word. */
function fogText(node, text) {
  node.replaceChildren(...[...text].map((c, i) => { const s = el("i", c === " " ? "\u00a0" : c); s.style.setProperty("--i", i); return s; }));
  node.setAttribute("aria-label", text);
}
document.querySelectorAll("[data-split]").forEach(n => { const t = n.textContent; fogText(n, t); n.removeAttribute("aria-label"); });

function view(name) {
  document.body.dataset.view = name;
  $("loading").hidden = true; home.hidden = name !== "home"; tripView.hidden = $("again").hidden = name !== "trip";
}
const jump = y => scrollTo({ top: y, behavior: "instant" });

/* ---------- form ---------- */

async function showForm() {
  clearTimeout(timer); current = shown = null;
  if (!form.elements.station.options.length) {
    const { stations, scenarios } = await api("/options");
    for (const [code, name] of Object.entries(stations)) form.elements.station.add(new Option(`${name} (${code})`, code));
    for (const [key, text] of Object.entries(scenarios)) form.elements.scenario.add(new Option(text, key));
    form.elements.station.value = "CNB"; form.elements.scenario.value = "fog_buildup";
  }
  for (const [name, min] of Object.entries({ dep1: -240, arr1: 60, dep2: 88, arr2: 220 })) form.elements[name].value = inputTime(min);
  $("errors").hidden = true; document.title = "Fog Mode";
  view("home"); syncScene(); onScroll();
}

function showErrors(list) {
  $("errors").replaceChildren(...list.map(m => el("li", m))); $("errors").hidden = false;
  $("errors").scrollIntoView({ block: "nearest" });
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const empty = [...form.elements].find(e => e.willValidate && !e.validity.valid);
  if (empty) { showErrors([`Fill in "${empty.closest("label").firstChild.textContent.trim()}".`]); empty.focus(); return; }
  const f = Object.fromEntries(new FormData(form));
  $("submit").disabled = true; $("errors").hidden = true;
  try {
    const trip = await api("/trips", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({
        transfer_station: f.station, transfer_mode: f.mode, scenario: f.scenario, speed: Number(f.speed),
        leg1: { train: f.train1, station: f.from, departure: withOffset(f.dep1), arrival: withOffset(f.arr1) },
        leg2: { train: f.train2, station: f.to, departure: withOffset(f.dep2), arrival: withOffset(f.arr2) },
      }),
    });
    history.pushState(null, "", "#" + trip.trip_id);
    showTrip(trip); jump(0);
  } catch (err) {
    showErrors(err.errors || ["Could not reach the server. Check your connection and try again."]);
  } finally { $("submit").disabled = false; }
});

/* ---------- trip ---------- */

function showTrip(trip) {
  const first = current !== trip.trip_id;
  current = trip.trip_id; shown = lastShown = trip;
  view("trip"); render(trip);
  if (first) syncScene();
  clearTimeout(timer); if (trip.active) timer = setTimeout(poll, POLL_MS);
}

async function poll() {
  const id = current;
  try {
    const trip = await api("/trips/" + id);
    if (id === current) showTrip(trip);
  } catch (err) {
    if (id !== current) return;
    if (err.status === 404) { $("status").textContent = "This trip has expired."; return; }
    $("status").textContent = "Can't reach the server. Showing the last known status and retrying.";
    timer = setTimeout(poll, POLL_MS);
  }
}

function render(t) {
  const name = STATES[t.state];
  if (tripView.dataset.state !== t.state || !$("state").children.length) fogText($("state"), name);
  tripView.dataset.state = t.state;
  $("confidence").textContent = t.confidence[0] + t.confidence.slice(1).toLowerCase() + " confidence";
  if ($("reason").textContent !== t.reason) $("reason").textContent = t.reason;
  for (const k of ["typical", "worst", "best"]) $(k).textContent = t["slack_" + k];
  document.title = `${name}: Fog Mode`;

  // Gauge runs from -20 to 30 minutes.
  const at = m => Math.max(0, Math.min(100, (m + 20) * 2)), [range, mid, zero] = [".range", ".mid", ".zero"].map(s => document.querySelector(s));
  range.style.left = at(t.slack_worst) + "%"; range.style.width = Math.max(2, at(t.slack_best) - at(t.slack_worst)) + "%";
  mid.style.left = at(t.slack_typical) + "%"; zero.style.left = at(0) + "%";

  const line = (id, title, rest) => $(id).replaceChildren(el("b", title), rest);
  const late = Math.round((Date.parse(t.est_arrival) - Date.parse(t.leg1.arrival)) / 60000), m = t.transfer_minutes;
  line("leg1", t.leg1.train, t.arrived ? `Arrived ${hhmm(t.est_arrival)}`
    : `Due ${hhmm(t.leg1.arrival)}` + (late ? `, now expected ${hhmm(t.est_arrival)}` : ""));
  line("change", t.transfer_station_name, `The change takes ${m.min} to ${m.max} min, usually ${m.typical}`);
  line("leg2", t.leg2.train, `To ${t.leg2.station}, leaves ${hhmm(t.leg2.departure)}`);
  const tag = (id, title, rest) => { $(id).children[0].textContent = title.length > 22 ? title.slice(0, 21) + "…" : title; $(id).children[1].textContent = rest; };
  tag("tag1", t.leg1.train, t.arrived ? "Arrived" : late > 0 ? `${late} min late` : late < 0 ? `${-late} min early` : "On time");
  tag("tag2", t.leg2.train, `${liveTrip().departed ? "Left" : "Leaves"} ${hhmm(t.leg2.departure)}`);

  $("alt-title").textContent = `Next trains to ${t.leg2.station}`;
  $("alternatives").replaceChildren(...(t.alternatives.length ? t.alternatives.map(a => {
    const li = el("li"), info = el("div", a.train);
    if (a.arrival) info.append(el("br"), el("span", `Arrives ${hhmm(a.arrival)}`));
    li.append(el("time", hhmm(a.departure)), info); return li;
  }) : [el("li", "No later service found. Ask station staff about your options.")]));

  $("rows").replaceChildren(...t.history.slice().reverse().map(p => { const tr = el("tr");
    for (const v of [hhmm(p.t * 1000), STATES[p.state], p.worst, p.typical, p.best]) tr.append(el("td", v)); return tr; }));
  const alerts = t.alerts_sent === 1 ? "1 alert sent" : `${t.alerts_sent} alerts sent`;
  $("status").textContent = (t.active
    ? `Checked at ${hhmm(t.checked_at)}${t.speed > 1 ? ` on the simulated clock (${t.speed}x)` : ""}. ${alerts}.`
    : `This trip is over, so checks have stopped. ${alerts}.`) + " Train running data is simulated.";
  drawChart(t);
}

/* ---------- slack timeline ---------- */

function drawChart(t) {
  const box = $("chart"), W = Math.max(280, box.clientWidth || 680), H = W < 600 ? 250 : 330;
  const L = 36, R = 12, T = 12, B = 48, pts = t.history;
  const lo = Math.min(-5, ...pts.map(p => p.worst)), hi = Math.max(10, ...pts.map(p => p.best));
  const t0 = pts[0].t, t1 = Math.max(pts.at(-1).t, t0 + 600);
  const x = v => L + (v - t0) / (t1 - t0) * (W - L - R), y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const s = (tag, attrs, text) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; return e; };
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0,
    "aria-label": `Slack over time. Latest typical slack ${t.slack_typical} minutes, worst case ${t.slack_worst}. Arrow keys step through the points.` });
  const blue = "#1f6aa5", step = hi - lo > 60 ? 20 : 10;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    if (v) svg.append(s("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "#d2dce2" }));
    svg.append(s("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, v));
  }
  const path = key => pts.map(p => `${x(p.t).toFixed(1)},${y(p[key]).toFixed(1)}`);
  if (pts.length > 1) svg.append(s("polygon", { points: [...path("best"), ...path("worst").reverse()].join(" "), fill: blue, opacity: .18 }));
  svg.append(s("line", { x1: L, x2: W - R, y1: y(0), y2: y(0), stroke: "#465763", "stroke-width": 1.5, "stroke-dasharray": "6 4" }));
  svg.append(s("text", { x: L + 6, y: y(0) + 16 }, "Below 0 you miss train 2"));
  if (pts.length > 1) svg.append(s("polyline", { points: path("typical").join(" "), fill: "none", stroke: blue, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const end = pts.at(-1);
  svg.append(s("circle", { cx: x(end.t), cy: y(end.typical), r: 5, fill: blue, stroke: "#eaf0f3", "stroke-width": 2 }));

  const colour = { SAFE: "#0aac23", AT_RISK: "#fbb315", MISSED: "#dc3c3d" }, strip = H - B + 12;
  for (let i = 0; i < pts.length;) {                    // which state each stretch of time was in
    let j = i; while (j < pts.length && pts[j].state === pts[i].state) j++;
    const x0 = x(pts[i].t), w = Math.max(4, (j < pts.length ? x(pts[j].t) - 2 : x(end.t)) - x0);
    svg.append(s("rect", { x: x0, y: strip, width: w, height: 7, rx: 2, fill: colour[pts[i].state] }));
    if (w > 50) svg.append(s("text", { x: x0, y: strip + 24 }, STATES[pts[i].state]));
    i = j;
  }
  const cross = s("line", { y1: T, y2: H - B, stroke: "#465763", visibility: "hidden" }); svg.append(cross);
  const tip = el("div"); tip.id = "tip"; tip.hidden = true;
  let at = pts.length - 1;
  const show = i => {
    at = Math.max(0, Math.min(pts.length - 1, i));
    const p = pts[at], px = x(p.t);
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(el("b", `${hhmm(p.t * 1000)}  ${STATES[p.state]}`), el("div", `Typical ${p.typical} min`), el("div", `Range ${p.worst} to ${p.best} min`));
    tip.hidden = false; tip.style.left = Math.max(0, px > W / 2 ? px - tip.offsetWidth - 10 : px + 10) + "px";
  };
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
  svg.addEventListener("pointermove", e => {
    const when = t0 + ((e.clientX - svg.getBoundingClientRect().left) - L) / (W - L - R) * (t1 - t0);
    show(pts.reduce((b, p, i) => Math.abs(p.t - when) < Math.abs(pts[b].t - when) ? i : b, 0));
  });
  svg.addEventListener("pointerleave", hide); svg.addEventListener("blur", hide);
  svg.addEventListener("keydown", e => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d) { e.preventDefault(); show(tip.hidden ? at : at + d); } });
  box.replaceChildren(svg, tip);
}

/* ---------- start ---------- */

async function start() {
  clearTimeout(timer);
  const id = location.hash.slice(1);
  try {
    if (/^[0-9a-f]{16}$/.test(id)) {
      if (id === current) return;
      try { return showTrip(await api("/trips/" + id)); }
      catch (err) { if (err.status !== 404) throw err; history.replaceState(null, "", location.pathname + location.search); }
    }
    if (home.hidden) { await showForm(); if (id === "plan") $("plan").scrollIntoView({ behavior: "instant" }); }
  } catch {
    $("loading").hidden = false; $("loading").textContent = "Can't reach the server. Retrying...";
    timer = setTimeout(start, 5000);
  }
}
$("again").addEventListener("click", () => {
  history.pushState(null, "", location.pathname + location.search + "#plan"); start();
});
let width = innerWidth;
addEventListener("resize", () => { if (innerWidth !== width && shown) drawChart(shown); width = innerWidth; onScroll(); });
addEventListener("popstate", start);
start();
