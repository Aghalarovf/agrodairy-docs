from datetime import UTC, datetime, timedelta
import hashlib
import secrets
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
import jwt

from app.core.config import get_settings
from app.core.crypto import derive_subkey
from app.core.runtime_config import get_runtime_settings

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)


def _jwt_signing_key() -> bytes:
    # F-26: Domain-separated signing key derived from SECRET_KEY.
    return derive_subkey(b"agrodairy-jwt-access-v1", b"jwt-access-signing")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def validate_password_policy(password: str) -> None:
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters")
    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_special = any(not c.isalnum() for c in password)
    if not (has_upper and has_lower and has_digit and has_special):
        raise ValueError("Password must include upper, lower, digit, and special characters")


def create_access_token(subject: str, role: str, username: str) -> tuple[str, datetime]:
    settings = get_settings()
    runtime = get_runtime_settings()
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=runtime.jwt_access_expire_minutes)
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "username": username,
        "type": "access",
        "jti": secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    token = jwt.encode(payload, _jwt_signing_key(), algorithm=settings.jwt_algorithm)
    return token, expires


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    payload = jwt.decode(
        token,
        _jwt_signing_key(),
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "role", "exp", "type"]},
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    return payload


def generate_refresh_token() -> tuple[str, str, datetime]:
    settings = get_settings()
    raw = secrets.token_urlsafe(48)
    token_hash = hash_token(raw)
    expires = datetime.now(UTC) + timedelta(days=settings.jwt_refresh_expire_days)
    return raw, token_hash, expires


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)
