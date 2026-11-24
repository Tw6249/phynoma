"""跨平台行为回归测试：Linux / macOS shell 封装、Codex 命令清洗、图标容器有效性。"""
from __future__ import annotations

import struct
from pathlib import Path

from studio.core import codex
from studio.workspace import proc

ROOT = Path(__file__).resolve().parents[2]


def test_display_command_strips_powershell_and_posix_wrappers():
    assert codex.display_command("powershell.exe -Command 'pytest -q'") == "pytest -q"
    assert codex.display_command("/bin/bash -lc 'ls -la'") == "ls -la"
    assert codex.display_command("/bin/zsh -lc \"git status\"") == "git status"
    assert codex.display_command("/usr/bin/sh -c 'echo hi'") == "echo hi"


def test_shell_argv_posix_fallback(monkeypatch):
    monkeypatch.setattr(proc.os, "name", "posix")
    monkeypatch.setattr(proc.shutil, "which", lambda name: "/bin/bash" if name == "bash" else None)
    assert proc.shell_argv("echo 1") == ["/bin/bash", "-lc", "echo 1"]

    monkeypatch.setattr(proc.shutil, "which", lambda name: "/bin/zsh" if name == "zsh" else None)
    assert proc.shell_argv("echo 2") == ["/bin/zsh", "-lc", "echo 2"]

    monkeypatch.setattr(proc.shutil, "which", lambda name: None)
    assert proc.shell_argv("echo 3") == ["/bin/sh", "-c", "echo 3"]


def test_macos_icns_and_vscode_icons_are_valid():
    icns = ROOT / "desktop" / "icon.icns"
    assert icns.is_file()
    raw = icns.read_bytes()
    assert raw[:4] == b"icns"
    declared_len = struct.unpack(">I", raw[4:8])[0]
    assert declared_len == len(raw)

    tags = []
    offset = 8
    while offset < len(raw):
        tag = raw[offset : offset + 4]
        chunk_len = struct.unpack(">I", raw[offset + 4 : offset + 8])[0]
        assert chunk_len > 8
        payload = raw[offset + 8 : offset + chunk_len]
        assert payload.startswith(b"\x89PNG\r\n\x1a\n")
        tags.append(tag)
        offset += chunk_len
    assert offset == len(raw)
    assert {b"ic07", b"ic08", b"ic09"}.issubset(set(tags))

    assert (ROOT / "vscode-extension" / "media" / "icon.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert "<svg" in (ROOT / "vscode-extension" / "media" / "activity-bar.svg").read_text(encoding="utf-8")
