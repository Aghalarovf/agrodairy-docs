import os
from pathlib import Path
import tempfile

_TEST_DB = (Path(tempfile.gettempdir()) / "agrodairy_utils_pytest.db").as_posix()
_TEST_STORAGE = str(Path(tempfile.gettempdir()) / "agrodairy_docs_pytest_storage")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("SECRET_KEY", "t" * 64)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEST_DB}")
os.environ.setdefault("QUEUE_BACKEND", "local")
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("STORAGE_ROOT", _TEST_STORAGE)

import pytest

from app.core.config import get_settings
from app.core.runtime_config import invalidate_runtime_settings_cache


@pytest.fixture(autouse=True)
def _test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("SECRET_KEY", "t" * 64)
    monkeypatch.setenv("QUEUE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_ROOT", _TEST_STORAGE)
    get_settings.cache_clear()
    invalidate_runtime_settings_cache()
    yield
    get_settings.cache_clear()
    invalidate_runtime_settings_cache()
