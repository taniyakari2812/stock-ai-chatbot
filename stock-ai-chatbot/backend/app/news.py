"""Company news + lightweight lexicon sentiment (an LLM can refine the summary on top).

yfinance >=0.2.60 removed Ticker.news; we use yf.Search() instead which still
returns headlines. Falls back gracefully to an empty list if the API changes again.
"""
import yfinance as yf
from . import market_data as md

POS = {"surge", "gain", "gains", "rally", "beat", "beats", "profit", "growth", "record", "upgrade", "strong",
       "wins", "win", "order", "expansion", "dividend", "bullish", "jumps", "rises", "outperform", "buy"}
NEG = {"fall", "falls", "drop", "plunge", "miss", "misses", "loss", "losses", "downgrade", "weak", "probe",
       "fraud", "lawsuit", "decline", "slump", "bearish", "cut", "cuts", "layoffs", "penalty", "sell", "default"}


def sentiment(text: str) -> float:
    words = [w.strip(".,:;!?()'\"\u2019\u2018").lower() for w in text.split()]
    p, n = sum(w in POS for w in words), sum(w in NEG for w in words)
    return round((p - n) / (p + n), 2) if p + n else 0.0


def _fetch_news(symbol: str) -> list:
    """Fetch news via yf.Search (works with modern yfinance). Falls back to empty list."""
    try:
        # Try the company name for better results (e.g. "Reliance Industries" instead of "RELIANCE.NS")
        ticker = yf.Ticker(symbol)
        info = md.cached(("info", symbol), lambda: ticker.info or {})
        query = info.get("longName") or info.get("shortName") or symbol.replace(".NS", "").replace(".BO", "")
        results = yf.Search(query, news_count=10).news or []
        return results
    except Exception:
        return []


def get_news(symbol_or_name: str, limit: int = 8) -> dict:
    symbol = md.resolve_symbol(symbol_or_name)
    raw = md.cached(("news", symbol), lambda: _fetch_news(symbol))
    items = []
    for it in raw[:limit]:
        # yf.Search returns flat dicts; Ticker.news returned nested "content" dicts — handle both
        c = it.get("content", it)
        title = c.get("title") or it.get("title") or ""
        if not title:
            continue
        summary = c.get("summary") or it.get("summary") or ""
        url = (
            (c.get("canonicalUrl") or {}).get("url")
            or c.get("link")
            or it.get("link")
            or it.get("url")
            or ""
        )
        publisher = (
            (c.get("provider") or {}).get("displayName")
            or c.get("publisher")
            or it.get("publisher")
            or ""
        )
        items.append({
            "title": title,
            "summary": summary[:240],
            "url": url,
            "publisher": publisher,
            "sentiment": sentiment(title + " " + summary),
        })
    avg = round(sum(i["sentiment"] for i in items) / len(items), 2) if items else 0.0
    label = "positive" if avg > 0.15 else "negative" if avg < -0.15 else "neutral"
    return {"symbol": symbol, "overall_sentiment": label, "score": avg, "articles": items}
