from pathlib import Path
import zipfile

from pypdf import PdfReader, PdfWriter

from app.utils.files import parse_page_ranges, validate_pdf_file


def split_pdf(
    input_path: Path,
    output_path: Path,
    *,
    mode: str = "range",
    ranges: str | None = None,
) -> tuple[Path, str, int]:
    total_pages = validate_pdf_file(input_path)
    reader = PdfReader(str(input_path), strict=False)

    if mode == "each":
        zip_path = output_path.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, page in enumerate(reader.pages, start=1):
                part_path = output_path.parent / f"page_{idx:04d}.pdf"
                writer = PdfWriter()
                writer.add_page(page)
                with part_path.open("wb") as fh:
                    writer.write(fh)
                zf.write(part_path, arcname=f"page_{idx:04d}.pdf")
                part_path.unlink(missing_ok=True)
        return zip_path, "application/zip", total_pages

    selected = parse_page_ranges(ranges or "", total_pages)
    writer = PdfWriter()
    for idx in selected:
        writer.add_page(reader.pages[idx])
    with output_path.open("wb") as fh:
        writer.write(fh)
    return output_path, "application/pdf", len(selected)
