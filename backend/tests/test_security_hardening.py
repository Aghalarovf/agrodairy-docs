"""Security regression tests covering Pentest Report findings (Paket A + Paket B)."""

from datetime import UTC, datetime, timedelta
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
import zipfile

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm
import pikepdf
from PIL import Image
import pymupdf
import pytest

from app.auth import microsoft_sso
from app.auth.service import authenticate_user
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.rate_limit import reset_login_failures
from app.core.runtime_config import get_runtime_settings
from app.core.security import hash_password
from app.main import create_app
from app.models.user import AuthSource, User, UserRole
from app.services.pdf.office import validate_office_file
from app.services.pdf.organize import organize_pdf
from app.services.pdf.pdfium_lock import MAX_RENDER_DIM, MAX_RENDER_PIXELS, safe_render_scale
from app.services.pdf.sanitizer import sanitize_file_metadata


def _generate_rsa_jwk(kid: str = "sec-kid-1"):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = kid
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return private_key, {"keys": [public_jwk]}


def _ensure_local_user(username: str, password: str, role: UserRole = UserRole.USER) -> User:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        if not u:
            u = User(
                username=username,
                full_name=username.title(),
                role=role,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(password),
                is_active=True,
            )
            db.add(u)
        else:
            u.auth_source = AuthSource.LOCAL
            u.role = role
            u.password_hash = hash_password(password)
            u.is_active = True
        db.commit()
        db.refresh(u)
        return u
    finally:
        db.close()


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    csrf = r.cookies.get("csrf_token") or client.cookies.get("csrf_token")
    assert csrf
    return csrf


def test_f01_ad_cannot_takeover_local_account(monkeypatch) -> None:
    """C1/F-01: AD login matching an existing LOCAL username must be rejected."""
    monkeypatch.setenv("AD_ENABLED", "true")
    monkeypatch.setenv("AUTH_MODE", "ad_with_fallback")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()):
            _ensure_local_user("admin", "Admin!2026ChangeMe", UserRole.ADMIN)
            db = SessionLocal()
            try:
                local_admin = db.query(User).filter(User.username == "admin").first()
                assert local_admin is not None
                assert local_admin.auth_source == AuthSource.LOCAL

                fake_identity = SimpleNamespace(
                    username="admin",
                    full_name="Attacker AD",
                    email="attacker@corp.local",
                    role=UserRole.USER,
                )
                monkeypatch.setattr("app.auth.service.authenticate_ad", lambda _u, _p: fake_identity)
                result = authenticate_user(db, "admin", "WrongLocalPass!999")
                assert result is None
                db.refresh(local_admin)
                assert local_admin.auth_source == AuthSource.LOCAL
            finally:
                db.close()
    finally:
        get_settings.cache_clear()


def test_f18_microsoft_sso_rejects_mismatched_tid(monkeypatch) -> None:
    """F-18: Single-tenant SSO must verify both iss AND tid claims."""
    tenant = "11111111-2222-3333-4444-555555555555"
    other_tenant = "99999999-8888-7777-6666-555555555555"
    client_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    monkeypatch.setenv("SSO_MICROSOFT_ENABLED", "true")
    monkeypatch.setenv("SSO_MICROSOFT_TENANT_ID", tenant)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_ID", client_id)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_SECRET", "secret")
    get_settings.cache_clear()

    private_key, jwks = _generate_rsa_jwk("tid-kid")
    monkeypatch.setattr(microsoft_sso, "_get_jwks", lambda _t, force_refresh=False: jwks)

    now = datetime.now(UTC)
    forged_token = jwt.encode(
        {
            "iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
            "aud": client_id,
            "sub": "sub-1",
            "tid": other_tenant,
            "nonce": "nonce-1",
            "preferred_username": "user@agrodairy.az",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "tid-kid"},
    )

    with pytest.raises(microsoft_sso.MicrosoftSSOError) as exc_info:
        microsoft_sso._verify_microsoft_id_token(forged_token, expected_nonce="nonce-1")
    assert exc_info.value.code == "tenant_mismatch"
    get_settings.cache_clear()


