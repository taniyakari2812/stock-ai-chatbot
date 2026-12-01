from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import agent, market_data as md, news as nw, analysis as an
from .database import init_db, SessionLocal, ChatMessage, get_user
from .config import DISCLAIMER
from . import tools

app = FastAPI(title="Indian Stock AI Chatbot")
init_db()


class ChatIn(BaseModel):
    username: str = "demo"
    message: str


class ProfileIn(BaseModel):
    risk_tolerance: str = "moderate"
    horizon: str = "long"
    preferred_sectors: list[str] = []


class HoldingIn(BaseModel):
    symbol: str
    quantity: float
    avg_price: float


def guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Data provider error: {e}")


@app.post("/api/chat")
def chat(body: ChatIn):
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter_by(username=body.username).order_by(ChatMessage.id.desc()).limit(10).all()
        history = [{"role": r.role, "content": r.content} for r in reversed(rows)]
        while history and history[0]["role"] != "user":
            history.pop(0)
        out = agent.chat(body.username, body.message, history)
        db.add_all([ChatMessage(username=body.username, role="user", content=body.message),
                    ChatMessage(username=body.username, role="assistant", content=out["reply"])])
        db.commit()
    return out


@app.get("/api/chat/history/{username}")
def chat_history(username: str):
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter_by(username=username).order_by(ChatMessage.id.desc()).limit(30).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


@app.get("/api/status")
def status():
    return {"ai_enabled": agent.llm_available(), "disclaimer": DISCLAIMER}


@app.get("/api/ticker")
def ticker():
    return md.ticker_tape()


@app.get("/api/stock/{symbol}")
def stock(symbol: str, username: str = "demo"):
    return guard(tools.analyze_stock, symbol, username)


@app.get("/api/stock/{symbol}/history")
def history(symbol: str, period: str = "6mo"):
    df = guard(md.get_history, md.resolve_symbol(symbol), period)
    return {"dates": [d.strftime("%Y-%m-%d") for d in df.index], "close": [round(float(c), 2) for c in df["Close"]]}


@app.get("/api/news/{symbol}")
def news(symbol: str):
    return guard(nw.get_news, symbol)


@app.get("/api/compare")
def compare(a: str, b: str, username: str = "demo"):
    return guard(tools.compare_stocks, a, b, username)


@app.get("/api/top/{sector}")
def top(sector: str, username: str = "demo"):
    return guard(tools.top_stocks, sector, 5, username)


@app.get("/api/profile/{username}")
def get_profile(username: str):
    with SessionLocal() as db:
        return get_user(db, username).as_dict()


@app.put("/api/profile/{username}")
def put_profile(username: str, body: ProfileIn):
    with SessionLocal() as db:
        u = get_user(db, username)
        u.risk_tolerance, u.horizon = body.risk_tolerance, body.horizon
        u.preferred_sectors = ",".join(s.strip().lower() for s in body.preferred_sectors if s.strip())
        db.commit()
        return u.as_dict()


@app.get("/api/watchlist/{username}")
def watchlist(username: str):
    return tools.get_watchlist(username)


@app.post("/api/watchlist/{username}/{symbol}")
def watch_add(username: str, symbol: str):
    return guard(tools.add_to_watchlist, symbol, username)


@app.delete("/api/watchlist/{username}/{symbol}")
def watch_remove(username: str, symbol: str):
    return tools.remove_from_watchlist(symbol, username)


@app.get("/api/portfolio/{username}")
def portfolio(username: str):
    return tools.get_portfolio(username)


@app.post("/api/portfolio/{username}")
def portfolio_add(username: str, body: HoldingIn):
    return guard(tools.add_holding, body.symbol, body.quantity, body.avg_price, username)


@app.delete("/api/portfolio/{username}/{holding_id}")
def portfolio_remove(username: str, holding_id: int):
    return tools.remove_holding(holding_id, username)


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
