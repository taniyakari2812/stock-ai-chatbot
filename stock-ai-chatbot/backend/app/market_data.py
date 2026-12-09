"""Live Indian & global market data via Yahoo Finance & NSE Screener (NSE symbols end in .NS)."""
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

# Common spoken-name -> NSE ticker shortcuts (any other company is resolved dynamically via Yahoo Search)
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

# Fallback constituent lists (only used if live Yahoo Finance Screener is unreachable)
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

# Maps user-friendly sector names to Yahoo Finance's official EquityQuery sector taxonomy
YF_SECTORS = {
    "banking": "Financial Services",
    "it": "Technology",
    "pharma": "Healthcare",
    "auto": "Consumer Cyclical",
    "fmcg": "Consumer Defensive",
    "energy": "Energy",
    "metals": "Basic Materials",
    "industrials": "Industrials",
    "utilities": "Utilities",
    "telecom": "Communication Services",
    "realty": "Real Estate",
}

SECTOR_WORDS = {
    "bank": "banking", "banking": "banking", "banks": "banking", "finance": "banking", "financial": "banking",
    "it": "it", "tech": "it", "software": "it", "technology": "it",
    "pharma": "pharma", "healthcare": "pharma",
    "auto": "auto", "automobile": "auto", "automobiles": "auto",
    "fmcg": "fmcg", "consumer": "fmcg",
    "energy": "energy", "oil": "energy",
    "metal": "metals", "metals": "metals", "steel": "metals", "materials": "metals",
    "defence": "defence", "defense": "defence",
    "industrial": "industrials", "industrials": "industrials",
    "utilities": "utilities", "power": "utilities",
    "telecom": "telecom", "communication": "telecom",
    "realty": "realty", "realestate": "realty",
}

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

NIFTY_50_SYMBOLS = {
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "BHARTIARTL.NS", "ICICIBANK.NS",
    "INFY.NS", "SBIN.NS", "ITC.NS", "HINDUNILVR.NS", "LT.NS",
    "BAJFINANCE.NS", "HCLTECH.NS", "SUNPHARMA.NS", "MARUTI.NS", "NTPC.NS",
    "KOTAKBANK.NS", "M&M.NS", "AXISBANK.NS", "ULTRACEMCO.NS", "TITAN.NS",
    "ONGC.NS", "ADANIPORTS.NS", "POWERGRID.NS", "TATASTEEL.NS", "ADANIENT.NS",
    "COALINDIA.NS", "BAJAJFINSV.NS", "JSWSTEEL.NS", "TRENT.NS", "BEL.NS",
    "ETERNAL.NS", "JIOFIN.NS", "NESTLEIND.NS", "GRASIM.NS", "HINDALCO.NS",
    "SBILIFE.NS", "HDFCLIFE.NS", "BAJAJ-AUTO.NS", "TECHM.NS", "WIPRO.NS",
    "CIPLA.NS", "DRREDDY.NS", "EICHERMOT.NS", "TATACONSUM.NS", "APOLLOHOSP.NS",
    "SHRIRAMFIN.NS", "HEROMOTOCO.NS", "INDUSINDBK.NS", "INDIGO.NS", "MAXHEALTH.NS",
}

# Thread-safe in-memory cache
_cache: dict = {}
_cache_lock = threading.Lock()

# Known symbol roots (without exchange suffix) for strict bare-word matching
_KNOWN_SYMBOLS: set = set()
for _sym in (list(ALIASES.values()) + [t for tickers in SECTORS.values() for t in tickers]):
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
    # Do not cache empty lists/dicts/DataFrames caused by transient upstream throttling
    is_empty = (
        value is None
        or (isinstance(value, (list, dict)) and len(value) == 0)
        or (isinstance(value, pd.DataFrame) and value.empty)
    )
    if not is_empty:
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
    "he", "she", "it", "its", "this", "that", "these", "those", "any", "live",
    "fundamental", "fundamentals", "technical", "technicals", "score", "verdict", "details",
    "summary", "performance", "pulse", "global", "cues", "india", "indian", "nse", "bse",
    "pe", "roe", "eps", "rsi", "sma", "ema", "macd", "usd", "inr", "gold", "crude",
    "oil", "currency", "should", "invest", "between", "check", "analyze", "analyse",
}


def find_symbols(text: str) -> list[str]:
    """Pull company mentions out of free text (used by the offline fallback)."""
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