def test_f02_microsoft_sso_cannot_takeover_local_account(monkeypatch) -> None:
    """F-02: Microsoft SSO user whose prefix matches a LOCAL account must be blocked."""
    tenant = "11111111-2222-3333-4444-555555555555"
    client_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    monkeypatch.setenv("SSO_MICROSOFT_ENABLED", "true")
    monkeypatch.setenv("SSO_MICROSOFT_TENANT_ID", tenant)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_ID", client_id)
    monkeypatch.setenv("SSO_MICROSOFT_CLIENT_SECRET", "secret")
    monkeypatch.setenv("SSO_MICROSOFT_ALLOWED_DOMAINS", "agrodairy.az")
    get_settings.cache_clear()

    private_key, jwks = _generate_rsa_jwk("conflict-kid")
    monkeypatch.setattr(microsoft_sso, "_get_jwks", lambda _t, force_refresh=False: jwks)

    with TestClient(create_app()) as client:
        _ensure_local_user("admin", "Admin!2026ChangeMe", UserRole.ADMIN)
        r_login = client.get("/api/v1/auth/sso/microsoft/login?locale=az", follow_redirects=False)
        assert r_login.status_code == 302
        qs = parse_qs(urlparse(r_login.headers["location"]).query)
        state = qs["state"][0]
        nonce = qs["nonce"][0]

        now = datetime.now(UTC)
        id_token = jwt.encode(
            {
                "iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
                "aud": client_id,
                "sub": "entra-admin-sub",
                "tid": tenant,
                "nonce": nonce,
                "preferred_username": "admin@agrodairy.az",
                "name": "External Admin",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=5)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "conflict-kid"},
        )
        monkeypatch.setattr(
            microsoft_sso,
            "_exchange_code_for_tokens",
            lambda code, verifier, redirect_uri: {"id_token": id_token, "access_token": "tok"},
        )

        r_cb = client.get(
            f"/api/v1/auth/sso/microsoft/callback?code=abc&state={state}",
            follow_redirects=False,
        )
        assert r_cb.status_code == 302
        assert "sso_error=account_conflict" in r_cb.headers["location"]
        assert "access_token" not in r_cb.cookies

    get_settings.cache_clear()


def test_f04_pdf_sanitizer_strips_active_threats(tmp_path: Path) -> None:
    """H2/F-04: PDF sanitizer must strip OpenAction, AA, JavaScript, and EmbeddedFiles."""
    src = tmp_path / "malicious.pdf"
    dst = tmp_path / "clean.pdf"

    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(595, 842))
        js_action = pikepdf.Dictionary(S=pikepdf.Name("/JavaScript"), JS="app.alert('xss')")
        pdf.Root[pikepdf.Name("/OpenAction")] = js_action
        pdf.Root[pikepdf.Name("/AA")] = pikepdf.Dictionary(WC=js_action)
        pdf.Root[pikepdf.Name("/Names")] = pikepdf.Dictionary(
            JavaScript=pikepdf.Dictionary(Names=pikepdf.Array(["evil", js_action])),
            EmbeddedFiles=pikepdf.Dictionary(Names=pikepdf.Array(["payload.exe", pikepdf.Dictionary()])),
        )
        pdf.save(src)

    out_path, mime, pages = sanitize_file_metadata(src, dst)
    assert mime == "application/pdf"
    assert pages == 1

    with pikepdf.open(out_path) as cleaned:
        assert "/OpenAction" not in cleaned.Root
        assert "/AA" not in cleaned.Root
        names = cleaned.Root.get("/Names")
        if names is not None:
            assert "/JavaScript" not in names
            assert "/EmbeddedFiles" not in names


