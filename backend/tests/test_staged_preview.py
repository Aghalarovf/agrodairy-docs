from io import BytesIO
from pathlib import Path
import tempfile
import zipfile

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.main import create_app
from app.models import AuthSource, User, UserRole


def _make_pdf_bytes(pages: int = 2) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf)
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"Preview Page {i}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _make_minimal_docx_bytes(text: str) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
        )
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_preview_staged_pdf_docx_and_text(monkeypatch) -> None:
    tmp_storage = Path(tempfile.mkdtemp(prefix="agrodairy_prev_"))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_storage))

    with TestClient(create_app()) as client:
        db = SessionLocal()
        try:
            if not db.query(User).filter(User.username == "prev_user").first():
                db.add(
                    User(
                        username="prev_user",
                        full_name="Preview User",
                        password_hash=hash_password("PrevUser!2026#"),
                        role=UserRole.USER,
                        auth_source=AuthSource.LOCAL,
                        is_active=True,
                    )
                )
                db.commit()
        finally:
            db.close()

        login = client.post("/api/v1/auth/login", json={"username": "prev_user", "password": "PrevUser!2026#"})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}

        # 1. PDF preview (page 1 & page 2)
        pdf_bytes = _make_pdf_bytes(2)
        r_pdf = client.post(
            "/api/v1/tools/preview-staged",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            data={"page": "2"},
            headers=headers,
        )
        assert r_pdf.status_code == 200
        pdata = r_pdf.json()
        assert pdata["kind"] == "pdf"
        assert pdata["page"] == 2
        assert pdata["page_count"] == 2
        assert pdata["image_data_url"].startswith("data:image/png;base64,")

        # 2. DOCX preview
        docx_bytes = _make_minimal_docx_bytes("AgroDairy Muqavile 2026")
        r_docx = client.post(
            "/api/v1/tools/preview-staged",
            files={
                "file": (
                    "contract.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            headers=headers,
        )
        assert r_docx.status_code == 200
        ddata = r_docx.json()
        assert ddata["kind"] == "office"
        assert "AgroDairy Muqavile 2026" in ddata["text_excerpt"]

        # 3. TXT preview
        r_txt = client.post(
            "/api/v1/tools/preview-staged",
            files={"file": ("notes.txt", b"Salam AgroDairy", "text/plain")},
            headers=headers,
        )
        assert r_txt.status_code == 200
        assert r_txt.json()["kind"] == "text"
        assert "Salam AgroDairy" in r_txt.json()["text_excerpt"]

        # 4. Editor session + text-blocks extraction
        r_sess = client.post(
            "/api/v1/tools/editor/session",
            files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            headers=headers,
        )
        assert r_sess.status_code == 200
        sid = r_sess.json()["session_id"]
        r_tb = client.get(f"/api/v1/tools/editor/session/{sid}/page/1/text-blocks")
        assert r_tb.status_code == 200
        blocks = r_tb.json()["blocks"]
        assert len(blocks) >= 1
        assert any("Preview Page 1" in b["text"] for b in blocks)
        assert blocks[0]["bgColor"].startswith("#")
        assert blocks[0]["color"].startswith("#")

    engine.dispose()


def test_tool_cooldown_blocks_rapid_spam() -> None:
    from app.core.rate_limit import check_and_set_tool_cooldown, reset_tool_cooldowns

    reset_tool_cooldowns()
    ok1, wait1 = check_and_set_tool_cooldown("user-spam-1", cooldown_seconds=3.0)
    assert ok1 is True
    assert wait1 == 0.0

    # Immediate second call for same user must be blocked
    ok2, wait2 = check_and_set_tool_cooldown("user-spam-1", cooldown_seconds=3.0)
    assert ok2 is False
    assert 0.1 <= wait2 <= 3.0

    # Different user is NOT blocked
    ok_other, _ = check_and_set_tool_cooldown("user-other-2", cooldown_seconds=3.0)
    assert ok_other is True
    reset_tool_cooldowns()


def _make_encrypted_pdf_bytes(password: str, pages: int = 2) -> bytes:
    import pikepdf

    raw = _make_pdf_bytes(pages)
    out = BytesIO()
    with pikepdf.open(BytesIO(raw)) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=password, owner=password, R=6))
    return out.getvalue()


