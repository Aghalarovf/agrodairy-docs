import os
from pathlib import Path
import shutil

from pypdf import PdfReader, PdfWriter
import pypdfium2 as pdfium
import pytesseract

from app.services.pdf.pdfium_lock import PDFIUM_LOCK, safe_render_scale
from app.utils.files import PDF_MAGIC, validate_image_file, validate_pdf_file

ALLOWED_OCR_LANGS = frozenset({
    "aze",
    "eng",
    "rus",
    "aze+eng",
    "aze+rus",
    "eng+rus",
    "aze+eng+rus",
})


def _find_tesseract() -> str:
    found = shutil.which("tesseract")
    if found:
        return found
    for win_path in (
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ):
        if win_path.exists():
            return str(win_path)
    raise RuntimeError(
        "Tesseract OCR is not installed on this machine (included automatically in Docker, or install via: winget install UB-Mannheim.TesseractOCR)"
    )


def _run_tesseract(img_path: Path, out_base: Path, lang: str, mode: str) -> Path:
    pytesseract.pytesseract.tesseract_cmd = _find_tesseract()
    fmt = "pdf" if mode == "pdf" else "txt"
    produced = out_base.with_suffix(f".{fmt}")
    try:
        if mode == "pdf":
            pdf_bytes = pytesseract.image_to_pdf_or_hocr(
                str(img_path),
                lang=lang,
                config="--oem 1",
                extension="pdf",
                timeout=90,
            )
            produced.write_bytes(pdf_bytes)
        else:
            text = pytesseract.image_to_string(
                str(img_path),
                lang=lang,
                config="--oem 1",
                timeout=90,
            )
            produced.write_text(text, encoding="utf-8")
    except (pytesseract.TesseractError, pytesseract.TesseractNotFoundError, RuntimeError) as exc:
        raise RuntimeError(f"Tesseract OCR failed: {str(exc)[:200]}") from exc

    if not produced.exists():
        raise RuntimeError("OCR output file was not generated")
    return produced


def run_ocr(
    input_path: Path,
    output_path: Path,
    *,
    lang: str = "aze+eng+rus",
    output_mode: str = "pdf",
    dpi: int = 200,
) -> tuple[Path, str, int]:
    if lang not in ALLOWED_OCR_LANGS:
        raise ValueError("Unsupported OCR language selection")
    if output_mode not in ("pdf", "txt"):
        raise ValueError("Unsupported OCR output mode")

    with input_path.open("rb") as fh:
        is_pdf = fh.read(5).startswith(PDF_MAGIC)

    temp_dir = output_path.parent
    if is_pdf:
        page_count = validate_pdf_file(input_path)
        clamped_dpi = max(120, min(dpi, 300))
        scale = clamped_dpi / 72.0

        def _render_page_pil(idx: int):
            with PDFIUM_LOCK:
                doc = pdfium.PdfDocument(str(input_path))
                try:
                    page = doc[idx]
                    pw, ph = page.get_size()
                    bitmap = page.render(scale=safe_render_scale(pw, ph, scale))
                    pil_img = bitmap.to_pil()
                    bitmap.close()
                    page.close()
                    return pil_img
                finally:
                    doc.close()

        if output_mode == "txt":
            chunks: list[str] = []
            for idx in range(page_count):
                img_file = temp_dir / f"ocr_page_{idx + 1:04d}.png"
                txt_file: Path | None = None
                try:
                    pil_img = _render_page_pil(idx)
                    try:
                        pil_img.save(str(img_file), format="PNG")
                    finally:
                        pil_img.close()
                    out_base = temp_dir / f"ocr_txt_{idx + 1:04d}"
                    txt_file = _run_tesseract(img_file, out_base, lang, "txt")
                    chunks.append(txt_file.read_text(encoding="utf-8", errors="replace").strip())
                finally:
                    img_file.unlink(missing_ok=True)
                    if txt_file is not None:
                        txt_file.unlink(missing_ok=True)
            txt_output = output_path.with_suffix(".txt")
            txt_output.write_text("\n\n--- Page Break ---\n\n".join(chunks), encoding="utf-8")
            return txt_output, "text/plain; charset=utf-8", page_count

        writer = PdfWriter()
        for idx in range(page_count):
            img_file = temp_dir / f"ocr_page_{idx + 1:04d}.png"
            page_pdf: Path | None = None
            try:
                pil_img = _render_page_pil(idx)
                try:
                    pil_img.save(str(img_file), format="PNG")
                finally:
                    pil_img.close()
                out_base = temp_dir / f"ocr_pdf_{idx + 1:04d}"
                page_pdf = _run_tesseract(img_file, out_base, lang, "pdf")
                reader = PdfReader(str(page_pdf), strict=False)
                for p in reader.pages:
                    writer.add_page(p)
            finally:
                img_file.unlink(missing_ok=True)
                if page_pdf is not None:
                    page_pdf.unlink(missing_ok=True)

        with output_path.open("wb") as fh:
            writer.write(fh)
        return output_path, "application/pdf", page_count

    validate_image_file(input_path)
    if output_mode == "txt":
        out_base = temp_dir / "ocr_txt_0001"
        txt_file = _run_tesseract(input_path, out_base, lang, "txt")
        try:
            text_content = txt_file.read_text(encoding="utf-8", errors="replace").strip()
        finally:
            txt_file.unlink(missing_ok=True)
        txt_output = output_path.with_suffix(".txt")
        txt_output.write_text(text_content, encoding="utf-8")
        return txt_output, "text/plain; charset=utf-8", 1

    out_base = temp_dir / "ocr_pdf_0001"
    page_pdf = _run_tesseract(input_path, out_base, lang, "pdf")
    try:
        writer = PdfWriter()
        reader = PdfReader(str(page_pdf), strict=False)
        for p in reader.pages:
            writer.add_page(p)
        with output_path.open("wb") as fh:
            writer.write(fh)
    finally:
        page_pdf.unlink(missing_ok=True)
    return output_path, "application/pdf", 1
