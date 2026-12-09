from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.ad_provider import ADUnavailableError, authenticate_ad
from app.auth.local_provider import authenticate_local
from app.core.config import get_settings
from app.models.user import AuthSource, User, generate_transfer_code


def allocate_unique_transfer_code(db: Session) -> str:
    for _ in range(20):
        code = generate_transfer_code()
        if not db.scalar(select(User).where(User.transfer_code == code)):
            return code
    return generate_transfer_code()


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    settings = get_settings()
    normalized = username.strip().lower()

    if settings.auth_mode in ("ad_with_fallback", "ad_only") and settings.ad_enabled:
        try:
            ad_identity = authenticate_ad(username, password)
            if ad_identity is not None:
                user = db.scalar(select(User).where(User.username == ad_identity.username))
                if user is None:
                    user = User(
                        username=ad_identity.username,
                        full_name=ad_identity.full_name,
                        email=ad_identity.email,
                        password_hash=None,
                        role=ad_identity.role,
                        auth_source=AuthSource.AD,
                        transfer_code=allocate_unique_transfer_code(db),
                        is_active=True,
                    )
                    db.add(user)
                else:
                    # C1 / F-01: Never bind an AD login to an existing LOCAL account (prevents admin takeover).
                    if user.auth_source != AuthSource.AD:
                        return None
                    if not user.is_active:
                        return None
                    user.full_name = ad_identity.full_name
                    user.email = ad_identity.email
                    if settings.ad_admin_group_dn:
                        user.role = ad_identity.role
                user.last_login_at = datetime.now(UTC)
                db.commit()
                db.refresh(user)
                return user
        except ADUnavailableError:
            if settings.auth_mode == "ad_only":
                return None

    if settings.auth_mode in ("ad_with_fallback", "local_only"):
        local_user = authenticate_local(db, normalized, password)
        if local_user is not None:
            local_user.last_login_at = datetime.now(UTC)
            db.commit()
            db.refresh(local_user)
            return local_user

    return None
