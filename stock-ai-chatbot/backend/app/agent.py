"""AI agent: supports Anthropic Claude & Groq tool-calling, plus a live-data rule-based fallback."""
import json
import re
import httpx
from . import market_data as md
from .config import ANTHROPIC_API_KEY, GROQ_API_KEY, LLM_MODEL, GROQ_MODEL, DISCLAIMER
from .tools import anthropic_schemas, call_tool

SYSTEM_PROMPT = f"""You are an Indian stock market & financial research assistant with live market data AND live internet search.
- ALWAYS call a tool in this turn before stating any stock price, % change, market cap, volume, P/E, index level, or recent news/event. NEVER rely on memory or earlier chat turns for live facts.
- Use market tools (`analyze_stock`, `compare_stocks`, `get_market_overview`, `get_market_movers`, `get_nifty50_stocks`, `screen_nse_stocks`, `top_stocks`, `get_news_sentiment`) for live NSE quotes, fundamentals, technicals, and rankings.
- Use `search_web` (and `fetch_webpage` if deeper article text is needed) for ANY question requiring the live internet: RBI repo rate/monetary policy, upcoming IPOs, SEBI regulations, Union Budget, FII/DII flows, quarterly earnings commentary, dividends/splits/bonuses, why a stock moved, global news, or general questions outside structured ticker metrics.
- IMPORTANT: When answering from `search_web`, DO NOT just dump a list of article headlines or raw URLs. Synthesize a clear, direct, structured explanation answering the user's question (key facts, numbers, and market/sector impact) and cite sources inline using `[1]`, `[2]`, etc. (verified clickable source links are attached automatically).
- NEVER write "(AI model unavailable...)".
- Explain in simple language: what each metric means, why the verdict came out that way, and the main risks.
- Use ₹ for Indian prices and Indian market-cap units (`₹ Cr` or `₹ Lakh Cr`, not `trillion`). When writing Markdown tables, keep cell descriptions brief (one short phrase per cell) and always close every table row with `|`.
- End investment-related answers with: "{DISCLAIMER}"
"""

MAX_STEPS = 6
_client = None


def _is_real_key(k: str) -> bool:
    if not k:
        return False
    low = k.strip().lower()
    placeholders = ("your_", "replace_", "changeme", "placeholder", "example", "<", "xxx")
    return len(low) > 12 and not any(p in low for p in placeholders)


def _provider() -> tuple[str, str] | None:
    """Return ('groq', key) or ('anthropic', key) if a real key is configured."""
    if _is_real_key(GROQ_API_KEY):
        return ("groq", GROQ_API_KEY)
    if _is_real_key(ANTHROPIC_API_KEY):
        if ANTHROPIC_API_KEY.startswith("gsk_"):
            return ("groq", ANTHROPIC_API_KEY)
        return ("anthropic", ANTHROPIC_API_KEY)
    return None


def llm_available() -> bool:
    return _provider() is not None


def voice_available() -> bool:
    prov = _provider()
    return bool(prov and prov[0] == "groq")


_WHISPER_PROMPT = (
    "Indian stock market assistant query about NSE, BSE, NIFTY 50, SENSEX, Bank Nifty, "
    "Reliance, TCS, HDFC Bank, Infosys, Wipro, ICICI Bank, SBI, Eternal, Zomato, Paytm, "
    "Swiggy, Bajaj Finance, Tata Steel, HAL, BEL, IRCTC, RBI repo rate, SEBI, IPO, "
    "P/E ratio, ROE, RSI, MACD, watchlist, portfolio, top gainers, top losers."
)


