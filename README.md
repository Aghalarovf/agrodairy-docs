# AgroDairy Docs — Enterprise On-Premise Document & File Platform

**AgroDairy Docs** is a self-hosted, offline-capable enterprise web platform for PDF processing, visual PDF editing, OCR, high-fidelity Office-to-PDF conversion, secure internal file transfers, and user feedback ticketing. It is built for corporate intranets (zero external cloud dependencies), multi-user concurrency, and strict security isolation.

> **For AI Coding Agents & Maintainers:** This document is structured as an authoritative technical blueprint. Read [Section 5: Critical Engineering Invariants](#5-critical-engineering-invariants) and [Section 12: AI Agent Quick-Start Guide](#12-ai-agent-quick-start-guide) before making any code changes.

---

## 1. Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS, `next-intl` (`az`, `en`, `ru`), `lucide-react` |
| **Backend API** | FastAPI, Python 3.12+, SQLAlchemy 2.0, Pydantic v2 / `pydantic-settings`, Uvicorn |
| **Database** | PostgreSQL 16 (production / Docker) or SQLite (local dev / pytest) |
| **Queue & Cache** | Valkey 7.2 (Redis-compatible) + Celery 5.4 (`--autoscale=50,4`) + Celery Beat; or in-process `local` queue for single-machine Windows dev |
| **PDF & Document Engines** | `pypdf`, `pikepdf`, `pymupdf` (PyMuPDF), `pypdfium2`, `reportlab`, `Pillow`, `pytesseract` + Tesseract OCR 5.4 (`aze`, `eng`, `rus`), LibreOffice / Windows MS Office COM |
| **Reverse Proxy** | Nginx 1.27 Alpine (gzip, static asset caching, upload size enforcement, security headers) |
| **Auth & Security** | Active Directory (LDAP/LDAPS) with local Argon2id fallback, HttpOnly JWT Access/Refresh cookies, CSRF double-submit token |

---

## 2. High-Level Architecture

```mermaid
flowchart LR
    User["Browser (LAN / Intranet)"] --> Nginx["Nginx :80\n(gzip, /_next/static cache)"]
    Nginx -->|"/* (UI)"| Frontend["Next.js 15 Frontend :3000\n(az / en / ru)"]
    Nginx -->|"/api/*"| Backend["FastAPI Backend :8000\n(Auth, CSRF, Validation, Preview)"]
    Backend --> PG[("PostgreSQL 16\nUsers, Jobs, Docs, Settings, Tickets")]
    Backend --> Valkey[("Valkey 7.2\nBroker, Cooldowns, Rate Limits")]
    Backend --> Storage[("Shared Storage Volume\nuploads/ documents/ transfers/ logs/")]
    Valkey --> Worker["Celery Worker\n(--autoscale=50,4, OMP_THREAD_LIMIT=1)"]
    Valkey --> Beat["Celery Beat\n(Retention & Orphan Cleanup)"]
    Worker --> PG
    Worker --> Storage
    Beat --> PG
    Beat --> Storage
```

### Dual Queue Modes (`QUEUE_BACKEND`)
- **`celery` (Production / Docker):** FastAPI stages uploaded files to `storage/uploads/<job_id>/` and dispatches Celery tasks via Valkey. `concurrency.py` enforces global and per-user concurrency caps.
- **`local` (Single-host Windows / Dev):** Uses `app/workers/local_queue.py` (background thread pool + built-in retention scheduler) with zero Redis/Valkey dependency.

---

## 3. Repository Structure

```text
AgroDairy Docs/
├── .env                          # Single source of truth for local & Docker env vars (gitignored)
├── .env.example                  # Template with safe placeholders
├── docker-compose.yml            # Full 7-service production stack
├── nginx/
│   └── nginx.conf                # Reverse proxy, gzip, static cache, body limits
├── storage/                      # Local runtime storage (mapped to /app/storage in Docker)
│   ├── uploads/                  # Transient staged job inputs & editor sessions
│   ├── documents/                # Per-user processed output files (<user_id>/<uuid>.<ext>)
│   ├── transfers/                # Public share links & direct user-to-user transfers
│   └── logs/                     # Daily JSONL audit logs
├── backend/
│   ├── app.py                    # Local Windows launcher (auto-bootstraps root .env if missing)
│   ├── Dockerfile                # Python + LibreOffice + Tesseract (aze/eng/rus) + Office fonts
│   ├── pyproject.toml            # Pytest config
│   ├── requirements/
│   │   ├── base.txt              # Core Python dependencies
│   │   ├── dev.txt               # pytest, httpx, etc.
│   │   └── prod.txt              # Production extras (psycopg, etc.)
│   ├── app/
│   │   ├── main.py               # FastAPI factory, lifespan, DB init, CORS, security headers
│   │   ├── api/
│   │   │   ├── deps.py           # Auth cookie extraction, CSRF check, admin guard, client IP
│   │   │   └── v1/
│   │   │       ├── router.py     # Aggregates all v1 routers under /api/v1
│   │   │       ├── auth.py       # Login (AD/local), refresh, logout, /me, password change
│   │   │       ├── tools.py      # All PDF/Office/OCR tool endpoints, preview-staged, inspect-pdf, editor session & text-blocks
│   │   │       ├── documents.py  # User docs list, preview-meta, preview-image, /search, download, delete
│   │   │       ├── jobs.py       # Job status polling & user job history
│   │   │       ├── transfers.py  # Password/expiry-protected shareable download links
│   │   │       ├── direct_transfers.py # User-to-user transfers via transfer_code + /badge counter
│   │   │       ├── feedback.py   # User feedback tickets + live feedback_email lookup
│   │   │       └── admin.py      # Users CRUD, runtime settings, audit logs, tickets, stats
│   │   ├── core/
│   │   │   ├── config.py         # Pydantic Settings (auto-loads root .env)
│   │   │   ├── runtime_config.py # Zero-restart DB-backed runtime settings cache
│   │   │   ├── database.py       # SQLAlchemy engine & SessionLocal
│   │   │   ├── security.py       # Argon2id hashing, JWT encode/decode, transfer code gen
│   │   │   ├── crypto.py         # Encryption helpers
│   │   │   ├── rate_limit.py     # Login rate limiting & atomic 3s per-user tool cooldown
│   │   │   └── audit_logger.py   # Structured JSONL audit writer + chunked reverse reader
│   │   ├── models/               # SQLAlchemy ORM models (8 tables)
│   │   │   ├── user.py           # User, UserRole, AuthSource
│   │   │   ├── token.py          # RefreshToken (revocation/rotation)
│   │   │   ├── job.py            # Job, JobStatus
│   │   │   ├── document.py       # Document (output artifacts with retention)
│   │   │   ├── transfer.py       # Transfer (link-based file sharing)
│   │   │   ├── direct_transfer.py# DirectTransfer (user-to-user inbox/sent)
│   │   │   ├── feedback.py       # FeedbackTicket
│   │   │   └── system_setting.py # SystemSetting (key/value runtime overrides)
│   │   ├── services/pdf/         # Pure document-processing engines
│   │   │   ├── pdfium_lock.py    # Global RLock serializing all pypdfium2 C++ calls
│   │   │   ├── fonts.py          # Unicode TTF font discovery/registration (Arial/DejaVu for AZ/RU)
│   │   │   ├── merge.py          # Multi-PDF merge with custom page order & rotation
│   │   │   ├── split.py          # Range-based or per-page ZIP split
│   │   │   ├── images.py         # Images -> PDF and PDF -> PNG/JPG ZIP
│   │   │   ├── protect.py        # AES-256 PDF encrypt (permissions) & decrypt/unlock
│   │   │   ├── office.py         # Office (.docx/.xlsx/.pptx) -> PDF (LibreOffice / Win COM / fallback)
│   │   │   ├── ocr.py            # pytesseract + Tesseract OCR (aze/eng/rus -> searchable PDF or TXT)
│   │   │   ├── organize.py       # Visual PDF Editor export (PyMuPDF true redaction + pikepdf Form XObject overlays)
│   │   │   └── sanitizer.py      # Metadata, JavaScript, OpenAction, and annotation stripping
│   │   ├── utils/                # File validation (magic bytes, zip bombs), storage path guards
│   │   └── workers/              # Celery app, dispatcher, concurrency guards, local_queue, cleanup
│   └── tests/                    # 11 pytest modules (22 comprehensive tests)
└── frontend/
    ├── next.config.ts            # next-intl plugin + API rewrites (reads root .env)
    ├── messages/                 # Full i18n bundles: az.json, en.json, ru.json
    └── src/
        ├── context/
        │   ├── AuthContext.tsx   # Session state, CSRF sync, single-flight expiry handler
        │   └── StagedFilesContext.tsx # Dashboard Quick-Add in-memory staged files shared across tools
        ├── lib/
        │   ├── api.ts            # Fetch wrapper, CSRF header injection, single-flight refreshSessionLocked()
        │   └── types.ts          # Shared TypeScript interfaces
        ├── components/
        │   ├── layout/           # AppShell (top nav, equal-width buttons, badge polling), LanguageSwitcher, NavigationProgress
        │   ├── feedback/         # AdminTicketManager, FeedbackEmailCard
        │   └── pdf/
        │       ├── FileDropzone.tsx          # Drag-drop + reorderable file list
        │       ├── StagedFilePreviewPanel.tsx# Dashboard right-side live preview (PDF/Office/Image/Text, inline encrypted PDF unlock, fullscreen portal + cursor zoom/pan)
        │       ├── ResultPreviewPanel.tsx    # Tool output preview (fullscreen portal, cursor zoom/pan, 5s throttled document text search)
        │       ├── PdfEditorStudio.tsx       # Interactive visual PDF editor (thumbnails, Edit Text in-place, text/draw/stamp/highlight/redact/image/crop, scoped wheel zoom)
        │       └── JobStatusCard.tsx         # Live job status, queue position, download link
        └── app/[locale]/         # Localized routes: dashboard, tools/[tool], transfers, documents, feedback, admin, login, share/[token]
```

---

## 4. Feature & Tool Matrix

| Tool ID | UI Name (AZ / EN) | Status | Backend Endpoint(s) | Service Module | Encrypted PDF Support |
|---|---|---|---|---|---|
| `merge` | PDF Birləşdir / Merge PDF | **Active** | `POST /tools/merge`, `POST /tools/inspect-pdf` | `merge.py` | Auto-prompt `pdf_password` |
| `split` | PDF Böl / Split PDF | **Active** | `POST /tools/split` | `split.py` | Auto-prompt `pdf_password` |
| `images` | Şəkil və PDF Çeviricisi / Image & PDF Converter | **Active** | `POST /tools/images-to-pdf`, `POST /tools/pdf-to-images` | `images.py` | Auto-prompt `pdf_password` (PDF→Img) |
| `protect` | PDF Təhlükəsizliyi / PDF Security (Protect + Unlock) | **Active** | `POST /tools/protect`, `POST /tools/unlock` | `protect.py` | Built-in password UI |
| `office-to-pdf` | Ofis Sənədləri Çeviricisi / Office Document Converter | **Active** | `POST /tools/office-to-pdf` | `office.py` | N/A (OOXML inputs) |
| `sanitize` | PDF Təmizləmə / Sanitize PDF | **Active** | `POST /tools/sanitize` | `sanitizer.py` | Auto-prompt `pdf_password` |
| `ocr` | OCR (Mətn Tanıma) / OCR Text Recognition | **Active** | `POST /tools/ocr` | `ocr.py` | Auto-prompt `pdf_password` |
| `organize` | PDF Redaktor / PDF Editor | **Active** | `POST /tools/editor/session`, `GET /tools/editor/session/{id}/page/{p}`, `GET .../text-blocks`, `POST /tools/organize` | `organize.py` | Backend accepts `pdf_password` |

> **Note:** Compress PDF and Watermark were intentionally removed from the platform. Do not re-add them unless explicitly requested.

### Additional Platform Modules
- **Dashboard Quick-Add & Live Preview (`StagedFilePreviewPanel.tsx`):** Users can drag/drop files directly on the Dashboard; files persist in `StagedFilesContext` and pre-populate any compatible tool the user opens. The right-side preview panel aligns with the Quick-Add card, renders PDFs, Office files (visually converted with full design!), images, and text, supports unlocking encrypted PDFs inline, and expands to a fullscreen `createPortal` modal with cursor-anchored wheel zoom (`50%–400%`) and drag-to-pan.
- **Direct Transfers (`/transfers`) & Public Share Links (`/share/[token]`):** Send up to 2 GB files directly to colleagues via unique `transfer_code` (with live unread badge via `/transfers/direct/badge`), or generate expiring password-protected download links.
- **Feedback & Ticketing (`/feedback` & Admin Tickets tab):** Users submit bug reports/suggestions and see the live admin-configurable `feedback_email`. Admins triage, update status, and respond in `/admin`.
- **Zero-Restart Admin Runtime Settings (`/admin`):** Live-editable limits (`max_global_concurrency`, `max_user_concurrency`, `max_upload_mb`, `max_pdf_pages`, retention days, quotas, `feedback_email`, etc.) stored in `system_settings` and reflected immediately without restarting backend/workers.

---

## 5. Critical Engineering Invariants

**Every AI agent or developer modifying this codebase MUST preserve these invariants:**

### 5.1 `PDFIUM_LOCK` — Mandatory Thread Serialization (`backend/app/services/pdf/pdfium_lock.py`)
`pypdfium2` wraps Google's C++ PDFium library, which holds non-thread-safe global font/glyph cache state. Calling `pdfium.PdfDocument` concurrently from multiple FastAPI threadpool workers causes:
- `PdfiumError: Failed to load page.` (HTTP 500)
- Corrupted glyph advance widths (all characters stacked on top of each other)
- Blank white rendered pages

**Rule:** Every `pypdfium2` call (`PdfDocument`, `render()`, `get_textpage()`) MUST execute inside `with PDFIUM_LOCK:`. Convert bitmaps to PIL (`bitmap.to_pil()`), close PDFium objects, and release `PDFIUM_LOCK` *before* PNG encoding, disk I/O, or OCR.

### 5.2 Overlay Font Isolation via `pikepdf` Form XObjects (`organize.py`)
Never use `pypdf`'s `page.merge_page(overlay_page)` to merge a ReportLab overlay onto an arbitrary PDF. If the source PDF also uses ReportLab (or matching resource names `/F1`, `/F2+0`, `/F3+0`), `pypdf.merge_page()` overwrites the original page's font dictionary with the overlay's tiny subset font, collapsing all text on the original page into stacked glyphs.

**Rule:** Always stamp overlays using `pikepdf` as isolated Form XObjects (`base_pdf.copy_foreign(ovl_pdf.pages[0].as_form_xobject())` + `add_resource(..., "/XObject", unique_name)` + `q ... Q` graphics state wrapping).

### 5.3 True PDF Text Replacement (`organize.py` + `tools.py`)
The PDF Editor's **"Mətni Dəyiş" (Edit Text)** tool is NOT merely visual masking:
1. `GET /api/v1/tools/editor/session/{session_id}/page/{page}/text-blocks` extracts exact text rects via `pypdfium2` (with slight inward inset to avoid adjacent character bleed), calculates font size (`(top - bottom) * 0.85`), and samples border/interior pixels to detect exact `bgColor` and foreground `color`.
2. On export (`organize.py`), `_strip_redacted_text_from_pdf()` uses **`pymupdf`** (`add_redact_annot(..., fill=False)` + `apply_redactions(images=PDF_REDACT_IMAGE_NONE, graphics=PDF_REDACT_LINE_ART_NONE)`) to permanently delete the old text objects from the PDF's internal content stream without disturbing table borders or images.
3. Then `pikepdf` stamps the replacement Unicode text (`ə, ğ, ş, ç, ö, ü, ı` supported) as an isolated Form XObject.
4. Both **Edit Text** (`sourceBlockId` set) and **Redact** (`type == "redact"`) use this true text-stream redaction.

### 5.4 Office-to-PDF Fidelity & Staged Preview Cache (`office.py`, `tools.py`)
- Conversion priority: **LibreOffice headless** (with an isolated per-job `TemporaryDirectory` `-env:UserInstallation=...` so 50 parallel workers never lock-collide) → **Windows Microsoft Office COM** (`Word.Application`, `Excel.Application`, `PowerPoint.Application`, serialized via `_WIN_COM_LOCK`, skipped when `ENVIRONMENT == "test"`) → **OOXML text ReportLab fallback**.
- `POST /api/v1/tools/preview-staged` uses `convert_office_to_visual_pdf()` and caches converted PDF bytes in a thread-safe SHA-256 LRU cache (`_OFFICE_PREVIEW_CACHE`, max 16 entries) so page navigation on Office previews is instant and preserves full design/fonts/tables.

### 5.5 Encrypted PDF Support Across All Sections
- Backend `_unlock_staged_pdf_if_needed()` in `tools.py` decrypts staged PDFs in place with `pikepdf` before validation whenever `pdf_password` is supplied (returning HTTP `400` on missing/incorrect password).
- Frontend `tools/[tool]/page.tsx` inspects uploaded `.pdf` files via `POST /tools/inspect-pdf` on all non-`protect/unlock` tools, automatically showing an amber password input card and blocking submit until filled.
- `StagedFilePreviewPanel.tsx` displays an inline unlock form when `serverPreview.encrypted === true` and preserves the form with error feedback on wrong passwords.

### 5.6 Anti-Abuse 3-Second Per-User Cooldown & Throttled Search
- **Tool submission cooldown:** Enforced atomically server-side via `check_and_set_tool_cooldown(user_id, 3.0)` in `rate_limit.py` (disabled when `ENVIRONMENT == "test"`), paired with a silent 3-second button disable in `tools/[tool]/page.tsx` (no countdown text, uses `setInterval` gated on boolean `isCoolingDown`).
- **OCR / PDF preview text search (`ResultPreviewPanel.tsx`):** `GET /api/v1/documents/{id}/search?q=...` is throttled to **at most 1 request per 5 seconds** only when the query actually changes (never per keystroke).

### 5.7 Single-Flight Auth Refresh & Portal Modals
- `frontend/src/lib/api.ts` serializes concurrent 401 refresh attempts through `refreshSessionLocked()` and triggers `onSessionExpired` once to prevent infinite 401 polling storms.
- Polling in `AppShell.tsx` and `transfers/page.tsx` is gated on authenticated user state and `document.visibilityState === "visible"`.
- Fullscreen preview modals (`StagedFilePreviewPanel.tsx`, `ResultPreviewPanel.tsx`) MUST render via `createPortal(..., document.body)` so parent CSS transforms (`lg:translate-x-0`) never trap `position: fixed`.
- In `PdfEditorStudio.tsx`, the right editor grid column MUST use `lg:grid-cols-[300px_minmax(0,1fr)]` and `min-w-0` on inner flex containers so wheel-zooming the PDF never expands the outer container width.

### 5.8 Single Source of Truth `.env`
- Root `C:\AgroDairy Utils\.env` is loaded by `backend/app/core/config.py`, `backend/app.py`, `frontend/next.config.ts`, and `docker-compose.yml`.
- `backend/app.py` auto-creates `.env` from `.env.example` if missing and replaces any `CHANGE_ME` secret placeholders with cryptographically random values. Never hardcode LAN IPs or secrets in source files.

---

## 6. Database Models & Storage Layout

| Model (`backend/app/models/`) | Table | Purpose |
|---|---|---|
| `User` | `users` | Local & AD accounts, `role` (`user`/`admin`), `auth_source`, unique `transfer_code`, `is_active` |
| `RefreshToken` | `refresh_tokens` | Rotated/revoked JWT refresh token hashes |
| `Job` | `jobs` | Async processing jobs (`queued` → `processing` → `completed`/`failed`), `output_document_id`, `error_message` |
| `Document` | `documents` | Per-user output files, `mime_type`, `size_bytes`, `page_count`, retention expiry |
| `Transfer` | `transfers` | Public/password-protected shareable download links with expiry & download limits |
| `DirectTransfer` | `direct_transfers` | User-to-user direct file transfers (`is_read` drives the nav badge) |
| `FeedbackTicket` | `feedback_tickets` | User feedback/bug tickets, status (`open`/`in_progress`/`resolved`/`closed`), admin reply |
| `SystemSetting` | `system_settings` | Runtime admin overrides loaded by `runtime_config.py` |

### Storage Isolation & Retention
- All file paths are validated against their root directory (`Path.resolve().is_relative_to(...)`) to prevent path traversal.
- Deleting a user also purges their orphan files on disk (`documents/<user_id>/`).
- Scheduled cleanup (`cleanup_tasks.py` / `local_queue.py`) prunes expired documents, expired transfers, stale `uploads/` directories, and old JSONL audit logs.

---

## 7. REST API Reference (`/api/v1`)

| Group | Key Endpoints |
|---|---|
| **Health** | `GET /api/health` |
| **Auth** | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password` |
| **Tools** | `POST /tools/inspect-pdf`, `POST /tools/preview-staged`, `POST /tools/merge`, `POST /tools/split`, `POST /tools/images-to-pdf`, `POST /tools/pdf-to-images`, `POST /tools/protect`, `POST /tools/unlock`, `POST /tools/office-to-pdf`, `POST /tools/ocr`, `POST /tools/sanitize`, `POST /tools/editor/session`, `GET /tools/editor/session/{id}/page/{p}`, `GET /tools/editor/session/{id}/page/{p}/text-blocks`, `POST /tools/organize` |
| **Documents** | `GET /documents`, `GET /documents/{id}/preview-meta`, `GET /documents/{id}/preview-image?page=N`, `GET /documents/{id}/search?q=...`, `GET /documents/{id}/download`, `DELETE /documents/{id}` |
| **Jobs** | `GET /jobs`, `GET /jobs/{id}` |
| **Transfers** | `POST /transfers`, `GET /transfers`, `DELETE /transfers/{id}`, `GET /transfers/public/{token}`, `POST /transfers/public/{token}/download` |
| **Direct Transfers** | `POST /transfers/direct`, `GET /transfers/direct/inbox`, `GET /transfers/direct/sent`, `GET /transfers/direct/badge`, `GET /transfers/direct/{id}/download`, `DELETE /transfers/direct/{id}` |
| **Feedback** | `GET /feedback/config`, `POST /feedback`, `GET /feedback/mine` |
| **Admin** | `GET/POST/PATCH/DELETE /admin/users`, `GET/PATCH/POST /admin/settings` (+ `/reset`), `GET /admin/audit-logs`, `GET /admin/stats`, `GET/PATCH /admin/tickets` |

---

## 8. Security Architecture

- **PDF-XSS Defense-in-Depth:**
  - Previews NEVER embed raw PDFs in `<iframe>` or `<embed>` — all pages are rasterized server-side to static PNGs via `pypdfium2` (no JS execution).
  - Downloads always set `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: sandbox`.
  - Auth tokens are stored in `HttpOnly` cookies (inaccessible to JS).
  - The Sanitize tool strips `/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, metadata, and optional annotations.
- **CSRF Protection:** Double-submit `X-CSRF-Token` header required on all mutating endpoints.
- **Upload Validation:** Magic-byte signature checks (`%PDF-`, `PK\x03\x04` + OOXML internal markers, PIL image verify), decompression/zip-bomb byte limits (`250 MB`), page count caps, and streaming upload size limits.
- **Container Hardening (`docker-compose.yml`):** `no-new-privileges:true`, `cap_drop: [ALL]`, internal-only Docker network for Postgres/Valkey/Backend/Workers.

---

## 9. Configuration (`.env`)

Copy `.env.example` to `.env` (or run `python backend/app.py` to auto-generate it). Never commit `.env`.

| Variable | Default / Example | Description |
|---|---|---|
| `ENVIRONMENT` | `production` / `development` | Enables strict docs hiding (`production`), disables cooldown/COM in `test` |
| `SECRET_KEY` | *(32+ char random)* | JWT signing key (placeholders with `CHANGE_ME` are rejected) |
| `COOKIE_SECURE` | `true` (`false` for HTTP LAN) | Sets `Secure` flag on auth cookies |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated allowed origins |
| `DATABASE_URL` | `postgresql+psycopg://...` or `sqlite:///...` | SQLAlchemy connection string |
| `QUEUE_BACKEND` | `celery` or `local` | Distributed Celery/Valkey vs local thread-pool queue |
| `VALKEY_URL` / `VALKEY_PASSWORD` | `redis://:pass@valkey:6379/0` | Valkey broker & rate-limit backend |
| `AUTH_MODE` / `AD_*` | `ad_with_fallback` | Active Directory LDAP/LDAPS settings |
| `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` | `admin` / *(strong password)* | Bootstrapped admin account on first startup |
| `STORAGE_ROOT` | `/app/storage` (or `../storage` locally) | Root directory for uploads, documents, transfers, logs |
| `MAX_GLOBAL_CONCURRENCY` / `MAX_USER_CONCURRENCY` | `10` / `5` | Default concurrency caps (overridable live in Admin UI) |
| `MAX_UPLOAD_MB` / `MAX_TRANSFER_MB` | `50` / `2048` | File size limits |
| `FEEDBACK_EMAIL` | `support@agrodairy.az` | Default support contact (overridable live in Admin UI) |

---

## 10. Running & Deployment

### Option A: Docker Compose (Recommended for Production)
```bash
cp .env.example .env
# Edit .env with strong SECRET_KEY, POSTGRES_PASSWORD, VALKEY_PASSWORD, INITIAL_ADMIN_PASSWORD
docker compose up -d --build
```
- Nginx serves the full application on `http://<host>:<HTTP_PORT>` (default port `80`).
- LibreOffice, Tesseract OCR (`aze`, `eng`, `rus`), and Office-compatible fonts are pre-installed in `backend/Dockerfile`.

### Option B: Local Windows Development (No Docker)
1. **Backend:**
   ```powershell
   cd backend
   python -m pip install -r requirements/base.txt -r requirements/dev.txt
   # Optional for OCR on Windows:
   winget install UB-Mannheim.TesseractOCR
   # Place aze.traineddata & rus.traineddata in %LOCALAPPDATA%\Programs\Tesseract-OCR\tessdata\
   python app.py
   ```
   *(Uses `QUEUE_BACKEND=local` and SQLite if configured in root `.env`; auto-uses installed MS Office COM for Office-to-PDF fidelity.)*
2. **Frontend:**
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

---

## 11. Testing & Verification

Always run both verification gates after any change:

```powershell
# Backend test suite (22 tests — sets ENVIRONMENT=test via tests/conftest.py)
Set-Location 'backend'; python -m pytest -q

# Frontend strict TypeScript check
Set-Location 'frontend'; npx tsc --noEmit
```

> **Note on `ENVIRONMENT=test`:** `backend/tests/conftest.py` sets `ENVIRONMENT=test`, which disables the 3-second tool cooldown and Windows MS Office COM automation during automated tests so pytest runs deterministically in ~7–9 seconds.

---

## 12. AI Agent Quick-Start Guide

When an AI agent is asked to extend or debug this repository, follow these rules:

1. **Adding or renaming UI copy:** Always update **all three** locale files identically: `frontend/messages/az.json`, `frontend/messages/en.json`, and `frontend/messages/ru.json` (UTF-8, `ensure_ascii=False`).
2. **Adding a new PDF tool:**
   - Implement pure processing logic in `backend/app/services/pdf/<tool>.py` (wrap any `pypdfium2` call in `with PDFIUM_LOCK:`, use `pikepdf` Form XObjects for overlays, never `pypdf.merge_page()`).
   - Register the endpoint in `backend/app/api/v1/tools.py` with `pdf_password: str = Form(default="")` and `_stage_and_enqueue(...)`.
   - Wire the worker handler in `backend/app/workers/pdf_tasks.py`.
   - Add the card in `frontend/src/app/[locale]/dashboard/page.tsx` and workspace controls in `frontend/src/app/[locale]/tools/[tool]/page.tsx`.
3. **Modifying backend Python files while running locally:** If `uvicorn` was started without `--reload`, remind the user to restart the backend process so new Python bytecode takes effect.
4. **Windows PowerShell 5.1 shell note:** Do not use `&&` or `||` command chaining; use `;` and single-quoted here-strings (`@' ... '@ | python -`) for inline Python scripts.
5. **Security & hygiene:** Never print or commit real `.env` secrets; never leave temporary scripts or test artifacts inside the repository directory.