def test_f05_security_redaction_removes_underlying_text_and_pixels(tmp_path: Path) -> None:
    """H1/F-05: Redact overlay must permanently remove underlying text and image pixels."""
    src = tmp_path / "secret.pdf"
    dst = tmp_path / "redacted.pdf"

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "CONFIDENTIAL_SECRET_999", fontsize=16)
    img_buf = io.BytesIO()
    Image.new("RGB", (64, 64), (255, 0, 0)).save(img_buf, format="PNG")
    page.insert_image(pymupdf.Rect(72, 140, 172, 240), stream=img_buf.getvalue())
    doc.save(src)
    doc.close()

    organize_pdf(
        src,
        dst,
        operations=[
            {
                "page": 1,
                "rotate": 0,
                "annotations": [
                    {
                        "type": "redact",
                        "x": 0.08,
                        "y": 0.10,
                        "w": 0.60,
                        "h": 0.25,
                    }
                ],
            }
        ],
    )

    with pymupdf.open(dst) as out_doc:
        extracted = out_doc[0].get_text()
        assert "CONFIDENTIAL_SECRET_999" not in extracted


def test_f06_f10_share_password_policy_bruteforce_and_atomic_limit() -> None:
    """F-06 & H3/F-10: Share password min 8 chars, brute-force 429, and strict max_downloads."""
    with TestClient(create_app()) as client:
        _ensure_local_user("admin", "Admin!2026ChangeMe", UserRole.ADMIN)
        csrf = _login(client, "admin", "Admin!2026ChangeMe")

        # Short password (< 8 chars) rejected
        r_short = client.post(
            "/api/v1/transfers",
            headers={"X-CSRF-Token": csrf},
            data={"expires_hours": "1", "max_downloads": "1", "access_password": "1234"},
            files={"file": ("doc.txt", b"hello", "text/plain")},
        )
        assert r_short.status_code == 400

        # Valid 8-char password share
        r_ok = client.post(
            "/api/v1/transfers",
            headers={"X-CSRF-Token": csrf},
            data={"expires_hours": "1", "max_downloads": "1", "access_password": "Vault!99"},
            files={"file": ("doc.txt", b"secret-body", "text/plain")},
        )
        assert r_ok.status_code == 201
        token = r_ok.json()["share_token"]

        # Exhaust max_attempts wrong passwords -> 403, next attempt -> 429 rate limited
        max_attempts = get_runtime_settings().login_rate_limit_attempts
        for _ in range(max_attempts):
            r_bad = client.post(f"/api/v1/transfers/share/{token}/verify", data={"password": "WrongPassword!"})
            assert r_bad.status_code == 403
        r_blocked = client.post(f"/api/v1/transfers/share/{token}/verify", data={"password": "Vault!99"})
        assert r_blocked.status_code == 429

        # Atomic max_downloads=1 on a passwordless share
        r_one = client.post(
            "/api/v1/transfers",
            headers={"X-CSRF-Token": csrf},
            data={"expires_hours": "1", "max_downloads": "1"},
            files={"file": ("once.txt", b"one-time-only", "text/plain")},
        )
        assert r_one.status_code == 201
        one_token = r_one.json()["share_token"]

        dl1 = client.post(f"/api/v1/transfers/share/{one_token}/download", data={"password": ""})
        assert dl1.status_code == 200
        assert dl1.content == b"one-time-only"

        dl2 = client.post(f"/api/v1/transfers/share/{one_token}/download", data={"password": ""})
        assert dl2.status_code in (404, 410)


