from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import Any

from app.core.config import get_settings
from app.core.runtime_config import get_runtime_settings

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_write_lock = threading.Lock()


def _iter_lines_reversed(path: Path, chunk_size: int = 65536) -> Iterator[str]:
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        carry = b""
        while pos > 0:
            read_size = min(chunk_size, pos)
            pos -= read_size
            fh.seek(pos)
            chunk = fh.read(read_size) + carry
            parts = chunk.splitlines()
            if pos > 0:
                carry = parts[0] if parts else b""
                lines = parts[1:]
            else:
                carry = b""
                lines = parts
            for raw in reversed(lines):
                if raw:
                    yield raw.decode("utf-8", errors="replace")
        if carry:
            yield carry.decode("utf-8", errors="replace")


def _sanitize_str(value: str | None, max_len: int = 300) -> str | None:
    if value is None:
        return None
    cleaned = value.replace("\r", " ").replace("\n", " ").strip()
    return cleaned[:max_len]


class AuditLogger:
    def __init__(self, logs_dir: Path | None = None, retention_days: int | None = None) -> None:
        settings = get_settings()
        self.logs_dir = logs_dir or settings.logs_dir
        self.retention_days = retention_days or get_runtime_settings().audit_log_retention_days
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def _file_for_date(self, day: date) -> Path:
        return self.logs_dir / f"audit-{day.isoformat()}.jsonl"

    def write(
        self,
        *,
        event: str,
        status: str,
        user_id: str | None = None,
        username: str | None = None,
        role: str | None = None,
        auth_source: str | None = None,
        ip: str | None = None,
        tool: str | None = None,
        job_id: str | None = None,
        input_files: int | None = None,
        input_bytes: int | None = None,
        output_bytes: int | None = None,
        duration_ms: int | None = None,
        error: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(UTC)
        record: dict[str, Any] = {
            "ts": now.isoformat(),
            "event": _sanitize_str(event, 80),
            "status": _sanitize_str(status, 40),
            "user_id": user_id,
            "username": _sanitize_str(username, 120),
            "role": role,
            "auth_source": auth_source,
            "ip": _sanitize_str(ip, 64),
            "tool": _sanitize_str(tool, 64),
            "job_id": job_id,
            "input_files": input_files,
            "input_bytes": input_bytes,
            "output_bytes": output_bytes,
            "duration_ms": duration_ms,
            "error": _sanitize_str(error, 300),
            "meta": meta or {},
        }
        target = self._file_for_date(now.date())

        # F-31: Tamper-evident SHA-256 hash chain across daily JSONL audit records.
        # O_APPEND writes under PIPE_BUF/page size are atomic across worker processes on POSIX.
        with _write_lock:
            prev_hash = "0" * 64
            if target.exists() and target.stat().st_size > 0:
                for last_raw in _iter_lines_reversed(target):
                    if last_raw.strip():
                        try:
                            prev_entry = json.loads(last_raw)
                            prev_hash = str(prev_entry.get("entry_hash") or prev_hash)
                        except json.JSONDecodeError:
                            pass
                        break
            record["prev_hash"] = prev_hash
            canonical = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            record["entry_hash"] = hashlib.sha256(canonical).hexdigest()
            line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
            try:
                os.write(fd, line)
            finally:
                os.close(fd)

    def verify_chain(self, day_str: str) -> tuple[bool, int]:
        """Verify SHA-256 hash-chain integrity for a daily audit log file."""
        target = self.resolve_log_file(day_str)
        if not target.exists():
            return True, 0
        expected_prev = "0" * 64
        checked = 0
        with target.open("r", encoding="utf-8") as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                try:
                    entry = json.loads(raw)
                except json.JSONDecodeError:
                    return False, checked
                if entry.get("prev_hash") != expected_prev:
                    return False, checked
                stored_hash = entry.get("entry_hash")
                if not stored_hash:
                    return False, checked
                payload = {k: v for k, v in entry.items() if k != "entry_hash"}
                canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
                if hashlib.sha256(canonical).hexdigest() != stored_hash:
                    return False, checked
                expected_prev = str(stored_hash)
                checked += 1
        return True, checked

    def list_available_dates(self) -> list[str]:
        dates: list[str] = []
        if not self.logs_dir.exists():
            return dates
        for path in sorted(self.logs_dir.glob("audit-*.jsonl"), reverse=True):
            day_str = path.stem.removeprefix("audit-")
            if _DATE_RE.match(day_str):
                dates.append(day_str)
        return dates

    def resolve_log_file(self, day_str: str) -> Path:
        if not _DATE_RE.match(day_str):
            raise ValueError("Invalid date format")
        candidate = (self.logs_dir / f"audit-{day_str}.jsonl").resolve()
        if not candidate.is_relative_to(self.logs_dir.resolve()):
            raise ValueError("Invalid log path")
        return candidate

    def query(
        self,
        *,
        day_str: str | None = None,
        username: str | None = None,
        tool: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        files: list[Path] = []
        if day_str:
            target = self.resolve_log_file(day_str)
            if target.exists():
                files.append(target)
        else:
            for d in self.list_available_dates()[: self.retention_days]:
                p = self.resolve_log_file(d)
                if p.exists():
                    files.append(p)

        results: list[dict[str, Any]] = []
        uname_filter = username.lower().strip() if username else None
        for file_path in files:
            for raw in _iter_lines_reversed(file_path):
                if not raw.strip():
                    continue
                try:
                    entry = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if uname_filter and (entry.get("username") or "").lower() != uname_filter:
                    continue
                if tool and entry.get("tool") != tool:
                    continue
                if status and entry.get("status") != status:
                    continue
                results.append(entry)
                if len(results) >= limit:
                    return results
        return results

    def purge_expired(self, reference_date: date | None = None) -> int:
        cutoff = (reference_date or datetime.now(UTC).date()) - timedelta(days=self.retention_days)
        removed = 0
        if not self.logs_dir.exists():
            return 0
        for path in self.logs_dir.glob("audit-*.jsonl"):
            day_str = path.stem.removeprefix("audit-")
            if not _DATE_RE.match(day_str):
                continue
            try:
                file_day = date.fromisoformat(day_str)
            except ValueError:
                continue
            if file_day < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        return removed


def get_audit_logger() -> AuditLogger:
    return AuditLogger()
