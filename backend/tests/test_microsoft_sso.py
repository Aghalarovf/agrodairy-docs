from datetime import UTC, datetime, timedelta
import json
from urllib.parse import parse_qs, urlparse

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm

from app.auth import microsoft_sso
from app.core.config import get_settings
from app.core.database import engine
from app.main import create_app


def _generate_rsa_jwk(kid: str = "ms-test-key-1"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, {"keys": [public_jwk]}


def test_microsoft_sso_full_oidc_pkce_flow(monkeypatch) -> None:
    tenant = "11111111-2222-3333-4444-555555555555"
    client_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    admin_group_id = "99999999-8888-7777-6666-555555555555"

    # 1. Disabled by default
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        r_cfg = client.get("/api/v1/auth/sso/config")
        assert r_cfg.status_code == 200
        assert r_cfg.json() == {"microsoft_enabled": False}

    # 2. Enable Microsoft SSO with single-tenant + allowed domain + admin group
    monkeypatch.setenv("SSO_MICROSOFT_ENABLED", "true")
    monkeypatch.setenv("SSO_MICROSOFT_TENANT_ID", tenant)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_ID", client_id)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_SECRET", "super-secret-client-value")
    monkeypatch.setenv("SSO_MICROSOFT_ALLOWED_DOMAINS", "agrodairy.az")
    monkeypatch.setenv("SSO_MICROSOFT_ADMIN_GROUP_ID", admin_group_id)
    get_settings.cache_clear()

    private_key, jwks = _generate_rsa_jwk("ms-kid-1")

    with TestClient(create_app()) as client:
        assert client.get("/api/v1/auth/sso/config").json() == {"microsoft_enabled": True}

        # Step A: Initiate login -> 302 redirect to Microsoft authorize endpoint
        r_login = client.get("/api/v1/auth/sso/microsoft/login?locale=az", follow_redirects=False)
        assert r_login.status_code == 302
        loc = r_login.headers["location"]
        parsed = urlparse(loc)
        assert parsed.netloc == "login.microsoftonline.com"
        assert f"/{tenant}/oauth2/v2.0/authorize" in parsed.path
        qs = parse_qs(parsed.query)
        state = qs["state"][0]
        nonce = qs["nonce"][0]
        assert qs["code_challenge_method"][0] == "S256"
        assert len(qs["code_challenge"][0]) >= 40
        assert "sso_state" in client.cookies

        # Step B: State mismatch must be rejected
        r_bad_state = client.get(
            f"/api/v1/auth/sso/microsoft/callback?code=abc&state=wrong-state",
            follow_redirects=False,
        )
        assert r_bad_state.status_code == 302
        assert "sso_error=state_mismatch" in r_bad_state.headers["location"]

        # Re-initiate login to get fresh sso_state cookie
        r_login2 = client.get("/api/v1/auth/sso/microsoft/login?locale=az", follow_redirects=False)
        qs2 = parse_qs(urlparse(r_login2.headers["location"]).query)
        state2 = qs2["state"][0]
        nonce2 = qs2["nonce"][0]

        def _make_id_token(email: str, token_nonce: str, groups: list[str] | None = None) -> str:
            now = datetime.now(UTC)
            payload = {
                "iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
                "aud": client_id,
                "tid": tenant,
                "sub": "ms-oid-user-001",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
                "nonce": token_nonce,
                "email": email,
                "preferred_username": email,
                "name": "Sanan Aghalarov",
            }
            if groups is not None:
                payload["groups"] = groups
            return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "ms-kid-1"})

        # Step C: Unauthorized external domain must be rejected
        monkeypatch.setattr(microsoft_sso, "_get_jwks", lambda _t, force_refresh=False: jwks)
        monkeypatch.setattr(
            microsoft_sso,
            "_exchange_code_for_tokens",
            lambda code, verifier, redirect_uri: {"id_token": _make_id_token("outsider@gmail.com", nonce2)},
        )
        r_bad_dom = client.get(
            f"/api/v1/auth/sso/microsoft/callback?code=okcode&state={state2}",
            follow_redirects=False,
        )
        assert r_bad_dom.status_code == 302
        assert "sso_error=domain_not_allowed" in r_bad_dom.headers["location"]

        # Step D: Valid corporate user in admin group -> full login + dashboard redirect + /me works
        r_login3 = client.get("/api/v1/auth/sso/microsoft/login?locale=az", follow_redirects=False)
        qs3 = parse_qs(urlparse(r_login3.headers["location"]).query)
        state3 = qs3["state"][0]
        nonce3 = qs3["nonce"][0]

        monkeypatch.setattr(
            microsoft_sso,
            "_exchange_code_for_tokens",
            lambda code, verifier, redirect_uri: {
                "id_token": _make_id_token("sanan.aghalarov@agrodairy.az", nonce3, groups=[admin_group_id])
            },
        )
        r_cb = client.get(
            f"/api/v1/auth/sso/microsoft/callback?code=validcode&state={state3}",
            follow_redirects=False,
        )
        assert r_cb.status_code == 302
        assert r_cb.headers["location"].endswith("/az/dashboard")

        r_me = client.get("/api/v1/auth/me")
        assert r_me.status_code == 200
        me_data = r_me.json()
        assert me_data["username"] == "sanan.aghalarov"
        assert me_data["email"] == "sanan.aghalarov@agrodairy.az"
        assert me_data["role"] == "admin"
        assert me_data["auth_source"] == "ad"
        assert bool(me_data["transfer_code"])

    get_settings.cache_clear()
    engine.dispose()