def transcribe_audio(audio_bytes: bytes, content_type: str = "audio/webm", filename: str = "voice.webm") -> str:
    """Transcribe spoken user audio via Groq Whisper (whisper-large-v3-turbo with whisper-large-v3 fallback)."""
    prov = _provider()
    if not prov or prov[0] != "groq":
        raise ValueError("Server-side Whisper transcription requires a Groq API key.")
    if not audio_bytes or len(audio_bytes) < 200:
        raise ValueError("Recording was too short or empty. Please speak clearly and try again.")
    if len(audio_bytes) > 10 * 1024 * 1024:
        raise ValueError("Audio clip exceeds 10 MB limit.")

    ct = (content_type or "audio/webm").split(";")[0].strip().lower()
    ext_map = {
        "audio/ogg": "voice.ogg",
        "audio/mp4": "voice.m4a",
        "audio/x-m4a": "voice.m4a",
        "audio/wav": "voice.wav",
        "audio/x-wav": "voice.wav",
        "audio/mpeg": "voice.mp3",
        "audio/mp3": "voice.mp3",
    }
    clean_name = ext_map.get(ct, filename if filename and "." in filename else "voice.webm")
    headers = {"Authorization": f"Bearer {prov[1]}"}

    with httpx.Client(timeout=30.0) as client:
        last_resp = None
        for mdl in ("whisper-large-v3-turbo", "whisper-large-v3"):
            resp = client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers=headers,
                data={"model": mdl, "language": "en", "response_format": "json", "prompt": _WHISPER_PROMPT},
                files={"file": (clean_name, audio_bytes, ct or "audio/webm")},
            )
            last_resp = resp
            if resp.is_success:
                txt = (resp.json().get("text") or "").strip()
                if txt.lower() in {"thank you.", "thanks for watching.", "thanks for watching!", "you", "."}:
                    return ""
                return txt
            if resp.status_code not in (429, 404, 503):
                break
        if last_resp is not None:
            last_resp.raise_for_status()
    return ""


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


def _openai_schemas() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": s["name"],
                "description": s["description"],
                "parameters": s["input_schema"],
            },
        }
        for s in anthropic_schemas()
    ]


def _clean_llm_text(raw: str) -> str:
    txt = re.sub(r"<think>.*?</think>\s*", "", raw or "", flags=re.DOTALL).strip()
    txt = re.sub(r"^_?\(AI model unavailable[^)]*\)_?\s*", "", txt, flags=re.IGNORECASE).strip()
    return txt


def _sanitize_history(history: list[dict]) -> list[dict]:
    """Strip fallback banners and enforce strict user/assistant alternation so orphaned rows never break Groq calls."""
    cleaned: list[dict] = []
    for m in history or []:
        role = m.get("role")
        c = (m.get("content") or "").strip()
        if not c or role not in ("user", "assistant"):
            continue
        if role == "assistant" and ("AI model unavailable" in c or "Live Web Results for" in c):
            if cleaned and cleaned[-1]["role"] == "user":
                cleaned.pop()
            continue
        if cleaned and cleaned[-1]["role"] == role:
            # Replace consecutive duplicate-role turn with the newer message to keep strict alternation
            cleaned[-1] = {"role": role, "content": c}
        else:
            cleaned.append({"role": role, "content": c})
    while cleaned and cleaned[0]["role"] != "user":
        cleaned.pop(0)
    while cleaned and cleaned[-1]["role"] != "assistant":
        cleaned.pop()
    return cleaned


def _needs_live_data(message: str, reply: str) -> bool:
    """Detect whether the user asked a market/stock question or the LLM quoted figures without calling a tool."""
    if "₹" in reply or re.search(r"\b\d+\.\d+%", reply):
        return True
    low = message.lower()
    market_terms = (
        "nifty", "sensex", "stock", "stocks", "share", "invest", "buy", "sell", "price",
        "compare", "vs", "versus", "top", "best", "gainer", "loser", "mover", "sector",
        "news", "watchlist", "portfolio", "holding", "market", "pe", "roe", "rsi", "macd",
        "ipo", "rbi", "repo", "sebi", "budget", "inflation", "gdp", "fii", "dii", "dividend",
        "split", "bonus", "buyback", "earnings", "quarter", "why", "latest", "recent",
        "current", "today", "2025", "2026", "search", "internet", "web", "ceo", "founder",
    )
    if any(t in low for t in market_terms):
        return True
    return bool(md.find_symbols(message))


