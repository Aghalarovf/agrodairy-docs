import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen

import jwt
from jwt.algorithms import RSAAlgorithm

from app.core.config import get_settings
from app.core.crypto import derive_subkey
from app.models.user import UserRole

_JWKS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_JWKS_LOCK = threading.Lock()
_JWKS_TTL_SECONDS = 3600.0
_SSO_STATE_TTL_SECONDS = 600


class MicrosoftSSOError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class MicrosoftIdentity:
    username: str
    full_name: str
    email: str
    role: UserRole


def is_microsoft_sso_configured() -> bool:
    s = get_settings()
    return bool(
        s.sso_microsoft_enabled
        and s.sso_microsoft_tenant_id.strip()
        and s.sso_microsoft_client_id.strip()
        and s.sso_microsoft_client_secret.strip()
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def generate_pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def _sso_state_key() -> bytes:
    # F-26: Domain-separated key for Microsoft OIDC state cookies.
    return derive_subkey(b"agrodairy-ms-sso-state-v1", b"microsoft-sso-state")


def create_sso_state_cookie_value(
    *,
    state: str,
    nonce: str,
    code_verifier: str,
    locale: str,
    redirect_uri: str,
) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "typ": "ms_sso_state",
        "state": state,
        "nonce": nonce,
        "verifier": code_verifier,
        "locale": locale if locale in ("az", "en", "ru") else "az",
        "redirect_uri": redirect_uri,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=_SSO_STATE_TTL_SECONDS)).timestamp()),
    }
    return jwt.encode(payload, _sso_state_key(), algorithm=settings.jwt_algorithm)


def decode_sso_state_cookie(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, _sso_state_key(), algorithms=[settings.jwt_algorithm])
    except jwt.InvalidTokenError as exc:
        raise MicrosoftSSOError("state_expired", "SSO session expired. Please try again.") from exc
    if payload.get("typ") != "ms_sso_state":
        raise MicrosoftSSOError("state_invalid", "Invalid SSO session state.")
    return payload


def build_microsoft_authorize_url(
    *,
    state: str,
    nonce: str,
    code_challenge: str,
    redirect_uri: str,
) -> str:
    s = get_settings()
    tenant = s.sso_microsoft_tenant_id.strip()
    params = {
        "client_id": s.sso_microsoft_client_id.strip(),
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urlencode(params)}"


