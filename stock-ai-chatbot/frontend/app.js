const $ = (id) => document.getElementById(id);
let currentUser = localStorage.getItem("auth_user") || "demo";
let authToken = localStorage.getItem("auth_token") || "";
let currentSessionId = null;
let serverVoiceEnabled = false;

const user = () => currentUser;
const inr = (n) => (n == null ? "n/a" : "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 }));
const num = (n, d = 2) => (n == null ? "n/a" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: d }));
const mcapCr = (n) => (n == null ? "n/a" : "₹" + Math.round(Number(n) / 1e7).toLocaleString("en-IN") + " Cr");
const pct = (n) => (n == null ? "n/a" : (n > 0 ? "+" : "") + n + "%");
const cls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (authToken) headers["Authorization"] = "Bearer " + authToken;
  const r = await fetch("/api" + path, { ...opts, headers });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith("/auth/")) {
      clearAuthState();
      openAuthModal("login", data.detail || "Please log in to continue.");
    }
    const detail = Array.isArray(data.detail)
      ? data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ")
      : data.detail;
    throw new Error(detail || "Request failed");
  }
  return data;
}

function inlineFmt(s) {
  return s
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
    .replace(/\[((?:\[[^\]]+\]|[^\]])+)\]\((https?:\/\/(?:(?!&quot;|&lt;)[^\s<)])+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|\s)\*(?!\s)(.+?)(?<!\s)\*(?=\s|$|[.,;:!?])/g, "$1<em>$2</em>")
    .replace(/(^|\s)_(.+?)_(?=\s|$|[.,;:!?])/g, "$1<em>$2</em>");
}

