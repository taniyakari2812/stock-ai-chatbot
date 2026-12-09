"""Tool registry shared by the in-app AI agent and the MCP server.

Each function's signature + docstring is turned into a tool schema automatically.
A parameter called `username` is injected by the app and hidden from the LLM.
"""
import inspect
from concurrent.futures import ThreadPoolExecutor
from . import market_data as md, analysis as an, news as nw, web_search as ws
from .database import SessionLocal, WatchlistItem, Holding, get_user


def _profile(username: str) -> dict:
    with SessionLocal() as db:
        return get_user(db, username).as_dict()


def get_market_overview() -> dict:
    """Live Indian market indices (NIFTY 50, SENSEX, NIFTY BANK, INDIA VIX), global cues, USD/INR, gold, crude oil, and NSE open/closed status."""
    return md.market_overview()


def get_market_movers(limit: int = 6) -> dict:
    """Live NSE top gainers, top losers, most active stocks, market breadth (advances vs declines), and sector performance."""
    return md.market_movers(limit=limit)


def get_nifty50_stocks(limit: int = 10, sort_by: str = "market_cap") -> dict:
    """List live NIFTY 50 constituent stocks with live price, % change, market cap (in Cr), and P/E. sort_by can be 'market_cap', 'gainers', 'losers', or 'volume'."""
    return md.nifty50_stocks(limit=limit, sort_by=sort_by)


def screen_nse_stocks(limit: int = 10, sort_by: str = "market_cap", sector: str = "") -> dict:
    """Screen live NSE stocks across all 3,600+ listed companies. sort_by: 'market_cap', 'gainers', 'losers', or 'volume'. Optional sector filter."""
    return md.screen_nse_stocks(limit=limit, sort_by=sort_by, sector=sector)


def get_stock_overview(symbol: str) -> dict:
    """Live price plus key fundamentals and business summary for an NSE stock. Accepts a company name ('Infosys') or symbol ('INFY.NS')."""
    return md.overview(symbol)


def analyze_stock(symbol: str, username: str = "demo") -> dict:
    """Full analysis of one stock: P/E, EPS, ROE, margins, growth, trend, RSI, MACD, Bollinger Bands, volatility, a 0-100 score and a verdict, personalized to the user's risk profile."""
    return an.analyze(symbol, _profile(username))


def compare_stocks(symbol_a: str, symbol_b: str, username: str = "demo") -> dict:
    """Side-by-side comparison of two stocks with a metric table and which scores higher."""
    return an.compare(symbol_a, symbol_b, _profile(username))


def get_news_sentiment(symbol: str) -> dict:
    """Latest headlines for a stock with per-article and overall sentiment."""
    return nw.get_news(symbol)


def search_web(query: str, limit: int = 6) -> dict:
    """Search the live internet (DuckDuckGo + Google News India) for up-to-date information on IPOs, RBI policy, SEBI rules, corporate actions, macroeconomy, earnings commentary, or any current topic."""
    return ws.search_internet(query=query, limit=limit)


def fetch_webpage(url: str) -> dict:
    """Read the main text content of a public webpage URL returned by search_web when deeper details are needed."""
    return ws.read_webpage(url=url)


def top_stocks(sector: str, limit: int = 5, username: str = "demo") -> dict:
    """Rank the leading NSE stocks of a sector (banking, it, pharma, auto, fmcg, energy, metals, defence, industrials, utilities, telecom, realty) by analysis score."""
    key = md.SECTOR_WORDS.get(sector.lower().strip(), sector.lower().strip())
    symbols = md.live_sector_symbols(key, limit=max(limit + 2, 7))
    if not symbols:
        all_opts = sorted(set(md.SECTORS) | set(md.YF_SECTORS))
        return {"error": f"Unknown sector '{sector}'. Choose from: {', '.join(all_opts)}"}
    profile = _profile(username)

    def safe(sym):
        try:
            r = an.analyze(sym, profile)
            return {"symbol": sym, "name": r["fundamentals"]["name"], "price": r["quote"]["price"],
                    "change_pct": r["quote"]["change_pct"],
                    "pe": r["fundamentals"]["pe"], "roe": r["fundamentals"]["roe"],
                    "score": r["personalization"]["adjusted_score"], "verdict": r["verdict"]}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as ex:
        rows = [r for r in ex.map(safe, symbols) if r]
    rows.sort(key=lambda r: r["score"] or 0, reverse=True)
    return {"sector": key, "ranking": rows[:limit]}


def get_watchlist(username: str = "demo") -> dict:
    """The user's watchlist with live prices."""
    with SessionLocal() as db:
        symbols = [w.symbol for w in db.query(WatchlistItem).filter_by(username=username)]
    out = []
    for s in symbols:
        try:
            out.append(md.quote(s))
        except Exception:
            out.append({"symbol": s, "price": None, "change_pct": None})
    return {"watchlist": out}


