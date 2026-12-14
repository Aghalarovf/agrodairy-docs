#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

detect_ip() {
  local ip=""
  if command -v ip >/dev/null 2>&1; then
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)"
  fi
  if [ -z "$ip" ] && command -v hostname >/dev/null 2>&1; then
    ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  fi
  echo "${ip:-127.0.0.1}"
}

rand_hex() {
  local bytes="$1"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$bytes"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_hex($bytes))"
  else
    od -An -tx1 -N "$bytes" /dev/urandom | tr -d ' \n'
  fi
}

rand_admin_pwd() {
  echo "AgD!$(rand_hex 6)9z"
}

HOST_IP="$(detect_ip)"

if [ ! -f .env ]; then
  SECRET_KEY="$(rand_hex 32)"
  PG_PWD="$(rand_hex 24)"
  VALKEY_PWD="$(rand_hex 24)"
  ADMIN_PWD="$(rand_admin_pwd)"

  cat > .env <<EOF
ENVIRONMENT=production
APP_NAME=AgroDairy Docs
BIND_HOST=0.0.0.0
HOST=${HOST_IP}
HTTP_PORT=80
HTTPS_PORT=443
USE_HTTPS=true
TLS_CERT_PATH=
TLS_KEY_PATH=
PORT=8000
FRONTEND_PORT=3000

SECRET_KEY=${SECRET_KEY}
JWT_ACCESS_EXPIRE_MINUTES=15
JWT_REFRESH_EXPIRE_DAYS=7
COOKIE_SECURE=true
CORS_ORIGINS=https://${HOST_IP},https://localhost

POSTGRES_USER=pdfstudio
POSTGRES_PASSWORD=${PG_PWD}
POSTGRES_DB=pdfstudio
DATABASE_URL=postgresql+psycopg://pdfstudio:${PG_PWD}@postgres:5432/pdfstudio

VALKEY_PASSWORD=${VALKEY_PWD}
VALKEY_URL=redis://:${VALKEY_PWD}@valkey:6379/0
QUEUE_BACKEND=celery

AUTH_MODE=ad_with_fallback
AD_ENABLED=false
AD_SERVER_URI=ldaps://ad.agrodairy.local:636
AD_USE_TLS=true
AD_CA_CERT_PATH=
AD_DOMAIN=AGRODAIRY
AD_BASE_DN=DC=agrodairy,DC=local
AD_USER_SEARCH_FILTER=(sAMAccountName={username})
AD_ADMIN_GROUP_DN=CN=PDFStudio-Admins,OU=Groups,DC=agrodairy,DC=local
AD_TIMEOUT_SECONDS=5

INITIAL_ADMIN_USERNAME=admin
INITIAL_ADMIN_PASSWORD=${ADMIN_PWD}
INITIAL_ADMIN_FULLNAME=System Administrator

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

STORAGE_ROOT=/app/storage
NEXT_PUBLIC_API_BASE=/api/v1
FEEDBACK_EMAIL=support@agrodairy.az

SSO_MICROSOFT_ENABLED=false
SSO_MICROSOFT_TENANT_ID=
SSO_MICROSOFT_CLIENT_ID=
SSO_MICROSOFT_CLIENT_SECRET=
SSO_MICROSOFT_REDIRECT_URI=https://${HOST_IP}/api/v1/auth/sso/microsoft/callback
SSO_MICROSOFT_ADMIN_GROUP_ID=
SSO_MICROSOFT_ALLOWED_DOMAINS=
SSO_FRONTEND_BASE_URL=https://${HOST_IP}
EOF
  chmod 600 .env
  echo "[INIT] Created .env (HOST=${HOST_IP}, INITIAL_ADMIN_USERNAME=admin, password saved in .env)"
elif grep -q "CHANGE_ME" .env; then
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import sys; sys.path.insert(0, 'backend'); from app import _ensure_root_env_file; _ensure_root_env_file()"
    echo "[INIT] Replaced CHANGE_ME placeholders in .env"
  fi
fi

mkdir -p tls
if [ ! -f tls/fullchain.pem ] || [ ! -f tls/privkey.pem ]; then
  if command -v openssl >/dev/null 2>&1; then
    SAN="DNS:localhost,IP:127.0.0.1"
    if [[ "$HOST_IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && [ "$HOST_IP" != "127.0.0.1" ]; then
      SAN="${SAN},IP:${HOST_IP}"
    elif [ "$HOST_IP" != "localhost" ]; then
      SAN="${SAN},DNS:${HOST_IP}"
    fi
    openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
      -keyout tls/privkey.pem -out tls/fullchain.pem \
      -subj "/O=AgroDairy Docs/CN=${HOST_IP}" \
      -addext "subjectAltName=${SAN}" >/dev/null 2>&1
    chmod 600 tls/privkey.pem
    echo "[TLS] Generated temporary self-signed certificate in ./tls/ (replace with official CA cert for production)"
  else
    echo "[WARN] openssl not found — place tls/fullchain.pem and tls/privkey.pem manually before starting nginx."
  fi
fi

if [ $# -eq 0 ]; then
  exec docker compose up -d --build
else
  exec docker compose "$@"
fi