def _fetch_json(url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 12) -> dict[str, Any]:
    req = UrlRequest(url, data=data, headers=headers or {}, method="POST" if data is not None else "GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise MicrosoftSSOError("token_exchange_failed", f"Microsoft token endpoint returned HTTP {exc.code}: {body}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise MicrosoftSSOError("microsoft_unreachable", f"Failed to reach Microsoft identity service: {exc}") from exc


def _exchange_code_for_tokens(code: str, code_verifier: str, redirect_uri: str) -> dict[str, Any]:
    s = get_settings()
    tenant = s.sso_microsoft_tenant_id.strip()
    token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    form = urlencode(
        {
            "client_id": s.sso_microsoft_client_id.strip(),
            "client_secret": s.sso_microsoft_client_secret.strip(),
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
            "scope": "openid profile email",
        }
    ).encode("utf-8")
    return _fetch_json(
        token_url,
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )


def _get_jwks(tenant: str, *, force_refresh: bool = False) -> dict[str, Any]:
    now = time.monotonic()
    with _JWKS_LOCK:
        cached = _JWKS_CACHE.get(tenant)
        if not force_refresh and cached and (now - cached[0]) < _JWKS_TTL_SECONDS:
            return cached[1]
    jwks_url = f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys"
    jwks = _fetch_json(jwks_url, headers={"Accept": "application/json"})
    with _JWKS_LOCK:
        _JWKS_CACHE[tenant] = (now, jwks)
    return jwks


def _verify_microsoft_id_token(id_token: str, expected_nonce: str) -> dict[str, Any]:
    s = get_settings()
    tenant = s.sso_microsoft_tenant_id.strip()
    client_id = s.sso_microsoft_client_id.strip()

    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.InvalidTokenError as exc:
        raise MicrosoftSSOError("invalid_token", "Malformed Microsoft ID token") from exc

    kid = header.get("kid")
    if not kid:
        raise MicrosoftSSOError("invalid_token", "Microsoft ID token missing key ID")

    jwks = _get_jwks(tenant, force_refresh=False)
    matching_jwk = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if matching_jwk is None:
        jwks = _get_jwks(tenant, force_refresh=True)
        matching_jwk = next((k for k in jwks.get("keys", []) if k.get("kid") == kid), None)
    if matching_jwk is None:
        raise MicrosoftSSOError("invalid_token", "Signing key not found in Microsoft JWKS")

    public_key = RSAAlgorithm.from_jwk(json.dumps(matching_jwk))
    try:
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.InvalidTokenError as exc:
        raise MicrosoftSSOError("invalid_token", f"Microsoft ID token verification failed: {exc}") from exc

    # F-18: Strictly verify BOTH issuer AND tenant ID for single-tenant configurations.
    token_tid = str(claims.get("tid") or "").strip().lower()
    issuer = str(claims.get("iss") or "").strip().lower()
    if tenant.lower() not in ("common", "organizations", "consumers"):
        expected_iss = f"https://login.microsoftonline.com/{tenant.lower()}/v2.0"
        if issuer != expected_iss or token_tid != tenant.lower():
            raise MicrosoftSSOError("tenant_mismatch", "Token issuer or tenant ID does not match configured tenant")
    elif not issuer.startswith("https://login.microsoftonline.com/") or not token_tid:
        raise MicrosoftSSOError("tenant_mismatch", "Unexpected Microsoft token issuer")

    token_nonce = str(claims.get("nonce") or "")
    if not token_nonce or not hmac.compare_digest(token_nonce, expected_nonce):
        raise MicrosoftSSOError("nonce_mismatch", "OIDC nonce verification failed")

    return claims


def complete_microsoft_sso_callback(
    *,
    code: str,
    returned_state: str,
    state_cookie: str | None,
) -> tuple[MicrosoftIdentity, str]:
    if not is_microsoft_sso_configured():
        raise MicrosoftSSOError("sso_disabled", "Microsoft SSO is not enabled")
    if not state_cookie:
        raise MicrosoftSSOError("state_missing", "Missing SSO session cookie. Please retry login.")

    stored = decode_sso_state_cookie(state_cookie)
    expected_state = str(stored.get("state") or "")
    if not expected_state or not hmac.compare_digest(returned_state, expected_state):
        raise MicrosoftSSOError("state_mismatch", "SSO state verification failed.")

    locale = str(stored.get("locale") or "az")
    verifier = str(stored.get("verifier") or "")
    expected_nonce = str(stored.get("nonce") or "")
    redirect_uri = str(stored.get("redirect_uri") or "")

    token_payload = _exchange_code_for_tokens(code, verifier, redirect_uri)
    id_token = token_payload.get("id_token")
    if not id_token:
        raise MicrosoftSSOError("missing_id_token", "Microsoft did not return an ID token")

    claims = _verify_microsoft_id_token(str(id_token), expected_nonce)

    raw_email = str(
        claims.get("email")
        or claims.get("preferred_username")
        or claims.get("upn")
        or ""
    ).strip().lower()
    if not raw_email or "@" not in raw_email:
        raise MicrosoftSSOError("missing_email", "Microsoft account did not provide a valid corporate email")

    s = get_settings()
    allowed_domains = [d.strip().lower() for d in s.sso_microsoft_allowed_domains.split(",") if d.strip()]
    if allowed_domains:
        domain = raw_email.split("@", 1)[1]
        if domain not in allowed_domains:
            raise MicrosoftSSOError("domain_not_allowed", "This corporate email domain is not authorized")

    username = raw_email.split("@", 1)[0]
    full_name = str(claims.get("name") or username).strip()[:120]

    role = UserRole.USER
    admin_group = s.sso_microsoft_admin_group_id.strip().lower()
    groups = claims.get("groups")
    if admin_group and isinstance(groups, list):
        if any(str(g).strip().lower() == admin_group for g in groups):
            role = UserRole.ADMIN

    return MicrosoftIdentity(username=username, full_name=full_name, email=raw_email, role=role), locale
