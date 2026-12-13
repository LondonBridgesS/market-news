// Market Pulse terminal: reads the JSON files the bot commits to docs/data/.
// All text goes in via textContent (never innerHTML), so headlines can't inject HTML.
const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v; else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

async function getJSON(name) {
  try {
    const r = await fetch(`data/${name}?t=${Date.now()}`);
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

const fmt = (n) => Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function change(row) {
  if (row.change_bp != null) {
    const v = row.change_bp;
    return { txt: `${v > 0 ? "+" : ""}${v.toFixed(1)}bp`, v };
  }
  const v = row.change_pct ?? 0;
  return { txt: `${v > 0 ? "+" : ""}${v.toFixed(2)}%`, v };
}

function spark(closes, up) {
  if (!closes || closes.length < 2) return null;
  const min = Math.min(...closes), max = Math.max(...closes), span = max - min || 1;
  const pts = closes.map((c, i) => `${(i / (closes.length - 1)) * 100},${15 - ((c - min) / span) * 13}`).join(" ");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 16"); svg.setAttribute("preserveAspectRatio", "none");
  const line = document.createElementNS(ns, "polyline");
  line.setAttribute("points", pts); line.setAttribute("fill", "none");
  line.setAttribute("stroke", up ? "#1ee05a" : "#ff3b3b"); line.setAttribute("stroke-width", "1.25");
  line.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(line);
  return svg;
}

function quoteRows(tbody, rows) {
  tbody.replaceChildren();
  for (const row of rows) {
    const c = change(row), cls = c.v >= 0 ? "up" : "down";
    tbody.append(el("tr", {},
      el("td", {}, row.label),
      el("td", {}, fmt(row.last)),
      el("td", { class: cls }, c.txt),
      el("td", { class: "sp" }, spark(row.closes, c.v >= 0))));
  }
  if (!rows.length) tbody.append(el("tr", {}, el("td", { colspan: "4", class: "dim" }, "NO DATA")));
}

function renderTape(market) {
  const rows = [...(market?.futures || []), ...(market?.macro || []), ...(market?.watchlist || [])];
  const make = () => rows.map((r) => {
    const c = change(r);
    return el("span", { class: "tape-item" }, el("span", { class: "t" }, r.label), fmt(r.last) + " ",
      el("span", { class: c.v >= 0 ? "up" : "down" }, `${c.v >= 0 ? "▲" : "▼"}${c.txt.replace(/^[+-]/, "")}`));
  });
  $("tape").replaceChildren(...make(), ...make()); // duplicated for a seamless loop
}

function renderBrief(rec) {
  const b = rec?.brief || {};
  $("pulse").textContent = b.pulse || "—";
  $("world").textContent = b.world || "—";
  $("watch-text").textContent = b.watchlist || "";
  $("edition").textContent = rec?.edition ? (rec.edition === "morning" ? "AM RECAP" : "PRE-OPEN") : "";

  const evening = rec?.edition === "evening";
  $("cafe-title").textContent = evening ? "COFFEE FOLLOW-UP" : "THOUGHTS DURING COFFEE TIME";
  const c = b.coffee || {}, box = $("coffee");
  box.replaceChildren();
  if (c.topic) {
    box.append(el("div", { class: "topic" }, c.topic.toUpperCase()), el("div", { class: "txt" }, c.whats_happening || ""));
    const views = (c.perspectives || []).filter(Boolean);
    if (views.length) box.append(el("div", { class: "lbl" }, "DIFFERENT VIEWS"), el("ul", {}, ...views.map((v) => el("li", {}, v))));
    if (c.question) box.append(el("div", { class: "q" }, "? " + c.question));
    if (c.watch_for) box.append(el("div", { class: "small dim", style: "margin-bottom:8px" }, "WATCH FOR: " + c.watch_for));
  } else box.append(el("p", { class: "dim" }, "NO THINK PIECE IN THIS BRIEF"));

  const sec = $("sectors"); sec.replaceChildren();
  for (const [key, title] of Object.entries(rec?.sector_titles || {})) {
    const text = (b.sectors || {})[key];
    sec.append(el("div", { class: `sector ${text ? "" : "quiet"}` },
      el("h4", {}, title.toUpperCase()), el("p", {}, text || "QUIET, NOTHING NOTABLE")));
  }
  const when = rec?.generated_at ? new Date(rec.generated_at) : null;
  $("updated").textContent = when ? `UPD ${when.toLocaleString("en-SG", { dateStyle: "medium", timeStyle: "short" }).toUpperCase()}` : "";
}

function renderMarket(rec) {
  quoteRows($("monitor"), [...(rec?.market?.futures || []), ...(rec?.market?.macro || [])]);
  quoteRows($("watchlist"), rec?.market?.watchlist || []);
  renderTape(rec?.market);
  const cal = $("calendar"); cal.replaceChildren();
  for (const e of rec?.calendar || []) {
    cal.append(el("li", {}, el("span", { class: e.impact === "High" ? "hi" : "md" }, e.impact === "High" ? "■ " : "□ "),
      `${e.time_sgt}  ${e.title}${e.forecast ? `  F:${e.forecast}` : ""}${e.previous ? `  P:${e.previous}` : ""}`));
  }
  if (!cal.children.length) cal.append(el("li", { class: "dim" }, "NO MAJOR US EVENTS NEXT 24H"));
}

const LABELS = { insider_buy: "INS BUY", insider_sale: "INS SELL", stake: "13D/G", volume: "VOL SPIKE" };
const money = (v) => v >= 1e9 ? `$${(v / 1e9).toFixed(2)}B` : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${Math.round(v / 1e3)}K`;

function describe(e) {
  if (e.type === "insider_buy" || e.type === "insider_sale")
    return `${e.who}${e.role ? ` (${e.role})` : ""} ${e.type === "insider_buy" ? "bought" : "sold"} ${Number(e.shares).toLocaleString()} sh ≈ ${money(e.value_usd)}${e.planned ? " · 10b5-1 plan" : ""}`;
  if (e.type === "stake") return `Form ${e.form}: ${e.form.includes("13D") ? "possible activist" : "passive"} holder crossed 5%`;
  if (e.type === "volume") return `${e.ratio}× 20D avg volume, px ${e.change_pct >= 0 ? "+" : ""}${Number(e.change_pct).toFixed(2)}%`;
  return "";
}

function renderWhales(w) {
  const body = $("whales"); body.replaceChildren();
  $("whale-updated").textContent = w?.updated_at ? `LAST SCAN ${new Date(w.updated_at).toLocaleString("en-SG", { dateStyle: "short", timeStyle: "short" })}` : "";
  const events = w?.events || [];
  if (!events.length) { body.append(el("tr", {}, el("td", { colspan: "5", class: "dim" }, "NO ACTIVITY"))); return; }
  for (const e of events.slice(0, 50)) {
    body.append(el("tr", {},
      el("td", {}, e.filed || ""),
      el("td", {}, el("span", { class: `tag ${e.type}` }, LABELS[e.type] || e.type)),
      el("td", { style: "color:var(--amber);font-weight:600" }, e.ticker),
      el("td", { class: "left" }, describe(e)),
      el("td", {}, e.url ? el("a", { href: e.url, target: "_blank", rel: "noopener" }, "SEC ↗") : el("span", { class: "dim" }, "—"))));
  }
}

// Live clocks + US market status
function tick() {
  const t = (tz) => new Date().toLocaleTimeString("en-GB", { timeZone: tz, hour12: false });
  $("clk-sgt").textContent = t("Asia/Singapore");
  $("clk-ny").textContent = t("America/New_York");
  $("clk-ldn").textContent = t("Europe/London");
  const ny = new Date(new Date().toLocaleString("en-US", { timeZone: "America/New_York" }));
  const mins = ny.getHours() * 60 + ny.getMinutes(), wk = ny.getDay() > 0 && ny.getDay() < 6;
  const open = wk && mins >= 570 && mins < 960;
  const s = $("mkt-status"); s.textContent = open ? "US OPEN" : "US CLOSED"; s.className = `status ${open ? "open" : "closed"}`;
}

// Function keys: click or press F1–F5
function wireKeys() {
  const links = [...document.querySelectorAll(".fkeys a")];
  links.forEach((a) => a.addEventListener("click", () => { $("cmd-text").textContent = a.dataset.cmd; }));
  document.addEventListener("keydown", (e) => {
    const m = /^F([1-5])$/.exec(e.key);
    if (m) { e.preventDefault(); links[Number(m[1]) - 1].click(); }
  });
}

async function main() {
  tick(); setInterval(tick, 1000); wireKeys();
  const [latest, history, whales] = await Promise.all([getJSON("latest.json"), getJSON("briefs.json"), getJSON("whales.json")]);
  $("sample-banner").hidden = !(latest?.sample || whales?.sample);
  renderMarket(latest);
  renderBrief(latest);
  renderWhales(whales);

  const sel = $("history");
  const past = Array.isArray(history) ? [...history].reverse() : [];
  sel.replaceChildren(el("option", { value: "-1" }, "LATEST"));
  past.forEach((b, i) => sel.append(el("option", { value: String(i) },
    `${b.edition === "morning" ? "AM" : "PM"} ${new Date(b.generated_at).toLocaleString("en-SG", { dateStyle: "short", timeStyle: "short" })}`)));
  sel.onchange = () => renderBrief(sel.value === "-1" ? latest : past[Number(sel.value)]);
}

main();
