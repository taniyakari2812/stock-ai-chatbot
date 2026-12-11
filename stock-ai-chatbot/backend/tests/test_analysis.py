"""Offline tests: no network or API keys needed.   Run: pytest backend/tests"""
import math
import sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from fastapi import HTTPException
from pydantic import ValidationError
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import agent, analysis as an, auth, database as db_mod, main, market_data as md, news as nw, tools, web_search as ws  # noqa: E402


def _mock_df(n: int = 260, start: float = 100.0, end: float = 200.0) -> pd.DataFrame:
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    close = np.linspace(start, end, n)
    return pd.DataFrame(
        {
            "Open": close * 0.99,
            "High": close * 1.01,
            "Low": close * 0.98,
            "Close": close,
            "Volume": np.full(n, 1_000_000.0),
        },
        index=dates,
    )


def test_symbol_resolution():
    assert md.resolve_symbol("Infosys") == "INFY.NS"
    assert md.resolve_symbol("reliance") == "RELIANCE.NS"
    assert md.resolve_symbol("itc.ns") == "ITC.NS"
    assert md.resolve_symbol("zomato") == "ETERNAL.NS"
    assert md.resolve_symbol("eternal") == "ETERNAL.NS"
    assert md.resolve_symbol("nifty") == "^NSEI"


def test_find_symbols_in_text():
    assert md.find_symbols("Compare Infosys and Wipro") == ["INFY.NS", "WIPRO.NS"]
    assert md.find_symbols("Should I invest in TCS?")[0] == "TCS.NS"
    assert md.find_symbols("TELL ME ABOUT TCS") == ["TCS.NS"]
    with patch.object(md, "_resolve_candidate_cached", return_value=None):
        assert md.find_symbols("WHAT ARE THE BEST STOCKS?") == []


def test_clean_num_handles_nan_and_inf():
    assert md._clean_num(float("nan")) is None
    assert md._clean_num(float("inf")) is None
    assert md._clean_num(float("-inf")) is None
    assert md._clean_num(None) is None
    assert md._clean_num(12.3456, 2) == 12.35


def test_fundamental_score_strong_vs_weak():
    strong = {"pe": 20, "eps": 90, "roe": 0.30, "profit_margin": 0.20, "revenue_growth": 0.12, "debt_to_equity": 10}
    weak = {"pe": -5, "eps": -3, "roe": 0.02, "profit_margin": -0.1, "revenue_growth": -0.2, "debt_to_equity": 300}
    assert an.score_fundamentals(strong)["score"] == 100
    assert an.score_fundamentals(weak)["score"] == 0


def test_banks_skip_debt_rule():
    r = an.score_fundamentals({"sector": "Financial Services", "debt_to_equity": 900, "roe": 0.16})
    assert not any("Debt/Equity" in x for x in r["reasons"])


def test_technicals_uptrend_and_indicators():
    t = an.technicals(_mock_df(260, 100, 200))
    assert t["trend"] == "uptrend"
    assert t["return_1y_pct"] > 0
    assert t["sma20"] is not None
    assert t["ema20"] is not None
    assert t["macd"] is not None
    assert t["macd_signal"] is not None
    assert t["macd_hist"] is not None
    assert t["bb_upper"] > t["sma20"] > t["bb_lower"]
    assert not math.isnan(t["rsi14"])


def test_personalization_penalizes_volatility_for_low_risk():
    tech = {"annual_volatility_pct": 45, "trend": "sideways"}
    out = an.personalize(70, tech, {"sector": "Technology"}, {"risk_tolerance": "low", "horizon": "long", "preferred_sectors": []})
    assert out["adjusted_score"] == 60
    out = an.personalize(70, tech, {"sector": "Technology"}, {"risk_tolerance": "low", "preferred_sectors": ["technology"]})
    assert out["adjusted_score"] == 65


def test_sentiment_lexicon():
    assert nw.sentiment("Profit surges, record growth") > 0
    assert nw.sentiment("Shares plunge after fraud probe") < 0


def test_tool_schemas_hide_username_and_expose_all_tools():
    schemas = {s["name"]: s for s in tools.anthropic_schemas()}
    assert "username" not in schemas["analyze_stock"]["input_schema"]["properties"]
    assert schemas["compare_stocks"]["input_schema"]["required"] == ["symbol_a", "symbol_b"]
    for expected in ("get_market_overview", "get_market_movers", "get_nifty50_stocks", "screen_nse_stocks", "search_web", "fetch_webpage", "remove_holding"):
        assert expected in schemas
    assert not agent._is_real_key("")
    assert not agent._is_real_key("your_groq_api_key_here")
    assert agent._is_real_key("gsk_realkey1234567890")
    assert agent._clean_llm_text("<think>internal</think>_(AI model unavailable. Showing rule-based answer.)_\nHello") == "Hello"
    hist = [
        {"role": "user", "content": "q1"},
        {"role": "assistant", "content": "_(AI model unavailable: HTTPStatusError. Showing rule-based answer.)_\nold"},
        {"role": "user", "content": "orphan_user"},
        {"role": "user", "content": "q2"},
        {"role": "assistant", "content": "clean reply"},
        {"role": "user", "content": "trailing_orphan"},
    ]
    assert agent._sanitize_history(hist) == [{"role": "user", "content": "q2"}, {"role": "assistant", "content": "clean reply"}]


