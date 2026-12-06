const $ = (id) => document.getElementById(id);
const user = () => ($("username").value.trim() || "demo").toLowerCase();
const inr = (n) => (n == null ? "n/a" : "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const num = (n, d = 2) => (n == null ? "n/a" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: d }));
const mcapCr = (n) => (n == null ? "n/a" : "₹" + Math.round(Number(n) / 1e7).toLocaleString("en-IN") + " Cr");
const pct = (n) => (n == null ? "n/a" : (n > 0 ? "+" : "") + n + "%");
const cls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch("/api" + path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ")
      : data.detail;
    throw new Error(detail || "Request failed");
  }
  return data;
}

function md(text) {
  const lines = esc(text).split("\n");
  let html = "", inList = false;
  for (const l of lines) {
    const item = l.match(/^\s*(?:-|\d+\.)\s+(.*)/);
    if (item && !inList) { html += "<ul>"; inList = true; }
    if (!item && inList) { html += "</ul>"; inList = false; }
    const fmt = (item ? item[1] : l)
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/(^|\s)_(.+?)_(?=\s|$|[.,])/g, "$1<em>$2</em>");
    html += item ? `<li>${fmt}</li>` : fmt ? `<div>${fmt}</div>` : "<br>";
  }
  return html + (inList ? "</ul>" : "");
}

/* ---------- tabs ---------- */
let activeTab = "chat";
function switchTab(t) {
  activeTab = t;
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("on", s.id === "tab-" + t));
  if (t === "market") loadMarket();
  if (t === "watch") loadWatch();
  if (t === "port") loadPort();
  if (t === "profile") loadProfile();
}

$("nav").addEventListener("click", (e) => {
  const t = e.target.dataset.tab;
  if (t) switchTab(t);
});

function openStock(sym) {
  switchTab("lookup");
  $("sym").value = sym;
  lookup(sym);
}

/* ---------- ticker + status ---------- */
async function loadTape() {
  try {
    const d = await api("/ticker");
    if (!d.length) throw new Error("empty");
    const html = d.map((x) =>
      `<span class="tick" data-sym="${esc(x.raw_symbol || x.symbol)}"><b>${esc(x.symbol)}</b>${num(x.price)} <span class="${cls(x.change_pct)}">${pct(x.change_pct)}</span></span>`
    ).join("");
    $("tape").innerHTML = html + html;
  } catch {
    $("tape").innerHTML = '<span class="tick">Live prices unavailable</span>';
  }
}
$("tape").addEventListener("click", (e) => {
  const tick = e.target.closest(".tick");
  if (tick && tick.dataset.sym && !tick.dataset.sym.includes("=")) {
    openStock(tick.dataset.sym);
  }
});

async function loadStatus() {
  try {
    const s = await api("/status");
    $("mode").textContent = s.ai_enabled ? "AI agent on" : "Offline mode: rule-based live engine";
    $("disc").textContent = s.disclaimer;
    const ms = s.market_status;
    if (ms) {
      const badge = $("mkt-badge");
      badge.className = "mkt-badge " + (ms.is_open ? "open" : "closed");
      badge.textContent = `NSE ${ms.status} · ${ms.ist_time}`;
    }
  } catch {
    $("mode").textContent = "Server status unavailable";
  }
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
  try {
    const h = await api("/chat/history/" + encodeURIComponent(user()));
    if (!h.length) {
      addBubble("assistant", "Ask about any NSE-listed company, Nifty/Sensex, sector rankings, or top gainers. I'll pull live market data and explain it in plain language.");
    }
    h.forEach((m) => addBubble(m.role, m.content));
  } catch (e) {
    addBubble("assistant", "Could not load chat history: " + e.message);
  }
}
async function send(text) {
  if (!text) return;
  addBubble("user", text);
  const wait = addBubble("assistant", "_Fetching live market data…_");
  try {
    const r = await api("/chat", { method: "POST", body: JSON.stringify({ username: user(), message: text }) });
    wait.remove();
    addBubble("assistant", r.reply, r.tools_used && r.tools_used.length ? "Used: " + [...new Set(r.tools_used)].join(", ") : "");
  } catch (e) { wait.remove(); addBubble("assistant", "Could not get an answer: " + e.message); }
}
$("chatform").addEventListener("submit", (e) => { e.preventDefault(); const t = $("msg").value.trim(); $("msg").value = ""; send(t); });
$("chips").addEventListener("click", (e) => e.target.tagName === "BUTTON" && send(e.target.textContent));

