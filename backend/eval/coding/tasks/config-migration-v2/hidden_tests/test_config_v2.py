import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cfgkit import ConfigError, interpolate_env, load_config, migrate_v1_to_v2, validate_config, validate_v2


def test_env_interpolation_and_defaults():
    raw = {
        "a": "hello-${NAME}",
        "b": "${EMPTY:-fallback}",
        "c": "${MISSING:-def_val}",
        "nested": [{"x": "${HOST:-localhost}:${PORT:-8080}"}],
    }
    res = interpolate_env(raw, env={"NAME": "world", "EMPTY": "", "PORT": "9000"})
    assert res["a"] == "hello-world"
    assert res["b"] == "fallback"
    assert res["c"] == "def_val"
    assert res["nested"][0]["x"] == "localhost:9000"

    with pytest.raises(ConfigError) as ei:
        interpolate_env({"k": "${NO_SUCH_KEY}"}, env={})
    assert ei.value.code == "UNKNOWN_ENV_VAR"


def test_migrate_v1_to_v2_and_immutability():
    src = {
        "schema_version": 1,
        "service_name": "  Orders-SVC ",
        "environment": "STAGING",
        "db_url": "postgres://db/orders",
        "db_pool_size": 1,
        "timeout_ms": 1500,
        "retry_count": 0,
        "features": {"beta": True},
    }
    snap = json.dumps(src, sort_keys=True)
    v2 = migrate_v1_to_v2(src)
    assert json.dumps(src, sort_keys=True) == snap
    assert v2 == {
        "schema_version": 2,
        "service": {"name": "orders-svc", "env": "staging"},
        "database": {"url": "postgres://db/orders", "pool": {"min_size": 1, "max_size": 1}},
        "http": {"timeout_ms": 1500, "retry_count": 0},
        "features": {"beta": True},
    }
    # Idempotent on v2
    v2_again = migrate_v1_to_v2(v2)
    assert v2_again == v2 and v2_again is not v2


def test_migrate_defaults_and_unsupported_version():
    v2 = migrate_v1_to_v2({"service_name": "App", "db_url": "sqlite:///a.db"})
    assert v2["service"] == {"name": "app", "env": "dev"}
    assert v2["database"]["pool"] == {"min_size": 2, "max_size": 10}
    assert v2["http"] == {"timeout_ms": 5000, "retry_count": 2}
    assert v2["features"] == {}

    with pytest.raises(ConfigError) as ei:
        migrate_v1_to_v2({"schema_version": 99})
    assert ei.value.code == "UNSUPPORTED_VERSION"


def test_validate_v2_bounds():
    bad = {
        "schema_version": 2,
        "service": {"name": "ok", "env": "prod"},
        "database": {"url": "sqlite:///x", "pool": {"min_size": 5, "max_size": 2}},
        "http": {"timeout_ms": 1000, "retry_count": 1},
        "features": {},
    }
    with pytest.raises(ConfigError) as ei:
        validate_v2(bad)
    assert ei.value.code == "VALIDATION_ERROR"

    bad2 = {**bad, "database": {"url": "sqlite:///x", "pool": {"min_size": 1, "max_size": 2}},
            "http": {"timeout_ms": 0, "retry_count": 1}}
    with pytest.raises(ConfigError) as ei2:
        validate_config(bad2)
    assert ei2.value.code == "VALIDATION_ERROR"


def test_cli_migrate_and_validate(tmp_path):
    out = tmp_path / "v2.json"
    env = {**os.environ, "DB_PASS": "s3cr3t"}
    proc = subprocess.run(
        [sys.executable, "-m", "cfgkit.cli", "migrate", "samples/v1_app.json", str(out)],
        capture_output=True, text=True, env=env,
    )
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["status"] == "ok" and summary["from_version"] == 1 and summary["to_version"] == 2
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["service"] == {"name": "billing-api", "env": "prod"}
    assert "s3cr3t" in written["database"]["url"]

    proc_val = subprocess.run(
        [sys.executable, "-m", "cfgkit.cli", "validate", str(out)],
        capture_output=True, text=True, env=env,
    )
    assert proc_val.returncode == 0
    assert json.loads(proc_val.stdout) == {"status": "ok", "schema_version": 2}

    # Missing env var exits 2 with UNKNOWN_ENV_VAR on stderr
    clean_env = {k: v for k, v in os.environ.items() if k != "DB_PASS"}
    proc_err = subprocess.run(
        [sys.executable, "-m", "cfgkit.cli", "migrate", "samples/v1_app.json", str(tmp_path / "bad.json")],
        capture_output=True, text=True, env=clean_env,
    )
    assert proc_err.returncode == 2
    assert "UNKNOWN_ENV_VAR" in proc_err.stderr
