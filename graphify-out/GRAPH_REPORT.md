# Graph Report - AgroDairy Utils  (2026-12-14)

## Corpus Check
- 136 files · ~64,921 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 7 file(s) not represented in the graph (top: (none) 3, .example 1, .ico 1)

## Summary
- 1196 nodes · 3654 edges · 71 communities (57 shown, 14 thin omitted)
- Extraction: 94% EXTRACTED · 6% INFERRED · 0% AMBIGUOUS · INFERRED: 234 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Auth API & Microsoft SSO
- Direct Transfers & CSRF
- PDF Tools & Editor API
- Admin & Feedback UI
- Documents API & Storage
- FastAPI App & Bootstrap
- Tool Workspace UI
- AD & Local Auth Providers
- Admin API Endpoints
- Runtime Config & Audit
- Admin & Documents Pages
- Feedback API Endpoints
- Project Docs & Requirements
- Database Models & Jobs API
- Rate Limiting & Cooldowns
- Frontend Dev Dependencies
- Local HTTPS Proxy Server
- PDF Dropzone & Editor Types
- Office Conversion & Fonts
- PDF Merge, Protect & Images
- PDF Editor Studio Canvas
- PDF Organize & Redaction
- Locale Layout & Auth Context
- Standalone Launcher (app.py)
- Frontend Core & Preview Panel
- Dashboard & Tool Cards UI
- Transfers UI Page
- Frontend TypeScript Config
- Sample AgroDairy PDFs
- Audit Logger Service
- Metadata Sanitizer & Validation
- Login UI & AppShell
- App Settings & Paths
- Docker Edge & Compose Links
- OCR & PDFium Rendering
- Local Concurrency Queue
- Docker Worker Service
- Docker Networks & Volumes
- Docker Postgres Service
- CI Workflow & Docker Build
- CI Test & Check Jobs
- CI Workflow Steps & Env
- CI Action Inputs & SSH
- Docker Backend Service
- Docker Valkey Service
- API Dependencies & DB Session
- Env Bootstrap Tests
- Security & File Utils Tests
- Docker Beat Service
- Docker Frontend Service
- Project Zipper Utility
- E2E API Security Tests
- PDF Services Unit Tests
- Docker Service Dependencies
- Docker Healthchecks
- Docker Build Contexts
- CI Trigger Rules
- Frontend Brand Logo Asset
- CI On-Prem Deploy Job
- Root Brand Logo Asset

## God Nodes (most connected - your core abstractions)
1. `User` - 85 edges
2. `get_settings()` - 71 edges
3. `get_runtime_settings()` - 52 edges
4. `apiRequest()` - 40 edges
5. `get_client_ip()` - 38 edges
6. `get_audit_logger()` - 38 edges
7. `UserRole` - 34 edges
8. `_stage_and_enqueue()` - 30 edges
9. `hash_password()` - 30 edges
10. `PdfEditorStudio()` - 28 edges

## Surprising Connections (you probably didn't know these)
- `FastAPI Backend API` --references--> `Core Web & ORM Python Packages`  [INFERRED]
  README.md → backend/requirements/base.txt
- `PDF & Document Tools Suite (8 Active Tools)` --references--> `PDF, Imaging & OCR Python Packages`  [INFERRED]
  README.md → backend/requirements/base.txt
- `Database Layer (PostgreSQL 16 / SQLite & 8 ORM Models)` --references--> `Backend Prod Requirements (prod.txt: psycopg, bonsai)`  [INFERRED]
  README.md → backend/requirements/prod.txt
- `Dual Queue Modes (Celery + Valkey / Local Thread Pool)` --references--> `Queue & Broker Python Packages (redis, celery)`  [INFERRED]
  README.md → backend/requirements/base.txt
- `Authentication & Security Architecture` --references--> `Authentication & Cryptography Python Packages`  [INFERRED]
  README.md → backend/requirements/base.txt

## Import Cycles
- None detected.

## Communities (71 total, 14 thin omitted)

### Community 0 - "Auth API & Microsoft SSO"
Cohesion: 0.06
Nodes (46): change_password(), _clear_auth_cookies(), login(), logout(), me(), microsoft_sso_callback(), microsoft_sso_login(), refresh_session() (+38 more)

### Community 1 - "Direct Transfers & CSRF"
Cohesion: 0.07
Nodes (54): get_client_ip(), verify_csrf(), delete_user(), accept_direct_request(), cancel_direct_request(), create_direct_request(), download_direct_payload(), _stream_and_burn() (+46 more)