def _pick_groq_model(client: httpx.Client, headers: dict, preferred: str) -> str:
    """Resolve a working tool-capable chat model on Groq if preferred model was retired."""
    try:
        ids = [m["id"] for m in client.get("https://api.groq.com/openai/v1/models", headers=headers).json().get("data", [])]
        if preferred in ids:
            return preferred
        for cand in ("qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"):
            if cand in ids:
                return cand
        chat_ids = [i for i in ids if not any(x in i for x in ("whisper", "guard", "orpheus", "safeguard"))]
        return chat_ids[0] if chat_ids else preferred
    except Exception:
        return preferred


def _post_groq(client: httpx.Client, headers: dict, payload: dict) -> httpx.Response:
    """Send Groq request with low OTPM footprint, model-specific reasoning_effort, and 4-model failover on 429/400/404/503."""
    import time as _time
    chain = ("qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b", "allam-2-7b")
    models_to_try = [payload["model"]] + [m for m in chain if m != payload["model"]]
    has_tool_history = any(m.get("role") == "tool" or m.get("tool_calls") for m in payload.get("messages", []))

    last_resp = None
    for idx, mdl in enumerate(models_to_try):
        # Foreign tool_call_ids from Qwen can trigger 400 on gpt-oss/allam; flatten tool turns when failing over
        body = {**payload, "model": mdl}
        if idx > 0 and has_tool_history:
            flat_msgs = []
            for m in body["messages"]:
                if m.get("role") == "assistant" and m.get("tool_calls"):
                    continue
                if m.get("role") == "tool":
                    flat_msgs.append({"role": "user", "content": f"Live tool output:\n{m.get('content', '')}\n\nSynthesize a clear, direct answer to the user's question using ONLY these live facts."})
                else:
                    flat_msgs.append(m)
            body["messages"] = flat_msgs
            body.pop("tools", None)
            body.pop("tool_choice", None)

        if mdl.startswith("qwen/"):
            body["reasoning_effort"] = "none"
            body["max_tokens"] = min(int(body.get("max_tokens", 750)), 750)
        elif mdl.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        else:
            body.pop("reasoning_effort", None)

        resp = client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=body)
        last_resp = resp
        if resp.is_success:
            return resp
        if resp.status_code in (429, 400, 404, 503) and idx < len(models_to_try) - 1:
            continue

    # Final safety retry after brief Retry-After wait if all buckets were momentarily saturated (429)
    if last_resp is not None and last_resp.status_code == 429:
        wait_s = min(float(last_resp.headers.get("retry-after") or 3.0), 5.0)
        _time.sleep(max(1.0, wait_s))
        retry_body = {**payload, "model": "qwen/qwen3.8-27b", "reasoning_effort": "none", "max_tokens": min(payload.get("max_tokens", 500), 450)}
        last_resp = client.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=retry_body)
    return last_resp


def _compact_web_for_llm(res: dict) -> tuple[dict, list[dict]]:
    """Replace long URLs with short numbered citation IDs [1], [2]... so the LLM synthesizes content instead of copying long URLs."""
    items = res.get("results") or []
    compact = [
        {"id": i, "title": it["title"], "source": it["source"], "snippet": it["snippet"]}
        for i, it in enumerate(items, 1)
    ]
    return {"query": res.get("query", ""), "results": compact}, items


def _attach_web_sources(text: str, web_sources: list[dict]) -> str:
    """Turn [1], [2] citations into clickable links and append a compact clickable Sources footer."""
    if not web_sources:
        return text
    out = text
    for i, it in enumerate(web_sources, 1):
        url = it.get("url") or ""
        if url:
            out = re.sub(rf"\[{i}\](?!\()", f"[[{i}]]({url})", out)
    links = [
        f"[{i}. {it['source']}]({it['url']})"
        for i, it in enumerate(web_sources[:5], 1)
        if it.get("url")
    ]
    if links and "**Sources:**" not in out:
        out = out.rstrip() + "\n\n**Sources:** " + " · ".join(links)
    return out


