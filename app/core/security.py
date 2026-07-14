"""Password hashing + JWT helpers.

Two golden rules:
1. NEVER store the password — store a bcrypt hash. Verify by re-hashing.
2. A JWT is just a signed JSON payload: {"sub": email, "type": ..., "exp": ...}.
   The server verifies it wasn't tampered with using jwt_secret.
"""
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ---------- passwords ----------

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ---------- tokens ----------

def _create_token(subject: str, minutes: int, token_type: str) -> str:
    payload = {
        "sub": subject,
        "type": token_type,  # "access" vs "reset" so they can't be swapped
        "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def create_access_token(email: str) -> str:
    return _create_token(email, settings.access_token_expire_minutes, "access")


def create_reset_token(email: str) -> str:
    return _create_token(email, settings.reset_token_expire_minutes, "reset")


def decode_token(token: str, expected_type: str) -> str | None:
    """Returns the email if valid, else None."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != expected_type:
            return None
        return payload.get("sub")
    except JWTError:
        return None