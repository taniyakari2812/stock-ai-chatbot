from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import agent, market_data as md, news as nw, analysis as an
from .database import init_db, SessionLocal, ChatMessage, get_user
from .config import DISCLAIMER
from . import tools

app = FastAPI(title="Dalal Desk · Indian Stock AI Chatbot")
init_db()

ALLOWED_PERIODS = {"1mo", "3mo", "6mo", "1y", "2y", "5y"}


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path in ("/", "/app.js", "/style.css", "/index.html"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


class ChatIn(BaseModel):
    username: str = "demo"
    message: str = Field(..., min_length=1, max_length=2000)


class ProfileIn(BaseModel):
    risk_tolerance: str = "moderate"
    horizon: str = "long"
    preferred_sectors: list[str] = []


class HoldingIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=64)
    quantity: float = Field(..., gt=0)
    avg_price: float = Field(..., ge=0)


def guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Data provider error: {e}")


@app.post("/api/chat")
def chat(body: ChatIn):
    uname = body.username.strip().lower() or "demo"
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Message cannot be empty.")
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter_by(username=uname).order_by(ChatMessage.id.desc()).limit(10).all()
        history = [{"role": r.role, "content": r.content} for r in reversed(rows)]
        while history and history[0]["role"] != "user":
            history.pop(0)
        out = agent.chat(uname, msg, history)
        db.add_all([ChatMessage(username=uname, role="user", content=msg),
                    ChatMessage(username=uname, role="assistant", content=out["reply"])])
        db.commit()
    return out


@app.get("/api/chat/history/{username}")
def chat_history(username: str):
    uname = username.strip().lower() or "demo"
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter_by(username=uname).order_by(ChatMessage.id.desc()).limit(30).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


@app.get("/api/status")
def status():
    return {
        "ai_enabled": agent.llm_available(),
        "disclaimer": DISCLAIMER,
        "market_status": md.nse_market_status(),
    }


@app.get("/api/ticker")
def ticker():
    return md.ticker_tape()


@app.get("/api/market/overview")
def market_overview():
    return guard(md.market_overview)


@app.get("/api/market/movers")
def market_movers(limit: int = 6):
    return guard(md.market_movers, max(1, min(limit, 15)))


@app.get("/api/stock/{symbol}")
def stock(symbol: str, username: str = "demo"):
    return guard(tools.analyze_stock, symbol, username.strip().lower() or "demo")


@app.get("/api/stock/{symbol}/history")
def history(symbol: str, period: str = "6mo"):
    p = period if period in ALLOWED_PERIODS else "6mo"
    sym = md.resolve_symbol_live(symbol)
    df = guard(md.get_history, sym, p)
    close = df["Close"].dropna()
    sma50 = close.rolling(50).mean()
    return {
        "symbol": sym,
        "period": p,
        "dates": [d.strftime("%Y-%m-%d") for d in close.index],
        "close": [md._clean_num(c, 2) for c in close],
        "sma50": [md._clean_num(s, 2) for s in sma50],
        "volume": [md._clean_num(v, 0) for v in df.loc[close.index, "Volume"]] if "Volume" in df else [],
    }


@app.get("/api/news/{symbol}")
def news(symbol: str):
    return guard(nw.get_news, symbol)


@app.get("/api/compare")
def compare(a: str, b: str, username: str = "demo"):
    return guard(tools.compare_stocks, a, b, username.strip().lower() or "demo")


@app.get("/api/top/{sector}")
def top(sector: str, username: str = "demo"):
    return guard(tools.top_stocks, sector, 5, username.strip().lower() or "demo")


@app.get("/api/profile/{username}")
def get_profile(username: str):
    uname = username.strip().lower() or "demo"
    with SessionLocal() as db:
        return get_user(db, uname).as_dict()


@app.put("/api/profile/{username}")
def put_profile(username: str, body: ProfileIn):
    uname = username.strip().lower() or "demo"
    with SessionLocal() as db:
        u = get_user(db, uname)
        u.risk_tolerance, u.horizon = body.risk_tolerance, body.horizon
        u.preferred_sectors = ",".join(s.strip().lower() for s in body.preferred_sectors if s.strip())
        db.commit()
        return u.as_dict()


@app.get("/api/watchlist/{username}")
def watchlist(username: str):
    return tools.get_watchlist(username.strip().lower() or "demo")


@app.post("/api/watchlist/{username}/{symbol}")
def watch_add(username: str, symbol: str):
    return guard(tools.add_to_watchlist, symbol, username.strip().lower() or "demo")


@app.delete("/api/watchlist/{username}/{symbol}")
def watch_remove(username: str, symbol: str):
    return tools.remove_from_watchlist(symbol, username.strip().lower() or "demo")


@app.get("/api/portfolio/{username}")
def portfolio(username: str):
    return tools.get_portfolio(username.strip().lower() or "demo")


@app.post("/api/portfolio/{username}")
def portfolio_add(username: str, body: HoldingIn):
    return guard(tools.add_holding, body.symbol, body.quantity, body.avg_price, username.strip().lower() or "demo")


@app.delete("/api/portfolio/{username}/{holding_id}")
def portfolio_remove(username: str, holding_id: int):
    return tools.remove_holding(holding_id, username.strip().lower() or "demo")


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
