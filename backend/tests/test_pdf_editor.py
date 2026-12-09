from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from app.services.pdf.organize import organize_pdf


def _make_pdf(path: Path, pages: int = 3) -> Path:
    c = canvas.Canvas(str(path))
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"Editor Base Page {i}")
        c.showPage()
    c.save()
    return path


def test_full_pdf_editor_operations(tmp_path: Path) -> None:
    src = _make_pdf(tmp_path / "base.pdf", 3)
    stamp_png = tmp_path / "sig.png"
    Image.new("RGBA", (180, 60), (10, 120, 70, 200)).save(stamp_png, format="PNG")
    out = tmp_path / "edited.pdf"

    operations = [
        {
            "page": 3,
            "rotate": 0,
            "crop": {"top": 0.02, "bottom": 0.02, "left": 0.02, "right": 0.02},
            "annotations": [
                {"type": "whiteout", "x": 0.08, "y": 0.08, "w": 0.35, "h": 0.05},
                {
                    "type": "text",
                    "x": 0.08,
                    "y": 0.08,
                    "w": 0.45,
                    "h": 0.06,
                    "text": "Təsdiq edilmiş yeni mətn — ƏĞŞÇÖÜİ",
                    "fontSize": 14,
                    "bold": True,
                    "color": "#047857",
                    "bgColor": "#FFFFFF",
                },
                {"type": "redact", "x": 0.1, "y": 0.25, "w": 0.3, "h": 0.04, "color": "#000000"},
                {"type": "highlight", "x": 0.1, "y": 0.35, "w": 0.4, "h": 0.03, "color": "#FACC15", "opacity": 0.35},
                {"type": "stamp", "x": 0.6, "y": 0.12, "w": 0.28, "h": 0.08, "text": "TƏSDİQ EDİLDİ", "color": "#DC2626", "angle": -15},
                {
                    "type": "draw",
                    "color": "#1E3A8A",
                    "strokeWidth": 2.5,
                    "points": [{"x": 0.15, "y": 0.7}, {"x": 0.25, "y": 0.68}, {"x": 0.35, "y": 0.73}],
                },
                {"type": "image", "x": 0.55, "y": 0.72, "w": 0.28, "h": 0.1, "imageKey": "sig_1"},
            ],
        },
        {"blank": True, "rotate": 0, "annotations": [{"type": "text", "x": 0.1, "y": 0.1, "w": 0.6, "h": 0.1, "text": "Boş əlavə səhifə"}]},
        {"page": 1, "rotate": 90, "annotations": []},
        {"page": 1, "rotate": 0, "annotations": []},
    ]

    total = organize_pdf(
        src,
        out,
        operations,
        global_options={"headerText": "AgroDairy MMC — Rəsmi Sənəd", "footerText": "Daxili istifadə üçün", "addPageNumbers": True},
        image_map={"sig_1": stamp_png},
    )
    assert total == 4
    reader = PdfReader(str(out))
    assert len(reader.pages) == 4
    # Page 3 was rotated 90 deg and baked via transfer_rotation_to_content (landscape width > height).
    assert float(reader.pages[2].mediabox.width) > float(reader.pages[2].mediabox.height)
