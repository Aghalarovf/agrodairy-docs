from pathlib import Path

from fastapi.testclient import TestClient

from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.main import create_app
from app.models import AuthSource, User, UserRole


def test_direct_code_handshake_and_encrypted_relay(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "")

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        alice = User(
            username="alice_tx",
            full_name="Alice Sender",
            password_hash=hash_password("AlicePass!2026"),
            role=UserRole.USER,
            auth_source=AuthSource.LOCAL,
            is_active=True,
        )
        bob = User(
            username="bob_rx",
            full_name="Bob Receiver",
            password_hash=hash_password("BobPass!2026"),
            role=UserRole.USER,
            auth_source=AuthSource.LOCAL,
            is_active=True,
        )
        db.add_all([alice, bob])
        db.commit()
    finally:
        db.close()

    app = create_app()
    with TestClient(app) as alice_client, TestClient(app) as bob_client:
        a_login = alice_client.post("/api/v1/auth/login", json={"username": "alice_tx", "password": "AlicePass!2026"})
        b_login = bob_client.post("/api/v1/auth/login", json={"username": "bob_rx", "password": "BobPass!2026"})
        assert a_login.status_code == 200 and b_login.status_code == 200
        a_csrf = a_login.json()["csrf_token"]
        b_csrf = b_login.json()["csrf_token"]

        bob_feed = bob_client.get("/api/v1/transfers/direct/feed").json()
        bob_code = bob_feed["my_code"]
        assert len(bob_code) == 11 and bob_code.count("-") == 2

        payload = b"AgroDairy-Direct-Encrypted-Payload-2026" * 500

        # Cannot send to own code
        alice_code = alice_client.get("/api/v1/transfers/direct/feed").json()["my_code"]
        self_req = alice_client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": a_csrf},
            json={"recipient_code": alice_code, "filename": "report.pdf", "size_bytes": len(payload)},
        )
        assert self_req.status_code == 400

        # Alice sends handshake offer to Bob (accepts code without dashes too)
        req_resp = alice_client.post(
            "/api/v1/transfers/direct/request",
            headers={"X-CSRF-Token": a_csrf},
            json={
                "recipient_code": bob_code.replace("-", ""),
                "filename": "Hesabat_2026.pdf",
                "size_bytes": len(payload),
                "note": "Təcili baxın",
            },
        )
        assert req_resp.status_code == 201
        tx_id = req_resp.json()["id"]
        assert req_resp.json()["status"] == "pending_approval"

        # Alice cannot upload BEFORE Bob accepts
        early_up = alice_client.post(
            f"/api/v1/transfers/direct/{tx_id}/upload",
            headers={"X-CSRF-Token": a_csrf},
            files={"file": ("Hesabat_2026.pdf", payload, "application/pdf")},
        )
        assert early_up.status_code == 400

        # Bob sees pending request and accepts
        bob_inbox = bob_client.get("/api/v1/transfers/direct/feed").json()
        assert bob_inbox["pending_incoming_count"] == 1
        acc = bob_client.post(f"/api/v1/transfers/direct/{tx_id}/accept", headers={"X-CSRF-Token": b_csrf})
        assert acc.status_code == 200
        assert acc.json()["status"] == "accepted"

        # Alice uploads encrypted payload to central server
        up = alice_client.post(
            f"/api/v1/transfers/direct/{tx_id}/upload",
            headers={"X-CSRF-Token": a_csrf},
            files={"file": ("Hesabat_2026.pdf", payload, "application/pdf")},
        )
        assert up.status_code == 200
        assert up.json()["status"] == "ready"

        # Missing CSRF token on download must be rejected (F-20)
        assert bob_client.post(f"/api/v1/transfers/direct/{tx_id}/download").status_code == 403

        # Alice cannot download Bob's incoming payload (IDOR check)
        assert alice_client.post(
            f"/api/v1/transfers/direct/{tx_id}/download",
            headers={"X-CSRF-Token": a_csrf},
        ).status_code == 404

        # Bob downloads decrypted payload (with CSRF token) and relay file is immediately burned
        dl = bob_client.post(
            f"/api/v1/transfers/direct/{tx_id}/download",
            data={"csrf_token": b_csrf},
        )
        assert dl.status_code == 200
        assert dl.content == payload

        # Second download is rejected (already completed & burned)
        assert bob_client.post(
            f"/api/v1/transfers/direct/{tx_id}/download",
            headers={"X-CSRF-Token": b_csrf},
        ).status_code == 404

        # Bob rotates his 9-digit transfer code
        rot = bob_client.post("/api/v1/transfers/direct/code/rotate", headers={"X-CSRF-Token": b_csrf})
        assert rot.status_code == 200
        assert rot.json()["my_code"] != bob_code