def _screen_nse(sort_field: str = "intradaymarketcap", sort_asc: bool = False,
                size: int = 25, min_mcap: float | None = 10_000_000_000,
                sector: str | None = None) -> list[dict]:
    """Query live NSE equities dynamically via Yahoo Finance Screener (3,600+ listed stocks)."""
    key = ("screen", sort_field, sort_asc, size, min_mcap, sector)

    def _fetch():
        filters = [
            yf.EquityQuery("eq", ["region", "in"]),
            yf.EquityQuery("eq", ["exchange", "NSI"]),
        ]
        if min_mcap:
            filters.append(yf.EquityQuery("gt", ["intradaymarketcap", min_mcap]))
        if sector:
            filters.append(yf.EquityQuery("eq", ["sector", sector]))
        q = yf.EquityQuery("and", filters)
        try:
            res = yf.screen(q, sortField=sort_field, sortAsc=sort_asc, size=size) or {}
            rows = []
            for item in res.get("quotes", []):
                sym = item.get("symbol")
                price = _clean_num(item.get("regularMarketPrice"), 2)
                chg_pct = _clean_num(item.get("regularMarketChangePercent"), 2)
                if not sym or price is None or chg_pct is None:
                    continue
                rows.append({
                    "symbol": sym,
                    "short": sym.replace(".NS", "").replace(".BO", ""),
                    "name": item.get("shortName") or item.get("longName") or sym,
                    "price": price,
                    "change": _clean_num(item.get("regularMarketChange"), 2) or 0.0,
                    "change_pct": chg_pct,
                    "volume": _clean_num(item.get("regularMarketVolume"), 0),
                    "market_cap": _clean_num(item.get("marketCap"), 0),
                    "pe": _clean_num(item.get("trailingPE"), 2),
                })
            return rows
        except Exception:
            return []

    return cached(key, _fetch, ttl=CACHE_TTL_SECONDS)


def live_sector_symbols(sector_key: str, limit: int = 7) -> list[str]:
    """Fetch top NSE symbols for a sector dynamically via Yahoo Screener, falling back to SECTORS."""
    yf_sec = YF_SECTORS.get(sector_key)
    if yf_sec:
        rows = _screen_nse(sort_field="intradaymarketcap", sort_asc=False, size=limit, min_mcap=None, sector=yf_sec)
        if rows:
            return [r["symbol"] for r in rows]
    return SECTORS.get(sector_key, [])[:limit]


