"""Live Indian & global market data via Yahoo Finance (NSE symbols end in .NS)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import math
import re
import threading
import time
import pandas as pd
import yfinance as yf
from .config import CACHE_TTL_SECONDS

IST = timezone(timedelta(hours=5, minutes=30))

ALIASES = {
    "tcs": "TCS.NS", "tata consultancy": "TCS.NS", "infosys": "INFY.NS", "infy": "INFY.NS",
    "wipro": "WIPRO.NS", "hcl tech": "HCLTECH.NS", "hcltech": "HCLTECH.NS",
    "tech mahindra": "TECHM.NS", "techm": "TECHM.NS", "ltimindtree": "LTIM.NS",
    "hdfc bank": "HDFCBANK.NS", "hdfcbank": "HDFCBANK.NS", "icici bank": "ICICIBANK.NS",
    "icicibank": "ICICIBANK.NS", "sbi": "SBIN.NS", "state bank": "SBIN.NS",
    "state bank of india": "SBIN.NS", "kotak": "KOTAKBANK.NS", "kotak mahindra": "KOTAKBANK.NS",
    "axis bank": "AXISBANK.NS", "axisbank": "AXISBANK.NS", "indusind": "INDUSINDBK.NS",
    "bank of baroda": "BANKBARODA.NS", "bob": "BANKBARODA.NS",
    "reliance": "RELIANCE.NS", "ongc": "ONGC.NS", "ntpc": "NTPC.NS", "power grid": "POWERGRID.NS",
    "itc": "ITC.NS", "hul": "HINDUNILVR.NS", "hindustan unilever": "HINDUNILVR.NS",
    "nestle": "NESTLEIND.NS", "britannia": "BRITANNIA.NS",
    "maruti": "MARUTI.NS", "maruti suzuki": "MARUTI.NS", "mahindra": "M&M.NS",
    "bajaj auto": "BAJAJ-AUTO.NS", "eicher": "EICHERMOT.NS", "hero motocorp": "HEROMOTOCO.NS",
    "tvs motor": "TVSMOTOR.NS", "sun pharma": "SUNPHARMA.NS", "cipla": "CIPLA.NS",
    "dr reddy": "DRREDDY.NS", "divi": "DIVISLAB.NS", "bajaj finance": "BAJFINANCE.NS",
    "larsen": "LT.NS", "l&t": "LT.NS", "asian paints": "ASIANPAINT.NS",
    "adani enterprises": "ADANIENT.NS", "adani ports": "ADANIPORTS.NS",
    "titan": "TITAN.NS", "tata steel": "TATASTEEL.NS", "jsw steel": "JSWSTEEL.NS",
    "hindalco": "HINDALCO.NS", "bharti airtel": "BHARTIARTL.NS", "airtel": "BHARTIARTL.NS",
    "eternal": "ETERNAL.NS", "zomato": "ETERNAL.NS", "paytm": "PAYTM.NS", "swiggy": "SWIGGY.NS",
    "irctc": "IRCTC.NS", "hal": "HAL.NS", "bel": "BEL.NS", "bhel": "BHEL.NS",
    "tata power": "TATAPOWER.NS", "adani power": "ADANIPOWER.NS", "jio": "JIOFIN.NS",
    "jio financial": "JIOFIN.NS", "coal india": "COALINDIA.NS", "vedanta": "VEDL.NS",
    "trent": "TRENT.NS", "ultratech": "ULTRACEMCO.NS", "varun beverages": "VBL.NS",
    "nifty": "^NSEI", "nifty 50": "^NSEI", "sensex": "^BSESN", "bank nifty": "^NSEBANK",
}

SECTORS = {
    "banking": ["HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS", "KOTAKBANK.NS", "AXISBANK.NS", "INDUSINDBK.NS", "BANKBARODA.NS"],
    "it": ["TCS.NS", "INFY.NS", "WIPRO.NS", "HCLTECH.NS", "TECHM.NS", "LTIM.NS"],
    "pharma": ["SUNPHARMA.NS", "CIPLA.NS", "DRREDDY.NS", "DIVISLAB.NS"],
    "auto": ["MARUTI.NS", "M&M.NS", "BAJAJ-AUTO.NS", "EICHERMOT.NS", "HEROMOTOCO.NS", "TVSMOTOR.NS"],
    "fmcg": ["ITC.NS", "HINDUNILVR.NS", "NESTLEIND.NS", "BRITANNIA.NS", "VBL.NS"],
    "energy": ["RELIANCE.NS", "ONGC.NS", "NTPC.NS", "POWERGRID.NS", "TATAPOWER.NS"],
    "metals": ["TATASTEEL.NS", "JSWSTEEL.NS", "HINDALCO.NS", "COALINDIA.NS", "VEDL.NS"],
    "defence": ["HAL.NS", "BEL.NS", "BHEL.NS", "MAZDOCK.NS"],
}

SECTOR_WORDS = {
    "bank": "banking", "banking": "banking", "banks": "banking",
    "it": "it", "tech": "it", "software": "it",
    "pharma": "pharma", "healthcare": "pharma",
    "auto": "auto", "automobile": "auto", "automobiles": "auto",
    "fmcg": "fmcg", "consumer": "fmcg",
    "energy": "energy", "oil": "energy", "power": "energy",
    "metal": "metals", "metals": "metals", "steel": "metals",
    "defence": "defence", "defense": "defence",
}

TICKER_TAPE = [
    "^NSEI", "^BSESN", "^NSEBANK", "^INDIAVIX", "INR=X", "GC=F",
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "BHARTIARTL.NS", "ITC.NS", "SBIN.NS", "LT.NS",
]

INDIAN_INDICES = [
    ("^NSEI", "NIFTY 50"),
    ("^BSESN", "BSE SENSEX"),
    ("^NSEBANK", "NIFTY BANK"),
    ("^CNXIT", "NIFTY IT"),
    ("^INDIAVIX", "INDIA VIX"),
]

GLOBAL_MACRO = [
    ("^GSPC", "S&P 500"),
    ("^IXIC", "NASDAQ"),
    ("^FTSE", "FTSE 100"),
    ("^N225", "NIKKEI 225"),
    ("INR=X", "USD / INR"),
    ("GC=F", "GOLD (USD)"),
    ("BZ=F", "BRENT CRUDE"),
]

NIFTY_UNIVERSE = sorted({
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS", "BHARTIARTL.NS",
    "SBIN.NS", "ITC.NS", "LT.NS", "AXISBANK.NS", "KOTAKBANK.NS", "BAJFINANCE.NS",
    "HINDUNILVR.NS", "ASIANPAINT.NS", "MARUTI.NS", "M&M.NS", "SUNPHARMA.NS", "CIPLA.NS",
    "WIPRO.NS", "HCLTECH.NS", "TECHM.NS", "TITAN.NS", "TATASTEEL.NS", "JSWSTEEL.NS",
    "HINDALCO.NS", "ADANIENT.NS", "ADANIPORTS.NS", "NTPC.NS", "POWERGRID.NS", "ONGC.NS",
    "COALINDIA.NS", "ETERNAL.NS", "HAL.NS", "BEL.NS", "TRENT.NS", "ULTRACEMCO.NS",
    "NESTLEIND.NS", "BAJAJ-AUTO.NS", "DRREDDY.NS", "VBL.NS",
})

# Thread-safe in-memory cache
_cache: dict = {}
_cache_lock = threading.Lock()

# Known symbol roots (without exchange suffix) for strict bare-word matching
_KNOWN_SYMBOLS: set = set()
for _sym in (list(ALIASES.values()) + [t for tickers in SECTORS.values() for t in tickers] + NIFTY_UNIVERSE):
    _KNOWN_SYMBOLS.add(_sym.replace(".NS", "").replace(".BO", "").replace("^", ""))


def _clean_num(val, digits: int = 2):
    """Convert floats safely, turning NaN/Inf/None into None so JSON serialization never fails."""
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits) if digits is not None else f
    except (TypeError, ValueError):
        return None


def cached(key, fn, ttl=CACHE_TTL_SECONDS):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (time.time(), value)
    return value


def nse_market_status() -> dict:
    """Return current NSE market status based on IST (UTC+5:30) hours."""
    now = datetime.now(IST)
    wd = now.weekday()  # 0=Mon, 6=Sun
    hhmm = now.hour * 100 + now.minute
    if wd >= 5:
        status = "Closed (Weekend)"
        is_open = False
    elif 900 <= hhmm < 915:
        status = "Pre-open"
        is_open = False
    elif 915 <= hhmm <= 1530:
        status = "Open"
        is_open = True
    else:
        status = "Closed"
        is_open = False
    return {
        "status": status,
        "is_open": is_open,
        "ist_time": now.strftime("%d %b %Y, %I:%M %p IST"),
    }


def resolve_symbol(text: str) -> str:
    """Offline-safe deterministic resolution of company aliases or ticker symbols."""
    t = text.strip()
    low = t.lower()
    if low in ALIASES:
        return ALIASES[low]
    if t.startswith("^") or "=" in t or t.upper().endswith((".NS", ".BO")):
        return t.upper()
    return t.upper().replace(" ", "") + ".NS"


def _search_nse_symbol(query: str) -> str | None:
    """Look up an NSE/BSE equity symbol via Yahoo Finance Search (cached)."""
    key = ("search_sym", query.strip().lower())
    def _do():
        try:
            quotes = yf.Search(query, max_results=6).quotes or []
            ns = [q.get("symbol") for q in quotes if str(q.get("symbol", "")).endswith(".NS")]
            if ns:
                return ns[0]
            bo = [q.get("symbol") for q in quotes if str(q.get("symbol", "")).endswith(".BO")]
            return bo[0] if bo else None
        except Exception:
            return None
    return cached(key, _do, ttl=3600)


def resolve_symbol_live(text: str) -> str:
    """Resolve symbol using aliases first, then verify/search Yahoo Finance for full company names."""
    sym = resolve_symbol(text)
    t = text.strip()
    if t.lower() in ALIASES or t.startswith("^") or "=" in t or t.upper().endswith((".NS", ".BO")):
        return sym
    try:
        df = cached(("hist", sym, "5d"), lambda: yf.Ticker(sym).history(period="5d", auto_adjust=True))
        if df is not None and not df.empty:
            return sym
    except Exception:
        pass
    found = _search_nse_symbol(t)
    return found or sym


STOPWORDS = {
    "SHOULD", "WHAT", "THE", "AND", "TOP", "BEST", "BUY", "COMPARE", "NEWS", "ADD", "SHOW",
    "WATCHLIST", "PORTFOLIO", "STOCK", "STOCKS", "INVEST", "WITH", "VERSUS", "FOR", "ABOUT", "HOW",
    "ARE", "TELL", "GET", "CAN", "YOU", "GIVE", "FIND", "SECTOR", "ALL", "LIST", "LATEST",
    "HELP", "WHO", "WHEN", "WHERE", "WHY", "WHICH", "YOUR", "MINE", "HAS", "HAD",
    "LOOK", "ANALYSIS", "DATA", "INFO", "INFORMATION", "MARKET", "PRICE", "PRICES",
    "RECENT", "TODAY", "NOW", "CURRENT", "GOOD", "BAD", "SAFE", "RISK", "HIGH", "LOW",
    "PUT", "HOLD", "SELL", "LONG", "SHORT", "MEDIUM", "TERM", "TIME", "YEAR", "MONTH",
    "NIFTY", "SENSEX", "RATIO", "CAP", "EXPLAIN", "OVERVIEW", "GAINERS", "LOSERS", "MOVERS",
}

_CHAT_NOISE = {s.lower() for s in STOPWORDS} | {
    "i", "in", "is", "of", "me", "a", "an", "do", "think", "recommend", "to", "my",
    "please", "share", "shares", "company", "doing", "on", "views", "view", "worth",
    "buying", "selling", "at", "vs", "or", "one", "better", "remove", "from", "holdings",
    "hi", "hello", "hey", "whom", "whose", "they", "them", "their", "we", "us", "our",
    "he", "she", "it", "its", "this", "that", "these", "those", "any", "live", "please",
    "fundamental", "fundamentals", "technical", "technicals", "score", "verdict", "details",
    "summary", "performance", "pulse", "global", "cues", "india", "indian", "nse", "bse",
    "pe", "roe", "eps", "rsi", "sma", "ema", "macd", "usd", "inr", "gold", "crude",
    "oil", "currency", "should", "invest", "between", "check", "analyze", "analyse",
}


def find_symbols(text: str) -> list[str]:
    """Pull company mentions out of free text (used by the offline fallback).

    1. Multi-word aliases are matched first.
    2. Explicit .NS / .BO suffixed tickers are matched.
    3. Bare uppercase words matching known ticker roots are matched.
    4. If still needed (or for multi-company compare), remaining candidate keywords
       are dynamically resolved against Yahoo Finance (with negative caching).
    """
    low = text.lower()
    found: list[tuple[int, str]] = []
    matched_spans: list[tuple[int, int]] = []

    # 1. Named aliases (longest first to avoid partial matches)
    for name in sorted(ALIASES, key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", low):
            if any(a <= m.start() < b or a < m.end() <= b for a, b in matched_spans):
                continue
            found.append((m.start(), ALIASES[name]))
            matched_spans.append((m.start(), m.end()))

    # 2. Explicit .NS / .BO suffixed tickers
    for m in re.finditer(r"\b[A-Z&][A-Z&\-]{1,14}\.(?:NS|BO)\b", text, flags=re.IGNORECASE):
        found.append((m.start(), m.group().upper()))
        matched_spans.append((m.start(), m.end()))

    # 3. Bare uppercase words — only if they are in our known symbol set
    for m in re.finditer(r"\b[A-Z][A-Z&\-]{2,11}\b", text):
        raw = m.group().upper()
        if raw in STOPWORDS:
            continue
        root = raw.replace("-", "").replace("&", "")
        if raw in _KNOWN_SYMBOLS or root in _KNOWN_SYMBOLS:
            found.append((m.start(), raw + ".NS"))
            matched_spans.append((m.start(), m.end()))

    # 4. Dynamic lookup for unmatched candidate words when nothing found OR comparing (< 2 symbols)
    wants_compare = any(k in low for k in ("compare", " vs ", " versus "))
    if not found or (wants_compare and len({s for _, s in found}) < 2):
        for m in re.finditer(r"[a-zA-Z0-9\.\-]+", text):
            if any(a <= m.start() < b or a < m.end() <= b for a, b in matched_spans):
                continue
            cand = m.group()
            if len(cand) < 3 or cand.lower() in _CHAT_NOISE or cand.isdigit():
                continue
            # Check direct .NS first (cached), then Yahoo equity search (cached)
            resolved = _resolve_candidate_cached(cand)
            if resolved:
                found.append((m.start(), resolved))

    out: list[str] = []
    for _, s in sorted(found):
        if s not in out:
            out.append(s)
    return out


def _resolve_candidate_cached(cand: str) -> str | None:
    key = ("cand_sym", cand.lower())
    def _lookup():
        test_sym = resolve_symbol(cand)
        try:
            hist = cached(("hist", test_sym, "5d"), lambda: yf.Ticker(test_sym).history(period="5d", auto_adjust=True))
            if hist is not None and not hist.empty:
                return test_sym
        except Exception:
            pass
        try:
            quotes = yf.Search(cand, max_results=5).quotes or []
            for item in quotes:
                sym = str(item.get("symbol", ""))
                qtype = str(item.get("quoteType", "")).upper()
                if sym.endswith((".NS", ".BO")) and (not qtype or qtype == "EQUITY"):
                    return sym
        except Exception:
            pass
        return None
    return cached(key, _lookup, ttl=1800)


def get_history(symbol: str, period: str = "1y") -> pd.DataFrame:
    df = cached(("hist", symbol, period), lambda: yf.Ticker(symbol).history(period=period, auto_adjust=True))
    if df is None or df.empty:
        raise ValueError(f"No market data found for '{symbol}'. Check the symbol (e.g. TCS.NS).")
    return df


def get_info(symbol: str) -> dict:
    return cached(("info", symbol), lambda: yf.Ticker(symbol).info or {})


def fundamentals(symbol: str) -> dict:
    i = get_info(symbol)
    return {
        "name": i.get("longName") or i.get("shortName") or symbol,
        "sector": i.get("sector"),
        "industry": i.get("industry"),
        "currency": i.get("currency") or "INR",
        "market_cap": _clean_num(i.get("marketCap"), 0),
        "pe": _clean_num(i.get("trailingPE"), 2),
        "forward_pe": _clean_num(i.get("forwardPE"), 2),
        "eps": _clean_num(i.get("trailingEps"), 2),
        "roe": _clean_num(i.get("returnOnEquity"), 4),
        "roa": _clean_num(i.get("returnOnAssets"), 4),
        "debt_to_equity": _clean_num(i.get("debtToEquity"), 2),
        "profit_margin": _clean_num(i.get("profitMargins"), 4),
        "operating_margin": _clean_num(i.get("operatingMargins"), 4),
        "revenue_growth": _clean_num(i.get("revenueGrowth"), 4),
        "earnings_growth": _clean_num(i.get("earningsGrowth"), 4),
        "price_to_book": _clean_num(i.get("priceToBook"), 2),
        "dividend_yield": _clean_num(i.get("dividendYield"), 4),
        "beta": _clean_num(i.get("beta"), 2),
        "week52_high": _clean_num(i.get("fiftyTwoWeekHigh"), 2),
        "week52_low": _clean_num(i.get("fiftyTwoWeekLow"), 2),
        "target_mean_price": _clean_num(i.get("targetMeanPrice"), 2),
        "recommendation": i.get("recommendationKey"),
        "analyst_count": i.get("numberOfAnalystOpinions"),
        "summary": (i.get("longBusinessSummary") or "")[:600],
    }


def _quote_from_df(symbol: str, df: pd.DataFrame) -> dict | None:
    if df is None or df.empty or "Close" not in df:
        return None
    clean_df = df.dropna(subset=["Close"])
    if clean_df.empty:
        return None
    row_last = clean_df.iloc[-1]
    last = _clean_num(row_last["Close"], 2)
    if last is None:
        return None
    prev = _clean_num(clean_df["Close"].iloc[-2], 2) if len(clean_df) > 1 else last
    prev = prev if prev is not None else last
    chg = round(last - prev, 2)
    chg_pct = round((last - prev) / prev * 100, 2) if prev else 0.0
    vol = _clean_num(row_last.get("Volume"), 0)
    return {
        "symbol": symbol,
        "price": last,
        "open": _clean_num(row_last.get("Open"), 2),
        "day_high": _clean_num(row_last.get("High"), 2),
        "day_low": _clean_num(row_last.get("Low"), 2),
        "prev_close": prev,
        "volume": int(vol) if vol is not None else None,
        "change": chg,
        "change_pct": chg_pct,
    }


def quote(symbol: str) -> dict:
    """Return latest price + OHLCV. Re-uses long-period cached history when available."""
    with _cache_lock:
        for period in ("2y", "1y", "6mo", "5d"):
            hit = _cache.get(("hist", symbol, period))
            if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
                q = _quote_from_df(symbol, hit[1])
                if q:
                    return q
    df = get_history(symbol, "5d")
    q = _quote_from_df(symbol, df)
    if not q:
        raise ValueError(f"No market data found for '{symbol}'.")
    return q


def overview(symbol_or_name: str) -> dict:
    symbol = resolve_symbol_live(symbol_or_name)
    return {**quote(symbol), **fundamentals(symbol)}


def _batch_quotes(symbols: list[str]) -> dict[str, dict]:
    """Fetch 5-day OHLCV quotes for many tickers in a single batched yf.download call."""
    if not symbols:
        return {}
    key = ("batch", tuple(sorted(symbols)))

    def _fetch():
        out: dict[str, dict] = {}
        try:
            raw = yf.download(
                symbols,
                period="5d",
                group_by="ticker",
                threads=True,
                progress=False,
                auto_adjust=True,
            )
            if raw is None or raw.empty:
                return out
            if len(symbols) == 1:
                q = _quote_from_df(symbols[0], raw)
                if q:
                    out[symbols[0]] = q
                return out
            # MultiIndex columns: (Ticker, Field) when group_by='ticker'
            cols_lv0 = set(raw.columns.get_level_values(0))
            for sym in symbols:
                if sym in cols_lv0:
                    q = _quote_from_df(sym, raw[sym])
                    if q:
                        out[sym] = q
        except Exception:
            pass
        return out

    return cached(key, _fetch, ttl=CACHE_TTL_SECONDS)


def ticker_tape() -> list[dict]:
    """Fetch all ticker-tape prices concurrently in one batch."""
    quotes = _batch_quotes(TICKER_TAPE)
    out = []
    label_map = {
        "^NSEI": "NIFTY 50",
        "^BSESN": "SENSEX",
        "^NSEBANK": "NIFTY BANK",
        "^INDIAVIX": "INDIA VIX",
        "INR=X": "USD/INR",
        "GC=F": "GOLD",
    }
    for s in TICKER_TAPE:
        q = quotes.get(s)
        if q:
            out.append({
                "symbol": label_map.get(s, s.replace(".NS", "")),
                "raw_symbol": s,
                "price": q["price"],
                "change": q["change"],
                "change_pct": q["change_pct"],
            })
    return out


def market_overview() -> dict:
    """Live Indian indices, global equity cues, currency/commodities, and NSE session status."""
    all_syms = [s for s, _ in INDIAN_INDICES + GLOBAL_MACRO]
    quotes = _batch_quotes(all_syms)

    def pack(items):
        rows = []
        for sym, name in items:
            q = quotes.get(sym)
            if q:
                rows.append({**q, "name": name})
        return rows

    return {
        "market_status": nse_market_status(),
        "indian_indices": pack(INDIAN_INDICES),
        "global_macro": pack(GLOBAL_MACRO),
    }


def market_movers(limit: int = 6) -> dict:
    """Live top gainers, top losers, most active stocks, breadth, and sector performance across Nifty leaders."""
    sector_syms = {s for syms in SECTORS.values() for s in syms}
    universe = sorted(set(NIFTY_UNIVERSE) | sector_syms)
    quotes = _batch_quotes(universe)

    nifty_rows = []
    advances = declines = unchanged = 0
    for sym in NIFTY_UNIVERSE:
        q = quotes.get(sym)
        if not q:
            continue
        nifty_rows.append({**q, "short": sym.replace(".NS", "")})
        if q["change_pct"] > 0:
            advances += 1
        elif q["change_pct"] < 0:
            declines += 1
        else:
            unchanged += 1

    gainers = sorted(nifty_rows, key=lambda r: r["change_pct"], reverse=True)[:limit]
    losers = sorted(nifty_rows, key=lambda r: r["change_pct"])[:limit]
    active = sorted(
        [r for r in nifty_rows if r.get("volume") is not None],
        key=lambda r: r["volume"] * r["price"],
        reverse=True,
    )[:limit]

    sectors = []
    for sec, syms in SECTORS.items():
        sec_quotes = [quotes[s] for s in syms if s in quotes]
        if not sec_quotes:
            continue
        avg_chg = round(sum(q["change_pct"] for q in sec_quotes) / len(sec_quotes), 2)
        top_sym = max(sec_quotes, key=lambda q: q["change_pct"])
        sectors.append({
            "sector": sec,
            "avg_change_pct": avg_chg,
            "advances": sum(1 for q in sec_quotes if q["change_pct"] > 0),
            "count": len(sec_quotes),
            "leader": top_sym["symbol"].replace(".NS", ""),
            "leader_change_pct": top_sym["change_pct"],
        })
    sectors.sort(key=lambda s: s["avg_change_pct"], reverse=True)

    return {
        "market_status": nse_market_status(),
        "breadth": {"advances": advances, "declines": declines, "unchanged": unchanged, "total": len(nifty_rows)},
        "gainers": gainers,
        "losers": losers,
        "most_active": active,
        "sectors": sectors,
    }
