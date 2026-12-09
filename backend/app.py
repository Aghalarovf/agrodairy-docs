import atexit
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _cleanup_pycache() -> None:
    skip = {"node_modules", ".git", ".next", ".venv", "venv"}
    for root, dirs, files in os.walk(PROJECT_ROOT, topdown=True):
        dirs[:] = [d for d in dirs if d not in skip]
        if "__pycache__" in dirs:
            shutil.rmtree(Path(root) / "__pycache__", ignore_errors=True)
            dirs.remove("__pycache__")
        for fname in files:
            if fname.endswith((".pyc", ".pyo")):
                try:
                    (Path(root) / fname).unlink(missing_ok=True)
                except OSError:
                    pass


def _detect_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _build_default_env_content(host_ip: str) -> tuple[str, str]:
    secret_key = secrets.token_hex(32)
    pg_pwd = secrets.token_hex(24)
    valkey_pwd = secrets.token_hex(24)
    admin_pwd = f"AgD!{secrets.token_urlsafe(12)}9a"
    cors_origins = f"http://{host_ip},http://{host_ip}:3000,http://localhost:3000"

    content = f"""# AgroDairy Docs — Single Source of Truth Configuration
# Edit values here; changes apply across Backend, Frontend, and Docker.

# --- Server & Network ---
ENVIRONMENT=development
APP_NAME=AgroDairy Docs
BIND_HOST={host_ip}
HOST={host_ip}
HTTP_PORT=80
PORT=8000
FRONTEND_PORT=3000
CORS_ORIGINS={cors_origins}

# --- Security & Sessions ---
SECRET_KEY={secret_key}
JWT_ACCESS_EXPIRE_MINUTES=15
JWT_REFRESH_EXPIRE_DAYS=7
COOKIE_SECURE=false

# --- Initial Local Admin ---
INITIAL_ADMIN_USERNAME=admin
INITIAL_ADMIN_PASSWORD={admin_pwd}
INITIAL_ADMIN_FULLNAME=System Administrator

# --- Database & Queue (Docker uses Postgres/Valkey; Standalone auto-uses SQLite/Local) ---
POSTGRES_USER=pdfstudio
POSTGRES_PASSWORD={pg_pwd}
POSTGRES_DB=pdfstudio
DATABASE_URL=postgresql+psycopg://pdfstudio:{pg_pwd}@postgres:5432/pdfstudio
VALKEY_PASSWORD={valkey_pwd}
VALKEY_URL=redis://:{valkey_pwd}@valkey:6379/0
QUEUE_BACKEND=celery

# --- Active Directory ---
AUTH_MODE=ad_with_fallback
AD_ENABLED=false
AD_SERVER_URI=ldaps://ad.agrodairy.local:636
AD_USE_TLS=true
AD_CA_CERT_PATH=
AD_DOMAIN=AGRODAIRY
AD_BASE_DN=DC=agrodairy,DC=local
AD_USER_SEARCH_FILTER=(sAMAccountName={{username}})
AD_ADMIN_GROUP_DN=CN=PDFStudio-Admins,OU=Groups,DC=agrodairy,DC=local
AD_TIMEOUT_SECONDS=5

# --- Limits, Concurrency & Retention ---
MAX_GLOBAL_CONCURRENCY=10
MAX_USER_CONCURRENCY=5
MAX_UPLOAD_MB=50
MAX_REQUEST_MB=150
MAX_TRANSFER_MB=2048
MAX_TRANSFER_HOURS=168
MAX_PDF_PAGES=1000
USER_DOC_RETENTION_DAYS=14
USER_MAX_DOCUMENTS=50
USER_MAX_STORAGE_MB=500
AUDIT_LOG_RETENTION_DAYS=14

# --- Storage, Frontend & Feedback ---
STORAGE_ROOT=/app/storage
NEXT_PUBLIC_API_BASE=/api/v1
FEEDBACK_EMAIL=support@agrodairy.az

# --- Microsoft Entra ID (Azure AD) OIDC SSO ---
SSO_MICROSOFT_ENABLED=false
SSO_MICROSOFT_TENANT_ID=
SSO_MICROSOFT_CLIENT_ID=
SSO_MICROSOFT_CLIENT_SECRET=
SSO_MICROSOFT_REDIRECT_URI=
SSO_MICROSOFT_ADMIN_GROUP_ID=
SSO_MICROSOFT_ALLOWED_DOMAINS=
SSO_FRONTEND_BASE_URL=
"""
    return content, admin_pwd