### Community 2 - "PDF Tools & Editor API"
Cohesion: 0.15
Nodes (31): create_editor_session(), editor_page_text_blocks(), _enforce_tool_cooldown(), _extract_editor_page_text_blocks_sync(), _inspect_pdf_bytes_sync(), inspect_pdfs(), preview_staged_file(), render_editor_page() (+23 more)

### Community 3 - "Admin & Feedback UI"
Cohesion: 0.09
Nodes (26): SettingFieldMeta, SettingKey, SETTINGS_GROUPS, FeedbackPage(), MODULE_OPTIONS, AdminTicketManager(), TicketDraft, FeedbackEmailCard() (+18 more)

### Community 4 - "Documents API & Storage"
Cohesion: 0.14
Nodes (18): delete_document(), download_document(), list_my_documents(), preview_document_image(), preview_document_meta(), _purge_file_safely(), _render_pdf_page_png(), _search_document_sync() (+10 more)

### Community 5 - "FastAPI App & Bootstrap"
Cohesion: 0.14
Nodes (17): hash_password(), _bootstrap_initial_admin(), create_app(), _ensure_user_transfer_codes(), _init_database(), lifespan(), generate_transfer_code(), ensure_storage_dirs() (+9 more)

### Community 6 - "Tool Workspace UI"
Cohesion: 0.10
Nodes (22): acceptModeForTool(), COMING_SOON_TOOLS, MergePageEntry, OrganizeRow, ToolWorkspacePage(), switchEditorMode(), switchImagesMode(), switchSecurityMode() (+14 more)

### Community 7 - "AD & Local Auth Providers"
Cohesion: 0.14
Nodes (19): ADIdentity, ADUnavailableError, authenticate_ad(), escape_ldap_filter(), authenticate_local(), _get_dummy_hash(), allocate_unique_transfer_code(), authenticate_user() (+11 more)

### Community 8 - "Admin API Endpoints"
Cohesion: 0.16
Nodes (18): create_user(), download_audit_log(), get_admin_settings(), list_users(), query_audit_logs(), reset_admin_settings(), system_status(), _to_runtime_response() (+10 more)

### Community 9 - "Runtime Config & Audit"
Cohesion: 0.14
Nodes (12): _build_runtime_settings(), _clamp(), get_env_runtime_defaults(), get_feedback_email(), get_runtime_settings(), invalidate_runtime_settings_cache(), reset_runtime_settings(), RuntimeSettings (+4 more)

### Community 10 - "Admin & Documents Pages"
Cohesion: 0.14
Nodes (21): AdminPage(), handleCreateUser(), removeUser(), toggleActive(), toggleRole(), DocumentsPage(), handleDelete(), ShareDownloadPage() (+13 more)

### Community 11 - "Feedback API Endpoints"
Cohesion: 0.23
Nodes (17): create_feedback_ticket(), delete_feedback_ticket(), get_feedback_config(), list_feedback_tickets(), _to_ticket_out(), update_feedback_config(), update_feedback_ticket(), FeedbackCategory (+9 more)

### Community 12 - "Project Docs & Requirements"
Cohesion: 0.10
Nodes (27): Backend Base Requirements (base.txt), PDF, Imaging & OCR Python Packages, Queue & Broker Python Packages (redis, celery), Authentication & Cryptography Python Packages, Core Web & ORM Python Packages, Backend Dev Requirements (dev.txt: pytest, httpx), Backend Prod Requirements (prod.txt: psycopg, bonsai), AgroDairy Docs Enterprise Platform (+19 more)

### Community 13 - "Database Models & Jobs API"
Cohesion: 0.26
Nodes (4): get_job(), Base, generate_ticket_number(), Job

### Community 14 - "Rate Limiting & Cooldowns"
Cohesion: 0.16
Nodes (19): check_and_set_tool_cooldown(), check_login_rate_limit(), _check_mem_login_rl(), get_valkey(), record_login_failure(), _record_mem_login_failure(), reset_login_failures(), reset_tool_cooldowns() (+11 more)

### Community 15 - "Frontend Dev Dependencies"
Cohesion: 0.10
Nodes (24): devDependencies, autoprefixer@^10.4.20, postcss@^8.4.49, tailwindcss@^3.4.16, @types/node@^22.10.0, @types/react@^19.0.0, @types/react-dom@^19.0.0, typescript@^5.7.2 (+16 more)

