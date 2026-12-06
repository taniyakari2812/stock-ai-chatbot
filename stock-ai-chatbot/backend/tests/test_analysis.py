"""Offline tests: no network or API keys needed.   Run: pytest backend/tests"""
import math
import sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import agent, analysis as an, market_data as md, news as nw, tools  # noqa: E402
from app.main import app  # noqa: E402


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
    for expected in ("get_market_overview", "get_market_movers", "remove_holding"):
        assert expected in schemas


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
    with TestClient(app) as client:
        r = client.get("/api/status")
        assert r.status_code == 200
        assert "market_status" in r.json()

        r = client.get("/")
        assert r.status_code == 200
        assert "Dalal Desk" in r.text

        # Holding validation rejects qty <= 0 or negative avg_price
        r = client.post("/api/portfolio/test_user", json={"symbol": "TCS", "quantity": 0, "avg_price": 100})
        assert r.status_code == 422
        r = client.post("/api/portfolio/test_user", json={"symbol": "TCS", "quantity": 5, "avg_price": -10})
        assert r.status_code == 422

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
            s = client.get("/api/stock/TCS?username=test_user")
            assert s.status_code == 200
            data = s.json()
            assert data["symbol"] == "TCS.NS"
            assert data["technicals"]["macd"] is not None

            h = client.get("/api/stock/TCS/history?period=1y")
            assert h.status_code == 200
            assert len(h.json()["dates"]) == 260
            assert len(h.json()["sma50"]) == 260