def test_fallback_handles_none_watchlist_and_market_routes():
    with patch.dict(tools.REGISTRY, {"get_watchlist": lambda username="demo": {"watchlist": [{"symbol": "TCS.NS", "price": None, "change_pct": None}]}}):
        out = agent.run_fallback("demo", "Show my watchlist")
        assert "TCS.NS" in out["reply"] and "n/a" in out["reply"]

    with patch.object(md, "_resolve_candidate_cached", return_value=None):
        out = agent.run_fallback("demo", "Compare TCS and UnknownCompanyXYZ")
        assert "TCS.NS" in out["reply"] and "second company" in out["reply"]

    mock_ov = {
        "market_status": {"status": "Open", "is_open": True, "ist_time": "12:00 PM IST"},
        "indian_indices": [{"name": "NIFTY 50", "price": 25000.0, "change_pct": 0.5}],
        "global_macro": [{"name": "USD / INR", "price": 85.0, "change_pct": -0.1}],
    }
    with patch.object(md, "market_overview", return_value=mock_ov), \
         patch.object(md, "_resolve_candidate_cached", return_value=None):
        out = agent.run_fallback("demo", "How is nifty today?")
        assert "NIFTY 50" in out["reply"]


def test_api_endpoints_and_validation():
    st = main.status()
    assert "ai_enabled" in st
    assert "market_status" in st
    assert main.FRONTEND.joinpath("index.html").exists()
    assert main.FRONTEND.joinpath("app.js").exists()
    assert main.FRONTEND.joinpath("style.css").exists()

    # Holding validation rejects qty <= 0 or negative avg_price
    with pytest.raises(ValidationError):
        main.HoldingIn(symbol="TCS", quantity=0, avg_price=100)
    with pytest.raises(ValidationError):
        main.HoldingIn(symbol="TCS", quantity=5, avg_price=-10)
    with pytest.raises(HTTPException) as exc:
        main.chat(main.ChatIn(username="test_user", message="   "))
    assert exc.value.status_code == 400

    mock_df = _mock_df(260, 100, 150)
    mock_info = {
        "longName": "Tata Consultancy Services Limited",
        "sector": "Technology",
        "industry": "IT Services",
        "trailingPE": 22.0,
        "trailingEps": 120.0,
        "returnOnEquity": 0.45,
        "profitMargins": 0.19,
        "revenueGrowth": 0.08,
        "debtToEquity": 5.0,
    }
    with patch.object(md, "resolve_symbol_live", return_value="TCS.NS"), \
         patch.object(md, "get_history", return_value=mock_df), \
         patch.object(md, "get_info", return_value=mock_info), \
         patch.object(md, "quote", return_value={"symbol": "TCS.NS", "price": 150.0, "change": 1.0, "change_pct": 0.67, "day_high": 151.0, "day_low": 148.0, "volume": 1000}):
        data = main.stock("TCS", username="test_user")
        assert data["symbol"] == "TCS.NS"
        assert data["technicals"]["macd"] is not None

        h = main.history("TCS", period="1y")
        assert len(h["dates"]) == 260
        assert len(h["sma50"]) == 260

        ov = main.market_overview() if False else None
    mock_ov = {"market_status": md.nse_market_status(), "indian_indices": [], "global_macro": []}
    with patch.object(md, "market_overview", return_value=mock_ov):
        assert "market_status" in main.market_overview()