### Community 16 - "Local HTTPS Proxy Server"
Cohesion: 0.10
Nodes (14): BACKEND_PORT, __dirname, FRONTEND_PORT, getClientIp(), HTTP_PORT, HTTPS_PORT, httpsServer, PROJECT_ROOT (+6 more)

### Community 17 - "PDF Dropzone & Editor Types"
Cohesion: 0.10
Nodes (20): ACCEPT_ATTR, DropzoneAcceptMode, FileDropzoneProps, HINT_KEY, Annotation, COLOR_SWATCHES, EditorPageState, EditorTool (+12 more)

### Community 18 - "Office Conversion & Fonts"
Cohesion: 0.17
Nodes (12): _get_cached_office_pdf(), _render_staged_preview_sync(), _set_cached_office_pdf(), get_unicode_fonts(), convert_office_to_visual_pdf(), _convert_with_libreoffice(), _convert_with_windows_office(), _extract_ooxml_lines() (+4 more)

### Community 19 - "PDF Merge, Protect & Images"
Cohesion: 0.28
Nodes (8): images_to_pdf(), pdf_to_images(), merge_pdfs(), protect_pdf(), unlock_pdf(), split_pdf(), validate_pdf_file(), execute_pdf_job()

### Community 20 - "PDF Editor Studio Canvas"
Cohesion: 0.19
Nodes (19): PdfEditorStudio(), commitPages(), deleteAnnotation(), deletePage(), duplicatePage(), getCanvasCoords(), handleAddOverlayImage(), handleCanvasPointerDown() (+11 more)

### Community 21 - "PDF Organize & Redaction"
Cohesion: 0.17
Nodes (8): _clamp(), _make_blank_page(), organize_pdf(), _render_annotations_overlay(), _safe_color(), _strip_redacted_content_from_pdf(), _make_pdf(), test_full_pdf_editor_operations()

### Community 22 - "Locale Layout & Auth Context"
Cohesion: 0.15
Nodes (13): LocaleLayout(), NavigationProgress(), begin(), handleClick(), AuthContext, AuthContextValue, AuthProvider(), AppLocale (+5 more)

### Community 23 - "Standalone Launcher (app.py)"
Cohesion: 0.25
Nodes (12): _build_default_env_content(), _cleanup_pycache(), _configure_standalone_env(), _detect_local_ip(), _ensure_root_env_file(), _ensure_tls_certificate(), _find_node_bin(), _load_dotenv_if_present() (+4 more)

### Community 24 - "Frontend Core & Preview Panel"
Cohesion: 0.11
Nodes (14): dependencies, lucide-react@^0.468.0, next@^15.1.0, next-intl@^3.26.0, react@^19.0.0, react-dom@^19.0.0, getExt(), IMAGE_EXTS (+6 more)

### Community 25 - "Dashboard & Tool Cards UI"
Cohesion: 0.14
Nodes (11): metadata, DashboardPage(), TOOL_CARDS, AnimatedToolIcon(), AnimatedToolIconProps, DashboardToolId, AppShell(), handleVisibility() (+3 more)

### Community 26 - "Transfers UI Page"
Cohesion: 0.13
Nodes (11): formatCodeInput(), TransfersPage(), handleDirectAction(), handleDirectDownload(), handleRevoke(), FileDropzone(), directTransferDownloadUrl(), DirectTransferFeedResponse (+3 more)

### Community 27 - "Frontend TypeScript Config"
Cohesion: 0.11
Nodes (18): compilerOptions, allowJs, esModuleInterop, incremental, isolatedModules, jsx, lib, module (+10 more)