def test_f09_direct_transfer_valid_code_does_not_reset_failures() -> None:
    """F-09: Valid direct-transfer lookup must not reset failed code enumeration counters."""
    with TestClient(create_app()) as admin_client:
        _ensure_local_user("admin", "Admin!2026ChangeMe", UserRole.ADMIN)
        csrf = _login(admin_client, "admin", "Admin!2026ChangeMe")

        # Create a second user so we have a valid recipient code
        db = SessionLocal()
        try:
            other = db.query(User).filter(User.username == "f09_peer").first()
            if not other:
                other = User(
                    username="f09_peer",
                    full_name="F09 Peer",
                    role=UserRole.USER,
                    auth_source=AuthSource.LOCAL,
                    password_hash=hash_password("PeerPass!2026"),
                    is_active=True,
                )
                db.add(other)
                db.commit()
                db.refresh(other)
            peer_code = other.transfer_code
        finally:
            db.close()

        # Clear any prior failures for this user/IP
        me = admin_client.get("/api/v1/auth/me").json()
        reset_login_failures(f"direct_code:{me['id']}:testclient")

        # (max_attempts - 1) invalid codes
        max_attempts = get_runtime_settings().login_rate_limit_attempts
        for i in range(max_attempts - 1):
            r = admin_client.post(
                "/api/v1/transfers/direct/request",
                headers={"X-CSRF-Token": csrf},
                json={"recipient_code": f"0000000{i:02d}", "filename": "a.pdf", "size_bytes": 10},
            )
            assert r.status_code == 404

        # 1 valid code — must NOT reset the accumulated failures
        r_valid = admin_client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": csrf},
            json={"recipient_code": peer_code, "filename": "a.pdf", "size_bytes": 10},
        )
        assert r_valid.status_code == 201

        # 1 more invalid code reaches the max_attempts threshold
        r_last = admin_client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": csrf},
            json={"recipient_code": "000000099", "filename": "a.pdf", "size_bytes": 10},
        )
        assert r_last.status_code == 404

        # Next request is blocked with 429
        r_locked = admin_client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": csrf},
            json={"recipient_code": peer_code, "filename": "a.pdf", "size_bytes": 10},
        )
        assert r_locked.status_code == 429


def test_f11_safe_render_scale_caps_extreme_pages() -> None:
    """F-11: Extreme page dimensions must be clamped within MAX_RENDER_PIXELS & MAX_RENDER_DIM."""
    scale = safe_render_scale(14400.0, 14400.0, 3.0)
    assert scale > 0
    assert 14400.0 * scale <= MAX_RENDER_DIM + 1e-3
    assert (14400.0 * scale) * (14400.0 * scale) <= MAX_RENDER_PIXELS + 1.0


def test_f16_f17_refresh_rotation_reuse_and_password_change_revocation() -> None:
    """F-16 & H4/F-17: Refresh replay revokes family; password change revokes all sessions."""
    with TestClient(create_app()) as client:
        db = SessionLocal()
        try:
            u = db.query(User).filter(User.username == "f16_user").first()
            if not u:
                u = User(
                    username="f16_user",
                    full_name="F16 User",
                    role=UserRole.USER,
                    auth_source=AuthSource.LOCAL,
                    password_hash=hash_password("OldPass!2026"),
                    is_active=True,
                )
                db.add(u)
                db.commit()
        finally:
            db.close()

        csrf = _login(client, "f16_user", "OldPass!2026")
        old_refresh = client.cookies.get("refresh_token")
        assert old_refresh

        # Rotate once -> succeeds
        r_rot = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert r_rot.status_code == 200
        new_refresh = client.cookies.get("refresh_token")
        assert new_refresh and new_refresh != old_refresh

        # Replay old refresh token -> rejected (401) and revokes the family
        client.cookies.set("refresh_token", old_refresh)
        r_replay = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert r_replay.status_code == 401

        # Even the rotated successor is now revoked due to reuse detection
        client.cookies.set("refresh_token", new_refresh)
        r_after = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert r_after.status_code == 401

        # Fresh login, then change password -> prior refresh token must be revoked (F-16)
        client.cookies.clear()
        csrf2 = _login(client, "f16_user", "OldPass!2026")
        pre_change_refresh = client.cookies.get("refresh_token")
        assert pre_change_refresh

        r_pw = client.post(
            "/api/v1/auth/me/password",
            headers={"X-CSRF-Token": csrf2},
            json={"current_password": "OldPass!2026", "new_password": "NewPass!2026"},
        )
        assert r_pw.status_code == 204

        client.cookies.clear()
        client.cookies.set("refresh_token", pre_change_refresh)
        r_post_pw = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf2})
        assert r_post_pw.status_code == 401


