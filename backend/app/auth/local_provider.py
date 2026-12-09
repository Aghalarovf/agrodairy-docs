from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, needs_rehash, verify_password
from app.models.user import AuthSource, User

# F-25: Pre-computed dummy Argon2id hash to equalize response time on unknown usernames.
_DUMMY_PASSWORD_HASH: str | None = None


def _get_dummy_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("Dummy!Timing#Mitigation2026")
    return _DUMMY_PASSWORD_HASH


def authenticate_local(db: Session, username: str, password: str) -> User | None:
    normalized = username.strip().lower()
    user = db.scalar(select(User).where(User.username == normalized))
    if not user or not user.is_active or user.auth_source != AuthSource.LOCAL or not user.password_hash:
        verify_password(password, _get_dummy_hash())
        return None
    if not verify_password(password, user.password_hash):
        return None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
    return user
