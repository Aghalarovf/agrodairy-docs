from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.main import create_app
from app.models import AuthSource, User, UserRole


def _seed_user(username: str, password: str, role: UserRole = UserRole.USER) -> None:
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.username == username).first():
            db.add(
                User(
                    username=username,
                    full_name=username.upper(),
                    email=f"{username}@agrodairy.az",
                    password_hash=hash_password(password),
                    role=role,
                    auth_source=AuthSource.LOCAL,
                    is_active=True,
                )
            )
            db.commit()
    finally:
        db.close()


def test_feedback_email_and_ticket_workflow(monkeypatch) -> None:
    tmp_storage = Path(tempfile.mkdtemp(prefix="agrodairy_fb_"))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_storage))
    monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "fb_admin")
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "FbAdmin!2026#")

    with TestClient(create_app()) as client:
        _seed_user("fb_admin", "FbAdmin!2026#", UserRole.ADMIN)
        _seed_user("fb_user1", "FbUser1!2026#")
        _seed_user("fb_user2", "FbUser2!2026#")

        # 1. Admin checks default feedback email and updates it live
        admin_login = client.post("/api/v1/auth/login", json={"username": "fb_admin", "password": "FbAdmin!2026#"})
        assert admin_login.status_code == 200
        a_headers = {"X-CSRF-Token": admin_login.json()["csrf_token"]}

        cfg = client.get("/api/v1/feedback/config")
        assert cfg.status_code == 200
        assert cfg.json()["feedback_email"] == "support@agrodairy.az"

        bad_cfg = client.patch("/api/v1/feedback/config", json={"feedback_email": "not-an-email"}, headers=a_headers)
        assert bad_cfg.status_code == 400

        upd_cfg = client.patch("/api/v1/feedback/config", json={"feedback_email": "it-help@agrodairy.az"}, headers=a_headers)
        assert upd_cfg.status_code == 200
        assert upd_cfg.json()["feedback_email"] == "it-help@agrodairy.az"
        assert upd_cfg.json()["updated_by"] == "fb_admin"

        # 2. User 1 logs in, sees updated email, and creates bug + suggestion tickets
        client.post("/api/v1/auth/logout", headers=a_headers)
        u1_login = client.post("/api/v1/auth/login", json={"username": "fb_user1", "password": "FbUser1!2026#"})
        assert u1_login.status_code == 200
        u1_headers = {"X-CSRF-Token": u1_login.json()["csrf_token"]}

        assert client.get("/api/v1/feedback/config").json()["feedback_email"] == "it-help@agrodairy.az"
        assert client.patch("/api/v1/feedback/config", json={"feedback_email": "hack@evil.az"}, headers=u1_headers).status_code == 403

        t1 = client.post(
            "/api/v1/feedback/tickets",
            json={
                "category": "bug",
                "priority": "high",
                "subject": "Merge button lag",
                "message": "PDF merge takes too long on 50 pages.",
                "page_context": "PDF Merge / Split",
            },
            headers=u1_headers,
        )
        assert t1.status_code == 201
        t1_data = t1.json()
        assert t1_data["ticket_number"].startswith("TKT-")
        assert t1_data["status"] == "open"

        t2 = client.post(
            "/api/v1/feedback/tickets",
            json={
                "category": "suggestion",
                "priority": "low",
                "subject": "Dark mode",
                "message": "Please add optional dark theme.",
            },
            headers=u1_headers,
        )
        assert t2.status_code == 201

        # 3. User 2 creates a complaint ticket and cannot see User 1's tickets (IDOR check)
        client.post("/api/v1/auth/logout", headers=u1_headers)
        u2_login = client.post("/api/v1/auth/login", json={"username": "fb_user2", "password": "FbUser2!2026#"})
        assert u2_login.status_code == 200
        u2_headers = {"X-CSRF-Token": u2_login.json()["csrf_token"]}

        t3 = client.post(
            "/api/v1/feedback/tickets",
            json={
                "category": "complaint",
                "priority": "medium",
                "subject": "OCR timeout",
                "message": "Scanned PDF timed out after upload.",
            },
            headers=u2_headers,
        )
        assert t3.status_code == 201

        u2_list = client.get("/api/v1/feedback/tickets?scope=all")
        assert u2_list.status_code == 200
        assert u2_list.json()["total_count"] == 1
        assert u2_list.json()["items"][0]["id"] == t3.json()["id"]

        # Regular user cannot update or delete tickets
        assert (
            client.patch(
                f"/api/v1/feedback/tickets/{t1_data['id']}",
                json={"status": "resolved", "admin_reply": "Fixed"},
                headers=u2_headers,
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/feedback/tickets/{t1_data['id']}", headers=u2_headers).status_code == 403

        # 4. Admin lists all tickets, filters, resolves t1 with reply, and deletes t2
        client.post("/api/v1/auth/logout", headers=u2_headers)
        admin_login2 = client.post("/api/v1/auth/login", json={"username": "fb_admin", "password": "FbAdmin!2026#"})
        a_headers2 = {"X-CSRF-Token": admin_login2.json()["csrf_token"]}

        all_tickets = client.get("/api/v1/feedback/tickets?scope=all")
        assert all_tickets.status_code == 200
        assert all_tickets.json()["total_count"] == 3
        assert all_tickets.json()["open_count"] == 3

        bugs_only = client.get("/api/v1/feedback/tickets?scope=all&category=bug")
        assert bugs_only.status_code == 200
        assert len(bugs_only.json()["items"]) == 1

        resolved = client.patch(
            f"/api/v1/feedback/tickets/{t1_data['id']}",
            json={"status": "resolved", "admin_reply": "Optimized merge worker."},
            headers=a_headers2,
        )
        assert resolved.status_code == 200
        rdata = resolved.json()
        assert rdata["status"] == "resolved"
        assert rdata["admin_reply"] == "Optimized merge worker."
        assert rdata["handled_by"] == "fb_admin"
        assert rdata["resolved_at"] is not None

        deleted = client.delete(f"/api/v1/feedback/tickets/{t2.json()['id']}", headers=a_headers2)
        assert deleted.status_code == 204

        after_admin = client.get("/api/v1/feedback/tickets?scope=all").json()
        assert after_admin["total_count"] == 2
        assert after_admin["resolved_count"] == 1
        assert after_admin["open_count"] == 1

        # Audit logs recorded all feedback events
        events = {e["event"] for e in client.get("/api/v1/admin/logs").json()["entries"]}
        assert {
            "feedback_email_update",
            "feedback_ticket_create",
            "feedback_ticket_update",
            "feedback_ticket_delete",
        }.issubset(events)

        # 5. User 1 sees the admin reply on their resolved ticket
        client.post("/api/v1/auth/logout", headers=a_headers2)
        client.post("/api/v1/auth/login", json={"username": "fb_user1", "password": "FbUser1!2026#"})
        u1_list = client.get("/api/v1/feedback/tickets?scope=mine").json()
        assert u1_list["total_count"] == 1
        assert u1_list["items"][0]["status"] == "resolved"
        assert u1_list["items"][0]["admin_reply"] == "Optimized merge worker."

    engine.dispose()
