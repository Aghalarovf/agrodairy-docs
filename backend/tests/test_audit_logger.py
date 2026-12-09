from datetime import date, timedelta
from pathlib import Path

import pytest

from app.core.audit_logger import AuditLogger


def test_audit_logger_jsonl_and_14_day_retention(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "x" * 40)
    logger = AuditLogger(logs_dir=tmp_path, retention_days=14)

    logger.write(event="pdf_process", status="success", username="sanan", tool="merge", duration_ms=120)
    entries = logger.query(username="sanan", tool="merge")
    assert len(entries) == 1
    assert entries[0]["status"] == "success"

    old_day = date.today() - timedelta(days=15)
    recent_day = date.today() - timedelta(days=5)
    (tmp_path / f"audit-{old_day.isoformat()}.jsonl").write_text('{"event":"old"}\n', encoding="utf-8")
    (tmp_path / f"audit-{recent_day.isoformat()}.jsonl").write_text('{"event":"recent"}\n', encoding="utf-8")

    removed = logger.purge_expired()
    assert removed == 1
    assert not (tmp_path / f"audit-{old_day.isoformat()}.jsonl").exists()
    assert (tmp_path / f"audit-{recent_day.isoformat()}.jsonl").exists()

    with pytest.raises(ValueError):
        logger.resolve_log_file("../secret")
