from datetime import UTC, datetime
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, verify_csrf
from app.auth.microsoft_sso import (
    MicrosoftSSOError,
    build_microsoft_authorize_url,
    complete_microsoft_sso_callback,
    create_sso_state_cookie_value,
    generate_pkce_pair,
    is_microsoft_sso_configured,
)
from app.auth.service import allocate_unique_transfer_code, authenticate_user
from app.core.audit_logger import get_audit_logger
from app.core.config import get_settings
from app.core.database import as_utc, get_db
from app.core.runtime_config import get_runtime_settings
from app.core.rate_limit import (
    check_login_rate_limit,
    record_login_failure,
    reset_login_failures,
)
from app.core.security import (
    create_access_token,
    generate_csrf_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_password_policy,
    verify_password,
)
from app.models.token import RefreshToken
from app.models.user import AuthSource, User
from app.schemas.auth import (
    LocaleUpdateRequest,
    LoginRequest,
    LoginResponse,
    PasswordChangeRequest,
    UserProfile,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, access_token: str, refresh_raw: str, csrf_token: str) -> None:
    settings = get_settings()
    runtime = get_runtime_settings()
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=runtime.jwt_access_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_raw,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.jwt_refresh_expire_days * 86400,
        path="/api/v1/auth",
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.jwt_refresh_expire_days * 86400,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie("access_token", path="/")
    response.delete_cookie("refresh_token", path="/api/v1/auth")
    response.delete_cookie("csrf_token", path="/")


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    ip = get_client_ip(request)
    rate_key = f"{ip}:{payload.username.strip().lower()}"
    spray_key = f"spray:{ip}"
    spray_limit = max(25, get_runtime_settings(db).login_rate_limit_attempts * 3)
    allowed, retry_after = check_login_rate_limit(rate_key)
    if allowed:
        allowed, retry_after = check_login_rate_limit(spray_key, max_attempts_override=spray_limit)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after}s",
        )

    audit = get_audit_logger()
    user = authenticate_user(db, payload.username, payload.password)
    if not user:
        record_login_failure(rate_key)
        record_login_failure(spray_key)
        audit.write(
            event="auth_login",
            status="failed",
            username=payload.username.strip().lower(),
            ip=ip,
            error="Invalid credentials",
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    reset_login_failures(rate_key)
    access_token, _ = create_access_token(user.id, user.role.value, user.username)
    refresh_raw, refresh_hash, refresh_exp = generate_refresh_token()
    csrf_token = generate_csrf_token()

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=refresh_exp,
            client_ip=ip,
        )
    )
    db.commit()

    _set_auth_cookies(response, access_token, refresh_raw, csrf_token)
    audit.write(
        event="auth_login",
        status="success",
        user_id=user.id,
        username=user.username,
        role=user.role.value,
        auth_source=user.auth_source.value,
        ip=ip,
    )
    return LoginResponse(user=UserProfile.model_validate(user), csrf_token=csrf_token)


@router.post("/refresh", response_model=LoginResponse)
def refresh_session(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias="refresh_token"),
    db: Session = Depends(get_db),
) -> LoginResponse:
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token")

    token_hash = hash_token(refresh_token)
    stored = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    now = datetime.now(UTC)

    if not stored or stored.revoked or as_utc(stored.expires_at) < now:
        # Revoke all active tokens for this user on suspected reuse of a rotated token.
        if stored and stored.revoked:
            for t in db.scalars(select(RefreshToken).where(RefreshToken.user_id == stored.user_id)):
                t.revoked = True
            db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token invalid")

    user = db.get(User, stored.user_id)
    if not user or not user.is_active:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive")

    # H4 / F-17: Atomically claim the old refresh token before issuing a successor.
    claim = db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == stored.id, RefreshToken.revoked.is_(False))
        .values(revoked=True)
    )
    if claim.rowcount != 1:
        db.execute(update(RefreshToken).where(RefreshToken.user_id == stored.user_id).values(revoked=True))
        db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token already used")

    access_token, _ = create_access_token(user.id, user.role.value, user.username)
    new_raw, new_hash, new_exp = generate_refresh_token()
    csrf_token = generate_csrf_token()

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=new_hash,
            expires_at=new_exp,
            client_ip=get_client_ip(request),
        )
    )
    db.commit()

    _set_auth_cookies(response, access_token, new_raw, csrf_token)
    return LoginResponse(user=UserProfile.model_validate(user), csrf_token=csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def logout(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias="refresh_token"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if refresh_token:
        stored = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token)))
        if stored and stored.user_id == current_user.id:
            stored.revoked = True
            db.commit()

    _clear_auth_cookies(response)
    get_audit_logger().write(
        event="auth_logout",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        auth_source=current_user.auth_source.value,
        ip=get_client_ip(request),
    )


@router.get("/me", response_model=UserProfile)
def me(current_user: User = Depends(get_current_user)) -> UserProfile:
    return UserProfile.model_validate(current_user)


