import asyncio
from pathlib import Path
import zipfile

from PIL import Image
import pikepdf

from app.core.crypto import decrypt_file_stream, encrypt_stream_to_file
from app.services.pdf.sanitizer import sanitize_file_metadata


def test_streaming_aes_gcm_roundtrip(tmp_path: Path) -> None:
    payload = b"AgroDairyConfidentialData-" * 100_000
    enc_file = tmp_path / "payload.enc"

    async def _chunks():
        for i in range(0, len(payload), 131_072):
            yield payload[i : i + 131_072]

    size, sha = asyncio.run(encrypt_stream_to_file(_chunks(), enc_file, max_bytes=10 * 1024 * 1024))
    assert size == len(payload)
    assert len(sha) == 64
    assert payload[:64] not in enc_file.read_bytes()

    decrypted = b"".join(decrypt_file_stream(enc_file))
    assert decrypted == payload


def test_sanitizer_strips_pdf_office_and_image_metadata(tmp_path: Path) -> None:
    pdf_in = tmp_path / "dirty.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        pdf.docinfo["/Author"] = "Internal Author"
        pdf.docinfo["/Creator"] = "Secret Corp Tool"
        pdf.save(str(pdf_in))

    pdf_out, mime, pages = sanitize_file_metadata(pdf_in, tmp_path / "clean.pdf")
    assert mime == "application/pdf"
    assert pages == 1
    with pikepdf.open(str(pdf_out)) as cleaned:
        assert "/Author" not in cleaned.docinfo
        assert "/Creator" not in cleaned.docinfo

    docx_in = tmp_path / "report.docx"
    with zipfile.ZipFile(docx_in, "w") as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("docProps/core.xml", "<core><dc:creator>SecretUser</dc:creator></core>")
        zf.writestr("docProps/app.xml", "<app><Company>AgroDairyInternal</Company></app>")
        zf.writestr("word/comments.xml", "<comments>Internal review note</comments>")

    docx_out, docx_mime, _ = sanitize_file_metadata(docx_in, tmp_path / "clean_report.docx")
    assert "wordprocessingml" in docx_mime
    with zipfile.ZipFile(docx_out, "r") as zf:
        assert "SecretUser" not in zf.read("docProps/core.xml").decode("utf-8")
        assert "AgroDairyInternal" not in zf.read("docProps/app.xml").decode("utf-8")
        assert "word/comments.xml" not in zf.namelist()

    img_in = tmp_path / "photo.jpg"
    img = Image.new("RGB", (64, 64), (10, 120, 60))
    exif = img.getexif()
    exif[271] = "SecretCameraMake"
    img.save(img_in, format="JPEG", exif=exif)

    img_out, img_mime, _ = sanitize_file_metadata(img_in, tmp_path / "clean_photo.jpg")
    assert img_mime == "image/jpeg"
    with Image.open(img_out) as clean_img:
        assert 271 not in clean_img.getexif()
