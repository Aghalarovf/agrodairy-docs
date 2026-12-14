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
    cors_origins = f"https://{host_ip},https://localhost"

    content = f"""# AgroDairy Docs — Single Source of Truth Configuration
# Edit values here; changes apply across Backend, Frontend, and Docker.

# --- Server & Network ---
ENVIRONMENT=development
APP_NAME=AgroDairy Docs
BIND_HOST=0.0.0.0
HOST={host_ip}
HTTP_PORT=80
HTTPS_PORT=443
USE_HTTPS=true
PORT=8000
FRONTEND_PORT=3000
CORS_ORIGINS={cors_origins}

# --- Security & Sessions ---
SECRET_KEY={secret_key}
JWT_ACCESS_EXPIRE_MINUTES=15
JWT_REFRESH_EXPIRE_DAYS=7
COOKIE_SECURE=true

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
    use_https = os.environ.get("USE_HTTPS", "true").lower() not in ("0", "false", "no")
    os.environ["COOKIE_SECURE"] = "true" if use_https else os.environ.get("COOKIE_SECURE", "false")
    detected_ip = _detect_local_ip()
    host = os.environ.get("HOST") or os.environ.get("BIND_HOST") or detected_ip
    os.environ.setdefault("HOST", host)
    os.environ.setdefault("BIND_HOST", "0.0.0.0")
    frontend_port = os.environ.get("FRONTEND_PORT", "3000")
    https_port = os.environ.get("HTTPS_PORT", "443")

    connect_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    port_suffix = "" if https_port == "443" else f":{https_port}"
    https_origin = f"https://{connect_host}{port_suffix}"
    detected_https_origin = f"https://{detected_ip}{port_suffix}"
    localhost_https_origin = f"https://localhost{port_suffix}"
    default_cors = ",".join(
        dict.fromkeys([https_origin, detected_https_origin, localhost_https_origin, f"http://{connect_host}:{frontend_port}", f"http://localhost:{frontend_port}"])
    )
    existing_cors = os.environ.get("CORS_ORIGINS", "").strip()
    if not existing_cors:
        os.environ["CORS_ORIGINS"] = default_cors
    else:
        origins = [o.strip() for o in existing_cors.split(",") if o.strip()]
        for needed in (https_origin, detected_https_origin, localhost_https_origin):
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


def _ensure_tls_certificate(host_ip: str, extra_ips: list[str] | None = None) -> tuple[Path, Path, bool]:
    """Ensure tls/fullchain.pem & tls/privkey.pem exist; auto-generate a self-signed cert if absent."""
    tls_dir = PROJECT_ROOT / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert_path = Path(os.environ.get("TLS_CERT_PATH") or (tls_dir / "fullchain.pem"))
    key_path = Path(os.environ.get("TLS_KEY_PATH") or (tls_dir / "privkey.pem"))

    from datetime import UTC, datetime, timedelta
    import ipaddress

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    candidate_hosts = list(dict.fromkeys([h for h in [host_ip, *(extra_ips or [])] if h and h not in ("0.0.0.0", "::")]))

    if cert_path.exists() and key_path.exists():
        # Preserve official CA certificates untouched; only refresh our own auto-generated self-signed cert if LAN IP changed.
        try:
            existing = x509.load_pem_x509_certificate(cert_path.read_bytes())
            is_self_signed_auto = existing.issuer == existing.subject and any(
                attr.value == "AgroDairy Docs" for attr in existing.issuer.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
            )
            if not is_self_signed_auto:
                return cert_path, key_path, False
            san = existing.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            existing_ips = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
            existing_dns = set(san.get_values_for_type(x509.DNSName))
            if all((h in existing_ips or h in existing_dns) for h in candidate_hosts):
                return cert_path, key_path, False
        except Exception:
            return cert_path, key_path, False

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "AgroDairy Docs"),
        x509.NameAttribute(NameOID.COMMON_NAME, candidate_hosts[0] if candidate_hosts else "localhost"),
    ])
    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    seen_san: set[str] = {"localhost", "127.0.0.1"}
    for h in candidate_hosts:
        if h in seen_san:
            continue
        seen_san.add(h)
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(h)))
        except ValueError:
            san_entries.append(x509.DNSName(h))

    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path, True


def _find_node_bin() -> str | None:
    node_bin = shutil.which("node.exe") if os.name == "nt" else shutil.which("node")
    if not node_bin:
        node_bin = shutil.which("node")
    if not node_bin and os.name == "nt":
        for candidate in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "nodejs" / "node.exe",
        ):
            if candidate.exists():
                return str(candidate)
    return node_bin


def _start_https_proxy(
    bind_host: str,
    https_port: int,
    http_port: int,
    backend_port: int,
    frontend_port: int,
    cert_path: Path,
    key_path: Path,
) -> subprocess.Popen[bytes] | None:
    node_bin = _find_node_bin()
    script = FRONTEND_DIR / "https-server.mjs"
    if not node_bin or not script.exists():
        print("[WARN] Node.js or https-server.mjs not found — HTTPS proxy skipped.")
        return None
    env = os.environ.copy()
    env["HTTPS_BIND_HOST"] = bind_host
    env["HTTPS_PORT"] = str(https_port)
    env["HTTP_PORT"] = str(http_port)
    env["PORT"] = str(backend_port)
    env["FRONTEND_PORT"] = str(frontend_port)
    env["TLS_CERT_PATH"] = str(cert_path)
    env["TLS_KEY_PATH"] = str(key_path)
    proc = subprocess.Popen([node_bin, str(script)], cwd=str(FRONTEND_DIR), env=env)
    atexit.register(_terminate_process_tree, proc)
    return proc


def _frontend_build_needed() -> bool:
    standalone_server = FRONTEND_DIR / ".next" / "standalone" / "server.js"
    build_id = FRONTEND_DIR / ".next" / "BUILD_ID"
    if not standalone_server.exists() or not build_id.exists():
        return True
    try:
        build_mtime = build_id.stat().st_mtime
    except OSError:
        return True
    watch_files = [
        FRONTEND_DIR / "package.json",
        FRONTEND_DIR / "next.config.ts",
        FRONTEND_DIR / "tailwind.config.ts",
    ]
    for f in watch_files:
        if f.exists() and f.stat().st_mtime > build_mtime:
            return True
    for folder in ("src", "messages", "public"):
        base = FRONTEND_DIR / folder
        if not base.exists():
            continue
        for item in base.rglob("*"):
            if item.is_file():
                try:
                    if item.stat().st_mtime > build_mtime:
                        return True
                except OSError:
                    pass
    return False


def _sync_standalone_assets() -> None:
    standalone_dir = FRONTEND_DIR / ".next" / "standalone"
    pairs = [
        (FRONTEND_DIR / ".next" / "static", standalone_dir / ".next" / "static"),
        (FRONTEND_DIR / "public", standalone_dir / "public"),
        (FRONTEND_DIR / "messages", standalone_dir / "messages"),
    ]
    for src, dst in pairs:
        if not src.exists():
            continue
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)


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
        print("[WARN] npm not found — starting Backend API only.")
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
        print("[FRONTEND] node_modules not found, running npm install...")
        result = subprocess.run([npm_bin, "install"], cwd=str(FRONTEND_DIR), env=env, check=False)
        if result.returncode != 0:
            print("[WARN] npm install failed — starting Backend API only.")
            return None

    fe_mode = os.environ.get("FRONTEND_MODE", "").strip().lower()
    if not fe_mode:
        fe_mode = "production" if os.environ.get("ENVIRONMENT", "development").lower() == "production" else "development"

    node_bin = _find_node_bin()
    if fe_mode == "production" and node_bin:
        if _frontend_build_needed():
            print("[FRONTEND] Building optimized production bundle (one-time per source change)...")
            build_env = env.copy()
            build_env["NODE_ENV"] = "production"
            build_res = subprocess.run([npm_bin, "run", "build"], cwd=str(FRONTEND_DIR), env=build_env, check=False)
            if build_res.returncode != 0:
                print("[WARN] Production build failed — falling back to Next.js dev mode.")
                fe_mode = "development"
            else:
                _sync_standalone_assets()
        else:
            # Ensure standalone static assets are in place even after partial cleanup.
            if not (FRONTEND_DIR / ".next" / "standalone" / ".next" / "static").exists():
                _sync_standalone_assets()

    if fe_mode == "production" and node_bin and (FRONTEND_DIR / ".next" / "standalone" / "server.js").exists():
        prod_env = env.copy()
        prod_env["NODE_ENV"] = "production"
        standalone_dir = FRONTEND_DIR / ".next" / "standalone"
        print(f"[FRONTEND] Starting Next.js (production standalone) -> http://{bind_host}:{frontend_port}")
        proc = subprocess.Popen(
            [node_bin, "server.js"],
            cwd=str(standalone_dir),
            env=prod_env,
        )
        atexit.register(_terminate_process_tree, proc)
        return proc

    # Development mode: clear production standalone output so `next dev` does not conflict.
    if (FRONTEND_DIR / ".next" / "standalone").exists():
        shutil.rmtree(FRONTEND_DIR / ".next", ignore_errors=True)

    print(f"[FRONTEND] Starting Next.js (dev turbopack) -> http://{bind_host}:{frontend_port}")
    cmd = [npm_bin, "run", "dev", "--", "--turbopack", "-p", str(frontend_port), "-H", bind_host]
    proc = subprocess.Popen(
        cmd,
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
        print(f"[INIT] Created new .env file -> {PROJECT_ROOT / '.env'}")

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
    https_port = int(os.environ.get("HTTPS_PORT", "443"))
    http_port = int(os.environ.get("HTTP_PORT", "80"))
    use_https = os.environ.get("USE_HTTPS", "true").lower() not in ("0", "false", "no")
    if use_https and frontend_port == https_port:
        frontend_port = 3000

    if admin_pwd and not had_admin:
        username = os.environ.get("INITIAL_ADMIN_USERNAME", "admin")
        print(f"[INIT] Creating initial admin account -> username: {username} (credentials saved in .env)")

    atexit.register(_cleanup_pycache)

    https_proc: subprocess.Popen[bytes] | None = None
    if use_https:
        detected_ip = _detect_local_ip()
        cert_path, key_path, was_generated = _ensure_tls_certificate(host, extra_ips=[detected_ip])
        if was_generated:
            print(f"[TLS] Generated temporary self-signed certificate -> {cert_path}")
            print("[TLS] To use an official CA certificate, replace tls/fullchain.pem and tls/privkey.pem.")
        else:
            print(f"[TLS] Loaded certificate -> {cert_path}")
        # Bind Next.js on localhost (loopback-only, matches Next.js middleware URL) & Backend on 127.0.0.1;
        # expose HTTP(80)->HTTPS(443) publicly on 0.0.0.0.
        https_bind = os.environ.get("BIND_HOST", "0.0.0.0")
        frontend_proc = _start_frontend(bind_host="localhost", backend_port=port, frontend_port=frontend_port)
        https_proc = _start_https_proxy(
            bind_host=https_bind,
            https_port=https_port,
            http_port=http_port,
            backend_port=port,
            frontend_port=frontend_port,
            cert_path=cert_path,
            key_path=key_path,
        )
        urls = list(dict.fromkeys([f"https://{detected_ip}", f"https://{host}", "https://localhost"]))
        print(f"[HTTPS] Access URLs -> {'  |  '.join(urls)}  (port {http_port} redirects to {https_port} with HSTS)")
        backend_bind_host = "127.0.0.1"
    else:
        frontend_proc = _start_frontend(bind_host=host, backend_port=port, frontend_port=frontend_port)
        backend_bind_host = host

    print(f"[BACKEND] AgroDairy Docs API -> http://{backend_bind_host}:{port} (QUEUE_BACKEND={os.environ['QUEUE_BACKEND']})")
    try:
        uvicorn.run(fastapi_app, host=backend_bind_host, port=port, log_level="info")
    finally:
        _terminate_process_tree(https_proc)
        _terminate_process_tree(frontend_proc)
        _cleanup_pycache()


if __name__ == "__main__":
    main()
