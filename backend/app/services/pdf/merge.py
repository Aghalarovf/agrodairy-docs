from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from app.core.runtime_config import get_runtime_settings
from app.utils.files import validate_pdf_file


def merge_pdfs(
    input_paths: list[Path],
    output_path: Path,
    page_plan: list[dict[str, Any]] | None = None,
) -> int:
    max_pages = get_runtime_settings().max_pdf_pages
    writer = PdfWriter()

    if page_plan:
        if not input_paths:
            raise ValueError("At least 1 PDF file is required")
        if len(page_plan) > max_pages:
            raise ValueError(f"Output exceeds maximum allowed pages ({max_pages})")

        page_counts: list[int] = [validate_pdf_file(p) for p in input_paths]
        readers: list[PdfReader] = [PdfReader(str(p), strict=False) for p in input_paths]

        for entry in page_plan:
            fi = int(entry.get("file_index", -1))
            page_num = int(entry.get("page", 0))
            rotate = int(entry.get("rotate", 0)) % 360

            if fi < 0 or fi >= len(readers):
                raise ValueError(f"Invalid file index in page plan: {fi}")
            if page_num < 1 or page_num > page_counts[fi]:
                raise ValueError(f"Page out of bounds: file #{fi + 1}, page {page_num}")
            if rotate not in (0, 90, 180, 270):
                raise ValueError("Rotation angle must be a multiple of 90 degrees")

            added = writer.add_page(readers[fi].pages[page_num - 1])
            if rotate:
                added.rotate(rotate)

        with output_path.open("wb") as fh:
            writer.write(fh)
        return len(page_plan)

    if len(input_paths) < 2:
        raise ValueError("At least 2 PDF files are required for merge")

    total_pages = 0
    for path in input_paths:
        pages = validate_pdf_file(path)
        total_pages += pages
        if total_pages > max_pages:
            raise ValueError(f"Merged document exceeds maximum allowed pages ({max_pages})")
        reader = PdfReader(str(path), strict=False)
        for page in reader.pages:
            writer.add_page(page)

    with output_path.open("wb") as fh:
        writer.write(fh)
    return total_pages
