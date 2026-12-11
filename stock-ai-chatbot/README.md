# Dalal Desk — AI-Powered Live Indian Stock Market & Financial Research Platform

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?logo=fastapi&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00)
![Voice](https://img.shields.io/badge/Voice-Whisper%20STT%20%2B%20TTS-0E7C4A)
![MCP](https://img.shields.io/badge/MCP-17%20Tools-F2A900)
![License](https://img.shields.io/badge/Use-Educational%20Only-16213A)

**Dalal Desk** is a full-stack Indian equity research assistant, live market terminal, and portfolio tracker built for NSE/BSE retail investors. It combines **live market-wide NSE screening (3,600+ stocks)**, **explainable fundamental & technical scoring**, **real-time internet & financial news search**, **voice input/output (`whisper-large-v3-turbo` + `en-IN` TTS)**, **JWT user authentication with saved conversation threads**, and an **MCP (Model Context Protocol) server** exposing all 17 live tools to external AI clients.

> **Disclaimer:** Educational and research purposes only — not SEBI-registered investment advice.

---

## Key Highlights

- **Live Market Pulse Dashboard**: Real-time Indian indices (`NIFTY 50`, `BSE SENSEX`, `NIFTY BANK`, `NIFTY IT`, `INDIA VIX`), global & macro cues (`S&P 500`, `NASDAQ`, `FTSE 100`, `NIKKEI 225`, `USD/INR`, `Gold`, `Brent Crude`), live 100-stock market breadth, sector heat cards, Top Gainers, Top Losers, and Most Active stocks by turnover, plus an IST NSE session clock (`Open` / `Pre-open` / `Closed`).
- **Live Internet + Market Hybrid AI Agent**: Powered by **Groq** (`qwen/qwen3.8-27b` with automatic 4-model failover) or **Anthropic Claude**, plus a **zero-key rule-based live fallback engine** so the app works even without an LLM API key.
- **Real-Time Web & News Grounding**: Searches live web & news sources (Bing News RSS + DuckDuckGo Web + Google News India RSS) with SSRF-guarded webpage extraction and numbered clickable citations (`[1]`, `[2]`) for RBI policy, upcoming IPOs, SEBI circulars, Union Budget, corporate actions, and earnings commentary.
- **Voice Input & Read-Aloud TTS**: Built-in microphone recording (`MediaRecorder` + Groq `whisper-large-v3-turbo` primed with Indian stock market vocabulary, with `en-IN` Web Speech API fallback) in **Ask AI** and **Stock Lookup**, plus one-click **🔊 Listen** (`speechSynthesis`) on AI replies.
- **Explainable 0–100 Stock Scoring**: Transparent 70% Fundamental + 30% Technical scoring engine adjusted dynamically to each user's **Risk Tolerance**, **Investment Horizon**, and **Preferred Sectors**.
- **Interactive Stock Deep-Dive & Side-by-Side Comparison**: Multi-timeframe charts (`1M`, `3M`, `6M`, `1Y`, `2Y`, `5Y`) with 50-DMA overlay, 52-week range bar, MACD, RSI(14), Bollinger Bands, valuation multiples, analyst consensus targets, and normalized 6-month return comparison charts.
- **JWT Auth & ChatGPT-Style Saved Question Threads**: PBKDF2-HMAC-SHA256 (`260,000` iterations) password hashing, signed `HS256` JWT tokens, multi-session saved conversation threads, plus an instant zero-login `demo` guest workspace.
- **Native MCP Server**: Exposes all 17 live stock, screener, web search, watchlist, and portfolio tools over `stdio` to Claude Desktop, Claude Code, Cursor, or any MCP client.

---

## System Architecture

```
Browser SPA (HTML5 / CSS3 / Vanilla JS / Chart.js / MediaRecorder / Web Speech TTS)
   │
   ├──► REST APIs (FastAPI · backend/app/main.py)
   │       ├─ JWT Auth & Saved Chat Threads ──► SQLite / MySQL (database.py, auth.py)
   │       ├─ Voice STT (/api/voice/transcribe)► Groq Whisper (whisper-large-v3-turbo)
   │       ├─ Market Pulse, Lookup & Compare ─► Live Screener & Quotes (market_data.py, analysis.py)
   │       └─ Ask AI (/api/chat) ─────────────► AI Agent Loop (agent.py: Groq / Claude / Rule Fallback)
   │                                                  │
   │                                                  ▼
   └──► Shared 17-Tool Registry (backend/app/tools.py) ◄── MCP Server (backend/mcp_server.py)
           ├─ Yahoo Finance Batch & EquityQuery Screener (3,600+ NSE stocks)
           ├─ Fundamental + Technical Scoring & Personalization Engine
           ├─ Live Web Search & SSRF-Safe Webpage Reader (web_search.py)
           ├─ Company News & Lexicon Sentiment Engine (news.py)
           └─ User Watchlist, Portfolio P&L & Risk Profile Store
```

---

## Feature Breakdown

| Module | Capabilities | Source File |
|---|---|---|
| **Market Data & NSE Screener** | Live ticker tape, Indian/global indices, macro (`USD/INR`, `Gold`, `Crude`), live NSE screener (`yf.screen`), NIFTY 50 constituent leaderboard, dynamic company-name resolution, thread-safe TTL cache | `backend/app/market_data.py` |
| **Financial & Technical Analysis** | P/E, Forward P/E, EPS, P/B, ROE, ROA, margins, revenue/earnings growth, Debt/Equity (auto-skipped for banks/NBFCs), Beta, Analyst Target, `SMA 20/50/200`, `EMA 20`, `RSI(14)`, `MACD`, `Bollinger Bands`, annualized volatility | `backend/app/analysis.py` |
| **Live Web Search & Reader** | DuckDuckGo HTML + Bing News RSS + Google News India RSS search, direct publisher URL unwrapping, SSRF-protected webpage text extraction | `backend/app/web_search.py` |
| **News & Sentiment** | Live company headlines + financial lexicon sentiment scoring (`positive` / `neutral` / `negative`) | `backend/app/news.py` |
| **AI Agent & Voice STT** | Multi-step tool calling on Groq (`qwen/qwen3.8-27b` + 4-model failover) & Anthropic Claude, Groq `whisper-large-v3-turbo` audio transcription, anti-truncation continuation, forced live-tool grounding, zero-key rule-based engine | `backend/app/agent.py` |
| **Auth & Persistence** | PBKDF2-HMAC-SHA256 password hashing, JWT (`HS256`) bearer protection, auto-migrating SQLAlchemy models (`User`, `ChatSession`, `ChatMessage`, `WatchlistItem`, `Holding`) | `backend/app/auth.py`, `backend/app/database.py` |
| **Unified Tool Registry & MCP** | Auto-generates JSON tool schemas from Python type annotations & docstrings for both in-app LLMs and FastMCP | `backend/app/tools.py`, `backend/mcp_server.py` |
| **Interactive Web UI** | 7 views (`Ask AI` with saved threads, `Market Pulse`, `Stock Lookup`, `Compare`, `Watchlist`, `Portfolio`, `My Profile`), mic voice input & `en-IN` TTS read-aloud, dark/light theme support, question-aware loading steps, GFM table & citation renderer | `frontend/` |

---

## REST API Endpoints

| Group | Method & Route | Description |
|---|---|---|
| **Auth** | `POST /api/auth/register` · `POST /api/auth/login` · `GET /api/auth/me` | Register/login with PBKDF2 password hashing and verify `HS256` JWT |
| **Chat & Threads** | `POST /api/chat` · `GET/POST /api/chat/sessions/{user}` · `GET/DELETE /api/chat/sessions/{user}/{id}` | Multi-session AI chat with live tool execution and persistent threads |
| **Voice** | `POST /api/voice/transcribe` | Multipart audio transcription via Groq `whisper-large-v3-turbo` |
| **Market Pulse** | `GET /api/ticker` · `GET /api/market/overview` · `GET /api/market/movers` · `GET /api/top/{sector}` | Live ticker tape, Indian/global indices, NSE movers, breadth & sector rankings |
| **Stock & Web** | `GET /api/stock/{symbol}` · `GET /api/stock/{symbol}/history` · `GET /api/compare` · `GET /api/news/{symbol}` · `GET /api/web/search` | Deep-dive stock analysis, OHLCV + 50-DMA chart data, comparison, news & web search |
| **User Data** | `GET/PUT /api/profile/{user}` · `GET/POST/DELETE /api/watchlist/{user}...` · `GET/POST/DELETE /api/portfolio/{user}...` | Risk profile personalization, live watchlist, and portfolio unrealized P&L |

---

## Project Structure

```text
stock-ai-chatbot/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI routes, JWT protection, voice upload & static frontend mount
│   │   ├── agent.py         # Groq / Claude tool-calling loop, Whisper STT & rule-based fallback
│   │   ├── auth.py          # PBKDF2-HMAC-SHA256 hashing & JWT token lifecycle
│   │   ├── market_data.py   # Live Yahoo Finance batch feeds, NSE screener & IST clock
│   │   ├── analysis.py      # Technical indicators, explainable scoring & comparison
│   │   ├── web_search.py    # Live internet search & SSRF-safe webpage reader
│   │   ├── news.py          # Company news aggregation & sentiment scoring
│   │   ├── tools.py         # Shared 17-tool registry & automatic schema generator
│   │   ├── database.py      # SQLAlchemy 2.0 ORM models & automatic schema migration
│   │   └── config.py        # Environment & default settings loader
│   ├── tests/
│   │   └── test_analysis.py # Offline pytest suite (14 tests covering scoring, auth, voice, SSRF, APIs)
│   └── mcp_server.py        # FastMCP stdio server exposing all 17 tools
├── frontend/
│   ├── index.html           # Single-page app layout, mic buttons & auth modal
│   ├── style.css            # Responsive light/dark financial terminal styling
│   └── app.js               # Charts, voice recorder + TTS, live dashboards, markdown renderer & JWT state
├── sql/
│   └── schema.sql           # Optional MySQL schema
├── .env.example             # Environment variable template
└── requirements.txt         # Python dependencies
```

---

## Quick Start

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/<your-username>/stock-ai-chatbot.git
cd stock-ai-chatbot

python -m venv .venv
# Windows (PowerShell):
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Environment Variables

```bash
cp .env.example .env
```

Add either a free **Groq API key** (`GROQ_API_KEY=gsk_...` — enables both AI chat and Whisper voice transcription) or an **Anthropic API key** (`ANTHROPIC_API_KEY=sk-ant-...`) in `.env`.
*(Optional: leave both blank to run in zero-key rule-based live data mode.)*

### 3. Run the Application

```bash
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open **[http://localhost:8000](http://localhost:8000)** in your browser.

### 4. Run Automated Tests (100% Offline)

```bash
pytest backend/tests -v
```

---

## Using MySQL Instead of SQLite (Optional)

SQLite (`backend/stocks.db`) works out of the box with zero setup and automatic column migration. To switch to MySQL:

1. Run `sql/schema.sql` on your MySQL instance.
2. Set `DATABASE_URL` in `.env`:
   ```env
   DATABASE_URL=mysql+pymysql://user:password@localhost:3306/stockbot
   ```

---

## Connecting as an MCP Server

Expose all **17** live Indian stock, screener, web search, watchlist, and portfolio tools to Claude Desktop, Claude Code, or Cursor:

```json
{
  "mcpServers": {
    "dalal-desk": {
      "command": "python",
      "args": ["/absolute/path/to/stock-ai-chatbot/backend/mcp_server.py"],
      "cwd": "/absolute/path/to/stock-ai-chatbot/backend"
    }
  }
}
```

### Exposed Tools (17)
`get_market_overview` · `get_market_movers` · `get_nifty50_stocks` · `screen_nse_stocks` · `get_stock_overview` · `analyze_stock` · `compare_stocks` · `get_news_sentiment` · `search_web` · `fetch_webpage` · `top_stocks` · `get_watchlist` · `add_to_watchlist` · `remove_from_watchlist` · `get_portfolio` · `add_holding` · `remove_holding`

---

## How the Explainable Score Works

1. **Fundamentals (70% weight)**: Each available metric (`P/E`, `EPS`, `ROE`, `Profit Margin`, `Revenue Growth`, and `Debt/Equity` — skipped for `Financial Services`) earns `0` (weak), `1` (acceptable), or `2` (strong) points.
2. **Technicals (30% weight)**: Evaluates `Price vs. 200-DMA`, `14-day RSI`, `MACD Histogram`, and `6-Month Return`.
3. **Profile Personalization**: Adjusts the base `0–100` score using the signed-in user's profile (e.g., `-10` for high-volatility stocks on a `low` risk profile, `-8` for downtrends on a `short` horizon, `+5` for matching preferred sectors).
4. **Full Transparency**: Every point is listed under **"Why this score"** alongside a plain-language verdict (`Positive outlook`, `Neutral: worth watching`, or `Cautious`).

---

## Example Prompts to Try (Text or Voice)

- *"How is the market today?"*
- *"List top 10 NIFTY 50 stocks"*
- *"Should I invest in Eternal right now?"*
- *"Compare Infosys and Wipro"*
- *"What are the top banking stocks?"*
- *"Latest RBI repo rate & market impact"*
- *"Upcoming IPOs in India"*
- *"Add HDFC Bank to my watchlist"* / *"How is my portfolio doing?"*

---

## Limitations & Disclaimer

Market data is fetched via Yahoo Finance (`yfinance`) and public news/web feeds, which may carry exchange delays or rate limits. Scores and verdicts are transparent educational heuristics — **not financial predictions or investment advice**. Always consult a SEBI-registered investment advisor before making investment decisions.
