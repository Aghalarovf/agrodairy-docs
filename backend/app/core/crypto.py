import base64
from collections.abc import AsyncIterator, Iterator
import hashlib
from pathlib import Path
import secrets
import struct

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

_MAGIC = b"AGD1"
_CHUNK_SIZE = 1024 * 1024
_ENC_PARAM_PREFIX = "agd_enc1:"


def derive_subkey(salt: bytes, info: bytes, length: int = 32) -> bytes:
    """F-26: Derive an independent domain-separated key from SECRET_KEY via HKDF-SHA256."""
    secret = get_settings().secret_key.encode("utf-8")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=length,
        salt=salt,
        info=info,
    )
    return hkdf.derive(secret)


def _derive_kek() -> bytes:
    return derive_subkey(b"agrodairy-utils-transfer-kek-v1", b"file-transfer-at-rest")


def encrypt_ephemeral_secret(plaintext: str, aad: bytes = b"broker-param") -> str:
    """F-13: Encrypt sensitive transient parameters (e.g. PDF passwords) before enqueueing in broker."""
    if not plaintext:
        return ""
    key = derive_subkey(b"agrodairy-broker-params-v1", b"celery-ephemeral-secret")
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad)
    return _ENC_PARAM_PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_ephemeral_secret(token: str | None, aad: bytes = b"broker-param") -> str:
    """F-13: Decrypt transient broker parameters inside worker."""
    if not token:
        return ""
    if not token.startswith(_ENC_PARAM_PREFIX):
        return token
    raw = base64.urlsafe_b64decode(token[len(_ENC_PARAM_PREFIX):].encode("ascii"))
    if len(raw) < 28:
        raise ValueError("Invalid encrypted parameter payload")
    key = derive_subkey(b"agrodairy-broker-params-v1", b"celery-ephemeral-secret")
    return AESGCM(key).decrypt(raw[:12], raw[12:], aad).decode("utf-8")


async def encrypt_stream_to_file(
    chunks: AsyncIterator[bytes],
    dest_path: Path,
    max_bytes: int,
) -> tuple[int, str]:
    kek = AESGCM(_derive_kek())
    dek = secrets.token_bytes(32)
    wrap_nonce = secrets.token_bytes(12)
    wrapped_dek = wrap_nonce + kek.encrypt(wrap_nonce, dek, b"dek-wrap")

    aead = AESGCM(dek)
    nonce_prefix = secrets.token_bytes(8)
    sha256 = hashlib.sha256()
    total_plain = 0
    chunk_idx = 0
    buf = bytearray()

    try:
        with dest_path.open("wb") as fh:
            fh.write(_MAGIC)
            fh.write(nonce_prefix)
            fh.write(struct.pack(">H", len(wrapped_dek)))
            fh.write(wrapped_dek)

            async for raw in chunks:
                if not raw:
                    continue
                total_plain += len(raw)
                if total_plain > max_bytes:
                    raise ValueError("Transfer exceeds maximum allowed file size")
                sha256.update(raw)
                buf.extend(raw)

                while len(buf) >= _CHUNK_SIZE:
                    block = bytes(buf[:_CHUNK_SIZE])
                    del buf[:_CHUNK_SIZE]
                    nonce = nonce_prefix + struct.pack(">I", chunk_idx)
                    aad = struct.pack(">IQ", chunk_idx, len(block))
                    ct = aead.encrypt(nonce, block, aad)
                    fh.write(struct.pack(">I", len(ct)))
                    fh.write(ct)
                    chunk_idx += 1

            if buf:
                block = bytes(buf)
                nonce = nonce_prefix + struct.pack(">I", chunk_idx)
                aad = struct.pack(">IQ", chunk_idx, len(block))
                ct = aead.encrypt(nonce, block, aad)
                fh.write(struct.pack(">I", len(ct)))
                fh.write(ct)

            # Explicit zero-length sentinel guards against truncated ciphertext files.
            fh.write(struct.pack(">I", 0))
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise

    if total_plain == 0:
        dest_path.unlink(missing_ok=True)
        raise ValueError("Cannot transfer an empty file")

    return total_plain, sha256.hexdigest()


def decrypt_file_stream(src_path: Path) -> Iterator[bytes]:
    kek = AESGCM(_derive_kek())
    with src_path.open("rb") as fh:
        magic = fh.read(4)
        if magic != _MAGIC:
            raise ValueError("Corrupted encrypted transfer header")
        nonce_prefix = fh.read(8)
        raw_len = fh.read(2)
        if len(nonce_prefix) != 8 or len(raw_len) != 2:
            raise ValueError("Truncated transfer header")
        (wrapped_len,) = struct.unpack(">H", raw_len)
        wrapped = fh.read(wrapped_len)
        if len(wrapped) != wrapped_len or wrapped_len < 28:
            raise ValueError("Invalid wrapped key")

        dek = kek.decrypt(wrapped[:12], wrapped[12:], b"dek-wrap")
        aead = AESGCM(dek)
        chunk_idx = 0

        while True:
            len_bytes = fh.read(4)
            if len(len_bytes) != 4:
                raise ValueError("Unexpected EOF before sentinel")
            (ct_len,) = struct.unpack(">I", len_bytes)
            if ct_len == 0:
                break
            ct = fh.read(ct_len)
            if len(ct) != ct_len:
                raise ValueError("Truncated ciphertext chunk")
            plain_len = ct_len - 16
            if plain_len < 0:
                raise ValueError("Malformed ciphertext chunk")
            nonce = nonce_prefix + struct.pack(">I", chunk_idx)
            aad = struct.pack(">IQ", chunk_idx, plain_len)
            yield aead.decrypt(nonce, ct, aad)
            chunk_idx += 1