function _isSepRow(cells) {
  return cells.length >= 2 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function _splitPipeRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

function md(text) {
  const lines = esc(text).split("\n");
  let html = "", inList = false, tableRows = [];
  const flushTable = () => {
    if (!tableRows.length) return;
    const cols = tableRows[0].length;
    html += '<div class="tbl-wrap"><table>' + tableRows.map((cells, idx) => {
      const tag = idx === 0 ? "th" : "td";
      const norm = cells.length < cols
        ? [...cells, ...Array(cols - cells.length).fill("")]
        : cells.slice(0, cols);
      return "<tr>" + norm.map((c) => `<${tag}>${inlineFmt(c)}</${tag}>`).join("") + "</tr>";
    }).join("") + "</table></div>";
    tableRows = [];
  };
  for (let idx = 0; idx < lines.length; idx++) {
    const l = lines[idx];
    const t = l.trim();
    const nextT = (lines[idx + 1] || "").trim();
    const startsPipe = t.startsWith("|") && t.slice(1).includes("|");
    const contPipe = tableRows.length > 0 && t.startsWith("|");
    const headerBeforeSep = !tableRows.length && t.includes("|") && nextT.includes("|") && _isSepRow(_splitPipeRow(nextT));
    if (startsPipe || contPipe || headerBeforeSep) {
      if (inList) { html += "</ul>"; inList = false; }
      const cells = _splitPipeRow(t);
      if (!_isSepRow(cells)) tableRows.push(cells);
      continue;
    }
    flushTable();
    const item = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (item && !inList) { html += "<ul>"; inList = true; }
    if (!item && inList) { html += "</ul>"; inList = false; }
    if (item) {
      html += `<li>${inlineFmt(item[1])}</li>`;
    } else if (/^#{1,4}\s+/.test(t)) {
      html += `<h3>${inlineFmt(t.replace(/^#{1,4}\s+/, ""))}</h3>`;
    } else if (/^-{3,}$/.test(t)) {
      html += '<hr style="border:0;border-top:1px solid var(--line);margin:8px 0">';
    } else {
      html += t ? `<div>${inlineFmt(l)}</div>` : "<br>";
    }
  }
  if (inList) html += "</ul>";
  flushTable();
  return html;
}

/* ---------- tabs ---------- */
let activeTab = "chat";
function switchTab(t) {
  stopSpeaking();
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
    serverVoiceEnabled = Boolean(s.voice_enabled);
    $("mode").textContent = s.ai_enabled
      ? (serverVoiceEnabled ? "AI agent + Whisper voice on" : "AI agent on")
      : "Offline mode: rule-based live engine";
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

/* ---------- voice output (text-to-speech) ---------- */
let activeSpeakBtn = null;

function stripMarkdownForSpeech(raw) {
  return String(raw || "")
    .replace(/\[\[\d+\]\]\([^)]+\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/\*\*Sources:\*\*[\s\S]*$/i, "")
    .replace(/₹\s*/g, "rupees ")
    .replace(/^#{1,4}\s+/gm, "")
    .replace(/\|/g, ", ")
    .replace(/[-*_`~>]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function stopSpeaking() {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  if (activeSpeakBtn) {
    activeSpeakBtn.classList.remove("speaking");
    activeSpeakBtn.textContent = "🔊 Listen";
    activeSpeakBtn = null;
  }
}

function toggleSpeak(btn, rawText) {
  if (!("speechSynthesis" in window)) return;
  if (activeSpeakBtn === btn) {
    stopSpeaking();
    return;
  }
  stopSpeaking();
  const clean = stripMarkdownForSpeech(rawText);
  if (!clean) return;
  const utt = new SpeechSynthesisUtterance(clean.slice(0, 1800));
  const voices = window.speechSynthesis.getVoices() || [];
  const inVoice = voices.find((v) => /en[-_]IN/i.test(v.lang)) || voices.find((v) => /^en/i.test(v.lang));
  if (inVoice) utt.voice = inVoice;
  utt.lang = inVoice ? inVoice.lang : "en-IN";
  utt.rate = 1.02;
  activeSpeakBtn = btn;
  btn.classList.add("speaking");
  btn.textContent = "⏹ Stop";
  utt.onend = () => { if (activeSpeakBtn === btn) stopSpeaking(); };
  utt.onerror = () => { if (activeSpeakBtn === btn) stopSpeaking(); };
  window.speechSynthesis.speak(utt);
}

/* ---------- chat & saved question sessions ---------- */
function addBubble(role, text, meta) {
  const d = document.createElement("div");
  d.className = "bubble " + (role === "user" ? "me" : "");
  d.innerHTML = role === "user" ? esc(text) : md(text);
  if (role !== "user") {
    const metaRow = document.createElement("div");
    metaRow.className = "meta";
    const left = document.createElement("span");
    left.textContent = meta || "";
    metaRow.appendChild(left);
    if ("speechSynthesis" in window && text) {
      const spk = document.createElement("button");
      spk.type = "button";
      spk.className = "speak-btn";
      spk.textContent = "🔊 Listen";
      spk.addEventListener("click", () => toggleSpeak(spk, text));
      metaRow.appendChild(spk);
    }
    d.appendChild(metaRow);
  } else if (meta) {
    d.insertAdjacentHTML("beforeend", `<div class="meta"><span>${esc(meta)}</span></div>`);
  }
  $("log").appendChild(d);
  $("log").scrollTop = $("log").scrollHeight;
  return d;
}

function showWelcomeBubble() {
  $("log").innerHTML = "";
  const greeting = authToken
    ? `Welcome, **@${currentUser}**! Ask about any NSE stock, NIFTY 50, IPOs, or RBI policy — every question is automatically saved in your **Saved Questions** history.`
    : "Ask about any NSE-listed company, NIFTY 50, sector rankings, or live internet news. Sign in anytime from the sidebar to keep private saved question threads.";
  addBubble("assistant", greeting);
}

function renderSessionList(sessions) {
  const box = $("session-list");
  if (!sessions.length) {
    box.innerHTML = '<p class="empty" style="font-size:12.5px;margin:6px 4px">No saved questions yet. Ask your first question!</p>';
    return;
  }
  box.innerHTML = sessions.map((s) => {
    const dt = s.updated_at ? new Date(s.updated_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "";
    const count = s.message_count ? `${Math.ceil(s.message_count / 2)} Q&A` : "Empty";
    return `<div class="sess-item ${s.id === currentSessionId ? "on" : ""}" data-sid="${s.id}">
      <div class="sess-title">${esc(s.title)}<span class="sess-meta">${esc([count, dt].filter(Boolean).join(" · "))}</span></div>
      <button type="button" class="sess-del" data-del-sid="${s.id}" title="Delete conversation">×</button>
    </div>`;
  }).join("");
}

async function selectSession(sid) {
  currentSessionId = sid;
  $("log").innerHTML = "";
  try {
    const data = await api(`/chat/sessions/${encodeURIComponent(user())}/${sid}`);
    if (!data.messages.length) {
      showWelcomeBubble();
    } else {
      data.messages.forEach((m) => addBubble(m.role, m.content));
    }
    document.querySelectorAll(".sess-item").forEach((el) => el.classList.toggle("on", Number(el.dataset.sid) === sid));
  } catch (e) {
    addBubble("assistant", "Could not load conversation: " + e.message);
  }
}

async function loadHistory(selectLatest = true) {
  try {
    const sessions = await api("/chat/sessions/" + encodeURIComponent(user()));
    if (selectLatest) {
      if (sessions.length) {
        currentSessionId = sessions[0].id;
        renderSessionList(sessions);
        await selectSession(currentSessionId);
      } else {
        currentSessionId = null;
        renderSessionList([]);
        showWelcomeBubble();
      }
    } else {
      renderSessionList(sessions);
    }
  } catch (e) {
    $("log").innerHTML = "";
    addBubble("assistant", "Could not load chat history: " + e.message);
  }
}

$("new-chat").addEventListener("click", async () => {
  currentSessionId = null;
  document.querySelectorAll(".sess-item").forEach((el) => el.classList.remove("on"));
  showWelcomeBubble();
  $("msg").focus();
});

$("session-list").addEventListener("click", async (e) => {
  const delBtn = e.target.closest("[data-del-sid]");
  if (delBtn) {
    e.stopPropagation();
    const sid = Number(delBtn.dataset.delSid);
    await api(`/chat/sessions/${encodeURIComponent(user())}/${sid}`, { method: "DELETE" });
    await loadHistory(currentSessionId === sid);
    return;
  }
  const item = e.target.closest("[data-sid]");
  if (item) selectSession(Number(item.dataset.sid));
});
const _FILLER_WORDS = new Set([
  "should", "i", "we", "invest", "investing", "in", "into", "buy", "buying", "sell", "selling",
  "hold", "analyze", "analyse", "analysis", "check", "tell", "me", "us", "about", "what", "is",
  "are", "the", "a", "an", "current", "live", "latest", "recent", "price", "quote", "value",
  "share", "shares", "stock", "stocks", "company", "of", "for", "on", "at", "right", "now",
  "today", "good", "bad", "worth", "it", "news", "headlines", "sentiment", "add", "remove",
  "delete", "to", "from", "my", "our", "watchlist", "portfolio", "holdings", "how", "doing",
  "performing", "give", "show", "get", "view", "views", "opinion", "can", "you", "please",
]);
const _ACRONYMS = new Set(["TCS", "SBI", "ITC", "HUL", "HAL", "BEL", "BHEL", "ONGC", "NTPC", "INFY", "LT", "L&T", "IRCTC", "VBL", "M&M"]);
const _SECTORS = ["banking", "it", "tech", "software", "pharma", "healthcare", "auto", "automobile", "fmcg", "consumer", "energy", "oil", "power", "metals", "steel", "defence", "defense", "telecom", "realty", "utilities", "industrials"];

function _fmtEntity(raw) {
  return raw.trim().split(/\s+/).map((w) => {
    const up = w.toUpperCase();
    if (_ACRONYMS.has(up) || up.endsWith(".NS") || up.endsWith(".BO") || (w === up && w.length <= 5)) return up;
    return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
  }).join(" ");
}

function _extractCompany(text) {
  const cleaned = text.replace(/[?!.,;:'"()]/g, " ").trim();
  const kept = cleaned.split(/\s+/).filter((w) => w && !_FILLER_WORDS.has(w.toLowerCase()));
  if (!kept.length || kept.length > 4) return "";
  return _fmtEntity(kept.join(" "));
}

function loadingStepsFor(text) {
  const low = text.toLowerCase().trim();
  const shortQ = text.trim().length > 48 ? text.trim().slice(0, 45) + "…" : text.trim();

  // 1. Compare two companies
  const cmpMatch = text.match(/(?:compare\s+)?([a-z0-9.& -]+?)\s+(?:vs\.?|versus|and|with)\s+([a-z0-9.& -]+?)[?.!]*$/i);
  if ((/\b(compare|vs\.?|versus)\b/i.test(low)) && cmpMatch) {
    const a = _extractCompany(cmpMatch[1]) || _fmtEntity(cmpMatch[1]);
    const b = _extractCompany(cmpMatch[2]) || _fmtEntity(cmpMatch[2]);
    return [
      `Pulling live NSE quotes & fundamentals for ${a} vs ${b}…`,
      `Comparing P/E, ROE, technical indicators & risk scores for ${a} and ${b}…`,
      `Drafting side-by-side comparison for ${a} vs ${b}…`,
    ];
  }

  // 2. Watchlist actions
  if (low.includes("watchlist")) {
    const sym = _extractCompany(text);
    if ((low.includes("add") || low.includes("remove")) && sym) {
      return [`Validating ${sym} on NSE & updating your watchlist…`];
    }
    return ["Fetching live NSE prices & daily changes for your watchlist…"];
  }

  // 3. Portfolio
  if (low.includes("portfolio") || low.includes("holding")) {
    return [
      "Fetching live market prices for your portfolio holdings…",
      "Calculating total portfolio value & unrealized P/L…",
    ];
  }

  // 4. NIFTY 50 stock list
  if (low.includes("nifty") && /\b(stock|stocks|top|list|constituent|companies|10|50)\b/.test(low) && !low.includes("how is")) {
    return [
      "Screening live NIFTY 50 constituents by market cap & price…",
      "Compiling live NIFTY 50 prices, % changes & P/E multiples…",
      "Formatting NIFTY 50 leaderboard…",
    ];
  }

  // 5. Market movers / gainers / losers / breadth
  if (/\b(gainer|gainers|loser|losers|mover|movers|most active|breadth)\b/.test(low)) {
    const focus = low.includes("loser") ? "top losers" : low.includes("gainer") ? "top gainers" : "market movers";
    return [
      `Scanning 3,600+ live NSE stocks for today's ${focus}…`,
      "Computing NSE market breadth & high-turnover leaders…",
    ];
  }

  // 6. Sector ranking
  const sec = _SECTORS.find((s) => new RegExp(`\\b${s}\\b`, "i").test(low));
  if (sec && /\b(top|best|rank|sector|stocks|leaders)\b/.test(low)) {
    return [
      `Screening leading NSE ${sec.toUpperCase()} sector stocks…`,
      `Scoring fundamentals & technicals across ${sec.toUpperCase()} peers…`,
      `Ranking top ${sec.toUpperCase()} picks for your profile…`,
    ];
  }

  // 7. Market overview / indices / macro
  if (/\b(market|nifty|sensex|vix|global|usd|inr|gold|crude)\b/.test(low) && !_extractCompany(text.replace(/\b(nifty|sensex|market|gold|crude|usd|inr)\b/gi, ""))) {
    return [
      "Checking live NIFTY 50, SENSEX, BANK NIFTY & global macro cues…",
      "Summarizing live market pulse & index movements…",
    ];
  }

  // 8. Live Internet / Macro / IPO / Policy / Corporate Event search
  if (/\b(ipo|ipos|rbi|repo|sebi|budget|inflation|gdp|fii|dii|buyback|split|bonus|why did|search|internet|web)\b/.test(low)) {
    return [
      `Searching the live internet for "${shortQ}"…`,
      "Reading live web & news sources…",
      "Synthesizing answer with source links…",
    ];
  }

  // 9. Company news & sentiment
  if (/\b(news|headline|headlines|sentiment|update|updates)\b/.test(low)) {
    const sym = _extractCompany(text) || "the company";
    return [
      `Scanning latest financial headlines for ${sym}…`,
      `Scoring news sentiment & key catalysts for ${sym}…`,
    ];
  }

  // 10. Specific stock analysis / investment / technical / price question
  const company = _extractCompany(text);
  if (company && /\b(invest|buy|sell|hold|price|analyze|analyse|pe|roe|rsi|macd|chart|score|fundamental|technical|about|target|dividend)\b/.test(low)) {
    return [
      `Fetching live NSE quote & 2-year price history for ${company}…`,
      `Computing P/E, ROE, RSI, MACD & risk-adjusted score for ${company}…`,
      `Preparing plain-language analysis for ${company}…`,
    ];
  }
  if (company && company.split(" ").length <= 3) {
    return [
      `Looking up live NSE data & fundamentals for ${company}…`,
      `Analyzing technicals & valuation for ${company}…`,
    ];
  }

  // 11. Open-ended / internet research question — echo their exact topic
  return [
    `Searching live market & internet sources for "${shortQ}"…`,
    "Reading top sources & preparing plain-language answer…",
  ];
}

function addWaitBubble(steps) {
  const d = document.createElement("div");
  d.className = "bubble wait-bubble";
  d.innerHTML = `<span class="pulse-dot"></span><span class="wait-text">${esc(steps[0])}</span>`;
  $("log").appendChild(d);
  $("log").scrollTop = $("log").scrollHeight;
  let i = 0;
  const timer = steps.length > 1 ? setInterval(() => {
    i = Math.min(i + 1, steps.length - 1);
    const span = d.querySelector(".wait-text");
    if (span) span.textContent = steps[i];
  }, 1900) : null;
  return {
    stop() {
      if (timer) clearInterval(timer);
      d.remove();
    },
  };
}

async function send(text) {
  if (!text) return;
  addBubble("user", text);
  const wait = addWaitBubble(loadingStepsFor(text));
  try {
    const r = await api("/chat", {
      method: "POST",
      body: JSON.stringify({ username: user(), message: text, session_id: currentSessionId }),
    });
    wait.stop();
    if (r.session_id) currentSessionId = r.session_id;
    addBubble("assistant", r.reply, r.tools_used && r.tools_used.length ? "Used: " + [...new Set(r.tools_used)].join(", ") : "");
    loadHistory(false);
  } catch (e) { wait.stop(); addBubble("assistant", "Could not get an answer: " + e.message); }
}
$("chatform").addEventListener("submit", (e) => { e.preventDefault(); const t = $("msg").value.trim(); $("msg").value = ""; send(t); });
$("chips").addEventListener("click", (e) => e.target.tagName === "BUTTON" && send(e.target.textContent));
$("clear-chat").addEventListener("click", async () => {
  stopSpeaking();
  await api("/chat/history/" + encodeURIComponent(user()), { method: "DELETE" });
  loadHistory();
});

/* ---------- voice input (Groq Whisper + Web Speech fallback) ---------- */
let activeVoiceSession = null;

function _setHint(el, msg, isLive = false) {
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("live", isLive);
}

async function toggleVoiceInput({ btn, inputEl, hintEl, onResult, stripTrailingDot = false }) {
  if (btn.classList.contains("busy")) return;

  // Clicking the active recording mic stops and transcribes
  if (activeVoiceSession && activeVoiceSession.btn === btn) {
    activeVoiceSession.stop();
    return;
  }
  if (activeVoiceSession) {
    activeVoiceSession.stop();
  }

  const hadDraft = Boolean(inputEl.value.trim());

  // Path A: Server-side Groq Whisper via MediaRecorder (works in Brave, Chrome, Edge, Firefox, Safari)
  if (serverVoiceEnabled && navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined") {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      const msg = err.name === "NotAllowedError"
        ? "Microphone access was blocked. Allow microphone permission in your browser's address bar and try again."
        : "No microphone detected: " + err.message;
      _setHint(hintEl, msg, false);
      return;
    }

    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]
      .find((m) => MediaRecorder.isTypeSupported(m)) || "";
    const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    const chunks = [];
    recorder.ondataavailable = (ev) => { if (ev.data && ev.data.size > 0) chunks.push(ev.data); };

    const autoStopTimer = setTimeout(() => {
      if (recorder.state === "recording") recorder.stop();
    }, 30000);

    btn.classList.add("recording");
    _setHint(hintEl, "🎙️ Listening… speak clearly, then click the mic button again to submit.", true);

    activeVoiceSession = {
      btn,
      stop() {
        clearTimeout(autoStopTimer);
        if (recorder.state === "recording") recorder.stop();
      },
    };

    recorder.onstop = async () => {
      clearTimeout(autoStopTimer);
      stream.getTracks().forEach((t) => t.stop());
      btn.classList.remove("recording");
      activeVoiceSession = null;

      const blobType = recorder.mimeType || mime || "audio/webm";
      const blob = new Blob(chunks, { type: blobType });
      if (blob.size < 250) {
        _setHint(hintEl, "Recording was too brief. Click the mic and speak your question.", false);
        return;
      }

      btn.classList.add("busy");
      _setHint(hintEl, "Transcribing voice with Whisper…", false);
      try {
        const ext = blobType.includes("ogg") ? "ogg" : blobType.includes("mp4") ? "m4a" : "webm";
        const fd = new FormData();
        fd.append("file", blob, `voice.${ext}`);
        const headers = authToken ? { Authorization: "Bearer " + authToken } : {};
        const resp = await fetch("/api/voice/transcribe", { method: "POST", headers, body: fd });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || "Voice transcription failed");
        let text = (data.text || "").trim();
        if (stripTrailingDot) text = text.replace(/[.?!]+$/, "").trim();
        if (!text) {
          _setHint(hintEl, "Couldn't catch any words. Please try speaking again.", false);
          return;
        }
        _setHint(hintEl, "", false);
        if (hadDraft) {
          inputEl.value = (inputEl.value.trim() + " " + text).trim();
          inputEl.focus();
        } else {
          onResult(text);
        }
      } catch (err) {
        _setHint(hintEl, "Voice error: " + err.message, false);
      } finally {
        btn.classList.remove("busy");
      }
    };

    recorder.start();
    return;
  }

  // Path B: Browser Web Speech API fallback (en-IN) when Groq Whisper is not configured
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    _setHint(hintEl, "Voice input is not supported in this browser without a Groq API key.", false);
    return;
  }
  const rec = new SR();
  rec.lang = "en-IN";
  rec.interimResults = true;
  let finalTranscript = "";
  btn.classList.add("recording");
  _setHint(hintEl, "🎙️ Listening (browser speech)…", true);

  activeVoiceSession = {
    btn,
    stop() { rec.stop(); },
  };

  rec.onresult = (ev) => {
    let interim = "";
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const piece = ev.results[i][0].transcript;
      if (ev.results[i].isFinal) finalTranscript += piece + " ";
      else interim += piece;
    }
    inputEl.value = (finalTranscript + interim).trim();
  };
  rec.onerror = (ev) => {
    _setHint(hintEl, "Speech recognition error: " + ev.error, false);
  };
  rec.onend = () => {
    btn.classList.remove("recording");
    activeVoiceSession = null;
    let text = inputEl.value.trim();
    if (stripTrailingDot) text = text.replace(/[.?!]+$/, "").trim();
    _setHint(hintEl, "", false);
    if (text && !hadDraft) {
      inputEl.value = "";
      onResult(text);
    }
  };
  rec.start();
}