def _continue_if_truncated(client: httpx.Client, headers: dict, model: str,
                           base_msgs: list[dict], partial_text: str, finish_reason: str | None) -> str:
    """If max_tokens cut off a table or sentence (finish_reason == 'length'), seamlessly fetch the remaining tail."""
    if finish_reason != "length" or not partial_text:
        return partial_text
    cont_msgs = []
    for m in base_msgs:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            continue
        if m.get("role") == "tool":
            cont_msgs.append({"role": "user", "content": f"Live tool data:\n{m.get('content', '')}"})
        else:
            cont_msgs.append(m)
    cont_msgs += [
        {"role": "assistant", "content": partial_text},
        {
            "role": "user",
            "content": (
                "Your previous message was cut off mid-way. Continue seamlessly from the EXACT point where it stopped "
                "(do NOT repeat earlier rows or text) to finish the current line/table, brief verdict, and disclaimer."
            ),
        },
    ]
    r = _post_groq(client, headers, {"model": model, "messages": cont_msgs, "temperature": 0.1, "max_tokens": 450})
    if not r.is_success:
        return partial_text
    tail = _clean_llm_text(r.json()["choices"][0]["message"].get("content") or "")
    if not tail:
        return partial_text
    sep = "" if partial_text.endswith((" ", "\n", "|")) or tail.startswith((" ", "\n", "|", "%")) else " "
    return (partial_text + sep + tail).strip()


def _ground_with_live_data(client: httpx.Client, headers: dict, model: str,
                           username: str, message: str, history: list[dict]) -> dict:
    """Gather live tool data directly and let the Groq model write a synthesized answer from those live facts."""
    low = message.lower()
    web_sources: list[dict] = []
    if any(w in low for w in ("ipo", "ipos", "rbi", "repo", "sebi", "budget", "inflation", "gdp", "fii", "dii", "why did", "ceo", "founder", "split", "bonus", "buyback")):
        raw_web = call_tool("search_web", {"query": message, "limit": 5}, username)
        compact, web_sources = _compact_web_for_llm(raw_web)
        live_ctx = json.dumps(compact, ensure_ascii=False)
        tools_used = ["search_web"]
    else:
        fb = run_fallback(username, message)
        live_ctx = fb["reply"]
        tools_used = fb["tools_used"]

    grounded_msgs = (
        [{"role": "system", "content": SYSTEM_PROMPT}]
        + history[-4:]
        + [{
            "role": "user",
            "content": (
                f"User question: {message}\n\n"
                f"Live data retrieved right now:\n{live_ctx}\n\n"
                "Synthesize a clear, direct, structured answer to the user's question in plain language using ONLY the facts above. "
                "Do NOT just list article titles — explain the key numbers, takeaway, and market impact, citing [1], [2] where relevant."
            ),
        }]
    )
    resp = _post_groq(
        client,
        headers,
        {"model": model, "messages": grounded_msgs, "temperature": 0.2, "max_tokens": 1000},
    )
    resp.raise_for_status()
    choice = resp.json()["choices"][0]
    txt = _clean_llm_text(choice["message"].get("content") or "")
    txt = _continue_if_truncated(client, headers, model, grounded_msgs, txt, choice.get("finish_reason"))
    return {"reply": _attach_web_sources(txt, web_sources), "tools_used": tools_used, "mode": "ai"}


