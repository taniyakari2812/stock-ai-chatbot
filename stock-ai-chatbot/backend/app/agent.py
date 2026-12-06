"""AI agent: Claude with tool use, plus a rule-based fallback that works with no API key."""
import json
from . import market_data as md
from .config import ANTHROPIC_API_KEY, LLM_MODEL, DISCLAIMER
from .tools import anthropic_schemas, call_tool, REGISTRY

SYSTEM_PROMPT = f"""You are an Indian stock market research assistant for retail investors.
- Always call tools to get live data; never invent prices or ratios.
- Explain in simple language: what each metric means, why the verdict came out that way, and the main risks.
- For "should I invest" questions, give a balanced, educational view (strengths, risks, what to watch), mention the
  user's risk profile when the analysis was personalized, and never promise returns.
- Use ₹ for prices. Keep answers concise, with short bullets where helpful.
- End investment-related answers with: "{DISCLAIMER}"
"""

MAX_STEPS = 6
_client = None


def llm_available() -> bool:
    return bool(ANTHROPIC_API_KEY)


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    return _client


def run_agent(username: str, message: str, history: list[dict]) -> dict:
    """Agent loop: the model decides which tools to call, we execute them, until it answers."""
    msgs = history + [{"role": "user", "content": message}]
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
    elif any(w in low for w in ("gainer", "loser", "mover", "active", "breadth")):
        mv = use("get_market_movers")
        if "error" in mv:
            reply = f"Sorry, couldn't fetch market movers: {mv['error']}"
        else:
            b = mv["breadth"]
            g = "\n".join(f"- {x['short']}: \u20b9{x['price']:,} ({_pct(x['change_pct'])})" for x in mv["gainers"][:5])
            l = "\n".join(f"- {x['short']}: \u20b9{x['price']:,} ({_pct(x['change_pct'])})" for x in mv["losers"][:5])
            reply = (f"**NSE Market Movers** (Breadth: {b['advances']} advancing / {b['declines']} declining)\n\n"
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
    elif syms:
        r = use("analyze_stock", symbol=syms[0])
        reply = _fmt_analysis(r) if "error" not in r else f"Sorry: {r['error']}"
    else:
        reply = ("I can analyze any NSE stock ('Should I invest in TCS?'), compare two ('Compare Infosys and Wipro'), "
                 "show live market overview ('How is Nifty today?', 'Top gainers'), rank sectors ('Top banking stocks'), "
                 "fetch news, or manage your watchlist and portfolio.")
    return {"reply": reply + f"\n\n_{DISCLAIMER}_", "tools_used": used, "mode": "rules"}


def chat(username: str, message: str, history: list[dict]) -> dict:
    if llm_available():
        try:
            return run_agent(username, message, history)
        except Exception as e:  # network / quota issues: degrade gracefully
            out = run_fallback(username, message)
            out["reply"] = f"_(AI model unavailable: {type(e).__name__}. Showing rule-based answer.)_\n\n" + out["reply"]
            return out
    return run_fallback(username, message)
