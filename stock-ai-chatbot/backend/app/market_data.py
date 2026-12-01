"""Live Indian market data via Yahoo Finance (NSE symbols end in .NS)."""
import re
import time
import threading
import yfinance as yf
import pandas as pd
from .config import CACHE_TTL_SECONDS
from concurrent.futures import ThreadPoolExecutor

ALIASES = {
    "tcs": "TCS.NS", "tata consultancy": "TCS.NS", "infosys": "INFY.NS", "infy": "INFY.NS",
    "wipro": "WIPRO.NS", "hcl tech": "HCLTECH.NS", "hcltech": "HCLTECH.NS",
    "tech mahindra": "TECHM.NS", "techm": "TECHM.NS", "ltimindtree": "LTIM.NS",
    "hdfc bank": "HDFCBANK.NS", "hdfcbank": "HDFCBANK.NS", "icici bank": "ICICIBANK.NS",
    "icicibank": "ICICIBANK.NS", "sbi": "SBIN.NS", "state bank": "SBIN.NS",
    "kotak": "KOTAKBANK.NS", "axis bank": "AXISBANK.NS", "axisbank": "AXISBANK.NS",
    "indusind": "INDUSINDBK.NS", "bank of baroda": "BANKBARODA.NS",
    "reliance": "RELIANCE.NS", "ongc": "ONGC.NS", "ntpc": "NTPC.NS", "power grid": "POWERGRID.NS",
    "itc": "ITC.NS", "hul": "HINDUNILVR.NS", "hindustan unilever": "HINDUNILVR.NS",
    "nestle": "NESTLEIND.NS", "britannia": "BRITANNIA.NS",
    "maruti": "MARUTI.NS", "tata motors": "TATAMOTORS.NS", "mahindra": "M&M.NS",
    "bajaj auto": "BAJAJ-AUTO.NS", "eicher": "EICHERMOT.NS",
    "sun pharma": "SUNPHARMA.NS", "cipla": "CIPLA.NS", "dr reddy": "DRREDDY.NS", "divi": "DIVISLAB.NS",
    "bajaj finance": "BAJFINANCE.NS", "larsen": "LT.NS", "l&t": "LT.NS", "asian paints": "ASIANPAINT.NS",
    "adani enterprises": "ADANIENT.NS", "titan": "TITAN.NS", "tata steel": "TATASTEEL.NS",
    "eternal": "ETERNAL.NS", "zomato": "ETERNAL.NS", "paytm": "PAYTM.NS", "swiggy": "SWIGGY.NS",
    "irctc": "IRCTC.NS", "hal": "HAL.NS", "bel": "BEL.NS", "bhel": "BHEL.NS",
    "tata power": "TATAPOWER.NS", "adani power": "ADANIPOWER.NS", "jio": "JIOFIN.NS",
    "jio financial": "JIOFIN.NS", "coal india": "COALINDIA.NS", "vedanta": "VEDL.NS",
}

SECTORS = {
    "banking": ["HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS", "KOTAKBANK.NS", "AXISBANK.NS", "INDUSINDBK.NS", "BANKBARODA.NS"],
    "it": ["TCS.NS", "INFY.NS", "WIPRO.NS", "HCLTECH.NS", "TECHM.NS", "LTIM.NS"],
    "pharma": ["SUNPHARMA.NS", "CIPLA.NS", "DRREDDY.NS", "DIVISLAB.NS"],
    "auto": ["MARUTI.NS", "TATAMOTORS.NS", "M&M.NS", "BAJAJ-AUTO.NS", "EICHERMOT.NS"],
    "fmcg": ["ITC.NS", "HINDUNILVR.NS", "NESTLEIND.NS", "BRITANNIA.NS"],
    "energy": ["RELIANCE.NS", "ONGC.NS", "NTPC.NS", "POWERGRID.NS"],
}
SECTOR_WORDS = {"bank": "banking", "banking": "banking", "banks": "banking", "it": "it", "tech": "it",
                "software": "it", "pharma": "pharma", "healthcare": "pharma", "auto": "auto",
                "automobile": "auto", "fmcg": "fmcg", "consumer": "fmcg", "energy": "energy", "oil": "energy",
                "power": "energy"}