$("mic-chat").addEventListener("click", () =>
  toggleVoiceInput({
    btn: $("mic-chat"),
    inputEl: $("msg"),
    hintEl: $("voice-hint"),
    onResult: (text) => { $("msg").value = ""; send(text); },
  })
);

$("mic-lookup").addEventListener("click", () =>
  toggleVoiceInput({
    btn: $("mic-lookup"),
    inputEl: $("sym"),
    hintEl: $("lookup-voice-hint"),
    stripTrailingDot: true,
    onResult: (text) => { $("sym").value = text; lookup(text, "6mo"); },
  })
);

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
    $("mkt-sub").textContent = `NSE ${ms.status} (${ms.ist_time}) · ${mv.source || "Live Yahoo Finance feed"}`;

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

/* ---------- authentication modal & session lifecycle ---------- */
let authMode = "login";

function updateAccountUI() {
  const authed = Boolean(authToken && currentUser !== "demo");
  $("acct-dot").className = "acct-dot" + (authed ? " authed" : "");
  $("acct-label").textContent = authed ? "Signed in (JWT)" : "Guest workspace";
  $("acct-name").textContent = authed ? "@" + currentUser : "demo";
  $("open-auth").style.display = authed ? "none" : "";
  $("logout-btn").style.display = authed ? "" : "none";
}