def add_to_watchlist(symbol: str, username: str = "demo") -> dict:
    """Add a stock to the user's watchlist."""
    if not symbol or not symbol.strip():
        raise ValueError("Please provide a stock symbol or company name.")
    sym = md.resolve_symbol_live(symbol)
    md.get_history(sym, "5d")  # validates the symbol
    with SessionLocal() as db:
        if not db.query(WatchlistItem).filter_by(username=username, symbol=sym).first():
            db.add(WatchlistItem(username=username, symbol=sym))
            db.commit()
    return {"added": sym}


def remove_from_watchlist(symbol: str, username: str = "demo") -> dict:
    """Remove a stock from the user's watchlist."""
    sym = md.resolve_symbol_live(symbol)
    with SessionLocal() as db:
        db.query(WatchlistItem).filter_by(username=username, symbol=sym).delete()
        db.commit()
    return {"removed": sym}


def get_portfolio(username: str = "demo") -> dict:
    """The user's holdings with live value and profit/loss."""
    with SessionLocal() as db:
        holdings = db.query(Holding).filter_by(username=username).all()
    rows, invested, value = [], 0.0, 0.0
    for h in holdings:
        try:
            price = md.quote(h.symbol)["price"]
        except Exception:
            price = h.avg_price
        cost, now = h.quantity * h.avg_price, h.quantity * price
        invested, value = invested + cost, value + now
        rows.append({"id": h.id, "symbol": h.symbol, "quantity": h.quantity, "avg_price": h.avg_price,
                     "price": price, "value": round(now, 2), "pnl": round(now - cost, 2),
                     "pnl_pct": round((now / cost - 1) * 100, 2) if cost else 0})
    return {"holdings": rows, "invested": round(invested, 2), "current_value": round(value, 2),
            "total_pnl": round(value - invested, 2),
            "total_pnl_pct": round((value / invested - 1) * 100, 2) if invested else 0}


def add_holding(symbol: str, quantity: float, avg_price: float, username: str = "demo") -> dict:
    """Record shares bought: symbol, quantity and average buy price in rupees."""
    if not symbol or not symbol.strip():
        raise ValueError("Please provide a stock symbol or company name.")
    if quantity <= 0:
        raise ValueError("Quantity must be greater than 0.")
    if avg_price < 0:
        raise ValueError("Average buy price cannot be negative.")
    sym = md.resolve_symbol_live(symbol)
    md.get_history(sym, "5d")
    with SessionLocal() as db:
        db.add(Holding(username=username, symbol=sym, quantity=quantity, avg_price=avg_price))
        db.commit()
    return {"added": sym, "quantity": quantity, "avg_price": avg_price}


def remove_holding(holding_id: int, username: str = "demo") -> dict:
    """Delete a holding by its id."""
    with SessionLocal() as db:
        db.query(Holding).filter_by(id=holding_id, username=username).delete()
        db.commit()
    return {"removed": holding_id}


TOOLS = [get_market_overview, get_market_movers, get_nifty50_stocks, screen_nse_stocks,
         get_stock_overview, analyze_stock, compare_stocks,
         get_news_sentiment, search_web, fetch_webpage, top_stocks,
         get_watchlist, add_to_watchlist, remove_from_watchlist,
         get_portfolio, add_holding, remove_holding]
REGISTRY = {f.__name__: f for f in TOOLS}
_JSON_TYPES = {str: "string", int: "integer", float: "number"}


def anthropic_schemas() -> list[dict]:
    schemas = []
    for fn in TOOLS:
        props, required = {}, []
        for name, p in inspect.signature(fn).parameters.items():
            if name == "username":
                continue
            props[name] = {"type": _JSON_TYPES.get(p.annotation, "string")}
            if p.default is inspect.Parameter.empty:
                required.append(name)
        schemas.append({"name": fn.__name__, "description": inspect.getdoc(fn),
                        "input_schema": {"type": "object", "properties": props, "required": required}})
    return schemas


def call_tool(name: str, args: dict, username: str):
    fn = REGISTRY.get(name)
    if not fn:
        return {"error": f"unknown tool {name}"}
    sig = inspect.signature(fn).parameters
    try:
        clean_args = {}
        for k, v in (args or {}).items():
            if k not in sig or v is None:
                continue
            ann = sig[k].annotation
            if ann is int and not isinstance(v, bool):
                v = int(float(v))
            elif ann is float and not isinstance(v, bool):
                v = float(v)
            clean_args[k] = v
        if "username" in sig:
            clean_args["username"] = username
        return fn(**clean_args)
    except Exception as e:  # surface errors to the model so it can recover
        return {"error": str(e)}
