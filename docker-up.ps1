$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -c "import sys; sys.path.insert(0, 'backend'); from app import _ensure_root_env_file, _ensure_tls_certificate, _detect_local_ip; p, created = _ensure_root_env_file(); ip = _detect_local_ip(); _ensure_tls_certificate(ip); print(f'[INIT] .env ready (created={created}, host={ip})')"

if ($args.Count -eq 0) {
    docker compose up -d --build
} else {
    docker compose @args
}
