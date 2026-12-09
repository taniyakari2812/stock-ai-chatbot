"""Password hashing (PBKDF2-HMAC-SHA256) and JWT authentication helpers."""
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import re
import secrets
import jwt
from fastapi import HTTPException
from .config import JWT_SECRET, JWT_EXPIRY_HOURS

_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.\-]{2,31}$")
_ITERATIONS = 260_000


def normalize_username(raw: str) -> str:
    u = (raw or "").strip().lower()
    if not _USERNAME_RE.match(u):
        raise ValueError("Username must be 3–32 characters (lowercase letters, numbers, '_', '-', '.').")
    return u


def hash_password(password: str) -> str:
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters long.")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not password or not stored_hash:
        return False
    try:
        algo, iters_s, salt, hex_digest = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s))
        return hmac.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


def create_access_token(username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=JWT_EXPIRY_HOURS)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def decode_access_token(token: str) -> str:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        sub = payload.get("sub")
        if not sub:
            raise HTTPException(401, "Invalid authentication token.")
        return str(sub)
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Session expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid authentication token.")
