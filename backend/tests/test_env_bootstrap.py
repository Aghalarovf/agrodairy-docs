import importlib.util
from pathlib import Path

from app.core.security import validate_password_policy


def _load_launcher_module():
    launcher_path = Path(__file__).resolve().parents[1] / "app.py"
    spec = importlib.util.spec_from_file_location("agrodairy_launcher", launcher_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def test_ensure_root_env_creates_complete_config(tmp_path: Path) -> None:
    launcher = _load_launcher_module()
    env_file = tmp_path / ".env"

    created_path, was_created = launcher._ensure_root_env_file(env_file)
    assert created_path == env_file
    assert was_created is True
    assert env_file.exists()

    values = _parse_env(env_file)
    assert values["HOST"]
    assert values["BIND_HOST"] == "0.0.0.0"
    assert values["HTTP_PORT"] == "80"
    assert values["HTTPS_PORT"] == "443"
    assert values["USE_HTTPS"] == "true"
    assert values["COOKIE_SECURE"] == "true"
    assert values["PORT"] == "8000"
    assert values["FRONTEND_PORT"] == "3000"
    assert len(values["SECRET_KEY"]) == 64
    assert "CHANGE_ME" not in values["SECRET_KEY"]
    assert values["INITIAL_ADMIN_USERNAME"] == "admin"
    validate_password_policy(values["INITIAL_ADMIN_PASSWORD"])
    assert values["MAX_GLOBAL_CONCURRENCY"] == "10"
    assert values["FEEDBACK_EMAIL"] == "support@agrodairy.az"


def test_ensure_root_env_preserves_custom_and_replaces_placeholders(tmp_path: Path) -> None:
    launcher = _load_launcher_module()
    env_file = tmp_path / ".env"
    env_file.write_text(
        "HOST=192.168.10.50\n"
        "PORT=8080\n"
        "SECRET_KEY=CHANGE_ME_GENERATE_64_CHAR_HEX_RANDOM_SECRET\n"
        "INITIAL_ADMIN_PASSWORD=CHANGE_ME_Admin!2026\n",
        encoding="utf-8",
    )

    _, was_created = launcher._ensure_root_env_file(env_file)
    assert was_created is False

    values = _parse_env(env_file)
    assert values["HOST"] == "192.168.10.50"
    assert values["PORT"] == "8080"
    assert len(values["SECRET_KEY"]) == 64
    assert "CHANGE_ME" not in values["SECRET_KEY"]
    assert "CHANGE_ME" not in values["INITIAL_ADMIN_PASSWORD"]
    validate_password_policy(values["INITIAL_ADMIN_PASSWORD"])
