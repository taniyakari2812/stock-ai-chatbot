const $ = (id) => document.getElementById(id);
const user = () => ($("username").value.trim() || "demo").toLowerCase();
const inr = (n) => (n == null ? "n/a" : "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const pct = (n) => (n == null ? "n/a" : (n > 0 ? "+" : "") + n + "%");
const cls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch("/api" + path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || "Request failed");
  return data;
}

// tiny, safe markdown: **bold**, _italic_, "- " bullets
function md(text) {
  const lines = esc(text).split("\n");
  let html = "", inList = false;
  for (const l of lines) {
    const item = l.match(/^\s*(?:-|\d+\.)\s+(.*)/);
    if (item && !inList) { html += "<ul>"; inList = true; }
    if (!item && inList) { html += "</ul>"; inList = false; }
    const fmt = (item ? item[1] : l).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|\s)_(.+?)_(?=\s|$|[.,])/g, "$1<em>$2</em>");
    html += item ? `<li>${fmt}</li>` : fmt ? `<div>${fmt}</div>` : "<br>";
  }
  return html + (inList ? "</ul>" : "");
}

/* ---------- tabs ---------- */
$("nav").addEventListener("click", (e) => {
  const t = e.target.dataset.tab;
  if (!t) return;
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b === e.target));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + t));
  if (t === "watch") loadWatch();
  if (t === "port") loadPort();
  if (t === "profile") loadProfile();
});

/* ---------- ticker + status ---------- */
async function loadTape() {
  try {
    const d = await api("/ticker");
    const html = d.map((x) => `<span class="tick"><b>${esc(x.symbol)}</b>${x.price.toLocaleString("en-IN")} <span class="${cls(x.change_pct)}">${pct(x.change_pct)}</span></span>`).join("");
    $("tape").innerHTML = html + html; // duplicated for seamless loop
  } catch { $("tape").innerHTML = '<span class="tick">Live prices unavailable</span>'; }
}
async function loadStatus() {
  const s = await api("/status");
  $("mode").textContent = s.ai_enabled ? "AI agent on" : "Offline mode: add an API key for the AI agent";
  $("disc").textContent = s.disclaimer;
}

/* ---------- chat ---------- */
function addBubble(role, text, meta) {
  const d = document.createElement("div");
  d.className = "bubble " + (role === "user" ? "me" : "");
  d.innerHTML = role === "user" ? esc(text) : md(text);
  if (meta) d.insertAdjacentHTML("beforeend", `<div class="meta">${esc(meta)}</div>`);
  $("log").appendChild(d);
  $("log").scrollTop = $("log").scrollHeight;
  return d;
}
async function loadHistory() {
  $("log").innerHTML = "";
  const h = await api("/chat/history/" + encodeURIComponent(user()));
  if (!h.length) addBubble("assistant", "Ask about any NSE-listed company. I'll pull live numbers, explain what they mean, and tailor the view to your profile.");
  h.forEach((m) => addBubble(m.role, m.content));
}
async function send(text) {
  if (!text) return;
  addBubble("user", text);
  const wait = addBubble("assistant", "_Fetching live data…_");
  try {
    const r = await api("/chat", { method: "POST", body: JSON.stringify({ username: user(), message: text }) });
    wait.remove();
    addBubble("assistant", r.reply, r.tools_used && r.tools_used.length ? "Used: " + [...new Set(r.tools_used)].join(", ") : "");
  } catch (e) { wait.remove(); addBubble("assistant", "Could not get an answer: " + e.message); }
}
$("chatform").addEventListener("submit", (e) => { e.preventDefault(); const t = $("msg").value.trim(); $("msg").value = ""; send(t); });
$("chips").addEventListener("click", (e) => e.target.tagName === "BUTTON" && send(e.target.textContent));

