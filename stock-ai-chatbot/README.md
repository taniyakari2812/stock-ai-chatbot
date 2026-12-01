# Dalal Desk: AI-Powered Indian Stock Market Analysis Chatbot

A chatbot that analyzes NSE-listed companies using live data, explains the numbers in plain language, and tailors
answers to each user's risk profile. Educational use only, not investment advice.

## Features

| Feature | Where it lives |
|---|---|
| Live Indian market data (Yahoo Finance, `.NS` symbols) | `backend/app/market_data.py` |
| Financial analysis: P/E, EPS, ROE, margins, growth, debt, trend, RSI, volatility | `backend/app/analysis.py` |
| News and sentiment | `backend/app/news.py` |
| Stock comparison, sector rankings ("top banking stocks") | `analysis.compare`, `tools.top_stocks` |
| AI explanations and agent (Claude with tool use) | `backend/app/agent.py` |
| Personalized recommendations (risk, horizon, sectors) | `analysis.personalize` + profile tab |
| Watchlist and portfolio with live P&L | `backend/app/tools.py`, `database.py` |
| MCP server exposing every tool to other AI clients | `backend/mcp_server.py` |
| Web UI (chat, lookup with chart, watchlist, portfolio, profile) | `frontend/` |

## Architecture

```
Browser (HTML/CSS/JS)  ->  FastAPI  ->  agent.py  --(tool calls)-->  tools.py  -> market_data / analysis / news / DB
                                           |                              ^
                                       Claude API                         |
                                  (rule-based fallback)        mcp_server.py (same tools over MCP)
```

The **agent** gives the model a set of tools (`analyze_stock`, `compare_stocks`, `top_stocks`,
`get_news_sentiment`, watchlist/portfolio tools). The model decides which to call, reads the live results, and writes the
explanation. Tool schemas are generated from the Python function signatures, so the in-app agent and the MCP
server never drift apart. With no API key the app still works: `run_fallback` routes questions with simple rules.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # add ANTHROPIC_API_KEY for the AI agent
cd backend
uvicorn app.main:app --reload
```
Open http://localhost:8000.

**MySQL:** create the database (`sql/schema.sql`) and set
`DATABASE_URL=mysql+pymysql://user:password@localhost:3306/stockbot` in `.env`. SQLite is the default.

**Tests (no network needed):** `cd backend && pytest`

## MCP server

Lets Claude Desktop, Claude Code or any MCP client use the stock tools directly.

```json
{
  "mcpServers": {
    "indian-stock-analyst": {
      "command": "python",
      "args": ["/absolute/path/to/stock-ai-chatbot/backend/mcp_server.py"],
      "cwd": "/absolute/path/to/stock-ai-chatbot/backend"
    }
  }
}
```

## How the score works

Each available metric earns 0 to 2 points (strong, acceptable, weak). Fundamentals (P/E, EPS, ROE, profit margin,
revenue growth, debt/equity) carry 70% of the score, technicals (price vs 200-day average, RSI, 6-month return) 30%.
Debt/equity is skipped for banks and NBFCs. The user's profile then adjusts the score, for example -10 for volatile
stocks on a low-risk profile, +5 for a preferred sector. Every point is listed in the "Why this score" section, so
the output is explainable. The thresholds are simple and sector-agnostic; tune them in `analysis.py`.

## Example questions

- Should I invest in TCS?
- Compare Infosys and Wipro
- What are the top banking stocks?
- Latest news on Reliance
- Add HDFC Bank to my watchlist / How is my portfolio doing?

## Ideas to extend

- Replace Yahoo Finance with an NSE data vendor for guaranteed uptime
- Swap the lexicon sentiment for an LLM or FinBERT
- Add auth (JWT) instead of the username box, and alerts on watchlist price moves
- Add sector-relative valuation (compare P/E against the sector median)

## Limitations

Yahoo Finance is unofficial: fields can be missing and rate limits apply. Scores are heuristics, not predictions.