def test_web_search_helpers_and_ssrf_guard():
    wrapped = "//duckduckgo.com/l/?uddg=https%3A%2F%2Feconomictimes.indiatimes.com%2Fmarkets"
    assert ws._unwrap_ddg_url(wrapped) == "https://economictimes.indiatimes.com/markets"
    bing_wrapped = "http://www.bing.com/news/apiclick.aspx?ref=FexRss&url=https%3a%2f%2fwww.livemint.com%2fmarket%2frbi&c=123"
    assert ws._unwrap_bing_url(bing_wrapped) == "https://www.livemint.com/market/rbi"
    linked = agent._attach_web_sources("Rate raised to 6% [1].", [{"source": "Livemint", "url": "https://www.livemint.com/rbi"}])
    assert "[[1]](https://www.livemint.com/rbi)" in linked and "**Sources:**" in linked
    assert not ws._is_safe_public_url("http://127.0.0.1:8000/api/status")
    assert not ws._is_safe_public_url("http://localhost:8000/")
    assert not ws._is_safe_public_url("file:///C:/Windows/win.ini")
    blocked = ws.read_webpage("http://127.0.0.1:8000/api/status")
    assert "error" in blocked

    mock_web = {"query": "upcoming IPOs in India", "count": 1, "results": [
        {"title": "Upcoming IPO Calendar", "url": "https://example.com/ipo", "snippet": "New mainboard IPOs this week", "source": "example.com"}
    ]}
    with patch.dict(tools.REGISTRY, {"search_web": lambda query="", limit=5: mock_web}), \
         patch.object(md, "find_symbols", return_value=[]):
        out = agent.run_fallback("demo", "What are the upcoming IPOs in India?")
        assert "Upcoming IPO Calendar" in out["reply"] and "https://example.com/ipo" in out["reply"]


def test_jwt_auth_and_saved_chat_sessions():
    test_u = "pytest_auth_user"
    with db_mod.SessionLocal() as db:
        db.query(db_mod.ChatMessage).filter_by(username=test_u).delete()
        db.query(db_mod.ChatSession).filter_by(username=test_u).delete()
        db.query(db_mod.User).filter_by(username=test_u).delete()
        db.commit()

    try:
        # 1. Register new user
        reg = main.register(main.AuthIn(username=test_u, password="securePassword123"))
        assert reg["user"]["username"] == test_u
        assert reg["user"]["is_registered"] is True
        token = reg["token"]
        bearer = f"Bearer {token}"

        # 2. Duplicate registration fails with 409
        with pytest.raises(HTTPException) as dup_exc:
            main.register(main.AuthIn(username=test_u, password="securePassword123"))
        assert dup_exc.value.status_code == 409

        # 3. Wrong password fails with 401; correct password succeeds
        with pytest.raises(HTTPException) as bad_pw:
            main.login(main.AuthIn(username=test_u, password="wrongPassword"))
        assert bad_pw.value.status_code == 401
        lg = main.login(main.AuthIn(username=test_u, password="securePassword123"))
        assert lg["user"]["username"] == test_u

        # 4. Protected endpoints reject missing token (401) and wrong-user token (403)
        with pytest.raises(HTTPException) as unauth:
            main.list_chat_sessions(test_u, authorization=None)
        assert unauth.value.status_code == 401

        other_bearer = f"Bearer {auth.create_access_token('someone_else')}"
        with pytest.raises(HTTPException) as forbid:
            main.list_chat_sessions(test_u, authorization=other_bearer)
        assert forbid.value.status_code == 403

        # 5. Create session, ask question (auto-titles session), retrieve & delete session
        created = main.create_chat_session(test_u, authorization=bearer)
        sid = created["id"]
        assert created["title"] == "New chat"

        with patch.object(agent, "chat", return_value={"reply": "Mock TCS analysis", "tools_used": ["analyze_stock"], "mode": "ai"}):
            c_out = main.chat(
                main.ChatIn(username=test_u, message="Should I invest in TCS for 5 years?", session_id=sid),
                authorization=bearer,
            )
        assert c_out["session_id"] == sid
        assert "Should I invest in TCS" in c_out["session_title"]

        sessions = main.list_chat_sessions(test_u, authorization=bearer)
        assert len(sessions) == 1 and sessions[0]["message_count"] == 2

        detail = main.get_chat_session(test_u, sid, authorization=bearer)
        assert len(detail["messages"]) == 2
        assert detail["messages"][0]["content"] == "Should I invest in TCS for 5 years?"

        main.delete_chat_session(test_u, sid, authorization=bearer)
        assert main.list_chat_sessions(test_u, authorization=bearer) == []
    finally:
        with db_mod.SessionLocal() as db:
            db.query(db_mod.ChatMessage).filter_by(username=test_u).delete()
            db.query(db_mod.ChatSession).filter_by(username=test_u).delete()
            db.query(db_mod.User).filter_by(username=test_u).delete()
            db.commit()


def test_voice_transcription_validation_and_mock():
    st = main.status()
    assert "voice_enabled" in st

    with patch.object(agent, "_provider", return_value=("groq", "gsk_validmockkey12345")):
        with pytest.raises(ValueError):
            agent.transcribe_audio(b"tiny")

        class _FakeResp:
            is_success = True
            status_code = 200
            def json(self):
                return {"text": " Should I invest in HDFC Bank? "}

        with patch("httpx.Client.post", return_value=_FakeResp()) as mock_post:
            text = agent.transcribe_audio(b"0" * 1024, content_type="audio/webm;codecs=opus")
            assert text == "Should I invest in HDFC Bank?"
            assert mock_post.called