TICKER_TAPE = ["^NSEI", "^BSESN", "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS", "ITC.NS", "SBIN.NS"]

# Thread-safe in-memory cache
_cache: dict = {}
_cache_lock = threading.Lock()

# Build a set of all valid NSE root symbols (no .NS/.BO suffix) for strict bare-word matching
_KNOWN_SYMBOLS: set = set()
for _sym in (list(ALIASES.values()) + [t for tickers in SECTORS.values() for t in tickers] + TICKER_TAPE):
    _KNOWN_SYMBOLS.add(_sym.replace(".NS", "").replace(".BO", "").replace("^", ""))


def cached(key, fn, ttl=CACHE_TTL_SECONDS):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (time.time(), value)
    return value


def resolve_symbol(text: str) -> str:
    t = text.strip()
    low = t.lower()
    if low in ALIASES:
        return ALIASES[low]
    if t.startswith("^") or t.upper().endswith((".NS", ".BO")):
        return t.upper()
    return t.upper().replace(" ", "") + ".NS"


# Expanded stopwords to prevent common English words becoming fake tickers
STOPWORDS = {
    "SHOULD", "WHAT", "THE", "AND", "TOP", "BEST", "BUY", "COMPARE", "NEWS", "ADD", "SHOW",
    "WATCHLIST", "PORTFOLIO", "STOCK", "STOCKS", "INVEST", "WITH", "VERSUS", "FOR", "ABOUT", "HOW",
    "ARE", "TELL", "GET", "CAN", "YOU", "GIVE", "FIND", "SECTOR", "ALL", "LIST", "LATEST",
    "HELP", "WHO", "WHEN", "WHERE", "WHY", "WHICH", "YOUR", "MINE", "HAS", "HAD",
    "LOOK", "ANALYSIS", "DATA", "INFO", "INFORMATION", "MARKET", "PRICE", "PRICES",
    "RECENT", "TODAY", "NOW", "CURRENT", "GOOD", "BAD", "SAFE", "RISK", "HIGH", "LOW",
    "PUT", "HOLD", "SELL", "LONG", "SHORT", "MEDIUM", "TERM", "TIME", "YEAR", "MONTH",
}


