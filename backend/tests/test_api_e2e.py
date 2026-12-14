from pathlib import Path
import time
import zipfile

from fastapi.testclient import TestClient
from PIL import Image
from reportlab.pdfgen import canvas

from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.main import create_app
from app.models import AuthSource, User, UserRole
from app.services.pdf.office import office_to_pdf


def _make_pdf(path: Path, pages: int = 2) -> Path:
    c = canvas.Canvas(str(path))
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"Sample Page {i}")
        c.showPage()
    c.save()
    return path


def _make_docx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>AgroDairy Müqavilə — MƏXFİ</w:t></w:r></w:p></w:body></w:document>",
        )
        zf.writestr("docProps/core.xml", "<core><dc:creator>InternalUser</dc:creator></core>")
    return path


def test_office_fallback(tmp_path: Path) -> None:
    docx_in = _make_docx(tmp_path / "contract.docx")
    pdf_out = tmp_path / "contract.pdf"
    assert office_to_pdf(docx_in, pdf_out) >= 1
    assert pdf_out.stat().st_size > 0


def test_full_api_security_and_flows(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "")

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin = User(
            username="adm_e2e",
            full_name="Admin E2E",
            password_hash=hash_password("AdminPass!2026"),
            role=UserRole.ADMIN,
            auth_source=AuthSource.LOCAL,
            is_active=True,
        )
        normal = User(
            username="usr_e2e",
            full_name="User E2E",
            password_hash=hash_password("UserPass!2026"),
            role=UserRole.USER,
            auth_source=AuthSource.LOCAL,
            is_active=True,
        )
        db.add_all([admin, normal])
        db.commit()
    finally:
        db.close()

    app = create_app()
    with TestClient(app) as client:
        # Login & CSRF enforcement
        resp = client.post("/api/v1/auth/login", json={"username": "adm_e2e", "password": "AdminPass!2026"})
        assert resp.status_code == 200
        csrf = resp.json()["csrf_token"]

        # Missing CSRF rejected on state-changing endpoint
        assert client.patch("/api/v1/auth/me/locale", json={"locale": "en"}).status_code == 403
        assert client.patch("/api/v1/auth/me/locale", json={"locale": "en"}, headers={"X-CSRF-Token": csrf}).status_code == 200

        # Session refresh works cleanly on SQLite (as_utc check)
        ref = client.post("/api/v1/auth/refresh")
        assert ref.status_code == 200
        csrf = ref.json()["csrf_token"]

        # Merge PDF job with custom page_plan (reordering pages within & across PDFs) + Preview API
        p1 = _make_pdf(tmp_path / "p1.pdf", 2)
        p2 = _make_pdf(tmp_path / "p2.pdf", 1)
        insp = client.post(
            "/api/v1/tools/inspect-pdf",
            headers={"X-CSRF-Token": csrf},
            files=[
                ("files", ("p1.pdf", p1.read_bytes(), "application/pdf")),
                ("files", ("p2.pdf", p2.read_bytes(), "application/pdf")),
            ],
        )
        assert insp.status_code == 200
        assert [f["page_count"] for f in insp.json()["files"]] == [2, 1]

        m_resp = client.post(
            "/api/v1/tools/merge",
            headers={"X-CSRF-Token": csrf},
            data={
                "output_name": "combined.pdf",
                "page_plan_json": '[{"file_index":1,"page":1,"rotate":0},{"file_index":0,"page":2,"rotate":90},{"file_index":0,"page":1,"rotate":0}]',
            },
            files=[
                ("files", ("p1.pdf", p1.read_bytes(), "application/pdf")),
                ("files", ("p2.pdf", p2.read_bytes(), "application/pdf")),
            ],
        )
        assert m_resp.status_code == 202
        job_id = m_resp.json()["id"]

        for _ in range(40):
            j = client.get(f"/api/v1/jobs/{job_id}").json()
            if j["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert j["status"] == "completed", j
        doc_id = j["output_document_id"]
        assert doc_id

        p_meta = client.get(f"/api/v1/documents/{doc_id}/preview-meta")
        assert p_meta.status_code == 200
        assert p_meta.json()["kind"] == "pdf"
        assert p_meta.json()["preview_pages"] == 3

        p_img = client.get(f"/api/v1/documents/{doc_id}/preview-image?page=1")
        assert p_img.status_code == 200
        assert p_img.headers["content-type"] == "image/png"
        assert p_img.content.startswith(b"\x89PNG")

        # Office-to-PDF & Sanitizer via API
        docx_path = _make_docx(tmp_path / "doc1.docx")
        off_resp = client.post(
            "/api/v1/tools/office-to-pdf",
            headers={"X-CSRF-Token": csrf},
            files={"file": ("doc1.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert off_resp.status_code == 202
        off_id = off_resp.json()["id"]
        for _ in range(40):
            oj = client.get(f"/api/v1/jobs/{off_id}").json()
            if oj["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert oj["status"] == "completed", oj

        san_resp = client.post(
            "/api/v1/tools/sanitize",
            headers={"X-CSRF-Token": csrf},
            data={"strip_annotations": "true"},
            files={"file": ("doc1.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert san_resp.status_code == 202
        san_id = san_resp.json()["id"]
        for _ in range(40):
            sj = client.get(f"/api/v1/jobs/{san_id}").json()
            if sj["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert sj["status"] == "completed", sj

        # Documents list + download + ephemeral purge (default save_to_storage=False)
        docs = client.get("/api/v1/documents").json()
        assert len(docs["items"]) >= 3
        merged_item = next(item for item in docs["items"] if item["id"] == doc_id)
        assert merged_item["save_to_storage"] is False
        assert merged_item["file_available"] is False
        dl = client.get(f"/api/v1/documents/{doc_id}/download")
        assert dl.status_code == 200
        assert dl.content.startswith(b"%PDF-")
        # Default ephemeral document is purged after first download
        assert client.get(f"/api/v1/documents/{doc_id}/download").status_code == 404

        # Opt-in save_to_storage=True: persists across downloads and ephemeral cleanup
        saved_resp = client.post(
            "/api/v1/tools/split",
            headers={"X-CSRF-Token": csrf},
            data={"mode": "range", "ranges": "1", "save_to_storage": "true"},
            files={"file": ("p1.pdf", p1.read_bytes(), "application/pdf")},
        )
        assert saved_resp.status_code == 202
        saved_job_id = saved_resp.json()["id"]
        for _ in range(40):
            sj2 = client.get(f"/api/v1/jobs/{saved_job_id}").json()
            if sj2["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)
        assert sj2["status"] == "completed", sj2
        saved_doc_id = sj2["output_document_id"]
        assert saved_doc_id

        # First download does NOT purge saved document
        dl1 = client.get(f"/api/v1/documents/{saved_doc_id}/download")
        assert dl1.status_code == 200
        assert dl1.content.startswith(b"%PDF-")

        # Ephemeral cleanup does NOT delete saved document
        from app.workers.cleanup_tasks import purge_ephemeral_document_files
        purge_ephemeral_document_files(max_age_seconds=-60)

        # Second download still succeeds and documents list marks it saved & available
        dl2 = client.get(f"/api/v1/documents/{saved_doc_id}/download")
        assert dl2.status_code == 200
        assert dl2.content.startswith(b"%PDF-")
        docs_after = client.get("/api/v1/documents").json()
        saved_item = next(item for item in docs_after["items"] if item["id"] == saved_doc_id)
        assert saved_item["save_to_storage"] is True
        assert saved_item["file_available"] is True

        # Secure File Transfer: create (1-time + password) -> verify -> download -> burned!
        img_path = tmp_path / "big.png"
        Image.new("RGB", (300, 300), (20, 140, 80)).save(img_path)
        tr_resp = client.post(
            "/api/v1/transfers",
            headers={"X-CSRF-Token": csrf},
            data={
                "expires_hours": "24",
                "max_downloads": "1",
                "access_password": "Vault!99",
                "require_auth": "true",
                "note": "Confidential payload",
            },
            files={"file": ("big.png", img_path.read_bytes(), "image/png")},
        )
        assert tr_resp.status_code == 201
        token = tr_resp.json()["share_token"]

        info = client.get(f"/api/v1/transfers/share/{token}")
        assert info.status_code == 200
        assert info.json()["remaining_downloads"] == 1

        assert client.post(f"/api/v1/transfers/share/{token}/verify", data={"password": "wrong"}).status_code == 403
        assert client.post(f"/api/v1/transfers/share/{token}/verify", data={"password": "Vault!99"}).status_code == 200

        tr_dl = client.post(f"/api/v1/transfers/share/{token}/download", data={"password": "Vault!99"})
        assert tr_dl.status_code == 200
        assert tr_dl.content == img_path.read_bytes()

        # Second download must be 404 (burned after 1 download)
        assert client.get(f"/api/v1/transfers/share/{token}").status_code == 404

        # Admin status + JSONL audit logs
        st = client.get("/api/v1/admin/status")
        assert st.status_code == 200
        assert st.json()["max_global_concurrency"] == 10

        logs = client.get("/api/v1/admin/logs")
        assert logs.status_code == 200
        assert len(logs.json()["entries"]) >= 4

        # RBAC check: regular user cannot access admin endpoints
        assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
        u_login = client.post("/api/v1/auth/login", json={"username": "usr_e2e", "password": "UserPass!2026"})
        assert u_login.status_code == 200
        assert client.get("/api/v1/admin/status").status_code == 403
        # IDOR check: regular user cannot download admin's document
        assert client.get(f"/api/v1/documents/{doc_id}/download").status_code == 404
