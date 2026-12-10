from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
import pikepdf
import pymupdf
from pypdf import PdfReader, PdfWriter
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.core.runtime_config import get_runtime_settings
from app.services.pdf.fonts import get_unicode_fonts
from app.utils.files import validate_image_file, validate_pdf_file


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _safe_color(value: Any, default: str = "#0F172A") -> HexColor:
    try:
        return HexColor(str(value or default))
    except Exception:
        return HexColor(default)


def _make_blank_page(width: float = A4[0], height: float = A4[1]):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))
    c.showPage()
    c.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def _render_annotations_overlay(
    *,
    width: float,
    height: float,
    annotations: list[dict[str, Any]],
    image_map: dict[str, Path],
    header_text: str | None,
    footer_text: str | None,
    page_number_label: str | None,
) -> BytesIO:
    regular_font, bold_font = get_unicode_fonts()
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))

    for ann in annotations[:150]:
        kind = str(ann.get("type", ""))
        x = _clamp(ann.get("x"), 0.0, 1.0, 0.1) * width
        y_top = _clamp(ann.get("y"), 0.0, 1.0, 0.1) * height
        w = _clamp(ann.get("w"), 0.01, 1.0, 0.25) * width
        h = _clamp(ann.get("h"), 0.01, 1.0, 0.06) * height
        # Convert top-left canvas coordinates into bottom-left PDF coordinates.
        y_bottom = height - y_top - h

        if kind in ("redact", "whiteout"):
            c.saveState()
            fill = "#FFFFFF" if kind == "whiteout" else str(ann.get("color") or "#000000")
            c.setFillColor(_safe_color(fill, "#000000"))
            c.setFillAlpha(1.0)
            c.rect(x, y_bottom, w, h, stroke=0, fill=1)
            c.restoreState()

        elif kind == "highlight":
            c.saveState()
            c.setFillColor(_safe_color(ann.get("color"), "#FACC15"))
            c.setFillAlpha(_clamp(ann.get("opacity"), 0.1, 0.7, 0.35))
            c.rect(x, y_bottom, w, h, stroke=0, fill=1)
            c.restoreState()

        elif kind == "text":
            text = str(ann.get("text") or "").strip()[:500]
            bg = ann.get("bgColor")
            has_bg = bool(bg and str(bg).lower() != "transparent")
            if not text and not has_bg:
                continue
            font_size = _clamp(ann.get("fontSize"), 7.0, 72.0, 14.0)
            font_name = bold_font if ann.get("bold") else regular_font
            lines = text.splitlines() if text else []
            line_h = font_size * 1.25
            cover_w = max(w, _clamp(ann.get("origW"), 0.0, 1.0, 0.0) * width)
            cover_h = max(h, _clamp(ann.get("origH"), 0.0, 1.0, 0.0) * height)
            box_h = max(cover_h, (len(lines) * line_h + 4) if lines else cover_h)
            box_bottom = height - y_top - box_h

            c.saveState()
            if has_bg:
                c.setFillColor(_safe_color(bg, "#FFFFFF"))
                c.setFillAlpha(1.0)
                c.rect(x - 2.0, box_bottom - 1.5, cover_w + 4.0, box_h + 3.0, stroke=0, fill=1)

            if lines:
                c.setFillColor(_safe_color(ann.get("color"), "#0F172A"))
                c.setFont(font_name, font_size)
                cur_y = height - y_top - font_size * 0.88
                for line in lines[:25]:
                    c.drawString(x, cur_y, line)
                    cur_y -= line_h
            c.restoreState()

        elif kind == "stamp":
            label = str(ann.get("text") or "APPROVED").strip()[:40]
            color = _safe_color(ann.get("color"), "#DC2626")
            angle = _clamp(ann.get("angle"), -45.0, 45.0, -14.0)
            cx = x + w / 2.0
            cy = y_bottom + h / 2.0
            c.saveState()
            c.translate(cx, cy)
            c.rotate(angle)
            c.setStrokeColor(color)
            c.setFillColor(color)
            c.setFillAlpha(0.85)
            c.setStrokeAlpha(0.85)
            c.setLineWidth(2.2)
            c.roundRect(-w / 2.0, -h / 2.0, w, h, 5, stroke=1, fill=0)
            fit_size = max(9.0, min(22.0, h * 0.48, (w * 1.4) / max(4, len(label))))
            c.setFont(bold_font, fit_size)
            c.drawCentredString(0, -fit_size * 0.34, label)
            c.restoreState()

        elif kind == "draw":
            points = ann.get("points")
            if not isinstance(points, list) or len(points) < 2:
                continue
            c.saveState()
            c.setStrokeColor(_safe_color(ann.get("color"), "#1E3A8A"))
            c.setLineWidth(_clamp(ann.get("strokeWidth"), 0.8, 12.0, 2.2))
            c.setLineCap(1)
            c.setLineJoin(1)
            p_obj = c.beginPath()
            p0 = points[0]
            p_obj.moveTo(
                _clamp(p0.get("x"), 0.0, 1.0, 0.0) * width,
                height - _clamp(p0.get("y"), 0.0, 1.0, 0.0) * height,
            )
            for pt in points[1:800]:
                p_obj.lineTo(
                    _clamp(pt.get("x"), 0.0, 1.0, 0.0) * width,
                    height - _clamp(pt.get("y"), 0.0, 1.0, 0.0) * height,
                )
            c.drawPath(p_obj, stroke=1, fill=0)
            c.restoreState()

        elif kind == "image":
            img_key = str(ann.get("imageKey") or "")
            img_path = image_map.get(img_key)
            if not img_path or not img_path.exists():
                continue
            try:
                with Image.open(img_path) as raw_img:
                    oriented = ImageOps.exif_transpose(raw_img)
                    img_buf = BytesIO()
                    oriented.convert("RGBA").save(img_buf, format="PNG")
                    img_buf.seek(0)
                    c.saveState()
                    c.drawImage(
                        ImageReader(img_buf),
                        x,
                        y_bottom,
                        width=w,
                        height=h,
                        mask="auto",
                        preserveAspectRatio=True,
                        anchor="c",
                    )
                    c.restoreState()
            except Exception:
                continue

    if header_text:
        c.saveState()
        c.setFillColor(_safe_color("#475569"))
        c.setFont(regular_font, 9)
        c.drawCentredString(width / 2.0, height - 22.0, header_text[:120])
        c.restoreState()

    if footer_text:
        c.saveState()
        c.setFillColor(_safe_color("#475569"))
        c.setFont(regular_font, 9)
        c.drawString(28.0, 20.0, footer_text[:120])
        c.restoreState()

    if page_number_label:
        c.saveState()
        c.setFillColor(_safe_color("#334155"))
        c.setFont(regular_font, 9)
        c.drawRightString(width - 28.0, 20.0, page_number_label)
        c.restoreState()

    c.save()
    buf.seek(0)
    return buf


