"""Live company news via Yahoo Finance Search + Google News India RSS fallback, with lexicon sentiment."""
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import yfinance as yf
from . import market_data as md

POS = {"surge", "gain", "gains", "rally", "beat", "beats", "profit", "growth", "record", "upgrade", "strong",
       "wins", "win", "order", "expansion", "dividend", "bullish", "jumps", "rises", "outperform", "buy",
       "recovers", "high", "soars", "boost", "positive", "up"}
NEG = {"fall", "falls", "drop", "plunge", "miss", "misses", "loss", "losses", "downgrade", "weak", "probe",
       "fraud", "lawsuit", "decline", "slump", "bearish", "cut", "cuts", "layoffs", "penalty", "sell", "default",
       "low", "crash", "slides", "down"}


def sentiment(text: str) -> float:
    words = [w.strip(".,:;!?()'\"\u2019\u2018").lower() for w in text.split()]
    p, n = sum(w in POS for w in words), sum(w in NEG for w in words)
    return round((p - n) / (p + n), 2) if p + n else 0.0


def _fetch_google_rss(query: str, limit: int = 8) -> list[dict]:
    """Fetch live Indian financial headlines from Google News India RSS."""
    try:
        q = urllib.parse.quote_plus(f"{query} NSE stock share")
        url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            root = ET.fromstring(resp.read())
        out = []
        for item in root.findall("./channel/item")[:limit]:
            raw_title = item.findtext("title") or ""
            source_el = item.find("source")
            publisher = source_el.text.strip() if source_el is not None and source_el.text else ""
            if publisher and raw_title.endswith(f" - {publisher}"):
                raw_title = raw_title[: -(len(publisher) + 3)]
            link = item.findtext("link") or ""
            if raw_title:
                out.append({"title": raw_title, "summary": "", "link": link, "publisher": publisher})
        return out
    except Exception:
        return []


def _fetch_news(symbol: str) -> list:
    """Fetch news via yf.Search first, supplemented by Google News India RSS so headlines are never empty."""
    clean_root = symbol.replace(".NS", "").replace(".BO", "").replace("^", "")
    query = clean_root
    try:
        info = md.get_info(symbol)
        query = info.get("shortName") or info.get("longName") or clean_root
        # Clean corporate suffixes like "LTD." for cleaner search queries
        for suf in (" LIMITED", " LTD.", " LTD"):
            if query.upper().endswith(suf):
                query = query[: -len(suf)].strip()
    except Exception:
        pass

    results = []
    try:
        results = list(yf.Search(query, news_count=8).news or [])
    except Exception:
        results = []

    if len(results) < 3:
        rss_items = _fetch_google_rss(query, limit=8)
        seen = {(it.get("content", it).get("title") or "").lower() for it in results}
        for r in rss_items:
            if r["title"].lower() not in seen:
                results.append(r)
    return results


def get_news(symbol_or_name: str, limit: int = 8) -> dict:
    symbol = md.resolve_symbol_live(symbol_or_name)
    raw = md.cached(("news", symbol), lambda: _fetch_news(symbol))
    items = []
    for it in raw[:limit]:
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