def test_encrypted_pdf_preview_inspect_and_split_with_password(monkeypatch) -> None:
    tmp_storage = Path(tempfile.mkdtemp(prefix="agrodairy_enc_"))
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_storage))

    with TestClient(create_app()) as client:
        db = SessionLocal()
        try:
            if not db.query(User).filter(User.username == "enc_user").first():
                db.add(
                    User(
                        username="enc_user",
                        full_name="Encrypted PDF User",
                        password_hash=hash_password("EncUser!2026#"),
                        role=UserRole.USER,
                        auth_source=AuthSource.LOCAL,
                        is_active=True,
                    )
                )
                db.commit()
        finally:
            db.close()

        login = client.post("/api/v1/auth/login", json={"username": "enc_user", "password": "EncUser!2026#"})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}

        enc_pdf = _make_encrypted_pdf_bytes("Secret#2026", pages=2)

        # 1. preview-staged without password -> encrypted=True
        r_no_pw = client.post(
            "/api/v1/tools/preview-staged",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"page": "1"},
            headers=headers,
        )
        assert r_no_pw.status_code == 200
        assert r_no_pw.json()["encrypted"] is True
        assert r_no_pw.json()["image_data_url"] is None

        # 2. preview-staged with wrong password -> 400
        r_bad_pw = client.post(
            "/api/v1/tools/preview-staged",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"page": "1", "pdf_password": "wrong"},
            headers=headers,
        )
        assert r_bad_pw.status_code == 400

        # 3. preview-staged with correct password -> 200 + image
        r_ok_pw = client.post(
            "/api/v1/tools/preview-staged",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"page": "2", "pdf_password": "Secret#2026"},
            headers=headers,
        )
        assert r_ok_pw.status_code == 200
        ok_data = r_ok_pw.json()
        assert ok_data["encrypted"] is False
        assert ok_data["page_count"] == 2
        assert ok_data["image_data_url"].startswith("data:image/png;base64,")

        # 4. inspect-pdf detects encrypted
        r_insp = client.post(
            "/api/v1/tools/inspect-pdf",
            files=[("files", ("locked.pdf", enc_pdf, "application/pdf"))],
            headers=headers,
        )
        assert r_insp.status_code == 200
        assert r_insp.json()["files"][0]["encrypted"] is True

        # 5. split without password -> 400, wrong password -> 400, correct password -> 202
        r_split_no_pw = client.post(
            "/api/v1/tools/split",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"mode": "range", "ranges": "1"},
            headers=headers,
        )
        assert r_split_no_pw.status_code == 400

        r_split_bad_pw = client.post(
            "/api/v1/tools/split",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"mode": "range", "ranges": "1", "pdf_password": "wrong"},
            headers=headers,
        )
        assert r_split_bad_pw.status_code == 400

        r_split_ok = client.post(
            "/api/v1/tools/split",
            files={"file": ("locked.pdf", enc_pdf, "application/pdf")},
            data={"mode": "range", "ranges": "1", "pdf_password": "Secret#2026"},
            headers=headers,
        )
        assert r_split_ok.status_code == 202

        # 6. Document search endpoint works on completed split PDF
        job_id = r_split_ok.json()["id"]
        doc_id = None
        import time

        for _ in range(30):
            jr = client.get(f"/api/v1/jobs/{job_id}")
            if jr.status_code == 200 and jr.json()["status"] == "completed":
                doc_id = jr.json()["output_document_id"]
                break
            time.sleep(0.1)
        assert doc_id is not None

        sr = client.get(f"/api/v1/documents/{doc_id}/search", params={"q": "Preview Page 1"})
        assert sr.status_code == 200
        sdata = sr.json()
        assert sdata["total_matches"] == 1
        assert sdata["matches"][0]["page"] == 1
        assert "Preview Page 1" in sdata["matches"][0]["snippet"]

        # 7. Download purges binary from disk immediately while preserving DB metadata
        dl1 = client.get(f"/api/v1/documents/{doc_id}/download")
        assert dl1.status_code == 200
        assert dl1.content.startswith(b"%PDF-")

        docs_after = client.get("/api/v1/documents")
        assert docs_after.status_code == 200
        doc_item = next(d for d in docs_after.json()["items"] if d["id"] == doc_id)
        assert doc_item["file_available"] is False
        assert doc_item["size_bytes"] > 0
        assert docs_after.json()["total_bytes"] == 0

        dl2 = client.get(f"/api/v1/documents/{doc_id}/download")
        assert dl2.status_code == 404

    engine.dispose()
