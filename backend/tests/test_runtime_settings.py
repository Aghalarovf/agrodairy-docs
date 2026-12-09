from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.main import create_app
from app.models import AuthSource, User, UserRole


def test_admin_runtime_settings_live_update_and_reset(monkeypatch) -> None:
    tmp_storage = Path(tempfile.mkdtemp(prefix="agrodairy_rt_"))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_storage))
    monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "rt_admin")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "RtAdmin!2026#")
    monkeypatch.setenv("MAX_GLOBAL_CONCURRENCY", "10")
    monkeypatch.setenv("MAX_USER_CONCURRENCY", "5")

    with TestClient(create_app()) as client:
        db = SessionLocal()
        try:
            if not db.query(User).filter(User.username == "rt_admin").first():
                db.add(
                    User(
                        username="rt_admin",
                        full_name="Runtime Admin",
                        password_hash=hash_password("RtAdmin!2026#"),
                        role=UserRole.ADMIN,
                        auth_source=AuthSource.LOCAL,
                        is_active=True,
                    )
                )
            existing_user = db.query(User).filter(User.username == "rt_user").first()
            if not existing_user:
                db.add(
                    User(
                        username="rt_user",
                        full_name="Regular User",
                        password_hash=hash_password("RtUser!2026#"),
                        role=UserRole.USER,
                        auth_source=AuthSource.LOCAL,
                        is_active=True,
                    )
                )
            db.commit()
        finally:
            db.close()

        login = client.post("/api/v1/auth/login", json={"username": "rt_admin", "password": "RtAdmin!2026#"})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf}

        # 1. Initial defaults
        res = client.get("/api/v1/admin/settings")
        assert res.status_code == 200
        data = res.json()
        assert data["values"]["max_global_concurrency"] == 10
        assert data["defaults"]["max_global_concurrency"] == 10
        assert data["overridden_keys"] == []

        # 2. Live update without restart
        patch = client.patch(
            "/api/v1/admin/settings",
            json={
                "max_global_concurrency": 25,
                "max_user_concurrency": 4,
                "max_upload_mb": 100,
                "max_pdf_pages": 1500,
                "login_rate_limit_attempts": 15,
            },
            headers=headers,
        )
        assert patch.status_code == 200
        pdata = patch.json()
        assert pdata["values"]["max_global_concurrency"] == 25
        assert pdata["values"]["max_user_concurrency"] == 4
        assert pdata["values"]["max_upload_mb"] == 100
        assert pdata["values"]["max_pdf_pages"] == 1500
        assert pdata["values"]["login_rate_limit_attempts"] == 15
        assert set(pdata["overridden_keys"]) == {
            "login_rate_limit_attempts",
            "max_global_concurrency",
            "max_pdf_pages",
            "max_upload_mb",
            "max_user_concurrency",
        }
        assert pdata["updated_by"] == "rt_admin"

        # /admin/status reflects live change immediately
        st = client.get("/api/v1/admin/status")
        assert st.status_code == 200
        assert st.json()["max_global_concurrency"] == 25
        assert st.json()["max_user_concurrency"] == 4

        # 3. Cross-field validation rejects invalid combos
        bad_conc = client.patch(
            "/api/v1/admin/settings",
            json={"max_global_concurrency": 3, "max_user_concurrency": 5},
            headers=headers,
        )
        assert bad_conc.status_code == 400

        bad_req = client.patch(
            "/api/v1/admin/settings",
            json={"max_upload_mb": 200, "max_request_mb": 150},
            headers=headers,
        )
        assert bad_req.status_code == 400

        # 4. Reset restores defaults
        reset = client.post("/api/v1/admin/settings/reset", headers=headers)
        assert reset.status_code == 200
        rdata = reset.json()
        assert rdata["values"]["max_global_concurrency"] == 10
        assert rdata["overridden_keys"] == []

        st2 = client.get("/api/v1/admin/status")
        assert st2.status_code == 200
        assert st2.json()["max_global_concurrency"] == 10

        # 5. Audit log recorded update and reset
        logs = client.get("/api/v1/admin/logs").json()["entries"]
        events = {e["event"] for e in logs}
        assert "admin_settings_update" in events
        assert "admin_settings_reset" in events

        # 6. Non-admin RBAC enforcement
        client.post("/api/v1/auth/logout", headers=headers)
        ulogin = client.post("/api/v1/auth/login", json={"username": "rt_user", "password": "RtUser!2026#"})
        assert ulogin.status_code == 200
        uheaders = {"X-CSRF-Token": ulogin.json()["csrf_token"]}
        assert client.get("/api/v1/admin/settings").status_code == 403
        assert client.patch("/api/v1/admin/settings", json={"max_global_concurrency": 15}, headers=uheaders).status_code == 403
        assert client.post("/api/v1/admin/settings/reset", headers=uheaders).status_code == 403

    engine.dispose()
