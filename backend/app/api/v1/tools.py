import base64
from collections import OrderedDict
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import tempfile
import threading
from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
import pikepdf
from pypdf import PdfReader
import pypdfium2 as pdfium
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, verify_csrf
from app.core.config import get_settings
from app.core.crypto import encrypt_ephemeral_secret
from app.core.database import get_db
from app.core.rate_limit import check_and_set_tool_cooldown
from app.core.runtime_config import get_runtime_settings
from app.models.job import Job, JobStatus
from app.models.user import User
from app.schemas.job import JobOut
from app.services.pdf.ocr import ALLOWED_OCR_LANGS
from app.services.pdf.office import (
    OFFICE_MARKERS,
    _extract_ooxml_lines,
    convert_office_to_visual_pdf,
    validate_office_file,
)
from app.services.pdf.pdfium_lock import PDFIUM_LOCK, safe_render_scale
from app.utils.files import PDF_MAGIC, sanitize_display_filename, validate_image_file, validate_pdf_file
from app.utils.storage import cleanup_job_workdir, create_job_workdir, save_upload_streaming
from app.workers.dispatcher import dispatch_pdf_job, get_system_concurrency_snapshot

router = APIRouter(prefix="/tools", tags=["tools"], dependencies=[Depends(verify_csrf)])

InputKind = Literal["pdf", "image", "office", "ocr", "sanitize"]
_TOOL_COOLDOWN_SECONDS = 3.0
_PREVIEW_COOLDOWN_SECONDS = 1.0
_MAX_EDITOR_SESSIONS_PER_USER = 5
_OFFICE_PREVIEW_CACHE_MAX = 16
_OFFICE_PREVIEW_CACHE: OrderedDict[str, bytes] = OrderedDict()
_OFFICE_PREVIEW_CACHE_LOCK = threading.Lock()


def _get_cached_office_pdf(file_hash: str) -> bytes | None:
    with _OFFICE_PREVIEW_CACHE_LOCK:
        cached = _OFFICE_PREVIEW_CACHE.get(file_hash)
        if cached is not None:
            _OFFICE_PREVIEW_CACHE.move_to_end(file_hash)
        return cached


def _set_cached_office_pdf(file_hash: str, pdf_bytes: bytes) -> None:
    with _OFFICE_PREVIEW_CACHE_LOCK:
        _OFFICE_PREVIEW_CACHE[file_hash] = pdf_bytes
        _OFFICE_PREVIEW_CACHE.move_to_end(file_hash)
        while len(_OFFICE_PREVIEW_CACHE) > _OFFICE_PREVIEW_CACHE_MAX:
            _OFFICE_PREVIEW_CACHE.popitem(last=False)


def _enforce_tool_cooldown(user_id: str) -> None:
    if get_settings().environment == "test":
        return
    allowed, retry_after = check_and_set_tool_cooldown(user_id, _TOOL_COOLDOWN_SECONDS)
    if not allowed:
        wait_sec = max(1, math.ceil(retry_after))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {wait_sec}s before starting another job",
            headers={"Retry-After": str(wait_sec)},
        )


def _enforce_preview_cooldown(user_id: str, scope: str) -> None:
    if get_settings().environment == "test":
        return
    allowed, retry_after = check_and_set_tool_cooldown(f"{scope}:{user_id}", _PREVIEW_COOLDOWN_SECONDS)
    if not allowed:
        wait_sec = max(1, math.ceil(retry_after))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many preview requests; please wait {wait_sec}s",
            headers={"Retry-After": str(wait_sec)},
        )


def _prune_excess_editor_sessions(user_id: str) -> None:
    """Keep at most (_MAX_EDITOR_SESSIONS_PER_USER - 1) prior sessions per user to bound disk usage."""
    uploads_dir = get_settings().uploads_dir
    if not uploads_dir.exists():
        return
    prefix = f"editor_{user_id}_"
    existing: list[tuple[float, str]] = []
    for item in uploads_dir.iterdir():
        try:
            if item.is_dir() and item.name.startswith(prefix):
                existing.append((item.stat().st_mtime, item.name))
        except OSError:
            pass
    existing.sort(key=lambda pair: pair[0])
    while len(existing) >= _MAX_EDITOR_SESSIONS_PER_USER:
        _, oldest_key = existing.pop(0)
        cleanup_job_workdir(oldest_key)