def _run_groq(api_key: str, username: str, message: str, history: list[dict]) -> dict:
    """Tool-calling agent loop via Groq's OpenAI-compatible REST API with OTPM saver & 429 model failover."""
    clean_hist = _sanitize_history(history)[-4:]
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + clean_hist + [{"role": "user", "content": message}]
    used: list[str] = []
    web_sources: list[dict] = []
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    tools_payload = _openai_schemas()
    model = GROQ_MODEL
    forced_retry = False

    with httpx.Client(timeout=60.0) as client:
        for _ in range(MAX_STEPS):
            # Reserve 250 max_tokens for tool-selection turn; _post_groq caps Qwen synthesis to 750 and allows 1,000 on gpt-oss
            step_max_tokens = 250 if not used else 1000
            payload = {
                "model": model,
                "messages": msgs,
                "tools": tools_payload,
                "temperature": 0.1,
                "max_tokens": step_max_tokens,
            }
            if forced_retry and not used:
                payload["tool_choice"] = "required"
            resp = _post_groq(client, headers, payload)
            if resp.status_code == 400:
                if used:
                    payload_no_tools = {"model": model, "messages": msgs, "temperature": 0.2, "max_tokens": 1000}
                    r2 = _post_groq(client, headers, payload_no_tools)
                    if r2.is_success:
                        ch2 = r2.json()["choices"][0]
                        txt = _clean_llm_text(ch2["message"].get("content") or "")
                        txt = _continue_if_truncated(client, headers, model, msgs, txt, ch2.get("finish_reason"))
                        return {"reply": _attach_web_sources(txt, web_sources), "tools_used": used, "mode": "ai"}
                return _ground_with_live_data(client, headers, model, username, message, clean_hist)
            resp.raise_for_status()
            choice = resp.json()["choices"][0]
            msg = choice["message"]
            tool_calls = msg.get("tool_calls") or []
            clean_content = _clean_llm_text(msg.get("content") or "")
            if not tool_calls:
                if not used and not forced_retry and _needs_live_data(message, clean_content):
                    forced_retry = True
                    continue
                clean_content = _continue_if_truncated(client, headers, model, msgs, clean_content, choice.get("finish_reason"))
                return {"reply": _attach_web_sources(clean_content, web_sources), "tools_used": used, "mode": "ai"}
            msgs.append({"role": "assistant", "content": clean_content or None, "tool_calls": tool_calls})
            for tc in tool_calls:
                fn_name = tc["function"]["name"]
                raw_args = tc["function"].get("arguments")
                fn_args = json.loads(raw_args) if isinstance(raw_args, str) and raw_args.strip() else (raw_args if isinstance(raw_args, dict) else {})
                used.append(fn_name)
                tool_res = call_tool(fn_name, fn_args or {}, username)
                if fn_name == "search_web" and isinstance(tool_res, dict) and tool_res.get("results"):
                    tool_res, srcs = _compact_web_for_llm(tool_res)
                    web_sources.extend(srcs)
                out = json.dumps(tool_res, default=str)[:12000]
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
    return {"reply": "I needed too many steps for that. Try a more specific question.", "tools_used": used, "mode": "ai"}


def run_agent(username: str, message: str, history: list[dict]) -> dict:
    """Agent loop: the model decides which tools to call, we execute them, until it answers."""
    prov = _provider()
    if prov and prov[0] == "groq":
        return _run_groq(prov[1], username, message, history)

    clean_hist = _sanitize_history(history)
    msgs = clean_hist + [{"role": "user", "content": message}]
    used: list[str] = []
    for _ in range(MAX_STEPS):
        resp = _get_client().messages.create(model=LLM_MODEL, max_tokens=1500, system=SYSTEM_PROMPT,
                                             tools=anthropic_schemas(), messages=msgs)
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text")
            return {"reply": text, "tools_used": used, "mode": "ai"}
        msgs.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                used.append(b.name)
                out = json.dumps(call_tool(b.name, b.input, username), default=str)[:12000]
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
        msgs.append({"role": "user", "content": results})
    return {"reply": "I needed too many steps for that. Try a more specific question.", "tools_used": used, "mode": "ai"}


