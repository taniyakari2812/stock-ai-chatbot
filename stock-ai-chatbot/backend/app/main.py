from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func
from . import agent, auth, market_data as md, news as nw, analysis as an, web_search as ws
from .database import init_db, SessionLocal, ChatMessage, ChatSession, User, get_user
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


class AuthIn(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)


class ChatIn(BaseModel):
    username: str = "demo"
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: int | None = None


class ProfileIn(BaseModel):
    risk_tolerance: str = "moderate"
    horizon: str = "long"
    preferred_sectors: list[str] = []


class HoldingIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=64)
    quantity: float = Field(..., gt=0)
    avg_price: float = Field(..., ge=0)


def _extract_bearer(authorization: str | None) -> str | None:
    if not isinstance(authorization, str):
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def ensure_access(username: str, authorization: str | None = None) -> str:
    """Enforce JWT verification for registered (password-protected) accounts while keeping 'demo' guest open."""
    uname = (username or "").strip().lower() or "demo"
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=uname).first()
        is_protected = bool(u and u.password_hash)
    if is_protected:
        token = _extract_bearer(authorization)
        if not token:
            raise HTTPException(401, f"Account '{uname}' is password-protected. Please log in.")
        token_user = auth.decode_access_token(token)
        if token_user != uname:
            raise HTTPException(403, "Token does not match the requested user account.")
    return uname


def _make_title(msg: str) -> str:
    clean = " ".join(msg.strip().split())
    return (clean[:49] + "…") if len(clean) > 50 else (clean or "New chat")


def guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ValueError as e:
        raise HTTPException(404, str(e))
    except Exception as e:
        raise HTTPException(502, f"Data provider error: {e}")


# ---------------------------------------------------------------- authentication
@app.post("/api/auth/register")
def register(body: AuthIn):
    try:
        uname = auth.normalize_username(body.username)
        if uname == "demo":
            raise ValueError("'demo' is reserved for guest mode. Please choose your own username.")
        pw_hash = auth.hash_password(body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))

    with SessionLocal() as db:
        existing = db.query(User).filter_by(username=uname).first()
        if existing and existing.password_hash:
            raise HTTPException(409, "Username is already registered. Please log in instead.")
        if existing:
            existing.password_hash = pw_hash
            user_obj = existing
        else:
            user_obj = User(username=uname, password_hash=pw_hash)
            db.add(user_obj)
        db.commit()
        user_dict = user_obj.as_dict()

    return {"token": auth.create_access_token(uname), "user": user_dict}


@app.post("/api/auth/login")
def login(body: AuthIn):
    uname = body.username.strip().lower()
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=uname).first()
        if not u or not u.password_hash or not auth.verify_password(body.password, u.password_hash):
            raise HTTPException(401, "Invalid username or password.")
        user_dict = u.as_dict()
    return {"token": auth.create_access_token(uname), "user": user_dict}


@app.get("/api/auth/me")
def me(authorization: str | None = Header(default=None)):
    token = _extract_bearer(authorization)
    if not token:
        raise HTTPException(401, "Not logged in.")
    uname = auth.decode_access_token(token)
    with SessionLocal() as db:
        u = get_user(db, uname)
        return {"authenticated": True, "user": u.as_dict()}


