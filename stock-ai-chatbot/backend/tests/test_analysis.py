"""Offline tests: no network or API keys needed.   Run: pytest backend/tests"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import analysis as an, market_data as md, news as nw, tools  # noqa: E402


def test_symbol_resolution():
    assert md.resolve_symbol("Infosys") == "INFY.NS"
    assert md.resolve_symbol("reliance") == "RELIANCE.NS"
    assert md.resolve_symbol("itc.ns") == "ITC.NS"
    assert md.resolve_symbol("zomato") == "ZOMATO.NS"


def test_find_symbols_in_text():
    assert md.find_symbols("Compare Infosys and Wipro") == ["INFY.NS", "WIPRO.NS"]
    assert md.find_symbols("Should I invest in TCS?")[0] == "TCS.NS"


def test_fundamental_score_strong_vs_weak():
    strong = {"pe": 20, "eps": 90, "roe": 0.30, "profit_margin": 0.20, "revenue_growth": 0.12, "debt_to_equity": 10}
    weak = {"pe": -5, "eps": -3, "roe": 0.02, "profit_margin": -0.1, "revenue_growth": -0.2, "debt_to_equity": 300}
    assert an.score_fundamentals(strong)["score"] == 100
    assert an.score_fundamentals(weak)["score"] == 0


def test_banks_skip_debt_rule():
    r = an.score_fundamentals({"sector": "Financial Services", "debt_to_equity": 900, "roe": 0.16})
    assert not any("Debt/Equity" in x for x in r["reasons"])


def test_technicals_uptrend():
    close = pd.Series(np.linspace(100, 200, 260))
    t = an.technicals(pd.DataFrame({"Close": close}))
    assert t["trend"] == "uptrend" and t["return_1y_pct"] > 0


def test_personalization_penalizes_volatility_for_low_risk():
    tech = {"annual_volatility_pct": 45, "trend": "sideways"}
    out = an.personalize(70, tech, {"sector": "Technology"}, {"risk_tolerance": "low", "horizon": "long", "preferred_sectors": []})
    assert out["adjusted_score"] == 60
    out = an.personalize(70, tech, {"sector": "Technology"}, {"risk_tolerance": "low", "preferred_sectors": ["technology"]})
    assert out["adjusted_score"] == 65


def test_sentiment_lexicon():
    assert nw.sentiment("Profit surges, record growth") > 0
    assert nw.sentiment("Shares plunge after fraud probe") < 0


def test_tool_schemas_hide_username():
    schemas = {s["name"]: s for s in tools.anthropic_schemas()}
    assert "username" not in schemas["analyze_stock"]["input_schema"]["properties"]
    assert schemas["compare_stocks"]["input_schema"]["required"] == ["symbol_a", "symbol_b"]
