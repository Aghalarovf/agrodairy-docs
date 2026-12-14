from io import BytesIO
from pathlib import Path
from typing import Any
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from PIL import Image
from pypdf import PdfReader
import pypdfium2 as pdfium
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, verify_csrf
from app.core.audit_logger import get_audit_logger
from app.core.config import get_settings
from app.core.database import get_db
from app.core.runtime_config import get_runtime_settings
from app.models.document import Document
from app.models.user import User
from app.schemas.document import DocumentListResponse, DocumentOut
from app.services.pdf.pdfium_lock import PDFIUM_LOCK, safe_render_scale
from app.utils.files import content_disposition_header
from app.utils.storage import get_user_storage_bytes, resolve_user_document_path, user_documents_dir

router = APIRouter(prefix="/documents", tags=["documents"])

_MAX_PREVIEW_PAGES = 50
_MAX_PREVIEW_IMAGE_BYTES = 25 * 1024 * 1024
_MAX_ZIP_PREVIEW_ENTRY_BYTES = 25 * 1024 * 1024
_MAX_TEXT_PREVIEW_BYTES = 16384
_MAX_TEXT_SEARCH_BYTES = 200000
_ZIP_PREVIEW_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".pdf")


def _render_pdf_page_png(source: Path | bytes, page_index: int) -> bytes:
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(source) if isinstance(source, Path) else source)
        try:
            if page_index < 0 or page_index >= len(doc):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview page out of range")
            page = doc[page_index]
            pw, ph = page.get_size()
            bitmap = page.render(scale=safe_render_scale(pw, ph, 1.5))
            pil_img = bitmap.to_pil()
            bitmap.close()
            page.close()
        finally:
            doc.close()
    try:
        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    finally:
        pil_img.close()


@router.get("", response_model=DocumentListResponse)
def list_my_documents(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    runtime = get_runtime_settings(db)
    docs = list(
        db.scalars(
            select(Document)
            .where(Document.owner_id == current_user.id)
            .order_by(Document.created_at.desc())
        )
    )
    user_dir = user_documents_dir(current_user.id).resolve()
    items: list[DocumentOut] = []
    total_bytes = 0
    for d in docs:
        out = DocumentOut.model_validate(d)
        if d.save_to_storage:
            try:
                candidate = (user_dir / d.stored_filename).resolve()
                if candidate.is_relative_to(user_dir) and candidate.is_file():
                    out.file_available = True
                    total_bytes += candidate.stat().st_size
                else:
                    out.file_available = False
            except Exception:
                out.file_available = False
        else:
            out.file_available = False
        items.append(out)
    return DocumentListResponse(
        items=items,
        total_bytes=total_bytes,
        max_bytes=runtime.user_max_storage_bytes,
        max_documents=runtime.user_max_documents,
    )


@router.get("/{document_id}/preview-meta")
def preview_document_meta(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == current_user.id))
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_path = resolve_user_document_path(current_user.id, doc.stored_filename)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File no longer available")

    meta: dict[str, Any] = {
        "id": doc.id,
        "display_name": doc.display_name,
        "mime_type": doc.mime_type,
        "size_bytes": doc.size_bytes,
        "page_count": doc.page_count,
        "kind": "binary",
        "encrypted": False,
        "preview_pages": 0,
        "text_excerpt": None,
        "zip_entries": [],
    }

    if doc.mime_type == "application/pdf":
        meta["kind"] = "pdf"
        reader = PdfReader(str(file_path), strict=False)
        if reader.is_encrypted:
            meta["encrypted"] = True
        else:
            meta["preview_pages"] = min(len(reader.pages), _MAX_PREVIEW_PAGES)
    elif doc.mime_type.startswith("image/"):
        meta["kind"] = "image"
        meta["preview_pages"] = 1
    elif doc.mime_type.startswith("text/plain"):
        meta["kind"] = "text"
        with file_path.open("rb") as fh:
            meta["text_excerpt"] = fh.read(_MAX_TEXT_PREVIEW_BYTES).decode("utf-8", errors="replace")[:12000]
    elif doc.mime_type == "application/zip":
        meta["kind"] = "zip"
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            meta["zip_entries"] = [{"name": i.filename, "size_bytes": i.file_size} for i in infos[:50]]
            previewable = [i for i in infos if i.filename.lower().endswith(_ZIP_PREVIEW_EXTS)]
            meta["preview_pages"] = min(len(previewable), 30)

    return meta


