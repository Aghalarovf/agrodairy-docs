from pathlib import Path
import re
from urllib.parse import quote

from PIL import Image
from pypdf import PdfReader

from app.core.runtime_config import get_runtime_settings

# Guard against decompression bombs when decoding user-supplied images.
Image.MAX_IMAGE_PIXELS = 40_000_000

PDF_MAGIC = b"%PDF-"
IMAGE_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/webp": (b"RIFF",),
}

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._\-\u00C0-\u024F\u0400-\u04FF\u018F\u0259\u0130\u0131\u011E\u011F\u015E\u015F ]+")


def sanitize_display_filename(filename: str | None, fallback: str = "document.pdf") -> str:
    if not filename:
        return fallback
    base = Path(filename).name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip(" .")
    if not cleaned:
        return fallback
    return cleaned[:180]


def content_disposition_header(filename: str) -> str:
    safe = sanitize_display_filename(filename)
    ascii_fallback = safe.encode("ascii", "ignore").decode("ascii").strip(" .") or "document.pdf"
    encoded = quote(safe, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


def validate_pdf_file(path: Path, allow_encrypted: bool = False) -> int:
    with path.open("rb") as fh:
        header = fh.read(8)
    if not header.startswith(PDF_MAGIC):
        raise ValueError("Invalid PDF signature")

    reader = PdfReader(str(path), strict=False)
    if reader.is_encrypted and not allow_encrypted:
        raise ValueError("PDF is password-protected; unlock it first")
    if reader.is_encrypted:
        return 0

    page_count = len(reader.pages)
    max_pages = get_runtime_settings().max_pdf_pages
    if page_count == 0:
        raise ValueError("PDF contains no pages")
    if page_count > max_pages:
        raise ValueError(f"PDF exceeds maximum allowed page limit ({max_pages})")
    return page_count


def validate_image_file(path: Path) -> str:
    with path.open("rb") as fh:
        header = fh.read(16)

    matched_mime: str | None = None
    for mime, sigs in IMAGE_SIGNATURES.items():
        if any(header.startswith(sig) for sig in sigs):
            if mime == "image/webp" and header[8:12] != b"WEBP":
                continue
            matched_mime = mime
            break
    if not matched_mime:
        raise ValueError("Unsupported image format; only PNG, JPEG, and WEBP are allowed")

    with Image.open(path) as img:
        img.verify()
    return matched_mime


def parse_page_ranges(expression: str, total_pages: int) -> list[int]:
    if not expression or not expression.strip():
        raise ValueError("Page range expression is required")
    pages: list[int] = []
    seen: set[int] = set()
    for part in expression.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = token.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                raise ValueError(f"Invalid page range: {token}")
            start, end = int(bounds[0]), int(bounds[1])
            if start < 1 or end > total_pages or start > end:
                raise ValueError(f"Page range out of bounds: {token} (1-{total_pages})")
            for p in range(start, end + 1):
                if p not in seen:
                    seen.add(p)
                    pages.append(p - 1)
        else:
            if not token.isdigit():
                raise ValueError(f"Invalid page number: {token}")
            p = int(token)
            if p < 1 or p > total_pages:
                raise ValueError(f"Page out of bounds: {p} (1-{total_pages})")
            if p not in seen:
                seen.add(p)
                pages.append(p - 1)
    if not pages:
        raise ValueError("No valid pages selected")
    return pages
