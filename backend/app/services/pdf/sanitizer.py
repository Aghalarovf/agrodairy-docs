from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image, ImageOps
import pikepdf

from app.services.pdf.office import OFFICE_MARKERS, validate_office_file
from app.utils.files import PDF_MAGIC, validate_image_file, validate_pdf_file

_OFFICE_MIME: dict[str, str] = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

_CLEAN_CORE_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    b'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    b'xmlns:dcterms="http://purl.org/dc/terms/" '
    b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>'
)

_CLEAN_APP_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"/>'
)


def _sanitize_pdf(input_path: Path, output_path: Path, strip_annotations: bool) -> tuple[Path, str, int]:
    page_count = validate_pdf_file(input_path)
    with pikepdf.open(str(input_path)) as pdf:
        if pdf.docinfo:
            for key in list(pdf.docinfo.keys()):
                del pdf.docinfo[key]
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
        if strip_annotations:
            for page in pdf.pages:
                if "/Annots" in page:
                    del page["/Annots"]
        pdf.remove_unreferenced_resources()
        pdf.save(
            str(output_path),
            compress_streams=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            linearize=True,
        )
    return output_path, "application/pdf", page_count


def _sanitize_office(input_path: Path, output_path: Path, strip_comments: bool) -> tuple[Path, str, int | None]:
    ext = validate_office_file(input_path)
    final_path = output_path.with_suffix(ext)

    with zipfile.ZipFile(input_path, "r") as zin, zipfile.ZipFile(final_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError("Unsafe path inside Office archive")
            lower = name.lower()

            if lower == "docprops/core.xml":
                zout.writestr(name, _CLEAN_CORE_XML)
                continue
            if lower == "docprops/app.xml":
                zout.writestr(name, _CLEAN_APP_XML)
                continue
            if lower in ("docprops/custom.xml", "docprops/thumbnail.jpeg", "docprops/thumbnail.wmf"):
                continue
            if strip_comments and (
                lower == "word/comments.xml"
                or lower.startswith("xl/comments")
                or lower.startswith("ppt/comments/")
            ):
                continue

            data = zin.read(name)
            if lower == "word/settings.xml":
                data = _strip_xml_tags(data, {"rsids", "trackRevisions"})
            zout.writestr(info, data)

    return final_path, _OFFICE_MIME[ext], None


def _strip_xml_tags(raw: bytes, local_names: set[str]) -> bytes:
    try:
        root = ET.fromstring(raw)
        for parent in root.iter():
            for child in list(parent):
                tag = child.tag.split("}", 1)[-1]
                if tag in local_names:
                    parent.remove(child)
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)
    except Exception:
        return raw


def _sanitize_image(input_path: Path, output_path: Path) -> tuple[Path, str, int | None]:
    mime = validate_image_file(input_path)
    ext_map = {"image/png": (".png", "PNG"), "image/jpeg": (".jpg", "JPEG"), "image/webp": (".webp", "WEBP")}
    ext, fmt = ext_map[mime]
    final_path = output_path.with_suffix(ext)

    with Image.open(input_path) as raw:
        oriented = ImageOps.exif_transpose(raw)
        mode = "RGB" if fmt == "JPEG" and oriented.mode not in ("RGB", "L") else oriented.mode
        converted = oriented.convert(mode)
        clean = Image.frombytes(converted.mode, converted.size, converted.tobytes())
        if fmt == "JPEG":
            clean.save(str(final_path), format="JPEG", quality=92, optimize=True)
        else:
            clean.save(str(final_path), format=fmt)
        clean.close()
    return final_path, mime, 1


def sanitize_file_metadata(
    input_path: Path,
    output_path: Path,
    *,
    strip_annotations: bool = True,
) -> tuple[Path, str, int | None]:
    ext = input_path.suffix.lower()
    with input_path.open("rb") as fh:
        head = fh.read(8)

    if head.startswith(PDF_MAGIC):
        return _sanitize_pdf(input_path, output_path, strip_annotations=strip_annotations)
    if ext in OFFICE_MARKERS:
        return _sanitize_office(input_path, output_path, strip_comments=strip_annotations)
    return _sanitize_image(input_path, output_path)
