import os
from pathlib import Path
from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(_BACKEND_DIR.parent / ".env", override=True)
_DEFAULT_DB = f"sqlite:///{_BACKEND_DIR / 'stocks.db'}"

DATABASE_URL = os.getenv("DATABASE_URL") or _DEFAULT_DB
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "claude-3-5-sonnet-20241022").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
JWT_SECRET = os.getenv("JWT_SECRET", "dalal-desk-jwt-secret-change-in-prod-2026").strip()
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "168"))
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "120"))
DISCLAIMER = (
    "Educational information only, not investment advice. "
    "Markets carry risk; consult a SEBI-registered advisor before investing."
)
