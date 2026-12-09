"""Live internet search (DuckDuckGo Web + Bing News RSS + Google News RSS) and safe webpage reader."""
import ipaddress
import socket
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import httpx
from . import market_data as md

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _unwrap_ddg_url(href: str) -> str:
    """Extract target URL if DuckDuckGo wraps it in a /l/?uddg=... redirect."""
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return qs["uddg"][0]
    return href


def _unwrap_bing_url(href: str) -> str:
    """Extract direct publisher URL from Bing News apiclick.aspx?...&url=... wrapper."""
    if not href:
        return ""
    parsed = urllib.parse.urlparse(href)
    if "bing.com" in parsed.netloc:
        qs = urllib.parse.parse_qs(parsed.query)
        if "url" in qs and qs["url"]:
            return qs["url"][0]
    return href


def _is_safe_public_url(url: str) -> bool:
    """Guard against SSRF: allow only http/https and block loopback, private, or link-local hosts."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in ("localhost", "0.0.0.0") or host.endswith(".local"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            return ip.is_global
        except ValueError:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                ip = ipaddress.ip_address(info[4][0])
                if not ip.is_global:
                    return False
            return True
    except Exception:
        return False


def _ddg_search(query: str, limit: int = 5) -> list[dict]:
    """Query DuckDuckGo HTML search for live web pages and factual snippets."""
    try:
        clean_q = query.replace("&", " ")
        with httpx.Client(timeout=9.0, follow_redirects=True, headers={"User-Agent": _UA}) as client:
            resp = client.post("https://html.duckduckgo.com/html/", data={"q": clean_q})
            if not resp.is_success:
                return []
        soup = BeautifulSoup(resp.text, "html.parser")
        out = []
        for block in soup.select(".result"):
            a = block.select_one(".result__a")
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            url = _unwrap_ddg_url(a.get("href") or "")
            snip_el = block.select_one(".result__snippet")
            snippet = snip_el.get_text(" ", strip=True) if snip_el else ""
            domain = urllib.parse.urlparse(url).netloc.replace("www.", "") if url else ""
            if title and url.startswith(("http://", "https://")):
                out.append({
                    "title": title,
                    "url": url,
                    "snippet": snippet[:360],
                    "source": domain or "web",
                })
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


def _bing_news_rss(query: str, limit: int = 6) -> list[dict]:
    """Query Bing News RSS for rich factual article summaries and clean direct publisher URLs."""
    try:
        q = urllib.parse.quote_plus(query.replace("&", " "))
        url = f"https://www.bing.com/news/search?q={q}&setmkt=en-IN&format=rss"
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw_xml = resp.read()
        root = ET.fromstring(raw_xml)
        ns = {"News": "http://www.bing.com/schema/news"}
        out = []
        for item in root.findall("./channel/item")[:limit]:
            title = (item.findtext("title") or "").strip()
            raw_link = item.findtext("link") or ""
            clean_url = _unwrap_bing_url(raw_link)
            raw_desc = item.findtext("description") or ""
            desc = BeautifulSoup(raw_desc, "html.parser").get_text(" ", strip=True) if raw_desc else ""
            src_el = item.find("News:Source", ns)
            source = (
                src_el.text.strip()
                if src_el is not None and src_el.text
                else urllib.parse.urlparse(clean_url).netloc.replace("www.", "") or "News"
            )
            pub_date = (item.findtext("pubDate") or "")[:16].strip()
            snippet = f"{desc} ({pub_date})" if pub_date and desc else (desc or pub_date)
            if title and clean_url.startswith(("http://", "https://")):
                out.append({
                    "title": title,
                    "url": clean_url,
                    "snippet": snippet[:380],
                    "source": source,
                })
        return out
    except Exception:
        return []


def _google_news_rss_general(query: str, limit: int = 4) -> list[dict]:
    """Fallback news source via Google News India RSS."""
    try:
        q = urllib.parse.quote_plus(query.replace("&", " "))
        url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=8) as resp:
            root = ET.fromstring(resp.read())
        out = []
        for item in root.findall("./channel/item")[:limit]:
            raw_title = item.findtext("title") or ""
            source_el = item.find("source")
            publisher = source_el.text.strip() if source_el is not None and source_el.text else "Google News"
            if publisher and raw_title.endswith(f" - {publisher}"):
                raw_title = raw_title[: -(len(publisher) + 3)]
            link = item.findtext("link") or ""
            raw_desc = item.findtext("description") or ""
            desc = BeautifulSoup(raw_desc, "html.parser").get_text(" ", strip=True) if raw_desc else ""
            pub_date = (item.findtext("pubDate") or "")[:16].strip()
            snippet = desc if desc and desc.lower() != raw_title.lower() else f"Reported by {publisher} ({pub_date})"
            if raw_title and link:
                out.append({
                    "title": raw_title,
                    "url": link,
                    "snippet": snippet[:340],
                    "source": publisher,
                })
        return out
    except Exception:
        return []


def search_internet(query: str, limit: int = 6) -> dict:
    """Search the live internet combining Bing News summaries, DuckDuckGo web results, and Google News fallback."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "count": 0, "results": []}
    cap = max(1, min(int(limit), 10))

    def _do():
        bing_items = _bing_news_rss(q, limit=cap)
        ddg_items = _ddg_search(q, limit=cap)
        combined: list[dict] = []
        seen: set[str] = set()
        # Interleave rich Bing News summaries and DuckDuckGo web snippets
        for pool in (bing_items, ddg_items):
            for it in pool:
                key = it["title"].lower()[:60]
                if key not in seen:
                    combined.append(it)
                    seen.add(key)
        if len(combined) < 3:
            for it in _google_news_rss_general(q, limit=cap):
                key = it["title"].lower()[:60]
                if key not in seen:
                    combined.append(it)
                    seen.add(key)
        return combined[:cap]

    results = md.cached(("web_search_v2", q.lower(), cap), _do, ttl=120)
    return {"query": q, "count": len(results), "results": results}


def read_webpage(url: str, max_chars: int = 3500) -> dict:
    """Fetch and extract readable plain text from a public http/https webpage."""
    target = (url or "").strip()
    if not _is_safe_public_url(target):
        return {"error": "Invalid or restricted URL. Only public http/https URLs are permitted."}

    def _do():
        with httpx.Client(timeout=10.0, follow_redirects=True, headers={"User-Agent": _UA}) as client:
            resp = client.get(target)
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "html" not in ctype and "text" not in ctype and "xml" not in ctype:
                return {"url": target, "title": "", "content": f"Unsupported content-type: {ctype}"}
            html = resp.text

        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "svg", "form"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        text = " ".join(soup.get_text(" ", strip=True).split())
        return {"url": str(resp.url), "title": title, "content": text[:max_chars]}

    try:
        return md.cached(("webpage", target), _do, ttl=300)
    except Exception as e:
        return {"error": f"Could not read webpage: {e}"}