def _strip_redacted_content_from_pdf(
    pdf_bytes: bytes,
    text_replace_by_page: dict[int, list[tuple[float, float, float, float]]],
    security_redacts_by_page: dict[int, list[tuple[float, float, float, float]]],
) -> bytes:
    """
    H1 / F-05:
    - Security redactions (`redact`) permanently remove underlying text, image pixels, and touched vector art.
    - Text replacements (`sourceBlockId`) remove underlying text while preserving table borders/images.
    """
    if not text_replace_by_page and not security_redacts_by_page:
        return pdf_bytes
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        all_pages = sorted(set(text_replace_by_page.keys()) | set(security_redacts_by_page.keys()))
        for page_idx in all_pages:
            if page_idx < 0 or page_idx >= len(doc):
                continue
            page = doc[page_idx]
            pw = float(page.rect.width)
            ph = float(page.rect.height)

            sec_rects = security_redacts_by_page.get(page_idx, [])
            if sec_rects:
                for rx, ry, rw, rh in sec_rects:
                    x0 = max(0.0, rx * pw)
                    y0 = max(0.0, ry * ph)
                    x1 = min(pw, (rx + rw) * pw)
                    y1 = min(ph, (ry + rh) * ph)
                    if x1 > x0 and y1 > y0:
                        page.add_redact_annot(pymupdf.Rect(x0, y0, x1, y1), fill=(0, 0, 0))
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                    graphics=getattr(pymupdf, "PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED", 2),
                )

            txt_rects = text_replace_by_page.get(page_idx, [])
            if txt_rects:
                for rx, ry, rw, rh in txt_rects:
                    pad_x = min(1.0, rw * pw * 0.04)
                    pad_y = min(0.8, rh * ph * 0.04)
                    x0 = max(0.0, rx * pw + pad_x)
                    y0 = max(0.0, ry * ph + pad_y)
                    x1 = min(pw, (rx + rw) * pw - pad_x)
                    y1 = min(ph, (ry + rh) * ph - pad_y)
                    if x1 > x0 and y1 > y0:
                        page.add_redact_annot(pymupdf.Rect(x0, y0, x1, y1), fill=False)
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                )
        return doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()