# ---------------------------------------------------------------- chat & saved question sessions
@app.get("/api/chat/sessions/{username}")
def list_chat_sessions(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        sessions = (
            db.query(ChatSession)
            .filter_by(username=uname)
            .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
            .limit(40)
            .all()
        )
        counts = dict(
            db.query(ChatMessage.session_id, func.count(ChatMessage.id))
            .filter(ChatMessage.username == uname)
            .group_by(ChatMessage.session_id)
            .all()
        )
        return [{**s.as_dict(), "message_count": counts.get(s.id, 0)} for s in sessions]


@app.post("/api/chat/sessions/{username}")
def create_chat_session(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        s = ChatSession(username=uname, title="New chat")
        db.add(s)
        db.commit()
        return {**s.as_dict(), "message_count": 0}


@app.get("/api/chat/sessions/{username}/{session_id}")
def get_chat_session(username: str, session_id: int, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        s = db.query(ChatSession).filter_by(id=session_id, username=uname).first()
        if not s:
            raise HTTPException(404, "Conversation session not found.")
        rows = (
            db.query(ChatMessage)
            .filter_by(username=uname, session_id=session_id)
            .order_by(ChatMessage.id.asc())
            .all()
        )
        return {
            "session": s.as_dict(),
            "messages": [
                {"role": r.role, "content": r.content, "created_at": r.created_at.isoformat() if r.created_at else None}
                for r in rows
            ],
        }


@app.delete("/api/chat/sessions/{username}/{session_id}")
def delete_chat_session(username: str, session_id: int, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        db.query(ChatMessage).filter_by(username=uname, session_id=session_id).delete()
        deleted = db.query(ChatSession).filter_by(id=session_id, username=uname).delete()
        db.commit()
    return {"deleted": deleted, "session_id": session_id}


@app.post("/api/chat")
def chat(body: ChatIn, authorization: str | None = Header(default=None)):
    uname = ensure_access(body.username, authorization)
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Message cannot be empty.")

    with SessionLocal() as db:
        sess = None
        if body.session_id is not None:
            sess = db.query(ChatSession).filter_by(id=body.session_id, username=uname).first()
        if not sess:
            sess = ChatSession(username=uname, title=_make_title(msg))
            db.add(sess)
            db.flush()
        elif sess.title == "New chat":
            sess.title = _make_title(msg)

        rows = (
            db.query(ChatMessage)
            .filter_by(username=uname, session_id=sess.id)
            .order_by(ChatMessage.id.desc())
            .limit(10)
            .all()
        )
        history = [{"role": r.role, "content": r.content} for r in reversed(rows)]
        while history and history[0]["role"] != "user":
            history.pop(0)

        out = agent.chat(uname, msg, history)
        now = datetime.now(timezone.utc)
        sess.updated_at = now
        db.add_all([
            ChatMessage(username=uname, session_id=sess.id, role="user", content=msg, created_at=now),
            ChatMessage(username=uname, session_id=sess.id, role="assistant", content=out["reply"], created_at=now),
        ])
        db.commit()
        return {**out, "session_id": sess.id, "session_title": sess.title}


@app.get("/api/chat/history/{username}")
def chat_history(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter_by(username=uname).order_by(ChatMessage.id.desc()).limit(30).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


@app.delete("/api/chat/history/{username}")
def clear_chat_history(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        deleted = db.query(ChatMessage).filter_by(username=uname).delete()
        db.query(ChatSession).filter_by(username=uname).delete()
        db.commit()
    return {"cleared": deleted}


# ---------------------------------------------------------------- market & stock data
@app.get("/api/status")
def status():
    return {
        "ai_enabled": agent.llm_available(),
        "voice_enabled": agent.voice_available(),
        "disclaimer": DISCLAIMER,
        "market_status": md.nse_market_status(),
    }


@app.post("/api/voice/transcribe")
async def voice_transcribe(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        text = agent.transcribe_audio(raw, content_type=file.content_type or "audio/webm", filename=file.filename or "voice.webm")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Voice transcription error: {e}")
    return {"text": text}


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
def stock(symbol: str, username: str = "demo", authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return guard(tools.analyze_stock, symbol, uname)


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


@app.get("/api/web/search")
def web_search(q: str, limit: int = 6):
    return guard(ws.search_internet, q, max(1, min(limit, 10)))


@app.get("/api/compare")
def compare(a: str, b: str, username: str = "demo", authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return guard(tools.compare_stocks, a, b, uname)


@app.get("/api/top/{sector}")
def top(sector: str, username: str = "demo", authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return guard(tools.top_stocks, sector, 5, uname)


# ---------------------------------------------------------------- user profile, watchlist & portfolio
@app.get("/api/profile/{username}")
def get_profile(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        return get_user(db, uname).as_dict()


@app.put("/api/profile/{username}")
def put_profile(username: str, body: ProfileIn, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    with SessionLocal() as db:
        u = get_user(db, uname)
        u.risk_tolerance, u.horizon = body.risk_tolerance, body.horizon
        u.preferred_sectors = ",".join(s.strip().lower() for s in body.preferred_sectors if s.strip())
        db.commit()
        return u.as_dict()


@app.get("/api/watchlist/{username}")
def watchlist(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return tools.get_watchlist(uname)


@app.post("/api/watchlist/{username}/{symbol}")
def watch_add(username: str, symbol: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return guard(tools.add_to_watchlist, symbol, uname)


@app.delete("/api/watchlist/{username}/{symbol}")
def watch_remove(username: str, symbol: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return tools.remove_from_watchlist(symbol, uname)


@app.get("/api/portfolio/{username}")
def portfolio(username: str, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return tools.get_portfolio(uname)


@app.post("/api/portfolio/{username}")
def portfolio_add(username: str, body: HoldingIn, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return guard(tools.add_holding, body.symbol, body.quantity, body.avg_price, uname)


@app.delete("/api/portfolio/{username}/{holding_id}")
def portfolio_remove(username: str, holding_id: int, authorization: str | None = Header(default=None)):
    uname = ensure_access(username, authorization)
    return tools.remove_holding(holding_id, uname)


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