def find_symbols(text: str) -> list[str]:
    """Pull company mentions out of free text (used by the offline fallback).

    Multi-word aliases are matched first. Bare uppercase words are only
    accepted when they exactly match a known ticker root, preventing common
    English words (ARE, TELL, WHAT…) from being treated as stock symbols.
    """
    low = text.lower()
    found: list[tuple[int, str]] = []

    # 1. Named aliases (longest first to avoid partial matches)
    for name in sorted(ALIASES, key=len, reverse=True):
        for m in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", low):
            found.append((m.start(), ALIASES[name]))

    # 2. Explicit .NS / .BO suffixed tickers
    for m in re.finditer(r"\b[A-Z&][A-Z&\-]{2,11}\.(?:NS|BO)\b", text):
        found.append((m.start(), m.group().upper()))

    # 3. Bare uppercase words — only if they are in our known symbol set
    for m in re.finditer(r"\b[A-Z][A-Z&\-]{2,11}\b", text):
        raw = m.group().upper()
        if raw in STOPWORDS:
            continue
        root = raw.replace("-", "").replace("&", "")
        if raw in _KNOWN_SYMBOLS or root in _KNOWN_SYMBOLS:
            found.append((m.start(), raw + ".NS"))

    # 4. If no symbol found yet, extract candidate keywords and dynamically search
    if not found:
        # Common conversational stopwords to ignore
        chat_noise = {
            "should", "i", "invest", "in", "what", "is", "the", "price", "of", "how", "are",
            "tell", "me", "about", "a", "an", "do", "you", "think", "good", "bad", "buy", "sell",
            "hold", "recommend", "can", "to", "my", "your", "for", "please", "stocks", "stock",
            "share", "shares", "company", "doing", "market", "latest", "news", "on", "views",
            "view", "worth", "buying", "selling", "today", "now", "at", "versus", "vs", "compare",
            "and", "with", "or", "which", "one", "better", "top", "best", "add", "remove", "from",
            "watchlist", "portfolio", "holdings", "show", "get", "help", "hi", "hello", "hey",
            "who", "whom", "whose", "where", "when", "why", "how", "they", "them", "their",
            "we", "us", "our", "he", "she", "it", "its", "this", "that", "these", "those"
        }
        words = [re.sub(r"[^a-zA-Z0-9\.\-]", "", w) for w in text.split()]
        candidates = [w for w in words if w and w.lower() not in chat_noise and len(w) >= 3]

        for cand in candidates:
            # Try direct candidate.NS
            test_sym = resolve_symbol(cand)
            try:
                hist = cached(("hist", test_sym, "5d"), lambda: yf.Ticker(test_sym).history(period="5d"))
                if hist is not None and not hist.empty:
                    found.append((text.lower().find(cand.lower()), test_sym))
                    continue
            except Exception:
                pass

            # Try Yahoo search
            try:
                sq = yf.Search(cand, max_results=3).quotes
                for item in sq:
                    sym = item.get("symbol", "")
                    if sym.endswith((".NS", ".BO")):
                        found.append((text.lower().find(cand.lower()), sym))
                        break
            except Exception:
                pass

    # De-duplicate preserving order
    out: list[str] = []
    for _, s in sorted(found):
        if s not in out:
            out.append(s)
    return out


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
        "sector": i.get("sector"), "industry": i.get("industry"),
        "market_cap": i.get("marketCap"),
        "pe": i.get("trailingPE"), "forward_pe": i.get("forwardPE"), "eps": i.get("trailingEps"),
        "roe": i.get("returnOnEquity"), "debt_to_equity": i.get("debtToEquity"),
        "profit_margin": i.get("profitMargins"), "revenue_growth": i.get("revenueGrowth"),
        "price_to_book": i.get("priceToBook"), "dividend_yield": i.get("dividendYield"),
        "week52_high": i.get("fiftyTwoWeekHigh"), "week52_low": i.get("fiftyTwoWeekLow"),
        "summary": (i.get("longBusinessSummary") or "")[:500],
    }


def quote(symbol: str) -> dict:
    """Return latest price. Re-uses long-period cached history when available
    to avoid a redundant HTTP call right after analyze()."""
    with _cache_lock:
        for period in ("2y", "1y", "6mo", "5d"):
            hit = _cache.get(("hist", symbol, period))
            if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
                df = hit[1]
                if df is None or df.empty:
                    continue  # cached empty result — try next period or re-fetch
                last = float(df["Close"].iloc[-1])
                prev = float(df["Close"].iloc[-2]) if len(df) > 1 else last
                return {"symbol": symbol, "price": round(last, 2), "change": round(last - prev, 2),
                        "change_pct": round((last - prev) / prev * 100, 2) if prev else 0.0}
    # Cache miss — fetch a minimal 5-day slice (raises ValueError for unknown symbols)
    df = get_history(symbol, "5d")
    last = float(df["Close"].iloc[-1])
    prev = float(df["Close"].iloc[-2]) if len(df) > 1 else last
    return {"symbol": symbol, "price": round(last, 2), "change": round(last - prev, 2),
            "change_pct": round((last - prev) / prev * 100, 2) if prev else 0.0}


def overview(symbol_or_name: str) -> dict:
    symbol = resolve_symbol(symbol_or_name)
    return {**quote(symbol), **fundamentals(symbol)}


def ticker_tape() -> list[dict]:
    """Fetch all ticker-tape prices concurrently instead of sequentially."""
    def fetch_one(s):
        try:
            q = quote(s)
            label = {"^NSEI": "NIFTY 50", "^BSESN": "SENSEX"}.get(s, s.replace(".NS", ""))
            return {"symbol": label, "price": q["price"], "change_pct": q["change_pct"]}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=len(TICKER_TAPE)) as ex:
        results = list(ex.map(fetch_one, TICKER_TAPE))
    return [r for r in results if r is not None]