def organize_pdf(
    input_path: Path,
    output_path: Path,
    operations: list[dict[str, Any]],
    *,
    global_options: dict[str, Any] | None = None,
    image_map: dict[str, Path] | None = None,
) -> int:
    total_pages = validate_pdf_file(input_path)
    if not operations:
        raise ValueError("At least one page operation is required")

    max_pages = get_runtime_settings().max_pdf_pages
    if len(operations) > max_pages:
        raise ValueError(f"Output exceeds maximum allowed pages ({max_pages})")

    opts = global_options or {}
    header_text = str(opts.get("headerText") or "").strip() or None
    footer_text = str(opts.get("footerText") or "").strip() or None
    add_page_numbers = bool(opts.get("addPageNumbers", False))
    images = image_map or {}

    for img_path in images.values():
        validate_image_file(img_path)

    reader = PdfReader(str(input_path), strict=False)
    writer = PdfWriter()
    out_total = len(operations)
    pending_overlays: list[tuple[int, BytesIO, float, float]] = []
    text_replace_by_page: dict[int, list[tuple[float, float, float, float]]] = {}
    security_redacts_by_page: dict[int, list[tuple[float, float, float, float]]] = {}

    for out_idx, op in enumerate(operations, start=1):
        is_blank = bool(op.get("blank", False))
        rotate = int(op.get("rotate", 0)) % 360
        if rotate not in (0, 90, 180, 270):
            raise ValueError("Rotation angle must be a multiple of 90 degrees")

        if is_blank:
            added_page = writer.add_page(_make_blank_page())
        else:
            page_num = int(op.get("page", 0))
            if page_num < 1 or page_num > total_pages:
                raise ValueError(f"Page number out of bounds: {page_num}")
            added_page = writer.add_page(reader.pages[page_num - 1])

        if rotate:
            added_page.rotate(rotate)
            if hasattr(added_page, "transfer_rotation_to_content"):
                added_page.transfer_rotation_to_content()

        crop = op.get("crop")
        if isinstance(crop, dict):
            top = _clamp(crop.get("top"), 0.0, 0.4, 0.0)
            bottom = _clamp(crop.get("bottom"), 0.0, 0.4, 0.0)
            left = _clamp(crop.get("left"), 0.0, 0.4, 0.0)
            right = _clamp(crop.get("right"), 0.0, 0.4, 0.0)
            if any((top, bottom, left, right)):
                llx = float(added_page.mediabox.left)
                lly = float(added_page.mediabox.bottom)
                urx = float(added_page.mediabox.right)
                ury = float(added_page.mediabox.top)
                pw = urx - llx
                ph = ury - lly
                added_page.cropbox.lower_left = (llx + pw * left, lly + ph * bottom)
                added_page.cropbox.upper_right = (urx - pw * right, ury - ph * top)
                added_page.mediabox.lower_left = added_page.cropbox.lower_left
                added_page.mediabox.upper_right = added_page.cropbox.upper_right

        annotations = op.get("annotations") if isinstance(op.get("annotations"), list) else []
        for ann in annotations[:150]:
            akind = str(ann.get("type", ""))
            if akind == "redact":
                rx = _clamp(ann.get("x"), 0.0, 1.0, 0.0)
                ry = _clamp(ann.get("y"), 0.0, 1.0, 0.0)
                rw = _clamp(ann.get("w"), 0.005, 1.0, 0.05)
                rh = _clamp(ann.get("h"), 0.005, 1.0, 0.02)
                security_redacts_by_page.setdefault(out_idx - 1, []).append((rx, ry, rw, rh))
            elif akind == "text" and ann.get("sourceBlockId"):
                rx = _clamp(ann.get("x"), 0.0, 1.0, 0.0)
                ry = _clamp(ann.get("y"), 0.0, 1.0, 0.0)
                rw = _clamp(ann.get("origW") or ann.get("w"), 0.005, 1.0, 0.05)
                rh = _clamp(ann.get("origH") or ann.get("h"), 0.005, 1.0, 0.02)
                text_replace_by_page.setdefault(out_idx - 1, []).append((rx, ry, rw, rh))

        if annotations or header_text or footer_text or add_page_numbers:
            llx = float(added_page.mediabox.left)
            lly = float(added_page.mediabox.bottom)
            pw = float(added_page.mediabox.width)
            ph = float(added_page.mediabox.height)
            overlay_buf = _render_annotations_overlay(
                width=pw,
                height=ph,
                annotations=annotations,
                image_map=images,
                header_text=header_text,
                footer_text=footer_text,
                page_number_label=f"{out_idx} / {out_total}" if add_page_numbers else None,
            )
            pending_overlays.append((out_idx - 1, overlay_buf, llx, lly))

    if not pending_overlays:
        with output_path.open("wb") as fh:
            writer.write(fh)
        return out_total

    # 1) Permanently remove original text objects inside replaced/redacted rects via PyMuPDF.
    # 2) Stamp overlays as isolated Form XObjects via pikepdf so overlay fonts (/F1, /F2+0, etc.)
    #    can never collide with or overwrite the original PDF's embedded font subsets.
    base_buf = BytesIO()
    writer.write(base_buf)
    base_bytes = _strip_redacted_content_from_pdf(
        base_buf.getvalue(),
        text_replace_by_page,
        security_redacts_by_page,
    )
    with pikepdf.open(BytesIO(base_bytes)) as base_pdf:
        for page_idx, overlay_buf, llx, lly in pending_overlays:
            overlay_buf.seek(0)
            target_page = base_pdf.pages[page_idx]
            with pikepdf.open(overlay_buf) as ovl_pdf:
                ovl_form = base_pdf.copy_foreign(ovl_pdf.pages[0].as_form_xobject())
                xobj_name = pikepdf.Name(f"/AgroEdOvl{page_idx}")
                target_page.add_resource(ovl_form, pikepdf.Name("/XObject"), xobj_name)
                target_page.contents_add(b"q\n", prepend=True)
                target_page.contents_add(
                    f"\nQ\nq 1 0 0 1 {llx:.4f} {lly:.4f} cm {xobj_name} Do Q\n".encode("ascii")
                )
        base_pdf.save(output_path)
    return out_total