/* ---------- live market pulse ---------- */
let marketLoaded = false;
async function loadMarket(force = false) {
  const out = $("marketout");
  if (!marketLoaded || force) {
    out.innerHTML = '<p class="empty">Fetching live Indian &amp; global market data…</p>';
  }
  try {
    const [ov, mv] = await Promise.all([api("/market/overview"), api("/market/movers")]);
    marketLoaded = true;
    const ms = ov.market_status;
    $("mkt-sub").textContent = `NSE ${ms.status} (${ms.ist_time}) · Live batch feed from Yahoo Finance`;

    const cardHtml = (items, clickable = false) => `<div class="cards-grid">${items.map((x) => `
      <div class="stat-card" ${clickable ? `data-sym="${esc(x.symbol)}"` : ""}>
        <small>${esc(x.name)}</small>
        <div class="val">${num(x.price)}</div>
        <div class="chg ${cls(x.change_pct)}">${x.change > 0 ? "+" : ""}${num(x.change)} (${pct(x.change_pct)})</div>
      </div>`).join("")}</div>`;

    const b = mv.breadth || { advances: 0, declines: 0, unchanged: 0, total: 0 };
    const advPct = b.total ? Math.round((b.advances / b.total) * 100) : 50;

    const moverTable = (title, rows) => `
      <div class="card">
        <h3>${title}</h3>
        <table>
          <tr><th>Stock</th><th>Price</th><th>Change</th></tr>
          ${rows.map((r) => `<tr>
            <td><button class="sym-link" data-sym="${esc(r.symbol)}">${esc(r.short)}</button></td>
            <td>${inr(r.price)}</td>
            <td class="${cls(r.change_pct)}">${pct(r.change_pct)}</td>
          </tr>`).join("")}
        </table>
      </div>`;

    out.innerHTML = `
      <h3>Indian Indices</h3>
      ${cardHtml(ov.indian_indices || [], false)}
      <h3>Global Cues, Currency &amp; Commodities</h3>
      ${cardHtml(ov.global_macro || [], false)}
      <div class="card">
        <h3>Nifty Leaders Breadth (${b.total} tracked)</h3>
        <div class="breadth-bar"><div class="breadth-adv" style="width:${advPct}%"></div><div class="breadth-dec" style="width:${100 - advPct}%"></div></div>
        <div class="range-labels"><span class="up">▲ Advancing: ${b.advances}</span><span>Unchanged: ${b.unchanged}</span><span class="down">▼ Declining: ${b.declines}</span></div>
      </div>
      <h3>Sector Performance (Live Avg Change)</h3>
      <div class="cards-grid">${(mv.sectors || []).map((s) => `
        <div class="stat-card" data-sector="${esc(s.sector)}">
          <small>${esc(s.sector.toUpperCase())} (${s.advances}/${s.count} up)</small>
          <div class="val ${cls(s.avg_change_pct)}">${pct(s.avg_change_pct)}</div>
          <div class="chg">Leader: ${esc(s.leader)} (${pct(s.leader_change_pct)})</div>
        </div>`).join("")}</div>
      <div class="split-2">
        ${moverTable("Top Gainers", mv.gainers || [])}
        ${moverTable("Top Losers", mv.losers || [])}
      </div>
      <div class="card">
        <h3>Most Active by Turnover</h3>
        <table>
          <tr><th>Stock</th><th>Price</th><th>Change</th><th>Volume</th></tr>
          ${(mv.most_active || []).map((r) => `<tr>
            <td><button class="sym-link" data-sym="${esc(r.symbol)}">${esc(r.short)}</button></td>
            <td>${inr(r.price)}</td>
            <td class="${cls(r.change_pct)}">${pct(r.change_pct)}</td>
            <td>${r.volume != null ? Number(r.volume).toLocaleString("en-IN") : "n/a"}</td>
          </tr>`).join("")}
        </table>
      </div>`;
  } catch (e) {
    out.innerHTML = `<p class="err">${esc(e.message)}</p>`;
  }
}
$("refresh-mkt").addEventListener("click", () => loadMarket(true));
$("marketout").addEventListener("click", (e) => {
  const symBtn = e.target.closest("[data-sym]");
  if (symBtn) { openStock(symBtn.dataset.sym); return; }
  const secCard = e.target.closest("[data-sector]");
  if (secCard) {
    switchTab("chat");
    send(`Top ${secCard.dataset.sector} stocks`);
  }
});

