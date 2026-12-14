from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password, validate_password_policy
from app.models import AuthSource, User, UserRole, generate_transfer_code
from app.utils.storage import ensure_storage_dirs
from app.workers.local_queue import local_queue


def _bootstrap_initial_admin() -> None:
    settings = get_settings()
    if not settings.initial_admin_password or "CHANGE_ME" in settings.initial_admin_password:
        return
    db = SessionLocal()
    try:
        existing = db.scalar(select(User).where(User.role == UserRole.ADMIN))
        if existing:
            return
        validate_password_policy(settings.initial_admin_password)
        admin = User(
            username=settings.initial_admin_username.strip().lower(),
            full_name=settings.initial_admin_fullname,
            password_hash=hash_password(settings.initial_admin_password),
            role=UserRole.ADMIN,
            auth_source=AuthSource.LOCAL,
            is_active=True,
        )
        db.add(admin)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    finally:
        db.close()


def _ensure_user_transfer_codes() -> None:
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("users")}
        if "transfer_code" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN transfer_code VARCHAR(16)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_transfer_code ON users (transfer_code)"))

    db = SessionLocal()
    try:
        missing = list(db.scalars(select(User).where(User.transfer_code.is_(None))))
        for user in missing:
            for _ in range(10):
                code = generate_transfer_code()
                if not db.scalar(select(User).where(User.transfer_code == code)):
                    user.transfer_code = code
                    break
        if missing:
            db.commit()
    finally:
        db.close()


def _ensure_document_save_column() -> None:
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(conn).get_columns("documents")}
        if "save_to_storage" not in cols:
            conn.execute(text("ALTER TABLE documents ADD COLUMN save_to_storage BOOLEAN NOT NULL DEFAULT FALSE"))


def _init_database() -> None:
    # Serialize schema creation, column migrations, and initial admin bootstrap across multi-worker startup.
    if engine.dialect.name == "postgresql":
        with engine.connect() as lock_conn:
            lock_conn.execute(text("SELECT pg_advisory_lock(724910381)"))
            lock_conn.commit()
            try:
                Base.metadata.create_all(bind=engine)
                _ensure_user_transfer_codes()
                _ensure_document_save_column()
                _bootstrap_initial_admin()
            finally:
                lock_conn.execute(text("SELECT pg_advisory_unlock(724910381)"))
                lock_conn.commit()
    else:
        Base.metadata.create_all(bind=engine)
        _ensure_user_transfer_codes()
        _ensure_document_save_column()
        _bootstrap_initial_admin()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_storage_dirs()
    _init_database()
    if get_settings().queue_backend == "local":
        local_queue.start_retention_scheduler()
    try:
        yield
    finally:
        if get_settings().queue_backend == "local":
            local_queue.stop_retention_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    is_prod = settings.environment == "production"

    app = FastAPI(
        title=settings.app_name,
        docs_url=None if is_prod else "/api/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/api/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api_router)
    return app


app = create_app()
