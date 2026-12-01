import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Resolve SQLite path relative to this file (backend/app/config.py → backend/)
# so the same DB is used regardless of the working directory uvicorn is started from.
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_DB = f"sqlite:///{_BACKEND_DIR / 'stocks.db'}"

DATABASE_URL = os.getenv("DATABASE_URL", _DEFAULT_DB)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-3-5-sonnet-20241022")
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "120"))
DISCLAIMER = (
    "Educational information only, not investment advice. "
    "Markets carry risk; consult a SEBI-registered advisor before investing."
)