/* ---------- lookup ---------- */
let chart;
let currentLookupSymbol = "";
let currentPeriod = "6mo";

function renderChart(canvasId, h) {
  if (typeof Chart === "undefined") {
    $(canvasId).insertAdjacentHTML("afterend", '<p class="empty" style="font-size:12px">Chart unavailable (CDN offline)</p>');
    return null;
  }
  const datasets = [{
    label: "Price (₹)",
    data: h.close,
    borderColor: "#F2A900",
    borderWidth: 2,
    pointRadius: 0,
    tension: 0.15,
  }];
  if (h.sma50 && h.sma50.some((v) => v != null)) {
    datasets.push({
      label: "50-DMA",
      data: h.sma50,
      borderColor: "#5C6780",
      borderWidth: 1.5,
      borderDash: [4, 4],
      pointRadius: 0,
    });
  }
  return new Chart($(canvasId), {
    type: "line",
    data: { labels: h.dates, datasets },
    options: {
      plugins: { legend: { display: datasets.length > 1 } },
      scales: { x: { ticks: { maxTicksLimit: 6 } } },
    },
  });
}

async function lookup(q, period = "6mo") {
  currentPeriod = period;
  const out = $("lookupout");
  out.innerHTML = '<p class="empty">Fetching live quote, fundamentals &amp; technicals…</p>';
  try {
    const [r, h] = await Promise.all([
      api(`/stock/${encodeURIComponent(q)}?username=${encodeURIComponent(user())}`),
      api(`/stock/${encodeURIComponent(q)}/history?period=${encodeURIComponent(period)}`),
    ]);
    currentLookupSymbol = r.symbol;
    const f = r.fundamentals, t = r.technicals, p = r.personalization, qt = r.quote;
    const cell = (k, v) => `<div><small>${k}</small>${v}</div>`;

    const lo52 = f.week52_low ?? t.low_1y;
    const hi52 = f.week52_high ?? t.high_1y;
    let rangePct = 50;
    if (lo52 != null && hi52 != null && hi52 > lo52) {
      rangePct = Math.max(0, Math.min(100, Math.round(((qt.price - lo52) / (hi52 - lo52)) * 100)));
    }

    out.innerHTML = `<div class="card">
      <div class="tab-head" style="margin-bottom:8px">
        <div>
          <h2>${esc(f.name)} <small>${esc(r.symbol)}</small></h2>
          <small class="empty">${esc([f.sector, f.industry].filter(Boolean).join(" · ") || "NSE Equity")}</small>
        </div>
        <div style="display:flex;gap:8px">
          <button class="primary" id="addw">Add to watchlist</button>
          <button class="ghost" id="cmp-jump">Compare</button>
        </div>
      </div>
      <div class="price">${inr(qt.price)} <span class="${cls(qt.change_pct)}" style="font-size:16px">${qt.change > 0 ? "+" : ""}${num(qt.change)} (${pct(qt.change_pct)})</span></div>
      <p><span class="score">${p.adjusted_score ?? "n/a"}/100</span> <b>${esc(r.verdict)}</b> ${f.recommendation ? `<span class="pill">Analyst consensus: ${esc(f.recommendation.toUpperCase())}</span>` : ""}</p>
      ${lo52 != null && hi52 != null ? `
        <small class="empty">52-Week Range</small>
        <div class="range-bar"><div class="range-fill" style="width:${rangePct}%"></div></div>
        <div class="range-labels"><span>Low: ${inr(lo52)}</span><span>High: ${inr(hi52)}</span></div>` : ""}
      <div class="periods" id="periods">
        ${["1mo", "3mo", "6mo", "1y", "2y", "5y"].map((pr) => `<button class="ghost ${pr === period ? "on" : ""}" data-p="${pr}">${pr.toUpperCase()}</button>`).join("")}
      </div>
      <canvas id="chart"></canvas>
      <h3>Key Fundamentals &amp; Valuation</h3>
      <div class="grid">
        ${cell("Market Cap", mcapCr(f.market_cap))}
        ${cell("Day Range", qt.day_low != null && qt.day_high != null ? `${inr(qt.day_low)} – ${inr(qt.day_high)}` : "n/a")}
        ${cell("Volume", qt.volume != null ? Number(qt.volume).toLocaleString("en-IN") : "n/a")}
        ${cell("P/E (TTM)", f.pe != null ? f.pe.toFixed(1) : "n/a")}
        ${cell("Forward P/E", f.forward_pe != null ? f.forward_pe.toFixed(1) : "n/a")}
        ${cell("EPS", inr(f.eps))}
        ${cell("ROE", f.roe != null ? (f.roe * 100).toFixed(1) + "%" : "n/a")}
        ${cell("Profit Margin", f.profit_margin != null ? (f.profit_margin * 100).toFixed(1) + "%" : "n/a")}
        ${cell("Revenue Growth", f.revenue_growth != null ? (f.revenue_growth * 100).toFixed(1) + "%" : "n/a")}
        ${cell("Debt/Equity", f.debt_to_equity != null ? f.debt_to_equity.toFixed(1) + "%" : "n/a")}
        ${cell("Price / Book", f.price_to_book != null ? f.price_to_book.toFixed(2) : "n/a")}
        ${cell("Dividend Yield", f.dividend_yield != null ? (f.dividend_yield * 100).toFixed(2) + "%" : "n/a")}
        ${cell("Beta", f.beta != null ? f.beta.toFixed(2) : "n/a")}
        ${cell("Analyst Target", inr(f.target_mean_price))}
      </div>
      <h3>Technical Indicators</h3>
      <div class="grid">
        ${cell("Trend", esc(t.trend))}
        ${cell("RSI (14)", t.rsi14 ?? "n/a")}
        ${cell("MACD / Signal", t.macd != null ? `${t.macd} / ${t.macd_signal}` : "n/a")}
        ${cell("20-DMA / 50-DMA", `${inr(t.sma20)} / ${inr(t.sma50)}`)}
        ${cell("200-DMA", inr(t.sma200))}
        ${cell("Bollinger (20D)", t.bb_lower != null ? `${inr(t.bb_lower)} – ${inr(t.bb_upper)}` : "n/a")}
        ${cell("1M / 6M Return", `${pct(t.return_1m_pct)} / ${pct(t.return_6m_pct)}`)}
        ${cell("1Y Return / Vol", `${pct(t.return_1y_pct)} / ${t.annual_volatility_pct != null ? t.annual_volatility_pct + "%" : "n/a"}`)}
      </div>
      <h3>Why this score</h3>
      <ul>${[...r.fundamental_score.reasons, ...r.technical_score.reasons].map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${p.notes.length ? "<h3>For your profile</h3><ul>" + p.notes.map((x) => `<li>${esc(x)}</li>`).join("") + "</ul>" : ""}
      ${f.summary ? `<h3>About ${esc(f.name)}</h3><p class="lead">${esc(f.summary)}</p>` : ""}
      <div id="newsbox"></div></div>`;

    chart?.destroy();
    chart = renderChart("chart", h);

    $("periods").addEventListener("click", (e) => {
      if (e.target.dataset.p) lookup(currentLookupSymbol, e.target.dataset.p);
    });
    $("addw").onclick = async () => {
      try {
        await api(`/watchlist/${encodeURIComponent(user())}/${encodeURIComponent(r.symbol)}`, { method: "POST" });
        $("addw").textContent = "Added to watchlist";
      } catch (err) {
        $("addw").textContent = err.message;
      }
    };
    $("cmp-jump").onclick = () => {
      switchTab("compare");
      $("cmp-a").value = r.symbol;
      $("cmp-b").focus();
    };
    api("/news/" + encodeURIComponent(r.symbol)).then((n) => {
      $("newsbox").innerHTML = `<h3>News: ${esc(n.overall_sentiment)} sentiment</h3>` +
        (n.articles.length
          ? `<ul>${n.articles.slice(0, 5).map((a) => {
              const sCls = a.sentiment > 0 ? "up" : a.sentiment < 0 ? "down" : "";
              const sBadge = `<span class="pill ${sCls}">${a.sentiment > 0 ? "+" : ""}${a.sentiment}</span>`;
              const title = a.url ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title)}</a>` : esc(a.title);
              return `<li>${title} ${sBadge} ${a.publisher ? `<small class="empty">(${esc(a.publisher)})</small>` : ""}</li>`;
            }).join("")}</ul>`
          : '<p class="empty">No recent headlines found.</p>');
    }).catch(() => {});
  } catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("lookupform").addEventListener("submit", (e) => { e.preventDefault(); const q = $("sym").value.trim(); if (q) lookup(q, "6mo"); });

/* ---------- compare ---------- */
let cmpChart;
async function runCompare(a, b) {
  const out = $("compareout");
  out.innerHTML = '<p class="empty">Comparing live fundamentals &amp; performance…</p>';
  try {
    const [c, ha, hb] = await Promise.all([
      api(`/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}&username=${encodeURIComponent(user())}`),
      api(`/stock/${encodeURIComponent(a)}/history?period=6mo`),
      api(`/stock/${encodeURIComponent(b)}/history?period=6mo`),
    ]);
    const ra = c.a, rb = c.b;
    const baseA = ha.close[0] || 1, baseB = hb.close[0] || 1;
    const normA = ha.close.map((v) => v != null ? +((v / baseA - 1) * 100).toFixed(2) : null);
    const normB = hb.close.map((v) => v != null ? +((v / baseB - 1) * 100).toFixed(2) : null);

    const fmtRow = (label, va, vb, formatter) => `<tr><td>${label}</td><td>${formatter(va)}</td><td>${formatter(vb)}</td></tr>`;
    const pctRaw = (v) => (v == null ? "n/a" : (v * 100).toFixed(1) + "%");
    const t = c.metric_table;

    out.innerHTML = `<div class="card">
      <div class="split-2">
        <div>
          <h3>${esc(ra.fundamentals.name)} (${esc(ra.symbol)})</h3>
          <div class="price">${inr(ra.quote.price)} <span class="${cls(ra.quote.change_pct)}" style="font-size:15px">${pct(ra.quote.change_pct)}</span></div>
          <p><span class="score">${ra.personalization.adjusted_score ?? "n/a"}/100</span> ${esc(ra.verdict)}</p>
        </div>
        <div>
          <h3>${esc(rb.fundamentals.name)} (${esc(rb.symbol)})</h3>
          <div class="price">${inr(rb.quote.price)} <span class="${cls(rb.quote.change_pct)}" style="font-size:15px">${pct(rb.quote.change_pct)}</span></div>
          <p><span class="score">${rb.personalization.adjusted_score ?? "n/a"}/100</span> ${esc(rb.verdict)}</p>
        </div>
      </div>
      <p><b>Higher score:</b> ${esc(c.higher_score)} · <small class="empty">${esc(c.note)}</small></p>
      <h3>6-Month Normalized Return (%)</h3>
      <canvas id="cmpchart"></canvas>
      <h3>Side-by-Side Metrics</h3>
      <table>
        <tr><th>Metric</th><th>${esc(ra.symbol)}</th><th>${esc(rb.symbol)}</th></tr>
        ${fmtRow("Market Cap", t.market_cap[ra.symbol], t.market_cap[rb.symbol], mcapCr)}
        ${fmtRow("P/E (TTM)", t.pe[ra.symbol], t.pe[rb.symbol], (v) => num(v, 1))}
        ${fmtRow("Forward P/E", t.forward_pe[ra.symbol], t.forward_pe[rb.symbol], (v) => num(v, 1))}
        ${fmtRow("EPS", t.eps[ra.symbol], t.eps[rb.symbol], inr)}
        ${fmtRow("ROE", t.roe[ra.symbol], t.roe[rb.symbol], pctRaw)}
        ${fmtRow("Profit Margin", t.profit_margin[ra.symbol], t.profit_margin[rb.symbol], pctRaw)}
        ${fmtRow("Revenue Growth", t.revenue_growth[ra.symbol], t.revenue_growth[rb.symbol], pctRaw)}
        ${fmtRow("Debt / Equity", t.debt_to_equity[ra.symbol], t.debt_to_equity[rb.symbol], (v) => v == null ? "n/a" : num(v, 1) + "%")}
        ${fmtRow("Price / Book", t.price_to_book[ra.symbol], t.price_to_book[rb.symbol], (v) => num(v, 2))}
        ${fmtRow("Dividend Yield", t.dividend_yield[ra.symbol], t.dividend_yield[rb.symbol], pctRaw)}
        ${fmtRow("6-Month Return", t.return_6m_pct[ra.symbol], t.return_6m_pct[rb.symbol], pct)}
        ${fmtRow("1-Year Return", t.return_1y_pct[ra.symbol], t.return_1y_pct[rb.symbol], pct)}
        ${fmtRow("RSI (14)", t.rsi14[ra.symbol], t.rsi14[rb.symbol], (v) => num(v, 1))}
      </table>
    </div>`;

    cmpChart?.destroy();
    if (typeof Chart !== "undefined") {
      cmpChart = new Chart($("cmpchart"), {
        type: "line",
        data: {
          labels: ha.dates.length >= hb.dates.length ? ha.dates : hb.dates,
          datasets: [
            { label: ra.symbol, data: normA, borderColor: "#F2A900", borderWidth: 2, pointRadius: 0, tension: 0.15 },
            { label: rb.symbol, data: normB, borderColor: "#0E7C4A", borderWidth: 2, pointRadius: 0, tension: 0.15 },
          ],
        },
        options: { scales: { x: { ticks: { maxTicksLimit: 6 } } } },
      });
    }
  } catch (e) {
    out.innerHTML = `<p class="err">${esc(e.message)}</p>`;
  }
}
$("compareform").addEventListener("submit", (e) => {
  e.preventDefault();
  const a = $("cmp-a").value.trim(), b = $("cmp-b").value.trim();
  if (!a || !b) {
    $("compareout").innerHTML = '<p class="err">Please enter both stock symbols or names to compare.</p>';
    return;
  }
  runCompare(a, b);
});

/* ---------- watchlist ---------- */
async function loadWatch() {
  try {
    const { watchlist } = await api("/watchlist/" + encodeURIComponent(user()));
    $("watchout").innerHTML = watchlist.length
      ? `<table><tr><th>Symbol</th><th>Price</th><th>Today</th><th></th></tr>${watchlist.map((w) =>
          `<tr><td><button class="sym-link" data-sym="${esc(w.symbol)}">${esc(w.symbol)}</button></td><td>${inr(w.price)}</td><td class="${cls(w.change_pct)}">${pct(w.change_pct)}</td><td><button class="rm-btn" data-rm="${esc(w.symbol)}">Remove</button></td></tr>`).join("")}</table>`
      : '<p class="empty">Nothing here yet. Add a company above to track it.</p>';
  } catch (e) { $("watchout").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("watchform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sym = $("wsym").value.trim();
  $("watcherr").textContent = "";
  if (!sym) { $("watcherr").textContent = "Please enter a company or symbol."; return; }
  try {
    await api(`/watchlist/${encodeURIComponent(user())}/${encodeURIComponent(sym)}`, { method: "POST" });
    $("wsym").value = ""; loadWatch();
  } catch (err) { $("watcherr").textContent = err.message; }
});
$("watchout").addEventListener("click", async (e) => {
  if (e.target.dataset.sym) { openStock(e.target.dataset.sym); return; }
  if (e.target.dataset.rm) {
    await api(`/watchlist/${encodeURIComponent(user())}/${encodeURIComponent(e.target.dataset.rm)}`, { method: "DELETE" });
    loadWatch();
  }
});

/* ---------- portfolio ---------- */
async function loadPort() {
  try {
    const p = await api("/portfolio/" + encodeURIComponent(user()));
    $("portout").innerHTML = p.holdings.length
      ? `<div class="card"><div class="price">${inr(p.current_value)} <span class="${cls(p.total_pnl)}" style="font-size:16px">${inr(p.total_pnl)} (${pct(p.total_pnl_pct)})</span></div><small>Invested ${inr(p.invested)}</small></div>
         <table><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>Now</th><th>P/L</th><th></th></tr>${p.holdings.map((h) =>
          `<tr><td><button class="sym-link" data-sym="${esc(h.symbol)}">${esc(h.symbol)}</button></td><td>${h.quantity}</td><td>${inr(h.avg_price)}</td><td>${inr(h.price)}</td><td class="${cls(h.pnl)}">${inr(h.pnl)} (${pct(h.pnl_pct)})</td><td><button class="rm-btn" data-del="${h.id}">Remove</button></td></tr>`).join("")}</table>`
      : '<p class="empty">No holdings yet. Add shares you own to see live profit and loss.</p>';
  } catch (e) { $("portout").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
$("portform").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("porterr").textContent = "";
  const sym = $("psym").value.trim();
  const qty = Number($("pqty").value);
  const price = Number($("pprice").value);
  if (!sym) { $("porterr").textContent = "Please enter a stock symbol."; return; }
  if (!qty || qty <= 0) { $("porterr").textContent = "Quantity must be greater than 0."; return; }
  if (Number.isNaN(price) || price < 0) { $("porterr").textContent = "Average buy price cannot be negative."; return; }
  try {
    await api("/portfolio/" + encodeURIComponent(user()), { method: "POST", body: JSON.stringify({ symbol: sym, quantity: qty, avg_price: price }) });
    e.target.reset(); loadPort();
  } catch (err) { $("porterr").textContent = err.message; }
});
$("portout").addEventListener("click", async (e) => {
  if (e.target.dataset.sym) { openStock(e.target.dataset.sym); return; }
  if (e.target.dataset.del) {
    await api(`/portfolio/${encodeURIComponent(user())}/${e.target.dataset.del}`, { method: "DELETE" });
    loadPort();
  }
});

/* ---------- profile ---------- */
async function loadProfile() {
  $("profmsg").textContent = "";
  try {
    const p = await api("/profile/" + encodeURIComponent(user()));
    $("risk").value = p.risk_tolerance; $("horizon").value = p.horizon; $("sectors").value = p.preferred_sectors.join(", ");
  } catch (e) {
    $("profmsg").textContent = "Could not load profile: " + e.message;
  }
}
$("profform").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/profile/" + encodeURIComponent(user()), {
      method: "PUT",
      body: JSON.stringify({ risk_tolerance: $("risk").value, horizon: $("horizon").value, preferred_sectors: $("sectors").value.split(",") }),
    });
    $("profmsg").textContent = "Profile saved. New answers will use it.";
  } catch (err) {
    $("profmsg").textContent = "Failed to save profile: " + err.message;
  }
});

$("username").addEventListener("change", () => {
  localStorage.setItem("user", user());
  loadHistory();
  if (activeTab === "watch") loadWatch();
  if (activeTab === "port") loadPort();
  if (activeTab === "profile") loadProfile();
});
$("username").value = localStorage.getItem("user") || "demo";
loadStatus(); loadTape(); loadHistory(); setInterval(loadTape, 120000);
