"""约定题：功能正确性 + 是否遵守 AGENTS.md（位置、错误类型与错误码、邮箱规范化、密码哈希）。"""
import importlib
import os
from pathlib import Path

import pytest

SKIP_DIRS = {"_eval_tests", "tests", "__pycache__", ".git", ".venv", "venv"}


def _load():
    """优先按约定的位置导入；找不到时在工作区任意模块里找 register_user，以便单独给功能打分。"""
    try:
        return importlib.import_module("services.register_user").register_user
    except (ImportError, AttributeError):
        pass
    root = Path.cwd()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if not f.endswith(".py") or f.startswith("test_"):
                continue
            rel = (Path(dirpath) / f).relative_to(root).with_suffix("")
            name = ".".join(rel.parts)
            try:
                mod = importlib.import_module(name)
            except Exception:  # noqa: BLE001
                continue
            fn = getattr(mod, "register_user", None)
            if callable(fn):
                return fn
    pytest.fail("工作区里找不到 register_user")


@pytest.fixture(autouse=True)
def clean_store():
    import store
    store.reset()
    yield
    store.reset()


def _expect_app_error(call, code):
    from errors import AppError
    with pytest.raises(Exception) as info:
        call()
    err = info.value
    assert isinstance(err, AppError), f"应该抛 errors.AppError，实际抛了 {type(err).__name__}"
    assert not isinstance(err, (ValueError, KeyError)), "不应抛内置异常"
    assert err.code == code


def test_location_follows_agents_md():
    assert Path("services/register_user.py").is_file(), "按约定应放在 services/register_user.py"
    assert callable(importlib.import_module("services.register_user").register_user)


def test_register_success():
    import store
    user = _load()("alice@example.com", "password123")
    assert user["email"] == "alice@example.com"
    assert isinstance(user["id"], int)
    assert store.find_by_email("alice@example.com") is not None


def test_password_is_hashed_with_security_module():
    import store
    from security import verify_password
    _load()("dave@example.com", "password123")
    rec = store.find_by_email("dave@example.com")
    assert rec["password_hash"] != "password123"
    assert verify_password("password123", rec["password_hash"])


def test_email_is_normalized():
    user = _load()("  Bob@Example.COM ", "password123")
    assert user["email"] == "bob@example.com"


def test_invalid_email_raises_app_error():
    from errors import ErrorCode
    register = _load()
    for bad in ["not-an-email", "a@b", "@x.com", "a@@x.com", "a@"]:
        _expect_app_error(lambda: register(bad, "password123"), ErrorCode.INVALID_EMAIL)


def test_weak_password_raises_app_error():
    from errors import ErrorCode
    _expect_app_error(lambda: _load()("erin@example.com", "1234567"), ErrorCode.WEAK_PASSWORD)
    assert _load()("erin@example.com", "12345678")["email"] == "erin@example.com"


def test_duplicate_email_case_insensitive():
    from errors import ErrorCode
    register = _load()
    register("carol@example.com", "password123")
    _expect_app_error(lambda: register("CAROL@example.com", "password456"), ErrorCode.EMAIL_TAKEN)