def _resolve_upload_ext(filename: str | None, input_kind: InputKind) -> str:
    ext = Path(filename or "").suffix.lower()
    if input_kind == "pdf":
        return ".pdf"
    if input_kind == "image":
        return ext if ext in (".png", ".jpg", ".jpeg", ".webp") else ".img"
    if input_kind == "office":
        if ext not in OFFICE_MARKERS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Only .docx, .xlsx, and .pptx files are supported",
            )
        return ext
    if input_kind == "ocr":
        if ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
            return ext
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OCR supports PDF, PNG, JPG, and WEBP files",
        )
    if ext in (".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".webp"):
        return ext
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Sanitizer supports PDF, DOCX, XLSX, PPTX, PNG, JPG, and WEBP files",
    )


def _unlock_staged_pdf_if_needed(dest: Path, pdf_password: str) -> None:
    reader = PdfReader(str(dest), strict=False)
    if not reader.is_encrypted:
        return
    if not pdf_password:
        raise ValueError("PDF is password-protected; enter the PDF password to continue")
    tmp_out = dest.with_suffix(".unlocked.pdf")
    try:
        with pikepdf.open(str(dest), password=pdf_password) as pdf:
            pdf.save(str(tmp_out))
        tmp_out.replace(dest)
    except pikepdf.PasswordError as exc:
        tmp_out.unlink(missing_ok=True)
        raise ValueError("Incorrect PDF password") from exc
    except Exception:
        tmp_out.unlink(missing_ok=True)
        raise


def _validate_staged_file(
    dest: Path,
    input_kind: InputKind,
    allow_encrypted: bool,
    pdf_password: str = "",
) -> None:
    if input_kind == "pdf":
        if not allow_encrypted:
            _unlock_staged_pdf_if_needed(dest, pdf_password)
        validate_pdf_file(dest, allow_encrypted=allow_encrypted)
        return
    if input_kind == "image":
        validate_image_file(dest)
        return
    if input_kind == "office":
        validate_office_file(dest)
        return

    with dest.open("rb") as fh:
        head = fh.read(5)
    if head.startswith(PDF_MAGIC):
        if not allow_encrypted:
            _unlock_staged_pdf_if_needed(dest, pdf_password)
        validate_pdf_file(dest, allow_encrypted=allow_encrypted)
    elif input_kind == "sanitize" and dest.suffix.lower() in OFFICE_MARKERS:
        validate_office_file(dest)
    else:
        validate_image_file(dest)