@router.patch("/me/locale", response_model=UserProfile, dependencies=[Depends(verify_csrf)])
def update_locale(
    payload: LocaleUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfile:
    current_user.preferred_locale = payload.locale
    db.commit()
    db.refresh(current_user)
    return UserProfile.model_validate(current_user)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    if current_user.auth_source != AuthSource.LOCAL or not current_user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active Directory passwords must be changed in Active Directory",
        )
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    try:
        validate_password_policy(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    current_user.password_hash = hash_password(payload.new_password)
    # F-16: Revoke all active refresh sessions when a user changes their password.
    db.execute(update(RefreshToken).where(RefreshToken.user_id == current_user.id).values(revoked=True))
    db.commit()


def _resolve_frontend_base() -> str:
    return get_settings().sso_frontend_base_url.strip().rstrip("/")


def _resolve_microsoft_redirect_uri(request: Request) -> str:
    configured = get_settings().sso_microsoft_redirect_uri.strip()
    if configured:
        return configured
    return f"{str(request.base_url).rstrip('/')}/api/v1/auth/sso/microsoft/callback"


@router.get("/sso/config")
def sso_config() -> dict[str, bool]:
    return {"microsoft_enabled": is_microsoft_sso_configured()}


@router.get("/sso/microsoft/login")
def microsoft_sso_login(
    request: Request,
    locale: str = Query(default="az"),
) -> RedirectResponse:
    if not is_microsoft_sso_configured():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Microsoft SSO is not configured",
        )
    safe_locale = locale if locale in ("az", "en", "ru") else "az"
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = generate_pkce_pair()
    redirect_uri = _resolve_microsoft_redirect_uri(request)

    authorize_url = build_microsoft_authorize_url(
        state=state,
        nonce=nonce,
        code_challenge=challenge,
        redirect_uri=redirect_uri,
    )
    cookie_val = create_sso_state_cookie_value(
        state=state,
        nonce=nonce,
        code_verifier=verifier,
        locale=safe_locale,
        redirect_uri=redirect_uri,
    )
    settings = get_settings()
    resp = RedirectResponse(url=authorize_url, status_code=status.HTTP_302_FOUND)
    resp.set_cookie(
        key="sso_state",
        value=cookie_val,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=600,
        path="/api/v1/auth/sso",
    )
    return resp


@router.get("/sso/microsoft/callback")
def microsoft_sso_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    sso_state_cookie: str | None = Cookie(default=None, alias="sso_state"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    ip = get_client_ip(request)
    audit = get_audit_logger()
    fe_base = _resolve_frontend_base()
    fallback_locale = "az"

    def _fail_redirect(err_code: str, locale_str: str = fallback_locale) -> RedirectResponse:
        qs = urlencode({"sso_error": err_code})
        r = RedirectResponse(url=f"{fe_base}/{locale_str}/login?{qs}", status_code=status.HTTP_302_FOUND)
        r.delete_cookie("sso_state", path="/api/v1/auth/sso")
        return r

    if error:
        audit.write(
            event="auth_sso_login",
            status="failed",
            ip=ip,
            error=f"{error}: {(error_description or '')[:160]}",
        )
        return _fail_redirect("microsoft_cancelled")

    if not code or not state:
        return _fail_redirect("missing_code")

    try:
        identity, safe_locale = complete_microsoft_sso_callback(
            code=code,
            returned_state=state,
            state_cookie=sso_state_cookie,
        )
    except MicrosoftSSOError as exc:
        audit.write(event="auth_sso_login", status="failed", ip=ip, error=f"{exc.code}: {exc}")
        return _fail_redirect(exc.code)

    user = db.scalar(select(User).where(User.username == identity.username))
    if user is None and identity.email:
        user = db.scalar(select(User).where(User.email == identity.email))

    if user is None:
        user = User(
            username=identity.username,
            full_name=identity.full_name,
            email=identity.email,
            password_hash=None,
            role=identity.role,
            auth_source=AuthSource.AD,
            transfer_code=allocate_unique_transfer_code(db),
            preferred_locale=safe_locale,
            is_active=True,
        )
        db.add(user)
    else:
        # F-02: Never auto-bind a Microsoft SSO identity to an existing LOCAL account.
        if user.auth_source != AuthSource.AD:
            audit.write(
                event="auth_sso_login",
                status="failed",
                user_id=user.id,
                username=user.username,
                ip=ip,
                error="Local account collision blocked",
            )
            return _fail_redirect("account_conflict", safe_locale)
        if not user.is_active:
            audit.write(
                event="auth_sso_login",
                status="failed",
                user_id=user.id,
                username=user.username,
                ip=ip,
                error="Account disabled",
            )
            return _fail_redirect("account_disabled", safe_locale)
        if not user.transfer_code:
            user.transfer_code = allocate_unique_transfer_code(db)
        user.full_name = identity.full_name
        user.email = identity.email
        if get_settings().sso_microsoft_admin_group_id.strip():
            user.role = identity.role

    user.last_login_at = datetime.now(UTC)
    db.commit()
    db.refresh(user)

    access_token, _ = create_access_token(user.id, user.role.value, user.username)
    refresh_raw, refresh_hash, refresh_exp = generate_refresh_token()
    csrf_token = generate_csrf_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=refresh_exp,
            client_ip=ip,
        )
    )
    db.commit()

    resp = RedirectResponse(url=f"{fe_base}/{safe_locale}/dashboard", status_code=status.HTTP_302_FOUND)
    _set_auth_cookies(resp, access_token, refresh_raw, csrf_token)
    resp.delete_cookie("sso_state", path="/api/v1/auth/sso")
    audit.write(
        event="auth_sso_login",
        status="success",
        user_id=user.id,
        username=user.username,
        role=user.role.value,
        auth_source=user.auth_source.value,
        ip=ip,
    )
    return resp