function setAuthState(token, uname) {
  authToken = token || "";
  currentUser = (uname || "demo").toLowerCase();
  currentSessionId = null;
  if (authToken) {
    localStorage.setItem("auth_token", authToken);
    localStorage.setItem("auth_user", currentUser);
  } else {
    localStorage.removeItem("auth_token");
    localStorage.removeItem("auth_user");
  }
  updateAccountUI();
}

function clearAuthState() {
  setAuthState("", "demo");
}

function reloadActiveWorkspace() {
  loadHistory(true);
  if (activeTab === "watch") loadWatch();
  if (activeTab === "port") loadPort();
  if (activeTab === "profile") loadProfile();
}

function setAuthTab(mode) {
  authMode = mode;
  document.querySelectorAll("#auth-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  $("auth-submit").textContent = mode === "register" ? "Create Account & Sign In" : "Login";
  $("auth-pass").autocomplete = mode === "register" ? "new-password" : "current-password";
  $("auth-err").textContent = "";
}

function openAuthModal(mode = "login", errMsg = "") {
  setAuthTab(mode);
  $("auth-err").textContent = errMsg;
  $("auth-modal").hidden = false;
  $("auth-user").focus();
}

function closeAuthModal() {
  $("auth-modal").hidden = true;
  $("auth-form").reset();
  $("auth-err").textContent = "";
}

$("open-auth").addEventListener("click", () => openAuthModal("login"));
$("close-auth").addEventListener("click", closeAuthModal);
$("auth-modal").addEventListener("click", (e) => { if (e.target === $("auth-modal")) closeAuthModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("auth-modal").hidden) closeAuthModal(); });
$("auth-tabs").addEventListener("click", (e) => { if (e.target.dataset.mode) setAuthTab(e.target.dataset.mode); });

$("auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("auth-err").textContent = "";
  const uname = $("auth-user").value.trim().toLowerCase();
  const pw = $("auth-pass").value;
  const endpoint = authMode === "register" ? "/auth/register" : "/auth/login";
  try {
    const res = await api(endpoint, { method: "POST", body: JSON.stringify({ username: uname, password: pw }) });
    setAuthState(res.token, res.user.username);
    closeAuthModal();
    reloadActiveWorkspace();
  } catch (err) {
    $("auth-err").textContent = err.message;
  }
});

$("logout-btn").addEventListener("click", () => {
  clearAuthState();
  reloadActiveWorkspace();
});

async function bootstrap() {
  loadStatus();
  loadTape();
  setInterval(loadTape, 120000);
  if (authToken) {
    try {
      const me = await api("/auth/me");
      setAuthState(authToken, me.user.username);
    } catch {
      clearAuthState();
    }
  } else {
    clearAuthState();
  }
  loadHistory(true);
}

bootstrap();