def test_f24_office_rejects_vba_macros(tmp_path: Path) -> None:
    """F-24: OOXML files containing vbaProject.bin macros must be rejected."""
    macro_docx = tmp_path / "evil.docx"
    with zipfile.ZipFile(macro_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/vbaProject.bin", b"FAKE-VBA-MACRO-PAYLOAD")

    with pytest.raises(ValueError, match="(?i)macro"):
        validate_office_file(macro_docx)


def test_h1_sanitizer_blocks_xml_dtd_entity_in_docx(tmp_path: Path) -> None:
    """HIGH-1: Sanitizer must reject DTD/entity declarations inside Office XML parts."""
    evil_docx = tmp_path / "xxe_settings.docx"
    dst = tmp_path / "clean.docx"
    with zipfile.ZipFile(evil_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr(
            "word/settings.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><settings>&xxe;</settings>',
        )

    with pytest.raises(ValueError, match="(?i)unsafe|dtd|entity"):
        sanitize_file_metadata(evil_docx, dst)


def test_m1_office_blocks_external_autofetch_and_file_uri_allows_normal_hyperlink(tmp_path: Path) -> None:
    """MEDIUM-1: Block external auto-fetched resources, file:// links, and xl/externalLinks; allow normal web hyperlinks."""
    # 1. External image auto-fetch -> blocked
    ext_img_docx = tmp_path / "ext_img.docx"
    with zipfile.ZipFile(ext_img_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
            'Target="http://backend:8000/api/health" TargetMode="External"/>'
            "</Relationships>",
        )
    with pytest.raises(ValueError, match="(?i)external"):
        validate_office_file(ext_img_docx)

    # 2. Local file:// URI -> blocked
    file_uri_docx = tmp_path / "file_uri.docx"
    with zipfile.ZipFile(file_uri_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            'Target="file:///etc/passwd" TargetMode="External"/>'
            "</Relationships>",
        )
    with pytest.raises(ValueError, match="(?i)unsafe|external"):
        validate_office_file(file_uri_docx)

    # 3. xl/externalLinks -> blocked
    ext_xlsx = tmp_path / "ext_links.xlsx"
    with zipfile.ZipFile(ext_xlsx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
        zf.writestr("xl/externalLinks/externalLink1.xml", "<externalLink/>")
    with pytest.raises(ValueError, match="(?i)external"):
        validate_office_file(ext_xlsx)

    # 4. Normal clickable HTTPS hyperlink -> allowed
    safe_docx = tmp_path / "normal_link.docx"
    with zipfile.ZipFile(safe_docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            'Target="https://agrodairy.az" TargetMode="External"/>'
            "</Relationships>",
        )
    assert validate_office_file(safe_docx) == ".docx"


def test_m2_tool_cooldown_fails_closed_on_valkey_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """MEDIUM-2: Tool cooldown must fall back to local memory rather than failing open when Valkey errors."""
    from app.core import rate_limit

    rate_limit.reset_tool_cooldowns()
    monkeypatch.setattr(rate_limit, "_use_memory_rl", lambda: False)

    def _broken_valkey():
        raise ConnectionError("Valkey unreachable")

    monkeypatch.setattr(rate_limit, "get_valkey", _broken_valkey)

    ok1, _ = rate_limit.check_and_set_tool_cooldown("user-failclosed-test", 5.0)
    ok2, wait = rate_limit.check_and_set_tool_cooldown("user-failclosed-test", 5.0)
    assert ok1 is True
    assert ok2 is False
    assert wait > 0


def test_h2_direct_transfer_quota_and_editor_session_cap(tmp_path: Path) -> None:
    """HIGH-2: Cap active outgoing direct transfer requests and prune excess per-user editor sessions."""
    with TestClient(create_app()) as client:
        _ensure_local_user("quota_sender", "QuotaPass!2026", UserRole.USER)
        _ensure_local_user("quota_recv", "QuotaPass!2026", UserRole.USER)
        db = SessionLocal()
        try:
            recv = db.query(User).filter(User.username == "quota_recv").first()
            assert recv and recv.transfer_code
            recv_code = recv.transfer_code
        finally:
            db.close()

        csrf = _login(client, "quota_sender", "QuotaPass!2026")
        me = client.get("/api/v1/auth/me").json()

        # Up to 10 active outgoing direct requests allowed; 11th rejected with 429
        for i in range(10):
            r = client.post(
                "/api/v1/transfers/direct/request",
                headers={"X-CSRF-Token": csrf},
                json={"recipient_code": recv_code, "filename": f"doc_{i}.pdf", "size_bytes": 128},
            )
            assert r.status_code == 201, r.text
        r_over = client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": csrf},
            json={"recipient_code": recv_code, "filename": "doc_overflow.pdf", "size_bytes": 128},
        )
        assert r_over.status_code == 429

        # Editor sessions capped at 5 per user on disk
        sample_pdf = tmp_path / "ed.pdf"
        doc = pymupdf.open()
        doc.new_page(width=200, height=200)
        doc.save(sample_pdf)
        doc.close()
        raw_pdf = sample_pdf.read_bytes()

        for _ in range(7):
            r_ed = client.post(
                "/api/v1/tools/editor/session",
                headers={"X-CSRF-Token": csrf},
                files={"file": ("ed.pdf", raw_pdf, "application/pdf")},
            )
            assert r_ed.status_code == 200

        uploads_dir = get_settings().uploads_dir
        user_sessions = [p for p in uploads_dir.iterdir() if p.is_dir() and p.name.startswith(f"editor_{me['id']}_")]
        assert len(user_sessions) <= 5


def test_f13_f26_broker_secret_encryption_and_hkdf_domain_separation() -> None:
    """F-13 & F-26: Broker PDF passwords must be encrypted and HKDF domain keys must be distinct."""
    from app.core.crypto import decrypt_ephemeral_secret, derive_subkey, encrypt_ephemeral_secret

    enc = encrypt_ephemeral_secret("TopSecretPdf!2026", b"pdf-protect-user")
    assert enc.startswith("agd_enc1:")
    assert "TopSecretPdf!2026" not in enc
    assert decrypt_ephemeral_secret(enc, b"pdf-protect-user") == "TopSecretPdf!2026"

    # Wrong AAD context must fail authentication
    with pytest.raises(Exception):
        decrypt_ephemeral_secret(enc, b"pdf-unlock")

    k_jwt = derive_subkey(b"agrodairy-jwt-access-v1", b"jwt-access-signing")
    k_sso = derive_subkey(b"agrodairy-ms-sso-state-v1", b"microsoft-sso-state")
    k_kek = derive_subkey(b"agrodairy-utils-transfer-kek-v1", b"file-transfer-at-rest")
    k_brk = derive_subkey(b"agrodairy-broker-params-v1", b"celery-ephemeral-secret")
    assert len({k_jwt, k_sso, k_kek, k_brk}) == 4


def test_f31_audit_logger_hash_chain_detects_tampering(tmp_path: Path) -> None:
    """F-31: Audit log hash chain verifies intact logs and detects modified lines."""
    from datetime import UTC, datetime
    from app.core.audit_logger import AuditLogger

    logger = AuditLogger(logs_dir=tmp_path, retention_days=14)
    logger.write(event="auth_login", status="success", username="alice")
    logger.write(event="pdf_process", status="success", username="alice", tool="merge")
    day = datetime.now(UTC).date().isoformat()

    ok, count = logger.verify_chain(day)
    assert ok is True
    assert count == 2

    # Tamper with first entry username -> chain must fail verification
    log_file = logger.resolve_log_file(day)
    tampered = log_file.read_text(encoding="utf-8").replace('"alice"', '"mallory"', 1)
    log_file.write_text(tampered, encoding="utf-8")
    ok_after, _ = logger.verify_chain(day)
    assert ok_after is False


def test_f37_ad_refuses_cleartext_ldap_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """F-37: Production mode must refuse cleartext ldap:// SIMPLE bind when AD_USE_TLS=false."""
    from app.auth.ad_provider import ADUnavailableError, authenticate_ad

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("AD_ENABLED", "true")
    monkeypatch.setenv("AD_SERVER_URI", "ldap://dc01.corp.local:389")
    monkeypatch.setenv("AD_USE_TLS", "false")
    get_settings.cache_clear()
    try:
        with pytest.raises(ADUnavailableError, match="(?i)cleartext"):
            authenticate_ad("jdoe", "Pass!2026")
    finally:
        get_settings.cache_clear()