/* ---------- lookup ---------- */
let chart;
async function lookup(q) {
  const out = $("lookupout");
  out.innerHTML = '<p class="empty">Analyzing…</p>';
  try {
    const [r, h] = await Promise.all([api(`/stock/${encodeURIComponent(q)}?username=${user()}`), api(`/stock/${encodeURIComponent(q)}/history`)]);
    const f = r.fundamentals, t = r.technicals, p = r.personalization;
    const cell = (k, v) => `<div><small>${k}</small>${v}</div>`;
    out.innerHTML = `<div class="card">
      <h2>${esc(f.name)} <small>${esc(r.symbol)}</small></h2>
      <div class="price">${inr(r.quote.price)} <span class="${cls(r.quote.change_pct)}" style="font-size:16px">${pct(r.quote.change_pct)}</span></div>
      <p><span class="score">${p.adjusted_score ?? "n/a"}/100</span> ${esc(r.verdict)}</p>
      <canvas id="chart"></canvas>
      <div class="grid">
        ${cell("P/E", f.pe?.toFixed(1) ?? "n/a")}${cell("EPS", inr(f.eps))}${cell("ROE", f.roe != null ? (f.roe * 100).toFixed(1) + "%" : "n/a")}
        ${cell("Debt/Equity", f.debt_to_equity?.toFixed(0) ?? "n/a")}${cell("Trend", t.trend)}${cell("RSI (14)", t.rsi14)}
        ${cell("1-year return", pct(t.return_1y_pct))}${cell("Volatility", t.annual_volatility_pct != null ? t.annual_volatility_pct + "%" : "n/a")}
      </div>
      <h3>Why this score</h3>
      <ul>${[...r.fundamental_score.reasons, ...r.technical_score.reasons].map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${p.notes.length ? "<h3>For your profile</h3><ul>" + p.notes.map((x) => `<li>${esc(x)}</li>`).join("") + "</ul>" : ""}
      <p><button class="primary" id="addw">Add to watchlist</button></p>
      <div id="newsbox"></div></div>`;
    chart?.destroy();
    if (typeof Chart !== "undefined") {
      chart = new Chart($("chart"), { type: "line", data: { labels: h.dates, datasets: [{ data: h.close, borderColor: "#F2A900", borderWidth: 2, pointRadius: 0, tension: 0.15 }] },
        options: { plugins: { legend: { display: false } }, scales: { x: { ticks: { maxTicksLimit: 6 } } } } });
    } else {
      $("chart").insertAdjacentHTML("afterend", '<p class="empty" style="font-size:12px">Chart unavailable (CDN offline)</p>');
    }
    $("addw").onclick = async () => { await api(`/watchlist/${user()}/${encodeURIComponent(r.symbol)}`, { method: "POST" }); $("addw").textContent = "Added"; };
    api("/news/" + encodeURIComponent(q)).then((n) => {
      $("newsbox").innerHTML = `<h3>News: ${esc(n.overall_sentiment)} sentiment</h3><ul>` +
        n.articles.slice(0, 5).map((a) => `<li>${a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>` : esc(a.title)}</li>`).join("") + "</ul>";
    }).catch(() => {});
  } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("lookupform").addEventListener("submit", (e) => { e.preventDefault(); const q = $("sym").value.trim(); q && lookup(q); });

/* ---------- watchlist ---------- */
async function loadWatch() {
  try {
    const { watchlist } = await api("/watchlist/" + user());
    $("watchout").innerHTML = watchlist.length
      ? `<table><tr><th>Symbol</th><th>Price</th><th>Today</th><th></th></tr>${watchlist.map((w) =>
          `<tr><td>${esc(w.symbol)}</td><td>${inr(w.price)}</td><td class="${cls(w.change_pct)}">${pct(w.change_pct)}</td><td><button data-rm="${esc(w.symbol)}">Remove</button></td></tr>`).join("")}</table>`
      : '<p class="empty">Nothing here yet. Add a company above to track it.</p>';
  } catch (e) { $("watchout").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("watchform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("watchform").querySelector(".form-err") || Object.assign(document.createElement("p"), { className: "err form-err" });
  $("watchform").appendChild(errEl);
  errEl.textContent = "";
  try {
    await api(`/watchlist/${user()}/${encodeURIComponent($("wsym").value.trim())}`, { method: "POST" });
    $("wsym").value = ""; loadWatch();
  } catch (err) { errEl.textContent = err.message; }
});
$("watchout").addEventListener("click", async (e) => {
  if (e.target.dataset.rm) { await api(`/watchlist/${user()}/${encodeURIComponent(e.target.dataset.rm)}`, { method: "DELETE" }); loadWatch(); }
});

/* ---------- portfolio ---------- */
async function loadPort() {
  try {
    const p = await api("/portfolio/" + user());
    $("portout").innerHTML = p.holdings.length
      ? `<div class="card"><div class="price">${inr(p.current_value)} <span class="${cls(p.total_pnl)}" style="font-size:16px">${inr(p.total_pnl)} (${pct(p.total_pnl_pct)})</span></div><small>Invested ${inr(p.invested)}</small></div>
         <table><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>Now</th><th>P/L</th><th></th></tr>${p.holdings.map((h) =>
          `<tr><td>${esc(h.symbol)}</td><td>${h.quantity}</td><td>${inr(h.avg_price)}</td><td>${inr(h.price)}</td><td class="${cls(h.pnl)}">${pct(h.pnl_pct)}</td><td><button data-del="${h.id}">Remove</button></td></tr>`).join("")}</table>`
      : '<p class="empty">No holdings yet. Add shares you own to see live profit and loss.</p>';
  } catch (e) { $("portout").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("portform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const errEl = $("portform").querySelector(".form-err") || Object.assign(document.createElement("p"), { className: "err form-err" });
  $("portform").appendChild(errEl);
  errEl.textContent = "";
  try {
    await api("/portfolio/" + user(), { method: "POST", body: JSON.stringify({ symbol: $("psym").value.trim(), quantity: +$("pqty").value, avg_price: +$("pprice").value }) });
    e.target.reset(); loadPort();
  } catch (err) { errEl.textContent = err.message; }
});
$("portout").addEventListener("click", async (e) => {
  if (e.target.dataset.del) { await api(`/portfolio/${user()}/${e.target.dataset.del}`, { method: "DELETE" }); loadPort(); }
});

/* ---------- profile ---------- */
async function loadProfile() {
  const p = await api("/profile/" + user());
  $("risk").value = p.risk_tolerance; $("horizon").value = p.horizon; $("sectors").value = p.preferred_sectors.join(", ");
}
$("profform").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/profile/" + user(), { method: "PUT", body: JSON.stringify({ risk_tolerance: $("risk").value, horizon: $("horizon").value, preferred_sectors: $("sectors").value.split(",") }) });
  $("profmsg").textContent = "Profile saved. New answers will use it.";
});

$("username").addEventListener("change", () => { localStorage.setItem("user", user()); loadHistory(); });
$("username").value = localStorage.getItem("user") || "demo";
loadStatus(); loadTape(); loadHistory(); setInterval(loadTape, 120000);
