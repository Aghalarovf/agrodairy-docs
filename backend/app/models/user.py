from datetime import UTC, datetime
import enum
import secrets
import uuid

from sqlalchemy import Boolean, DateTime, Enum, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def generate_transfer_code() -> str:
    n = secrets.randbelow(900_000_000) + 100_000_000
    s = str(n)
    return f"{s[:3]}-{s[3:6]}-{s[6:]}"


class UserRole(str, enum.Enum):
    ADMIN = "admin"
    USER = "user"


class AuthSource(str, enum.Enum):
    LOCAL = "local"
    AD = "ad"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="user_role"), default=UserRole.USER, nullable=False)
    auth_source: Mapped[AuthSource] = mapped_column(
        Enum(AuthSource, name="auth_source"), default=AuthSource.LOCAL, nullable=False
    )
    preferred_locale: Mapped[str] = mapped_column(String(5), default="az", nullable=False)
    transfer_code: Mapped[str | None] = mapped_column(
        String(16), unique=True, index=True, nullable=True, default=generate_transfer_code
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    documents = relationship("Document", back_populates="owner", cascade="all, delete-orphan")
    jobs = relationship("Job", back_populates="owner", cascade="all, delete-orphan")
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")