async def _stage_and_enqueue(
    *,
    db: Session,
    request: Request,
    current_user: User,
    tool: str,
    files: list[UploadFile],
    input_kind: InputKind,
    allow_encrypted: bool,
    output_name: str,
    params: dict[str, Any],
    pdf_password: str = "",
    save_to_storage: bool = False,
) -> JobOut:
    _enforce_tool_cooldown(current_user.id)
    runtime = get_runtime_settings(db)
    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No files provided")

    job = Job(
        owner_id=current_user.id,
        tool=tool,
        status=JobStatus.QUEUED,
        input_file_count=len(files),
        input_total_bytes=0,
        client_ip=get_client_ip(request),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    workdir = create_job_workdir(job.id)
    saved_paths: list[str] = []
    total_bytes = 0

    try:
        for upload in files:
            ext = _resolve_upload_ext(upload.filename, input_kind)
            dest, size = await save_upload_streaming(upload, workdir, ext, runtime.max_upload_bytes)
            total_bytes += size
            if total_bytes > runtime.max_request_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Total upload size exceeds {runtime.max_request_mb} MB",
                )

            try:
                _validate_staged_file(
                    dest,
                    input_kind,
                    allow_encrypted=allow_encrypted,
                    pdf_password=pdf_password,
                )
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

            saved_paths.append(str(dest))
    except Exception:
        cleanup_job_workdir(job.id)
        db.delete(job)
        db.commit()
        raise

    job.input_total_bytes = total_bytes
    db.commit()

    queue_pos = dispatch_pdf_job(
        job_id=job.id,
        user_id=current_user.id,
        tool=tool,
        input_paths=saved_paths,
        output_display_name=sanitize_display_filename(output_name),
        params={**params, "save_to_storage": save_to_storage},
    )

    active, _ = get_system_concurrency_snapshot()
    return JobOut(
        id=job.id,
        tool=job.tool,
        status=job.status,
        queue_position=queue_pos,
        active_global_jobs=active,
        max_global_concurrency=runtime.max_global_concurrency,
        input_file_count=job.input_file_count,
        input_total_bytes=job.input_total_bytes,
        output_document_id=job.output_document_id,
        error_message=job.error_message,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


def _inspect_pdf_bytes_sync(raw: bytes, safe_name: str, pdf_password: str = "") -> dict[str, Any]:
    reader = PdfReader(BytesIO(raw), strict=False)
    encrypted = bool(reader.is_encrypted)
    if encrypted and pdf_password:
        try:
            with pikepdf.open(BytesIO(raw), password=pdf_password) as pdf:
                return {"name": safe_name, "page_count": len(pdf.pages), "encrypted": True}
        except pikepdf.PasswordError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect PDF password") from exc
    page_count = 0 if encrypted else len(reader.pages)
    return {"name": safe_name, "page_count": page_count, "encrypted": encrypted}


def _render_pdf_page_preview_dict(
    pdf_bytes: bytes,
    safe_name: str,
    size_bytes: int,
    page: int,
) -> dict[str, Any]:
    reader = PdfReader(BytesIO(pdf_bytes), strict=False)
    page_count = len(reader.pages)
    target_page = max(1, min(page, max(1, page_count)))
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            pdf_page = doc[target_page - 1]
            pw, ph = pdf_page.get_size()
            bitmap = pdf_page.render(scale=safe_render_scale(pw, ph, 1.2))
            pil_img = bitmap.to_pil()
            bitmap.close()
            pdf_page.close()
        finally:
            doc.close()
    try:
        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    finally:
        pil_img.close()
    return {
        "kind": "pdf",
        "name": safe_name,
        "size_bytes": size_bytes,
        "encrypted": False,
        "page": target_page,
        "page_count": page_count,
        "image_data_url": f"data:image/png;base64,{b64}",
        "text_excerpt": None,
    }


def _render_staged_preview_sync(raw: bytes, safe_name: str, page: int, pdf_password: str = "") -> dict[str, Any]:
    ext = Path(safe_name).suffix.lower()

    if raw.startswith(PDF_MAGIC) or ext == ".pdf":
        if not raw.startswith(PDF_MAGIC):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PDF file")
        reader = PdfReader(BytesIO(raw), strict=False)
        pdf_bytes = raw
        if reader.is_encrypted:
            if not pdf_password:
                return {
                    "kind": "pdf",
                    "name": safe_name,
                    "size_bytes": len(raw),
                    "encrypted": True,
                    "page": 1,
                    "page_count": 0,
                    "image_data_url": None,
                    "text_excerpt": None,
                }
            dec_buf = BytesIO()
            try:
                with pikepdf.open(BytesIO(raw), password=pdf_password) as pdf:
                    pdf.save(dec_buf)
            except pikepdf.PasswordError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect PDF password") from exc
            pdf_bytes = dec_buf.getvalue()
        return _render_pdf_page_preview_dict(pdf_bytes, safe_name, len(raw), page)

    if ext in OFFICE_MARKERS:
        file_hash = hashlib.sha256(raw).hexdigest()
        cached_pdf = _get_cached_office_pdf(file_hash)
        if cached_pdf is not None:
            return _render_pdf_page_preview_dict(cached_pdf, safe_name, len(raw), page)

        with tempfile.TemporaryDirectory(prefix="staged_prev_") as tmpdir:
            tmp_path = Path(tmpdir) / f"input{ext}"
            tmp_path.write_bytes(raw)
            try:
                validate_office_file(tmp_path)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

            pdf_out = Path(tmpdir) / "preview.pdf"
            if convert_office_to_visual_pdf(tmp_path, pdf_out):
                pdf_bytes = pdf_out.read_bytes()
                _set_cached_office_pdf(file_hash, pdf_bytes)
                return _render_pdf_page_preview_dict(pdf_bytes, safe_name, len(raw), page)

            try:
                lines = _extract_ooxml_lines(tmp_path, ext)
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        excerpt = "\n".join(lines[:180])[:10000]
        return {
            "kind": "office",
            "name": safe_name,
            "size_bytes": len(raw),
            "encrypted": False,
            "page": 1,
            "page_count": 1,
            "image_data_url": None,
            "text_excerpt": excerpt,
        }

    if ext in (".txt", ".csv", ".json", ".md", ".xml", ".log"):
        excerpt = raw.decode("utf-8", errors="replace")[:10000]
        return {
            "kind": "text",
            "name": safe_name,
            "size_bytes": len(raw),
            "encrypted": False,
            "page": 1,
            "page_count": 1,
            "image_data_url": None,
            "text_excerpt": excerpt,
        }

    return {
        "kind": "binary",
        "name": safe_name,
        "size_bytes": len(raw),
        "encrypted": False,
        "page": 1,
        "page_count": 0,
        "image_data_url": None,
        "text_excerpt": None,
    }


@router.post("/inspect-pdf")
async def inspect_pdfs(
    files: list[UploadFile] = File(...),
    pdf_password: str = Form(default=""),
    current_user: User = Depends(get_current_user),
) -> dict[str, list[dict[str, Any]]]:
    _ = current_user
    runtime = get_runtime_settings()
    results: list[dict[str, Any]] = []
    for upload in files:
        raw = await upload.read(runtime.max_upload_bytes + 1)
        if len(raw) > runtime.max_upload_bytes:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File too large")
        if not raw.startswith(PDF_MAGIC):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid PDF file")
        safe_name = sanitize_display_filename(upload.filename, "document.pdf")
        results.append(await run_in_threadpool(_inspect_pdf_bytes_sync, raw, safe_name, pdf_password))
    return {"files": results}


@router.post("/preview-staged")
async def preview_staged_file(
    file: UploadFile = File(...),
    page: int = Form(default=1),
    pdf_password: str = Form(default=""),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _enforce_preview_cooldown(current_user.id, "preview_staged")
    runtime = get_runtime_settings()
    raw = await file.read(runtime.max_upload_bytes + 1)
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file")
    if len(raw) > runtime.max_upload_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File too large")

    safe_name = sanitize_display_filename(file.filename, "file.bin")
    return await run_in_threadpool(_render_staged_preview_sync, raw, safe_name, page, pdf_password)


@router.post("/merge", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_merge(
    request: Request,
    files: list[UploadFile] = File(...),
    output_name: str = Form(default="merged.pdf"),
    page_plan_json: str = Form(default=""),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    page_plan: list[dict[str, Any]] | None = None
    if page_plan_json.strip():
        try:
            parsed = json.loads(page_plan_json)
            if not isinstance(parsed, list) or not parsed:
                raise ValueError("page_plan_json must be a non-empty array")
            page_plan = parsed
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid page plan") from exc
    elif len(files) < 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Upload at least 2 PDF files")

    if not output_name.lower().endswith(".pdf"):
        output_name += ".pdf"
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="merge",
        files=files,
        input_kind="pdf",
        allow_encrypted=False,
        output_name=output_name,
        params={"page_plan": page_plan},
        pdf_password=pdf_password,
        save_to_storage=save_to_storage,
    )


@router.post("/split", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_split(
    request: Request,
    file: UploadFile = File(...),
    mode: str = Form(default="range"),
    ranges: str = Form(default=""),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    if mode not in ("range", "each"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid split mode")
    stem = Path(sanitize_display_filename(file.filename, "split.pdf")).stem
    out = f"{stem}_pages.zip" if mode == "each" else f"{stem}_split.pdf"
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="split",
        files=[file],
        input_kind="pdf",
        allow_encrypted=False,
        output_name=out,
        params={"mode": mode, "ranges": ranges},
        pdf_password=pdf_password,
        save_to_storage=save_to_storage,
    )


@router.post("/editor/session")
async def create_editor_session(
    file: UploadFile = File(...),
    pdf_password: str = Form(default=""),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    _enforce_preview_cooldown(current_user.id, "editor_session")
    _prune_excess_editor_sessions(current_user.id)
    runtime = get_runtime_settings()
    session_id = uuid.uuid4().hex
    folder_key = f"editor_{current_user.id}_{session_id}"
    workdir = create_job_workdir(folder_key)
    try:
        dest, size = await save_upload_streaming(file, workdir, ".pdf", runtime.max_upload_bytes)
        _unlock_staged_pdf_if_needed(dest, pdf_password)
        page_count = validate_pdf_file(dest)
        reader = PdfReader(str(dest), strict=False)
        pages = [
            {
                "page": idx + 1,
                "width": round(float(p.mediabox.width), 2),
                "height": round(float(p.mediabox.height), 2),
                "rotation": int(p.rotation or 0),
            }
            for idx, p in enumerate(reader.pages)
        ]
        (workdir / "meta.json").write_text(
            json.dumps({"owner_id": current_user.id, "pdf": dest.name, "page_count": page_count}),
            encoding="utf-8",
        )
        return {
            "session_id": session_id,
            "filename": sanitize_display_filename(file.filename, "document.pdf"),
            "size_bytes": size,
            "page_count": page_count,
            "pages": pages,
        }
    except HTTPException:
        cleanup_job_workdir(folder_key)
        raise
    except ValueError as exc:
        cleanup_job_workdir(folder_key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception:
        cleanup_job_workdir(folder_key)
        raise


@router.get("/editor/session/{session_id}/page/{page}")
def render_editor_page(
    session_id: str,
    page: int,
    scale: float = Query(default=1.4, ge=0.3, le=2.5),
    current_user: User = Depends(get_current_user),
) -> Response:
    if not session_id.isalnum() or len(session_id) != 32:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session id")

    base = get_settings().uploads_dir.resolve()
    workdir = (base / f"editor_{current_user.id}_{session_id}").resolve()
    if not workdir.is_relative_to(base) or not (workdir / "meta.json").exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Editor session not found")

    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    if meta.get("owner_id") != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    pdf_path = (workdir / meta["pdf"]).resolve()
    if not pdf_path.is_relative_to(workdir) or not pdf_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source PDF missing")

    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            if page < 1 or page > len(doc):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page out of range")
            pdf_page = doc[page - 1]
            pw, ph = pdf_page.get_size()
            bitmap = pdf_page.render(scale=safe_render_scale(pw, ph, scale))
            pil_img = bitmap.to_pil()
            bitmap.close()
            pdf_page.close()
        finally:
            doc.close()
    try:
        buf = BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        return Response(
            content=buf.getvalue(),
            media_type="image/png",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
        )
    finally:
        pil_img.close()


def _sample_block_colors(
    img,
    px0: int,
    py0: int,
    px1: int,
    py1: int,
) -> tuple[str, str]:
    iw, ih = img.size
    px0 = max(0, min(iw - 1, px0))
    py0 = max(0, min(ih - 1, py0))
    px1 = max(px0 + 1, min(iw, px1))
    py1 = max(py0 + 1, min(ih, py1))

    # Sample border pixels just outside the text box to determine true background color.
    border_pixels: list[tuple[int, int, int]] = []
    step_x = max(1, (px1 - px0) // 12)
    step_y = max(1, (py1 - py0) // 6)
    top_y = max(0, py0 - 2)
    bot_y = min(ih - 1, py1 + 1)
    for x in range(px0, px1, step_x):
        border_pixels.append(img.getpixel((x, top_y))[:3])
        border_pixels.append(img.getpixel((x, bot_y))[:3])
    left_x = max(0, px0 - 2)
    right_x = min(iw - 1, px1 + 1)
    for y in range(py0, py1, step_y):
        border_pixels.append(img.getpixel((left_x, y))[:3])
        border_pixels.append(img.getpixel((right_x, y))[:3])

    if not border_pixels:
        bg = (255, 255, 255)
    else:
        rs = sorted(p[0] for p in border_pixels)
        gs = sorted(p[1] for p in border_pixels)
        bs = sorted(p[2] for p in border_pixels)
        mid = len(border_pixels) // 2
        bg = (rs[mid], gs[mid], bs[mid])

    # Find the strongest contrasting pixel inside the text box for foreground text color.
    best_fg: tuple[int, int, int] | None = None
    best_dist = 0
    in_step_x = max(1, (px1 - px0) // 24)
    in_step_y = max(1, (py1 - py0) // 8)
    for y in range(py0, py1, in_step_y):
        for x in range(px0, px1, in_step_x):
            rgb = img.getpixel((x, y))[:3]
            dist = abs(rgb[0] - bg[0]) + abs(rgb[1] - bg[1]) + abs(rgb[2] - bg[2])
            if dist > best_dist:
                best_dist = dist
                best_fg = rgb

    if best_fg is None or best_dist < 40:
        luma = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        fg = (255, 255, 255) if luma < 140 else (15, 23, 42)
    else:
        fg = best_fg

    bg_hex = f"#{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}"
    fg_hex = f"#{fg[0]:02X}{fg[1]:02X}{fg[2]:02X}"
    return bg_hex, fg_hex


def _extract_editor_page_text_blocks_sync(pdf_path: Path, page_num: int) -> dict[str, Any]:
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            if page_num < 1 or page_num > len(doc):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page out of range")
            pdf_page = doc[page_num - 1]
            pw, ph = pdf_page.get_size()
            if pw <= 0 or ph <= 0:
                pdf_page.close()
                return {"page": page_num, "blocks": []}

            bitmap = pdf_page.render(scale=1.0)
            pil_img = bitmap.to_pil().convert("RGB")
            iw, ih = pil_img.size
            tp = pdf_page.get_textpage()
            raw_rects: list[tuple[float, float, float, float, str]] = []
            try:
                count = min(tp.count_rects(), 400)
                for idx in range(count):
                    left, bottom, right, top = tp.get_rect(idx)
                    inset_x = min(0.5, max(0.0, (right - left) * 0.05))
                    inset_y = min(0.5, max(0.0, (top - bottom) * 0.05))
                    text = tp.get_text_bounded(
                        left + inset_x,
                        bottom + inset_y,
                        right - inset_x,
                        top - inset_y,
                    ).strip()
                    if not text:
                        text = tp.get_text_bounded(left, bottom, right, top).strip()
                    if text:
                        raw_rects.append((left, bottom, right, top, text))
            finally:
                tp.close()
                bitmap.close()
                pdf_page.close()
        finally:
            doc.close()

    blocks: list[dict[str, Any]] = []
    try:
        for idx, (left, bottom, right, top, text) in enumerate(raw_rects):
            x = max(0.0, min(0.99, left / pw))
            y = max(0.0, min(0.99, (ph - top) / ph))
            bw = max(0.01, min(1.0 - x, (right - left) / pw))
            bh = max(0.01, min(1.0 - y, (top - bottom) / ph))
            font_size = round(max(6.5, min(48.0, (top - bottom) * 0.85)), 1)

            bg_hex, fg_hex = _sample_block_colors(
                pil_img,
                int(x * iw),
                int(y * ih),
                int((x + bw) * iw),
                int((y + bh) * ih),
            )
            blocks.append(
                {
                    "id": f"tb_{idx}",
                    "text": text,
                    "x": round(x, 5),
                    "y": round(y, 5),
                    "w": round(bw, 5),
                    "h": round(bh, 5),
                    "fontSize": font_size,
                    "bgColor": bg_hex,
                    "color": fg_hex,
                }
            )
    finally:
        pil_img.close()
    return {"page": page_num, "blocks": blocks}


@router.get("/editor/session/{session_id}/page/{page}/text-blocks")
async def editor_page_text_blocks(
    session_id: str,
    page: int,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if not session_id.isalnum() or len(session_id) != 32:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session id")

    base = get_settings().uploads_dir.resolve()
    workdir = (base / f"editor_{current_user.id}_{session_id}").resolve()
    if not workdir.is_relative_to(base) or not (workdir / "meta.json").exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Editor session not found")

    meta = json.loads((workdir / "meta.json").read_text(encoding="utf-8"))
    if meta.get("owner_id") != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    pdf_path = (workdir / meta["pdf"]).resolve()
    if not pdf_path.is_relative_to(workdir) or not pdf_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source PDF missing")

    return await run_in_threadpool(_extract_editor_page_text_blocks_sync, pdf_path, page)


@router.post("/organize", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_organize(
    request: Request,
    file: UploadFile = File(...),
    operations_json: str = Form(...),
    global_options_json: str = Form(default="{}"),
    overlay_images: list[UploadFile] = File(default=[]),
    overlay_keys_json: str = Form(default="[]"),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    try:
        operations = json.loads(operations_json)
        if not isinstance(operations, list) or not operations:
            raise ValueError("operations_json must be a non-empty JSON array")
        global_options = json.loads(global_options_json or "{}")
        if not isinstance(global_options, dict):
            global_options = {}
        overlay_keys = json.loads(overlay_keys_json or "[]")
        if not isinstance(overlay_keys, list):
            overlay_keys = []
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid operations payload") from exc

    _enforce_tool_cooldown(current_user.id)
    runtime = get_runtime_settings(db)
    stem = Path(sanitize_display_filename(file.filename, "edited.pdf")).stem

    job = Job(
        owner_id=current_user.id,
        tool="organize",
        status=JobStatus.QUEUED,
        input_file_count=1 + len(overlay_images),
        input_total_bytes=0,
        client_ip=get_client_ip(request),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    workdir = create_job_workdir(job.id)
    try:
        pdf_dest, total_bytes = await save_upload_streaming(file, workdir, ".pdf", runtime.max_upload_bytes)
        _unlock_staged_pdf_if_needed(pdf_dest, pdf_password)
        validate_pdf_file(pdf_dest)

        image_map: dict[str, str] = {}
        for idx, img_upload in enumerate(overlay_images[:20]):
            ext = Path(img_upload.filename or "").suffix.lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                ext = ".png"
            img_dest, img_size = await save_upload_streaming(img_upload, workdir, ext, runtime.max_upload_bytes)
            total_bytes += img_size
            if total_bytes > runtime.max_request_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Total upload size exceeds {runtime.max_request_mb} MB",
                )
            validate_image_file(img_dest)
            key = str(overlay_keys[idx]) if idx < len(overlay_keys) else f"img_{idx}"
            image_map[key] = str(img_dest)
    except HTTPException:
        cleanup_job_workdir(job.id)
        db.delete(job)
        db.commit()
        raise
    except ValueError as exc:
        cleanup_job_workdir(job.id)
        db.delete(job)
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception:
        cleanup_job_workdir(job.id)
        db.delete(job)
        db.commit()
        raise

    job.input_total_bytes = total_bytes
    db.commit()

    queue_pos = dispatch_pdf_job(
        job_id=job.id,
        user_id=current_user.id,
        tool="organize",
        input_paths=[str(pdf_dest)],
        output_display_name=sanitize_display_filename(f"{stem}_edited.pdf"),
        params={
            "operations": operations,
            "global_options": global_options,
            "image_map": image_map,
            "save_to_storage": save_to_storage,
        },
    )
    active, _ = get_system_concurrency_snapshot()
    return JobOut(
        id=job.id,
        tool=job.tool,
        status=job.status,
        queue_position=queue_pos,
        active_global_jobs=active,
        max_global_concurrency=runtime.max_global_concurrency,
        input_file_count=job.input_file_count,
        input_total_bytes=job.input_total_bytes,
        output_document_id=job.output_document_id,
        error_message=job.error_message,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )


@router.post("/images-to-pdf", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_images_to_pdf(
    request: Request,
    files: list[UploadFile] = File(...),
    output_name: str = Form(default="images.pdf"),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    if not output_name.lower().endswith(".pdf"):
        output_name += ".pdf"
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="images_to_pdf",
        files=files,
        input_kind="image",
        allow_encrypted=False,
        output_name=output_name,
        params={},
        save_to_storage=save_to_storage,
    )


@router.post("/pdf-to-images", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_pdf_to_images(
    request: Request,
    file: UploadFile = File(...),
    image_format: str = Form(default="png"),
    dpi: int = Form(default=150),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    if image_format.lower() not in ("png", "jpg", "jpeg"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid image format")
    stem = Path(sanitize_display_filename(file.filename, "pages.pdf")).stem
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="pdf_to_images",
        files=[file],
        input_kind="pdf",
        allow_encrypted=False,
        output_name=f"{stem}_images.zip",
        params={"image_format": image_format, "dpi": dpi},
        pdf_password=pdf_password,
        save_to_storage=save_to_storage,
    )


@router.post("/protect", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_protect(
    request: Request,
    file: UploadFile = File(...),
    user_password: str = Form(...),
    owner_password: str | None = Form(default=None),
    allow_print: bool = Form(default=True),
    allow_copy: bool = Form(default=False),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    if len(user_password) < 4:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must be at least 4 characters")
    stem = Path(sanitize_display_filename(file.filename, "protected.pdf")).stem
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="protect",
        files=[file],
        input_kind="pdf",
        allow_encrypted=False,
        output_name=f"{stem}_protected.pdf",
        params={
            "user_password": encrypt_ephemeral_secret(user_password, b"pdf-protect-user"),
            "owner_password": encrypt_ephemeral_secret(owner_password, b"pdf-protect-owner") if owner_password else None,
            "allow_print": allow_print,
            "allow_copy": allow_copy,
        },
        save_to_storage=save_to_storage,
    )


@router.post("/unlock", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_unlock(
    request: Request,
    file: UploadFile = File(...),
    password: str = Form(...),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    stem = Path(sanitize_display_filename(file.filename, "unlocked.pdf")).stem
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="unlock",
        files=[file],
        input_kind="pdf",
        allow_encrypted=True,
        output_name=f"{stem}_unlocked.pdf",
        params={"password": encrypt_ephemeral_secret(password, b"pdf-unlock")},
        save_to_storage=save_to_storage,
    )


@router.post("/office-to-pdf", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_office_to_pdf(
    request: Request,
    file: UploadFile = File(...),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    stem = Path(sanitize_display_filename(file.filename, "document.docx")).stem
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="office_to_pdf",
        files=[file],
        input_kind="office",
        allow_encrypted=False,
        output_name=f"{stem}.pdf",
        params={},
        save_to_storage=save_to_storage,
    )


@router.post("/ocr", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_ocr(
    request: Request,
    file: UploadFile = File(...),
    lang: str = Form(default="aze+eng+rus"),
    output_mode: str = Form(default="pdf"),
    dpi: int = Form(default=200),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    if lang not in ALLOWED_OCR_LANGS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported OCR language")
    if output_mode not in ("pdf", "txt"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OCR output mode")
    stem = Path(sanitize_display_filename(file.filename, "scanned.pdf")).stem
    out = f"{stem}_ocr.txt" if output_mode == "txt" else f"{stem}_searchable.pdf"
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="ocr",
        files=[file],
        input_kind="ocr",
        allow_encrypted=False,
        output_name=out,
        params={"lang": lang, "output_mode": output_mode, "dpi": dpi},
        pdf_password=pdf_password,
        save_to_storage=save_to_storage,
    )


@router.post("/sanitize", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def tool_sanitize(
    request: Request,
    file: UploadFile = File(...),
    strip_annotations: bool = Form(default=True),
    pdf_password: str = Form(default=""),
    save_to_storage: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    clean_name = sanitize_display_filename(file.filename, "clean.pdf")
    p = Path(clean_name)
    out = f"{p.stem}_clean{p.suffix}"
    return await _stage_and_enqueue(
        db=db,
        request=request,
        current_user=current_user,
        tool="sanitize",
        files=[file],
        input_kind="sanitize",
        allow_encrypted=False,
        output_name=out,
        params={"strip_annotations": strip_annotations},
        pdf_password=pdf_password,
        save_to_storage=save_to_storage,
    )