def ticker_tape() -> list[dict]:
    """Live indices + macro + top 10 live NSE stocks by market cap from Yahoo Screener."""
    base_syms = [
        ("^NSEI", "NIFTY 50"),
        ("^BSESN", "SENSEX"),
        ("^NSEBANK", "NIFTY BANK"),
        ("^INDIAVIX", "INDIA VIX"),
        ("INR=X", "USD/INR"),
        ("GC=F", "GOLD"),
    ]
    quotes = _batch_quotes([s for s, _ in base_syms])
    out = []
    for sym, label in base_syms:
        q = quotes.get(sym)
        if q:
            out.append({
                "symbol": label,
                "raw_symbol": sym,
                "price": q["price"],
                "change": q["change"],
                "change_pct": q["change_pct"],
            })

    leaders = _screen_nse(sort_field="intradaymarketcap", sort_asc=False, size=10, min_mcap=None)
    for row in leaders:
        out.append({
            "symbol": row["short"],
            "raw_symbol": row["symbol"],
            "price": row["price"],
            "change": row["change"],
            "change_pct": row["change_pct"],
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
    """Live NSE top gainers, top losers, most active, breadth (top 100), and sector performance with anti-throttle batching."""
    # Limit concurrency to 2 screener requests at a time so Yahoo never rate-limits parallel calls
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_top100 = ex.submit(_screen_nse, "intradaymarketcap", False, 100, None, None)
        f_gainers = ex.submit(_screen_nse, "percentchange", False, limit, 10_000_000_000, None)
        f_losers = ex.submit(_screen_nse, "percentchange", True, limit, 10_000_000_000, None)
        f_active = ex.submit(_screen_nse, "dayvolume", False, limit, 10_000_000_000, None)
        top100 = f_top100.result()
        gainers = f_gainers.result()
        losers = f_losers.result()
        active = f_active.result()

    # Single batched yf.download across sector leaders (1 HTTP call instead of 11 screener calls)
    all_sec_syms = sorted({s for syms in SECTORS.values() for s in syms})
    sec_quotes = _batch_quotes(all_sec_syms)

    # Fallback pool if Yahoo Screener transiently throttled any of top100/gainers/losers/active
    fallback_pool = [
        {**q, "short": sym.replace(".NS", ""), "name": sym.replace(".NS", "")}
        for sym, q in sec_quotes.items()
    ]
    breadth_pool = top100 if top100 else fallback_pool
    if not gainers and breadth_pool:
        gainers = sorted(breadth_pool, key=lambda r: r["change_pct"], reverse=True)[:limit]
    if not losers and breadth_pool:
        losers = sorted(breadth_pool, key=lambda r: r["change_pct"])[:limit]
    if not active and breadth_pool:
        active = sorted(
            [r for r in breadth_pool if r.get("volume") is not None],
            key=lambda r: (r.get("volume") or 0) * r["price"],
            reverse=True,
        )[:limit]

    sectors = []
    for sec_key, syms in SECTORS.items():
        sq = [sec_quotes[s] for s in syms if s in sec_quotes]
        if not sq:
            continue
        avg_chg = round(sum(q["change_pct"] for q in sq) / len(sq), 2)
        leader = max(sq, key=lambda q: q["change_pct"])
        sectors.append({
            "sector": sec_key,
            "avg_change_pct": avg_chg,
            "advances": sum(1 for q in sq if q["change_pct"] > 0),
            "count": len(sq),
            "leader": leader["symbol"].replace(".NS", ""),
            "leader_change_pct": leader["change_pct"],
        })
    sectors.sort(key=lambda s: s["avg_change_pct"], reverse=True)

    advances = sum(1 for r in breadth_pool if r["change_pct"] > 0)
    declines = sum(1 for r in breadth_pool if r["change_pct"] < 0)
    unchanged = len(breadth_pool) - advances - declines

    return {
        "market_status": nse_market_status(),
        "source": "Live Yahoo Finance NSE Screener (3,600+ NSE stocks)",
        "breadth": {"advances": advances, "declines": declines, "unchanged": unchanged, "total": len(breadth_pool)},
        "gainers": gainers,
        "losers": losers,
        "most_active": active,
        "sectors": sectors,
    }


def nifty50_stocks(limit: int = 10, sort_by: str = "market_cap") -> dict:
    """Live quotes, market cap (in Cr), P/E, and % change for NIFTY 50 constituents."""
    cap = max(1, min(int(limit), 50))
    pool = _screen_nse(sort_field="intradaymarketcap", sort_asc=False, size=150, min_mcap=None, sector=None)
    by_sym = {r["symbol"]: r for r in pool if r["symbol"] in NIFTY_50_SYMBOLS}

    missing = sorted(NIFTY_50_SYMBOLS - set(by_sym))
    if missing:
        extra = _batch_quotes(missing)
        for sym, q in extra.items():
            by_sym[sym] = {
                "symbol": sym,
                "short": sym.replace(".NS", ""),
                "name": sym.replace(".NS", ""),
                "price": q["price"],
                "change": q["change"],
                "change_pct": q["change_pct"],
                "volume": q.get("volume"),
                "market_cap": None,
                "pe": None,
            }

    rows = []
    for r in by_sym.values():
        mcap = r.get("market_cap")
        rows.append({
            **r,
            "market_cap_cr": round(mcap / 1e7, 1) if mcap else None,
        })

    sb = (sort_by or "market_cap").lower().strip()
    if sb in ("gainers", "change_pct", "top_gainers"):
        rows.sort(key=lambda r: r.get("change_pct") or -999, reverse=True)
    elif sb in ("losers", "top_losers"):
        rows.sort(key=lambda r: r.get("change_pct") if r.get("change_pct") is not None else 999)
    elif sb in ("volume", "active"):
        rows.sort(key=lambda r: r.get("volume") or 0, reverse=True)
    else:
        rows.sort(key=lambda r: r.get("market_cap") or 0, reverse=True)

    return {
        "index": "NIFTY 50",
        "market_status": nse_market_status(),
        "sort_by": sb,
        "count": min(cap, len(rows)),
        "stocks": rows[:cap],
    }


def screen_nse_stocks(limit: int = 10, sort_by: str = "market_cap", sector: str = "") -> dict:
    """Screen live NSE stocks (all 3,600+ listed equities) by market_cap, gainers, losers, or volume."""
    cap = max(1, min(int(limit), 50))
    sec_key = SECTOR_WORDS.get(sector.lower().strip(), sector.lower().strip()) if sector else ""
    yf_sec = YF_SECTORS.get(sec_key) if sec_key else None
    sb = (sort_by or "market_cap").lower().strip()
    if sb in ("gainers", "change_pct"):
        sf, asc = "percentchange", False
    elif sb == "losers":
        sf, asc = "percentchange", True
    elif sb in ("volume", "active"):
        sf, asc = "dayvolume", False
    else:
        sf, asc = "intradaymarketcap", False
    rows = _screen_nse(sort_field=sf, sort_asc=asc, size=cap, min_mcap=10_000_000_000, sector=yf_sec)
    for r in rows:
        if r.get("market_cap"):
            r["market_cap_cr"] = round(r["market_cap"] / 1e7, 1)
    return {
        "market_status": nse_market_status(),
        "sector": yf_sec or "All NSE",
        "sort_by": sb,
        "stocks": rows,
    }
