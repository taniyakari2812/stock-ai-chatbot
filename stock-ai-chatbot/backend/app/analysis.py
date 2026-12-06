"""Financial + technical analysis and rule-based scoring (transparent, explainable)."""
import math
import pandas as pd
from . import market_data as md


def _f(val, digits: int = 2):
    return md._clean_num(val, digits)


def technicals(df: pd.DataFrame) -> dict:
    close = df["Close"].dropna()
    if close.empty:
        raise ValueError("Not enough price history to compute technical indicators.")
    last = float(close.iloc[-1])

    def ret(days):
        if len(close) <= days:
            return None
        base = float(close.iloc[-days - 1])
        return _f((last / base - 1) * 100, 2) if base else None

    sma20 = float(close.tail(20).mean()) if len(close) >= 20 else None
    sma50 = float(close.tail(50).mean()) if len(close) >= 50 else None
    sma200 = float(close.tail(200).mean()) if len(close) >= 200 else None
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1]) if len(close) >= 20 else None

    # 14-day RSI
    delta = close.diff().dropna()
    gain = float(delta.clip(lower=0).tail(14).mean()) if not delta.empty else 0.0
    loss = float((-delta.clip(upper=0)).tail(14).mean()) if not delta.empty else 0.0
    if math.isnan(gain) or math.isnan(loss):
        rsi = 50.0
    elif loss == 0:
        rsi = 100.0 if gain > 0 else 50.0
    else:
        rsi = _f(100 - 100 / (1 + gain / loss), 1)

    # MACD (12, 26, 9)
    macd_val = macd_sig = macd_hist = None
    if len(close) >= 26:
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        macd_line = ema12 - ema26
        signal_line = macd_line.ewm(span=9, adjust=False).mean()
        macd_val = _f(macd_line.iloc[-1], 2)
        macd_sig = _f(signal_line.iloc[-1], 2)
        if macd_val is not None and macd_sig is not None:
            macd_hist = _f(macd_val - macd_sig, 2)

    # 20-day Bollinger Bands
    bb_upper = bb_lower = None
    if len(close) >= 20:
        std20 = float(close.tail(20).std())
        if not math.isnan(std20) and sma20 is not None:
            bb_upper = _f(sma20 + 2 * std20, 2)
            bb_lower = _f(sma20 - 2 * std20, 2)

    daily = close.pct_change().dropna()
    vol = _f(float(daily.std()) * math.sqrt(252) * 100, 1) if len(daily) > 20 else None

    # 1-year High / Low & 20-day avg volume
    yr = close.tail(252)
    high_1y = _f(yr.max(), 2)
    low_1y = _f(yr.min(), 2)
    avg_vol = None
    if "Volume" in df and not df["Volume"].dropna().empty:
        avg_vol = _f(df["Volume"].dropna().tail(20).mean(), 0)

    trend = "sideways"
    if sma50 and sma200:
        trend = "uptrend" if last > sma50 > sma200 else "downtrend" if last < sma50 < sma200 else "sideways"
    elif sma20:
        trend = "uptrend" if last > sma20 else "downtrend" if last < sma20 else "sideways"

    return {
        "price": _f(last, 2),
        "sma20": _f(sma20, 2),
        "sma50": _f(sma50, 2),
        "sma200": _f(sma200, 2),
        "ema20": _f(ema20, 2),
        "rsi14": rsi,
        "macd": macd_val,
        "macd_signal": macd_sig,
        "macd_hist": macd_hist,
        "bb_upper": bb_upper,
        "bb_lower": bb_lower,
        "high_1y": high_1y,
        "low_1y": low_1y,
        "avg_volume_20d": int(avg_vol) if avg_vol is not None else None,
        "return_1m_pct": ret(21),
        "return_6m_pct": ret(126),
        "return_1y_pct": ret(250),
        "annual_volatility_pct": vol,
        "trend": trend,
    }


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
    if t.get("macd_hist") is not None:
        mx += 2
        bull = t["macd_hist"] > 0
        pts += 2 if bull else 0
        reasons.append(f"MACD histogram {'positive (bullish momentum)' if bull else 'negative (bearish momentum)'}")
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
    symbol = md.resolve_symbol_live(symbol_or_name)
    hist = md.get_history(symbol, "2y")
    t = technicals(hist)
    quote = md.quote(symbol)
    f = md.fundamentals(symbol)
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
    keys = ["market_cap", "pe", "forward_pe", "eps", "roe", "profit_margin", "revenue_growth", "debt_to_equity", "price_to_book", "dividend_yield"]
    table = {k: {ra["symbol"]: ra["fundamentals"].get(k), rb["symbol"]: rb["fundamentals"].get(k)} for k in keys}
    table["return_6m_pct"] = {ra["symbol"]: ra["technicals"]["return_6m_pct"], rb["symbol"]: rb["technicals"]["return_6m_pct"]}
    table["return_1y_pct"] = {ra["symbol"]: ra["technicals"]["return_1y_pct"], rb["symbol"]: rb["technicals"]["return_1y_pct"]}
    table["rsi14"] = {ra["symbol"]: ra["technicals"]["rsi14"], rb["symbol"]: rb["technicals"]["rsi14"]}
    return {"a": ra, "b": rb, "metric_table": table, "higher_score": leader,
            "note": "Scores are rule-based and sector-agnostic; compare within the same sector for best results."}
