"""Financial + technical analysis and rule-based scoring (transparent, explainable)."""
import math
import pandas as pd
from . import market_data as md


def technicals(df: pd.DataFrame) -> dict:
    close = df["Close"].dropna()
    last = float(close.iloc[-1])

    def ret(days):
        return round((last / float(close.iloc[-days - 1]) - 1) * 100, 2) if len(close) > days else None

    sma50 = float(close.tail(50).mean()) if len(close) >= 50 else None
    sma200 = float(close.tail(200).mean()) if len(close) >= 200 else None
    delta = close.diff().dropna()
    gain = delta.clip(lower=0).tail(14).mean()
    loss = (-delta.clip(upper=0)).tail(14).mean()
    rsi = 100.0 if loss == 0 else round(100 - 100 / (1 + gain / loss), 1)
    daily = close.pct_change().dropna()
    vol = round(float(daily.std()) * math.sqrt(252) * 100, 1) if len(daily) > 20 else None
    trend = "sideways"
    if sma50 and sma200:
        trend = "uptrend" if last > sma50 > sma200 else "downtrend" if last < sma50 < sma200 else "sideways"
    return {"price": round(last, 2), "sma50": sma50 and round(sma50, 2), "sma200": sma200 and round(sma200, 2),
            "rsi14": rsi, "return_1m_pct": ret(21), "return_6m_pct": ret(126), "return_1y_pct": ret(250),
            "annual_volatility_pct": vol, "trend": trend}


def score_fundamentals(f: dict) -> dict:
    """Each available metric earns 0-2 points; score = share of points earned (0-100)."""
    pts, mx, reasons = 0, 0, []

    def rule(label, value, good, ok, fmt, higher_better=True):
        nonlocal pts, mx
        if value is None:
            return
        mx += 2
        g = value >= good if higher_better else value <= good
        o = value >= ok if higher_better else value <= ok
        earned = 2 if g else 1 if o else 0
        pts += earned
        mark = {2: "strong", 1: "acceptable", 0: "weak"}[earned]
        reasons.append(f"{label} {fmt(value)} is {mark}")

    pct = lambda v: f"{v * 100:.1f}%"
    pe = f.get("pe")
    if pe is not None and pe > 0:
        rule("P/E", pe, 25, 40, lambda v: f"{v:.1f}", higher_better=False)
    elif pe is not None:
        mx += 2
        reasons.append("P/E is negative (company is loss-making) and is weak")
    eps = f.get("eps")
    if eps is not None:
        mx += 2
        pts += 2 if eps > 0 else 0
        reasons.append(f"EPS ₹{eps:.2f} is {'positive' if eps > 0 else 'negative and weak'}")
    rule("ROE", f.get("roe"), 0.15, 0.10, pct)
    rule("Profit margin", f.get("profit_margin"), 0.15, 0.08, pct)
    rule("Revenue growth", f.get("revenue_growth"), 0.10, 0.0, pct)
    if f.get("sector") != "Financial Services":  # leverage is normal for banks/NBFCs
        rule("Debt/Equity", f.get("debt_to_equity"), 50, 100, lambda v: f"{v:.0f}%", higher_better=False)
    return {"score": round(pts / mx * 100) if mx else None, "reasons": reasons}


def score_technicals(t: dict) -> dict:
    pts, mx, reasons = 0, 0, []
    if t["sma200"]:
        mx += 2
        above = t["price"] > t["sma200"]
        pts += 2 if above else 0
        reasons.append(f"price is {'above' if above else 'below'} its 200-day average")
    mx += 2
    r = t["rsi14"]
    pts += 2 if 40 <= r <= 65 else 1 if r < 40 or r <= 75 else 0
    reasons.append(f"RSI {r} ({'overbought' if r > 70 else 'oversold' if r < 30 else 'neutral range'})")
    if t["return_6m_pct"] is not None:
        mx += 2
        pts += 2 if t["return_6m_pct"] > 8 else 1 if t["return_6m_pct"] > -5 else 0
        reasons.append(f"6-month return {t['return_6m_pct']}%")
    return {"score": round(pts / mx * 100) if mx else None, "reasons": reasons}


def verdict(score):
    if score is None:
        return "Insufficient data"
    return "Positive outlook" if score >= 70 else "Neutral: worth watching" if score >= 50 else "Cautious"


def personalize(score, tech, fundamentals, profile):
    """Adjust the base score using the user's risk tolerance and preferred sectors."""
    if score is None or not profile:
        return {"adjusted_score": score, "notes": []}
    adj, notes = score, []
    vol = tech.get("annual_volatility_pct")
    risk = profile.get("risk_tolerance", "moderate")
    if vol and risk == "low" and vol > 30:
        adj -= 10
        notes.append(f"Volatility is {vol}%, higher than a low-risk profile usually prefers (-10)")
    elif vol and risk == "high" and vol > 30 and tech.get("trend") == "uptrend":
        adj += 5
        notes.append("Higher volatility with an uptrend suits your high risk tolerance (+5)")
    if profile.get("horizon") == "short" and tech.get("trend") == "downtrend":
        adj -= 8
        notes.append("Downtrend is a concern for a short investment horizon (-8)")
    sectors = [s.lower() for s in profile.get("preferred_sectors", [])]
    sec = (fundamentals.get("sector") or "").lower() + " " + (fundamentals.get("industry") or "").lower()
    if any(s and s in sec for s in sectors):
        adj += 5
        notes.append("Matches one of your preferred sectors (+5)")
    return {"adjusted_score": max(0, min(100, adj)), "notes": notes}


def analyze(symbol_or_name: str, profile: dict | None = None) -> dict:
    symbol = md.resolve_symbol(symbol_or_name)
    quote = md.quote(symbol)
    f = md.fundamentals(symbol)
    t = technicals(md.get_history(symbol, "2y"))
    fs, ts = score_fundamentals(f), score_technicals(t)
    parts = [(fs["score"], 0.7), (ts["score"], 0.3)]
    parts = [(s, w) for s, w in parts if s is not None]
    base = round(sum(s * w for s, w in parts) / sum(w for _, w in parts)) if parts else None
    p = personalize(base, t, f, profile)
    return {"symbol": symbol, "quote": quote, "fundamentals": f, "technicals": t,
            "fundamental_score": fs, "technical_score": ts, "overall_score": base,
            "personalization": p, "verdict": verdict(p["adjusted_score"])}


def compare(a: str, b: str, profile: dict | None = None) -> dict:
    ra, rb = analyze(a, profile), analyze(b, profile)
    sa, sb = ra["personalization"]["adjusted_score"] or 0, rb["personalization"]["adjusted_score"] or 0
    leader = ra["symbol"] if sa > sb else rb["symbol"] if sb > sa else "tie"
    keys = ["pe", "eps", "roe", "profit_margin", "revenue_growth", "debt_to_equity", "price_to_book"]
    table = {k: {ra["symbol"]: ra["fundamentals"].get(k), rb["symbol"]: rb["fundamentals"].get(k)} for k in keys}
    table["return_1y_pct"] = {ra["symbol"]: ra["technicals"]["return_1y_pct"], rb["symbol"]: rb["technicals"]["return_1y_pct"]}
    return {"a": ra, "b": rb, "metric_table": table, "higher_score": leader,
            "note": "Scores are rule-based and sector-agnostic; compare within the same sector for best results."}
