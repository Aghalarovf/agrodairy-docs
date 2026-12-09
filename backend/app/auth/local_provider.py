from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, needs_rehash, verify_password
from app.models.user import AuthSource, User


def authenticate_local(db: Session, username: str, password: str) -> User | None:
    normalized = username.strip().lower()
    user = db.scalar(select(User).where(User.username == normalized))
    if not user or not user.is_active:
        return None
    if user.auth_source != AuthSource.LOCAL or not user.password_hash:
        return None
    if not verify_password(password, user.password_hash):
        return None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
    return user