# ---------------------------------------------------------------- offline fallback
def _n(v, d=1, suffix=""):
    return "n/a" if v is None else f"{v:,.{d}f}{suffix}"


def _fmt_analysis(r: dict) -> str:
    f, t, p = r["fundamentals"], r["technicals"], r["personalization"]
    lines = [f"**{f['name']}** ({r['symbol']}): ₹{r['quote']['price']:,} ({r['quote']['change_pct']:+}% today)",
             f"**Verdict: {r['verdict']}** (score {p['adjusted_score']}/100)", "",
             f"- P/E {_n(f['pe'])} | EPS ₹{_n(f['eps'], 2)} | ROE {_n(f['roe'] and f['roe'] * 100, 1, '%')}",
             f"- Trend: {t['trend']} | RSI {t['rsi14']} | MACD hist {_n(t.get('macd_hist'), 2)} | 1-year return {_n(t['return_1y_pct'], 1, '%')}",
             "", "**Why:**"]
    lines += [f"- {x}" for x in r["fundamental_score"]["reasons"] + r["technical_score"]["reasons"]]
    if p["notes"]:
        lines += ["", "**For your profile:**"] + [f"- {n}" for n in p["notes"]]
    return "\n".join(lines)


def run_fallback(username: str, message: str) -> dict:
    low, used = message.lower(), []
    syms = md.find_symbols(message)
    tokens = low.replace(",", " ").replace("?", " ").split()

    def use(name, **kw):
        used.append(name)
        return call_tool(name, kw, username)

    def _pct(v):
        """Format a percentage that may be None."""
        return "n/a" if v is None else f"{v:+}%"

    num_match = re.search(r"\b(\d{1,2})\b", low)
    req_limit = int(num_match.group(1)) if num_match and int(num_match.group(1)) != 50 else 10

    reply = None
    if "watchlist" in low and ("add" in low or "remove" in low) and syms:
        out = use("add_to_watchlist" if "add" in low else "remove_from_watchlist", symbol=syms[0])
        if "error" in out:
            reply = f"Sorry, I couldn't update the watchlist: {out['error']}"
        else:
            action = "added to" if "add" in low else "removed from"
            reply = f"Done: {out.get('added') or out.get('removed')} {action} your watchlist."
    elif "watchlist" in low:
        result = use("get_watchlist")
        if "error" in result:
            reply = f"Sorry, couldn't load your watchlist: {result['error']}"
        else:
            wl = result["watchlist"]
            if wl:
                lines = "\n".join(f"- {w['symbol']}: \u20b9{w['price']} ({_pct(w['change_pct'])})" for w in wl)
                reply = f"**Your watchlist**\n{lines}"
            else:
                reply = "Your watchlist is empty. Say 'add TCS to my watchlist'."
    elif "portfolio" in low or "holdings" in low:
        pf = use("get_portfolio")
        if "error" in pf:
            reply = f"Sorry, couldn't load your portfolio: {pf['error']}"
        else:
            header = (f"**Portfolio**: invested \u20b9{pf['invested']:,}, now \u20b9{pf['current_value']:,} "
                      f"({_pct(pf['total_pnl_pct'])})")
            rows = "\n".join(
                f"- {h['symbol']}: {h['quantity']} sh, P/L {_pct(h['pnl_pct'])}" for h in pf["holdings"]
            )
            reply = header + ("\n" + rows if rows else "\nNo holdings yet.")
    elif ("compare" in low or " vs " in low or "versus" in low) and len(syms) >= 2:
        c = use("compare_stocks", symbol_a=syms[0], symbol_b=syms[1])
        if "error" in c:
            reply = f"Sorry: {c['error']}"
        else:
            a, b = c["a"], c["b"]
            reply = (f"**{a['fundamentals']['name']} vs {b['fundamentals']['name']}**\n"
                     f"- Score: {a['personalization']['adjusted_score']} vs {b['personalization']['adjusted_score']}\n"
                     f"- P/E: {_n(a['fundamentals']['pe'])} vs {_n(b['fundamentals']['pe'])}\n"
                     f"- ROE: {_n(a['fundamentals']['roe'] and a['fundamentals']['roe'] * 100, 1, '%')} vs {_n(b['fundamentals']['roe'] and b['fundamentals']['roe'] * 100, 1, '%')}\n"
                     f"- 1-yr return: {_n(a['technicals']['return_1y_pct'], 1, '%')} vs {_n(b['technicals']['return_1y_pct'], 1, '%')}\n"
                     f"- Higher score: **{c['higher_score']}**\n\n{c['note']}")
    elif ("compare" in low or " vs " in low or "versus" in low) and len(syms) == 1:
        reply = (f"I found **{syms[0]}** but couldn't identify the second company. "
                 "Please name both companies clearly, e.g. 'Compare TCS and Infosys'.")
    elif ("compare" in low or " vs " in low or "versus" in low) and not syms:
        reply = "Please name two companies to compare, e.g. 'Compare TCS and Infosys'."
    elif "nifty" in low and any(w in low for w in ("stock", "stocks", "top", "list", "constituent", "companies")):
        sort_by = "gainers" if "gainer" in low else "losers" if "loser" in low else "volume" if "active" in low else "market_cap"
        lim = 50 if "all" in tokens or "50 stocks" in low and "top" not in low else req_limit
        nf = use("get_nifty50_stocks", limit=lim, sort_by=sort_by)
        if "error" in nf:
            reply = f"Sorry: {nf['error']}"
        else:
            rows = "\n".join(
                f"{i}. **{s['name']}** ({s['short']}): \u20b9{s['price']:,} ({_pct(s['change_pct'])}) · MCap \u20b9{_n(s.get('market_cap_cr'), 0)} Cr · P/E {_n(s.get('pe'))}"
                for i, s in enumerate(nf.get("stocks", []), 1)
            )
            reply = f"**Top {nf['count']} NIFTY 50 Stocks** (sorted by {nf['sort_by']})\n\n{rows}"
    elif any(w in low for w in ("ipo", "ipos", "rbi", "repo", "sebi", "budget", "inflation", "gdp", "fii", "dii", "why did", "ceo", "founder", "split", "bonus", "buyback")):
        w = use("search_web", query=message, limit=5)
        if not w.get("error") and w.get("results"):
            items = "\n".join(
                f"- **[{it['title']}]({it['url']})** ({it['source']}) — {it['snippet']}"
                for it in w["results"]
            )
            reply = f"**Live Web Results for \"{message.strip()}\"**\n\n{items}"
        else:
            reply = f"No recent web results found for \"{message.strip()}\"."
    elif any(w in low for w in ("gainer", "loser", "mover", "active", "breadth")):
        mv = use("get_market_movers")
        if "error" in mv:
            reply = f"Sorry, couldn't fetch market movers: {mv['error']}"
        else:
            b = mv["breadth"]
            g = "\n".join(f"- {x['short']}: \u20b9{x['price']:,} ({_pct(x['change_pct'])})" for x in mv["gainers"][:5])
            l = "\n".join(f"- {x['short']}: \u20b9{x['price']:,} ({_pct(x['change_pct'])})" for x in mv["losers"][:5])
            reply = (f"**NSE Market Movers** (Breadth across {b['total']} top stocks: {b['advances']} advancing / {b['declines']} declining)\n\n"
                     f"**Top Gainers**\n{g or '- n/a'}\n\n**Top Losers**\n{l or '- n/a'}")
    elif any(w in low for w in ("nifty", "sensex", "market", "global", "vix", "usd", "inr", "gold", "crude")) and (
        not syms or all(s.startswith("^") for s in syms)
    ):
        ov = use("get_market_overview")
        if "error" in ov:
            reply = f"Sorry, couldn't fetch live market overview: {ov['error']}"
        else:
            ms = ov["market_status"]
            ind = "\n".join(f"- {x['name']}: {x['price']:,} ({_pct(x['change_pct'])})" for x in ov["indian_indices"])
            mac = "\n".join(f"- {x['name']}: {x['price']:,} ({_pct(x['change_pct'])})" for x in ov["global_macro"])
            reply = (f"**Live Market Pulse** — NSE: **{ms['status']}** ({ms['ist_time']})\n\n"
                     f"**Indian Indices**\n{ind or '- n/a'}\n\n**Global & Macro**\n{mac or '- n/a'}")
    elif any(w in low for w in ("top", "best", "sector")) and any(w in tokens for w in md.SECTOR_WORDS):
        sector = next(w for w in tokens if w in md.SECTOR_WORDS)
        r = use("top_stocks", sector=sector)
        if "error" in r:
            reply = f"Sorry: {r['error']}"
        else:
            reply = f"**Top {r['sector']} stocks (by analysis score)**\n" + "\n".join(
                f"{i}. {x['name']} ({x['symbol']}): score {x['score']}, P/E {_n(x['pe'])}"
                for i, x in enumerate(r.get("ranking", []), 1))
    elif "news" in low and syms:
        n = use("get_news_sentiment", symbol=syms[0])
        if "error" in n:
            reply = f"Sorry: {n['error']}"
        elif not n.get("articles"):
            reply = f"No recent news found for **{n['symbol']}**."
        else:
            reply = (f"**{n['symbol']} news: {n['overall_sentiment']} sentiment**\n"
                     + "\n".join(f"- {a['title']} ({a['sentiment']:+})" for a in n["articles"][:5]))
    elif syms and not any(w in low for w in ("ipo", "rbi", "sebi", "budget", "why did", "ceo", "founder", "split", "bonus", "buyback")):
        r = use("analyze_stock", symbol=syms[0])
        reply = _fmt_analysis(r) if "error" not in r else f"Sorry: {r['error']}"
    elif len(tokens) >= 2 and low not in ("hi", "hello", "hey", "help"):
        w = use("search_web", query=message, limit=5)
        if not w.get("error") and w.get("results"):
            items = "\n".join(
                f"- **[{it['title']}]({it['url']})** ({it['source']}) — {it['snippet']}"
                for it in w["results"]
            )
            reply = f"**Live Web Results for \"{message.strip()}\"**\n\n{items}"
        else:
            reply = ("I can analyze any NSE stock ('Should I invest in TCS?'), search the live internet ('Latest RBI repo rate', 'Upcoming IPOs in India'), "
                     "list NIFTY 50 leaders, compare stocks, rank sectors, or manage your watchlist and portfolio.")
    else:
        reply = ("I can analyze any NSE stock ('Should I invest in TCS?'), search the live internet ('Latest RBI repo rate', 'Upcoming IPOs in India'), "
                 "list NIFTY 50 leaders ('List top 10 NIFTY 50 stocks'), compare two ('Compare Infosys and Wipro'), "
                 "show live market pulse, rank sectors, fetch news, or manage your watchlist and portfolio.")
    return {"reply": reply + f"\n\n_{DISCLAIMER}_", "tools_used": used, "mode": "rules"}


def chat(username: str, message: str, history: list[dict]) -> dict:
    if llm_available():
        try:
            return run_agent(username, message, history)
        except Exception as e:  # network / quota issues: degrade gracefully
            detail = f" ({e.response.status_code})" if hasattr(e, "response") and getattr(e, "response") is not None else ""
            print(f"[LLM FALLBACK] {type(e).__name__}{detail}: {e}", flush=True)
            out = run_fallback(username, message)
            out["reply"] = f"_(AI model unavailable: {type(e).__name__}{detail}. Showing rule-based answer.)_\n\n" + out["reply"]
            return out
    return run_fallback(username, message)
