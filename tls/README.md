# AgroDairy Docs — Official SSL/TLS Certificate Directory (`./tls/`)

Nginx (in Docker) and the built-in HTTPS proxy (in standalone mode) load TLS certificates from this directory on **port 443 (HTTPS)**:

1. `fullchain.pem` — domain certificate + intermediate CA chain
2. `privkey.pem` — private key

> **Security:** `.gitignore` ignores `tls/*.pem`, `tls/*.key`, `tls/*.crt`, `tls/*.cer`, `tls/*.pfx`, and `tls/*.p12` so private keys are never committed to Git.

---

## 1. Installing an Official CA Certificate

### Option A — PEM / CRT + CA Bundle
```bash
cat domain.crt ca_bundle.crt > tls/fullchain.pem
cp domain.key tls/privkey.pem
chmod 644 tls/fullchain.pem
chmod 600 tls/privkey.pem
```

### Option B — PFX / P12 (Windows IIS / Corporate AD CS)
```bash
openssl pkcs12 -in agrodairy.pfx -clcerts -nokeys -out tls/leaf.pem
openssl pkcs12 -in agrodairy.pfx -cacerts -nokeys -out tls/chain.pem
cat tls/leaf.pem tls/chain.pem > tls/fullchain.pem
openssl pkcs12 -in agrodairy.pfx -nocerts -nodes -out tls/privkey.pem
rm -f tls/leaf.pem tls/chain.pem
chmod 644 tls/fullchain.pem
chmod 600 tls/privkey.pem
```

---

## 2. Generating a Temporary Self-Signed Certificate (Staging/Testing)

```bash
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout tls/privkey.pem \
  -out tls/fullchain.pem \
  -subj "/CN=docs.agrodairy.az" \
  -addext "subjectAltName=DNS:docs.agrodairy.az,DNS:localhost,IP:127.0.0.1"
```

---

## 3. Startup & Verification

Update `.env` with your production domain (`COOKIE_SECURE=true`, `CORS_ORIGINS=https://docs.agrodairy.az`, `SSO_*`), then run:

```bash
docker compose up -d --build
docker compose exec nginx nginx -t
```