### Community 28 - "Sample AgroDairy PDFs"
Cohesion: 0.14
Nodes (16): AgroDairy Utils Internal Document Workflow Adoption, AgroDairy 2026 Annual Production Report (PDF #1), Planned Equipment Maintenance Schedule (Combines, Tractors, Pivots, Tankers), Report Executive Sign-off (04.12.2026), 2026 Quarterly Financial Dynamics (107,780k AZN Revenue, 34.5% Margin), 2027 Strategic Priority Steps (Irrigation Automation, Elevator, ERP, AgroDairy Utils), 2026 Production Summary (104.2% Plan Execution), Regional Farms Comparison (5 Regions) (+8 more)

### Community 29 - "Audit Logger Service"
Cohesion: 0.23
Nodes (4): AuditLogger, _iter_lines_reversed(), _sanitize_str(), test_audit_logger_jsonl_and_14_day_retention()

### Community 30 - "Metadata Sanitizer & Validation"
Cohesion: 0.29
Nodes (8): validate_office_file(), sanitize_file_metadata(), _sanitize_image(), _sanitize_office(), _sanitize_pdf(), _strip_active_objects_recursive(), _strip_xml_tags(), test_sanitizer_strips_pdf_office_and_image_metadata()

### Community 31 - "Login UI & AppShell"
Cohesion: 0.29
Nodes (10): LoginPage(), handleMicrosoftLogin(), handleSubmit(), LanguageSwitcher(), switchTo(), LOCALES, emitNavigationStart(), useAuth() (+2 more)

### Community 33 - "Docker Edge & Compose Links"
Cohesion: 0.14
Nodes (14): condition, backend, frontend, condition, depends_on, image, mem_limit, networks (+6 more)

### Community 34 - "OCR & PDFium Rendering"
Cohesion: 0.31
Nodes (6): _find_tesseract(), run_ocr(), _render_page_pil(), _run_tesseract(), safe_render_scale(), validate_image_file()

### Community 36 - "Docker Worker Service"
Cohesion: 0.18
Nodes (11): worker, cap_drop, command, env_file, environment, mem_limit, networks, pids_limit (+3 more)

### Community 37 - "Docker Networks & Volumes"
Cohesion: 0.20
Nodes (9): internal, networks, edge, internal, services, volumes, pdf_storage, pg_data (+1 more)

### Community 38 - "Docker Postgres Service"
Cohesion: 0.20
Nodes (10): POSTGRES_DB, POSTGRES_PASSWORD, POSTGRES_USER, environment, image, networks, restart, security_opt (+2 more)

### Community 39 - "CI Workflow & Docker Build"
Cohesion: 0.20
Nodes (9): concurrency, cancel-in-progress, group, name, needs, runs-on, jobs, docker-build (+1 more)

### Community 40 - "CI Test & Check Jobs"
Cohesion: 0.20
Nodes (10): defaults, name, runs-on, run, defaults, name, runs-on, backend-test (+2 more)

### Community 41 - "CI Workflow Steps & Env"
Cohesion: 0.33
Nodes (10): steps, steps, steps, ENVIRONMENT, NEXT_PUBLIC_API_BASE, steps, env, name (+2 more)

### Community 42 - "CI Action Inputs & SSH"
Cohesion: 0.20
Nodes (10): with, cache, cache-dependency-path, host, key, node-version, port, python-version (+2 more)

### Community 43 - "Docker Backend Service"
Cohesion: 0.22
Nodes (9): cap_drop, env_file, mem_limit, networks, pids_limit, restart, security_opt, volumes (+1 more)

### Community 44 - "Docker Valkey Service"
Cohesion: 0.22
Nodes (9): VALKEY_PASSWORD, valkey, command, environment, image, networks, restart, security_opt (+1 more)

### Community 45 - "API Dependencies & DB Session"
Cohesion: 0.29
Nodes (4): get_current_user(), _is_trusted_proxy(), require_admin(), get_db()

### Community 46 - "Env Bootstrap Tests"
Cohesion: 0.54
Nodes (5): validate_password_policy(), _load_launcher_module(), _parse_env(), test_ensure_root_env_creates_complete_config(), test_ensure_root_env_preserves_custom_and_replaces_placeholders()

### Community 47 - "Security & File Utils Tests"
Cohesion: 0.39
Nodes (4): parse_page_ranges(), test_filename_sanitization_and_signature_check(), test_page_ranges(), test_password_hashing_and_policy()

### Community 48 - "Docker Beat Service"
Cohesion: 0.25
Nodes (8): cap_drop, command, env_file, networks, restart, security_opt, volumes, beat

### Community 49 - "Docker Frontend Service"
Cohesion: 0.25
Nodes (8): cap_drop, environment, mem_limit, networks, pids_limit, restart, security_opt, frontend

### Community 51 - "E2E API Security Tests"
Cohesion: 0.62
Nodes (4): _make_docx(), _make_pdf(), test_full_api_security_and_flows(), test_office_fallback()

### Community 52 - "PDF Services Unit Tests"
Cohesion: 0.57
Nodes (5): _make_sample_pdf(), test_images_roundtrip(), test_merge_and_split(), test_organize_pdf(), test_protect_and_unlock()

### Community 53 - "Docker Service Dependencies"
Cohesion: 0.38
Nodes (7): depends_on, depends_on, postgres, valkey, condition, condition, depends_on

### Community 54 - "Docker Healthchecks"
Cohesion: 0.57
Nodes (7): healthcheck, interval, retries, test, timeout, healthcheck, healthcheck

### Community 55 - "Docker Build Contexts"
Cohesion: 0.53
Nodes (6): build, build, context, dockerfile, build, build

### Community 56 - "CI Trigger Rules"
Cohesion: 0.33
Nodes (6): on, pull_request, push, workflow_dispatch, branches, branches

### Community 57 - "Frontend Brand Logo Asset"
Cohesion: 0.50
Nodes (5): AgroDairy Visual Brand Identity, AgroDairy Frontend Brand Logo (logo.png), Eight-Petal Green and Gold Botanical Emblem, Brand Tagline (NATURE'S BEST), AgroDairy Brand Wordmark (agrodairy)

### Community 58 - "CI On-Prem Deploy Job"
Cohesion: 0.40
Nodes (5): if, name, needs, runs-on, deploy-onprem

### Community 59 - "Root Brand Logo Asset"
Cohesion: 0.60
Nodes (5): AgroDairy Brand Identity, AgroDairy Brand Logo (logo.png), AgroDairy Brand Palette (Forest Green, Golden Amber, Charcoal Gray), 8-Petal Green and Gold Leaf Emblem, Tagline: NATURE'S BEST

## Knowledge Gaps
- **16 isolated node(s):** `Platform Modules (Quick-Add, Transfers, Feedback, Runtime Settings)`, `PDFIUM_LOCK Mandatory Thread Serialization`, `Office-to-PDF Fidelity & Staged Preview Cache`, `Encrypted PDF Support Across Tools & Previews`, `Anti-Abuse 3s Tool Cooldown & 5s Throttled Search` (+11 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 353 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **14 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `get_settings()` connect `Auth API & Microsoft SSO` to `App Settings & Paths`, `Direct Transfers & CSRF`, `PDF Tools & Editor API`, `Documents API & Storage`, `FastAPI App & Bootstrap`, `AD & Local Auth Providers`, `Admin API Endpoints`, `Runtime Config & Audit`, `Feedback API Endpoints`, `Database Models & Jobs API`, `Rate Limiting & Cooldowns`, `Office Conversion & Fonts`, `Audit Logger Service`?**
  _High betweenness centrality (0.043) - this node is a cross-community bridge._
- **Are the 63 inferred relationships involving `User` (e.g. with `get_current_user()` and `require_admin()`) actually correct?**
  _`User` has 63 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Platform Modules (Quick-Add, Transfers, Feedback, Runtime Settings)`, `PDFIUM_LOCK Mandatory Thread Serialization`, `Office-to-PDF Fidelity & Staged Preview Cache` to the rest of the system?**
  _16 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Auth API & Microsoft SSO` be split into smaller, more focused modules?**
  _Cohesion score 0.05605124685426676 - nodes in this community are weakly interconnected._
- **Why does `User` connect `AD & Local Auth Providers` to `Auth API & Microsoft SSO`, `Direct Transfers & CSRF`, `PDF Tools & Editor API`, `Documents API & Storage`, `Admin API Endpoints`, `Feedback API Endpoints`, `API Dependencies & DB Session`, `Database Models & Jobs API`, `PDF Merge, Protect & Images`?**
  _High betweenness centrality (0.039) - this node is a cross-community bridge._
- **Should `Direct Transfers & CSRF` be split into smaller, more focused modules?**
  _Cohesion score 0.06975633062589584 - nodes in this community are weakly interconnected._
- **Why does `get_runtime_settings()` connect `Runtime Config & Audit` to `Auth API & Microsoft SSO`, `Direct Transfers & CSRF`, `PDF Tools & Editor API`, `Local Concurrency Queue`, `Documents API & Storage`, `AD & Local Auth Providers`, `Admin API Endpoints`, `Database Models & Jobs API`, `Rate Limiting & Cooldowns`, `PDF Merge, Protect & Images`, `PDF Organize & Redaction`, `Audit Logger Service`?**
  _High betweenness centrality (0.037) - this node is a cross-community bridge._