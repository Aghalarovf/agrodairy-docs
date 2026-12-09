from pathlib import Path
import zipfile

from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas
import pytest

from app.services.pdf.images import images_to_pdf, pdf_to_images
from app.services.pdf.merge import merge_pdfs
from app.services.pdf.organize import organize_pdf
from app.services.pdf.protect import protect_pdf, unlock_pdf
from app.services.pdf.split import split_pdf


def _make_sample_pdf(path: Path, pages: int = 3) -> Path:
    c = canvas.Canvas(str(path))
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"AgroDairy Sample Page {i}")
        c.showPage()
    c.save()
    return path


def test_merge_and_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    a = _make_sample_pdf(tmp_path / "a.pdf", 2)
    b = _make_sample_pdf(tmp_path / "b.pdf", 3)
    merged = tmp_path / "merged.pdf"

    assert merge_pdfs([a, b], merged) == 5
    assert len(PdfReader(str(merged)).pages) == 5

    split_out, mime, count = split_pdf(merged, tmp_path / "split.pdf", mode="range", ranges="1-2, 5")
    assert mime == "application/pdf"
    assert count == 3
    assert len(PdfReader(str(split_out)).pages) == 3

    zip_out, z_mime, z_count = split_pdf(merged, tmp_path / "each.pdf", mode="each")
    assert z_mime == "application/zip"
    assert z_count == 5
    with zipfile.ZipFile(zip_out) as zf:
        assert len(zf.namelist()) == 5


def test_organize_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    src = _make_sample_pdf(tmp_path / "src.pdf", 4)
    org = tmp_path / "org.pdf"

    count = organize_pdf(src, org, [{"page": 4, "rotate": 90}, {"page": 1, "rotate": 180}])
    assert count == 2
    reader = PdfReader(str(org))
    assert len(reader.pages) == 2
    assert float(reader.pages[0].mediabox.width) > float(reader.pages[0].mediabox.height)


def test_protect_and_unlock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    src = _make_sample_pdf(tmp_path / "src.pdf", 2)
    enc = tmp_path / "enc.pdf"
    dec = tmp_path / "dec.pdf"

    assert protect_pdf(src, enc, user_password="Secret123") == 2
    assert PdfReader(str(enc)).is_encrypted

    with pytest.raises(ValueError):
        unlock_pdf(enc, dec, password="WrongPassword")

    assert unlock_pdf(enc, dec, password="Secret123") == 2
    assert not PdfReader(str(dec)).is_encrypted


def test_images_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    img1 = tmp_path / "one.png"
    img2 = tmp_path / "two.jpg"
    Image.new("RGB", (200, 120), color=(30, 120, 80)).save(img1)
    Image.new("RGB", (200, 120), color=(80, 30, 120)).save(img2)

    pdf_out = tmp_path / "imgs.pdf"
    assert images_to_pdf([img1, img2], pdf_out) == 2

    zip_out, mime, count = pdf_to_images(pdf_out, tmp_path / "pages.zip", image_format="png", dpi=100)
    assert mime == "application/zip"
    assert count == 2
    with zipfile.ZipFile(zip_out) as zf:
        assert len(zf.namelist()) == 2
