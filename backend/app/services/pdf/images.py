from pathlib import Path
import zipfile

from PIL import Image, ImageOps
import pypdfium2 as pdfium

from app.services.pdf.pdfium_lock import PDFIUM_LOCK, safe_render_scale
from app.utils.files import validate_image_file, validate_pdf_file


def images_to_pdf(image_paths: list[Path], output_path: Path) -> int:
    if not image_paths:
        raise ValueError("At least one image is required")

    rgb_images: list[Image.Image] = []
    try:
        for img_path in image_paths:
            validate_image_file(img_path)
            with Image.open(img_path) as raw:
                oriented = ImageOps.exif_transpose(raw)
                if oriented.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", oriented.size, (255, 255, 255))
                    rgba = oriented.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb_images.append(bg)
                else:
                    rgb_images.append(oriented.convert("RGB"))

        first, rest = rgb_images[0], rgb_images[1:]
        first.save(str(output_path), "PDF", resolution=150.0, save_all=True, append_images=rest)
        return len(rgb_images)
    finally:
        for img in rgb_images:
            img.close()


def pdf_to_images(
    input_path: Path,
    output_zip_path: Path,
    *,
    image_format: str = "png",
    dpi: int = 150,
) -> tuple[Path, str, int]:
    page_count = validate_pdf_file(input_path)
    fmt = "JPEG" if image_format.lower() in ("jpg", "jpeg") else "PNG"
    ext = "jpg" if fmt == "JPEG" else "png"
    clamped_dpi = max(72, min(dpi, 300))
    scale = clamped_dpi / 72.0

    zip_path = output_zip_path.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx in range(page_count):
            with PDFIUM_LOCK:
                doc = pdfium.PdfDocument(str(input_path))
                try:
                    page = doc[idx]
                    pw, ph = page.get_size()
                    bitmap = page.render(scale=safe_render_scale(pw, ph, scale))
                    pil_img = bitmap.to_pil()
                    bitmap.close()
                    page.close()
                finally:
                    doc.close()
            img_file = output_zip_path.parent / f"page_{idx + 1:04d}.{ext}"
            try:
                if fmt == "JPEG":
                    pil_img.convert("RGB").save(str(img_file), format="JPEG", quality=88, optimize=True)
                else:
                    pil_img.save(str(img_file), format="PNG", optimize=True)
                zf.write(img_file, arcname=f"page_{idx + 1:04d}.{ext}")
            finally:
                img_file.unlink(missing_ok=True)
                pil_img.close()

    return zip_path, "application/zip", page_count