def _ensure_root_env_file(env_path: Path | None = None) -> tuple[Path, bool]:
    target = env_path or (PROJECT_ROOT / ".env")
    if not target.exists():
        host_ip = _detect_local_ip()
        content, _ = _build_default_env_content(host_ip)
        target.write_text(content, encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return target, True

    # Replace any leftover CHANGE_ME placeholders in-place while preserving all user settings.
    lines = target.read_text(encoding="utf-8").splitlines()
    changed = False
    pg_replacement: str | None = None
    valkey_replacement: str | None = None
    new_lines: list[str] = []

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "=" not in raw:
            new_lines.append(raw)
            continue
        key, value = raw.split("=", 1)
        k = key.strip()
        v = value.strip()
        if "CHANGE_ME" in v:
            if k == "SECRET_KEY":
                v = secrets.token_hex(32)
            elif k == "POSTGRES_PASSWORD":
                pg_replacement = pg_replacement or secrets.token_hex(24)
                v = pg_replacement
            elif k == "DATABASE_URL" and "CHANGE_ME" in v:
                pg_replacement = pg_replacement or secrets.token_hex(24)
                v = v.replace("CHANGE_ME_STRONG_DB_PASSWORD", pg_replacement)
            elif k == "VALKEY_PASSWORD":
                valkey_replacement = valkey_replacement or secrets.token_hex(24)
                v = valkey_replacement
            elif k == "VALKEY_URL" and "CHANGE_ME" in v:
                valkey_replacement = valkey_replacement or secrets.token_hex(24)
                v = v.replace("CHANGE_ME_STRONG_VALKEY_PASSWORD", valkey_replacement)
            elif k == "INITIAL_ADMIN_PASSWORD":
                v = f"AgD!{secrets.token_urlsafe(12)}9a"
            changed = True
            new_lines.append(f"{k}={v}")
        else:
            new_lines.append(raw)

    if changed:
        target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return target, False


def _load_dotenv_if_present(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def _configure_standalone_env() -> tuple[str | None, bool]:
    env_path, env_created = _ensure_root_env_file(PROJECT_ROOT / ".env")
    _load_dotenv_if_present(env_path)
    _load_dotenv_if_present(BACKEND_DIR / ".env")

    in_docker = Path("/.dockerenv").exists()
    raw_storage = os.environ.get("STORAGE_ROOT", "")
    if not raw_storage or (not in_docker and raw_storage == "/app/storage"):
        storage_root = (PROJECT_ROOT / "storage").resolve()
    else:
        storage_root = Path(raw_storage).resolve()
    storage_root.mkdir(parents=True, exist_ok=True)
    os.environ["STORAGE_ROOT"] = str(storage_root)

    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ.setdefault("COOKIE_SECURE", "false")
    host = os.environ.get("HOST") or os.environ.get("BIND_HOST") or _detect_local_ip()
    os.environ.setdefault("HOST", host)
    os.environ.setdefault("BIND_HOST", host)
    frontend_port = os.environ.get("FRONTEND_PORT", "3000")

    connect_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    default_cors = f"http://{connect_host}:{frontend_port},http://{connect_host},http://localhost:{frontend_port}"
    existing_cors = os.environ.get("CORS_ORIGINS", "").strip()
    if not existing_cors:
        os.environ["CORS_ORIGINS"] = default_cors
    else:
        # Ensure the currently configured HOST:FRONTEND_PORT is always allowed in CORS.
        origins = [o.strip() for o in existing_cors.split(",") if o.strip()]
        needed = f"http://{connect_host}:{frontend_port}"
        if needed not in origins:
            origins.append(needed)
            os.environ["CORS_ORIGINS"] = ",".join(origins)

    db_url = os.environ.get("DATABASE_URL", "")
    if not db_url or (not in_docker and "@postgres:" in db_url):
        os.environ["DATABASE_URL"] = f"sqlite:///{(storage_root / 'pdfstudio.db').as_posix()}"

    valkey_url = os.environ.get("VALKEY_URL", "")
    if not in_docker and "@valkey:" in valkey_url:
        os.environ["QUEUE_BACKEND"] = "local"
    else:
        os.environ.setdefault("QUEUE_BACKEND", "local")

    admin_pwd = os.environ.get("INITIAL_ADMIN_PASSWORD", "") or None
    return admin_pwd, env_created


def _terminate_process_tree(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _start_frontend(bind_host: str, backend_port: int, frontend_port: int) -> subprocess.Popen[bytes] | None:
    if os.environ.get("START_FRONTEND", "true").lower() in ("0", "false", "no"):
        return None
    if not (FRONTEND_DIR / "package.json").exists():
        return None

    npm_bin = shutil.which("npm.cmd") if os.name == "nt" else shutil.which("npm")
    if not npm_bin:
        npm_bin = shutil.which("npm")
    if not npm_bin and os.name == "nt":
        for candidate in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "npm.cmd",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "npm.cmd",
        ):
            if candidate.exists():
                npm_bin = str(candidate)
                break
    if not npm_bin:
        print("[WARN] npm tapilmadi — yalniz Backend API basladilir.")
        return None

    env = os.environ.copy()
    npm_dir = str(Path(npm_bin).parent)
    if npm_dir not in env.get("PATH", ""):
        env["PATH"] = f"{npm_dir}{os.pathsep}{env.get('PATH', '')}"
    connect_host = "127.0.0.1" if bind_host in ("0.0.0.0", "::") else bind_host
    env["BACKEND_INTERNAL_URL"] = f"http://{connect_host}:{backend_port}"
    env["HOSTNAME"] = bind_host
    env["PORT"] = str(frontend_port)
    env["NEXT_TELEMETRY_DISABLED"] = "1"

    if not (FRONTEND_DIR / "node_modules").exists():
        print("[FRONTEND] node_modules tapilmadi, npm install icra olunur...")
        result = subprocess.run([npm_bin, "install"], cwd=str(FRONTEND_DIR), env=env, check=False)
        if result.returncode != 0:
            print("[WARN] npm install ugursuz oldu — yalniz Backend API basladilir.")
            return None

    print(f"[FRONTEND] Next.js basladilir -> http://{bind_host}:{frontend_port}/az")
    proc = subprocess.Popen(
        [npm_bin, "run", "dev", "--", "-H", bind_host, "-p", str(frontend_port)],
        cwd=str(FRONTEND_DIR),
        env=env,
    )
    atexit.register(_terminate_process_tree, proc)
    return proc


def main() -> None:
    admin_pwd, env_created = _configure_standalone_env()

    import uvicorn
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.main import app as fastapi_app
    from app.models import User, UserRole

    if env_created:
        print(f"[INIT] Yeni .env fayli yaradildi -> {PROJECT_ROOT / '.env'}")

    had_admin = False
    try:
        db = SessionLocal()
        try:
            had_admin = db.scalar(select(User).where(User.role == UserRole.ADMIN)) is not None
        finally:
            db.close()
    except Exception:
        had_admin = False

    host = os.environ.get("HOST") or os.environ.get("BIND_HOST") or "127.0.0.1"
    port = int(os.environ.get("PORT", "8000"))
    frontend_port = int(os.environ.get("FRONTEND_PORT", "3000"))

    if admin_pwd and not had_admin:
        username = os.environ.get("INITIAL_ADMIN_USERNAME", "admin")
        print(f"[INIT] Admin hesabi yaradilir -> username: {username} | password: {admin_pwd} (saxlanildi: .env)")

    atexit.register(_cleanup_pycache)
    frontend_proc = _start_frontend(bind_host=host, backend_port=port, frontend_port=frontend_port)

    print(f"[BACKEND] AgroDairy Docs API -> http://{host}:{port} (QUEUE_BACKEND={os.environ['QUEUE_BACKEND']})")
    try:
        uvicorn.run(fastapi_app, host=host, port=port, log_level="info")
    finally:
        _terminate_process_tree(frontend_proc)
        _cleanup_pycache()


if __name__ == "__main__":
    main()