def _search_document_sync(file_path: Path, mime_type: str, query: str) -> dict[str, Any]:
    needle = query.strip().casefold()
    if not needle:
        return {"query": query, "total_matches": 0, "matches": []}

    matches: list[dict[str, Any]] = []
    total = 0

    def _extract_snippet(text: str, pos: int, qlen: int) -> str:
        start = max(0, pos - 45)
        end = min(len(text), pos + qlen + 65)
        raw_snip = " ".join(text[start:end].split())
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(text) else ""
        return f"{prefix}{raw_snip}{suffix}"

    if mime_type == "application/pdf":
        reader = PdfReader(str(file_path), strict=False)
        if reader.is_encrypted:
            return {"query": query, "total_matches": 0, "matches": []}
        for idx, pdf_page in enumerate(reader.pages[:_MAX_PREVIEW_PAGES], start=1):
            text = pdf_page.extract_text() or ""
            folded = text.casefold()
            count = folded.count(needle)
            if count > 0:
                total += count
                first_pos = folded.find(needle)
                matches.append(
                    {
                        "page": idx,
                        "count": count,
                        "snippet": _extract_snippet(text, first_pos, len(needle)),
                    }
                )
    elif mime_type.startswith("text/plain"):
        with file_path.open("rb") as fh:
            text = fh.read(_MAX_TEXT_SEARCH_BYTES).decode("utf-8", errors="replace")
        folded = text.casefold()
        count = folded.count(needle)
        if count > 0:
            total = count
            first_pos = folded.find(needle)
            matches.append(
                {
                    "page": 1,
                    "count": count,
                    "snippet": _extract_snippet(text, first_pos, len(needle)),
                }
            )

    return {"query": query, "total_matches": total, "matches": matches}


@router.get("/{document_id}/search")
async def search_document_text(
    document_id: str,
    q: str = Query(default="", max_length=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == current_user.id))
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_path = resolve_user_document_path(current_user.id, doc.stored_filename)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File no longer available")

    return await run_in_threadpool(_search_document_sync, file_path, doc.mime_type, q)


@router.get("/{document_id}/preview-image")
def preview_document_image(
    document_id: str,
    page: int = Query(default=1, ge=1, le=_MAX_PREVIEW_PAGES),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == current_user.id))
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_path = resolve_user_document_path(current_user.id, doc.stored_filename)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File no longer available")

    if doc.mime_type == "application/pdf":
        reader = PdfReader(str(file_path), strict=False)
        if reader.is_encrypted:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Encrypted PDF cannot be previewed")
        png_bytes = _render_pdf_page_png(file_path, page - 1)
        return Response(
            content=png_bytes,
            media_type="image/png",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
        )

    if doc.mime_type.startswith("image/"):
        if file_path.stat().st_size > _MAX_PREVIEW_IMAGE_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Image too large for preview")
        return Response(
            content=file_path.read_bytes(),
            media_type=doc.mime_type,
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
                "Cache-Control": "private, max-age=300",
            },
        )

    if doc.mime_type == "application/zip":
        with zipfile.ZipFile(file_path, "r") as zf:
            previewable = [
                i for i in zf.infolist() if not i.is_dir() and i.filename.lower().endswith(_ZIP_PREVIEW_EXTS)
            ]
            if page - 1 >= len(previewable):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview item out of range")
            entry = previewable[page - 1]
            if entry.file_size > _MAX_ZIP_PREVIEW_ENTRY_BYTES:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Archive entry too large for preview")
            raw = zf.read(entry.filename)
            if entry.filename.lower().endswith(".pdf"):
                png_bytes = _render_pdf_page_png(raw, 0)
                return Response(
                    content=png_bytes,
                    media_type="image/png",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
                )
            with Image.open(BytesIO(raw)) as img:
                buf = BytesIO()
                img.save(buf, format="PNG")
                return Response(
                    content=buf.getvalue(),
                    media_type="image/png",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
                )

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Visual preview unavailable for this file type")


def _purge_file_safely(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass


@router.get("/{document_id}/download")
def download_document(
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == current_user.id))
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    file_path = resolve_user_document_path(current_user.id, doc.stored_filename)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File no longer available")

    get_audit_logger().write(
        event="document_download",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        auth_source=current_user.auth_source.value,
        ip=get_client_ip(request),
        tool=doc.tool,
        output_bytes=doc.size_bytes,
        meta={"document_id": doc.id},
    )
    background = None if doc.save_to_storage else BackgroundTask(_purge_file_safely, file_path)
    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type,
        headers={
            "Content-Disposition": content_disposition_header(doc.display_name),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
        background=background,
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def delete_document(
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.owner_id == current_user.id))
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    try:
        path = resolve_user_document_path(current_user.id, doc.stored_filename)
        path.unlink(missing_ok=True)
    except Exception:
        pass

    db.delete(doc)
    db.commit()

    get_audit_logger().write(
        event="document_delete",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        auth_source=current_user.auth_source.value,
        ip=get_client_ip(request),
        meta={"document_id": document_id},
    )
