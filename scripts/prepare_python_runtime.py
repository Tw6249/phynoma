#!/usr/bin/env python3
"""为 Phynoma 桌面端构建零依赖自包含 Python 3.12 运行时（基于 Astral python-build-standalone）。

用法：
  python scripts/prepare_python_runtime.py --os win --arches x64 arm64
  python scripts/prepare_python_runtime.py --os mac --arches arm64 x64
  python scripts/prepare_python_runtime.py --os linux --arches x64 arm64

输出目录：desktop/runtime/<os>-<arch>/
  electron-builder 会按 extraResources 规则 `runtime/${os}-${arch} -> resources/python` 自动随安装包打包。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQ_FILE = ROOT / "backend" / "requirements.txt"
OUT_ROOT = ROOT / "desktop" / "runtime"

# 固定经过验证的 Astral python-build-standalone 发行版本（也可通过环境变量覆盖）
PBS_RELEASE_TAG = os.environ.get("PHYNOMA_PBS_TAG", "20261201")
PBS_PY_VERSION = os.environ.get("PHYNOMA_PBS_VERSION", "3.12.16")

TARGETS: dict[tuple[str, str], dict[str, object]] = {
    ("win", "x64"): {
        "triple": "x86_64-pc-windows-msvc",
        "site_rel": Path("Lib") / "site-packages",
        "exe_rel": Path("python.exe"),
        "pip_platforms": ["win_amd64"],
    },
    ("win", "arm64"): {
        "triple": "aarch64-pc-windows-msvc",
        "site_rel": Path("Lib") / "site-packages",
        "exe_rel": Path("python.exe"),
        "pip_platforms": ["win_arm64"],
    },
    ("mac", "arm64"): {
        "triple": "aarch64-apple-darwin",
        "site_rel": Path("lib") / "python3.12" / "site-packages",
        "exe_rel": Path("bin") / "python3",
        "pip_platforms": ["macosx_14_0_arm64", "macosx_12_0_arm64", "macosx_11_0_arm64", "macosx_11_0_universal2"],
    },
    ("mac", "x64"): {
        "triple": "x86_64-apple-darwin",
        "site_rel": Path("lib") / "python3.12" / "site-packages",
        "exe_rel": Path("bin") / "python3",
        "pip_platforms": [
            "macosx_13_0_x86_64",
            "macosx_12_0_x86_64",
            "macosx_11_0_x86_64",
            "macosx_10_15_x86_64",
            "macosx_10_9_universal2",
        ],
    },
    ("linux", "x64"): {
        "triple": "x86_64-unknown-linux-gnu",
        "site_rel": Path("lib") / "python3.12" / "site-packages",
        "exe_rel": Path("bin") / "python3",
        "pip_platforms": ["manylinux_2_28_x86_64", "manylinux2014_x86_64", "manylinux_2_17_x86_64", "linux_x86_64"],
    },
    ("linux", "arm64"): {
        "triple": "aarch64-unknown-linux-gnu",
        "site_rel": Path("lib") / "python3.12" / "site-packages",
        "exe_rel": Path("bin") / "python3",
        "pip_platforms": ["manylinux_2_28_aarch64", "manylinux2014_aarch64", "manylinux_2_17_aarch64", "linux_aarch64"],
    },
}

# 打包体积瘦身：移除桌面运行后端不需要的 stdlib 测试与 GUI 模块
PRUNE_STDLIB_DIRS = ("test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3")


def host_os_arch() -> tuple[str, str]:
    sys_name = platform.system().lower()
    os_key = "win" if sys_name.startswith("win") else "mac" if sys_name == "darwin" else "linux"
    mach = platform.machine().lower()
    arch_key = "arm64" if mach in ("arm64", "aarch64") else "x64"
    return os_key, arch_key


def read_runtime_requirements() -> list[str]:
    """从 backend/requirements.txt 读取运行时依赖（跳过测试依赖，去掉跨平台易缺失轮子的 [standard] extra）。"""
    pkgs: list[str] = []
    for raw in REQ_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if low.startswith("pytest"):
            continue
        # 生产环境 SSE 后端只需纯 uvicorn（无需 watchfiles / uvloop / httptools），且 100% 跨架构零编译
        if low.startswith("uvicorn[standard]"):
            line = "uvicorn" + line[len("uvicorn[standard]") :]
        pkgs.append(line)
    return pkgs


def resolve_download_url(triple: str) -> str:
    """构造或从 GitHub API 解析 python-build-standalone 下载地址。"""
    pinned_name = f"cpython-{PBS_PY_VERSION}+{PBS_RELEASE_TAG}-{triple}-install_only_stripped.tar.gz"
    pinned_url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE_TAG}/{pinned_name}"
    req = urllib.request.Request(pinned_url, method="HEAD", headers={"User-Agent": "Phynoma-Builder/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status < 400:
                return pinned_url
    except Exception:
        pass

    # 若固定版本不可用，自动回退查询 latest Release
    api_req = urllib.request.Request(
        "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Phynoma-Builder/1.0"},
    )
    with urllib.request.urlopen(api_req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    suffix = f"-{triple}-install_only_stripped.tar.gz"
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        if name.startswith("cpython-3.12.") and name.endswith(suffix):
            return str(asset["browser_download_url"])
    raise RuntimeError(f"找不到适配 {triple} 的 python-build-standalone 3.12 资产")


def download_file(url: str, dest: Path) -> None:
    print(f"[runtime] Downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Phynoma-Builder/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)


def extract_tarball(archive: Path, out_dir: Path) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phynoma-pbs-") as td:
        td_path = Path(td)
        with tarfile.open(archive, "r:gz") as tf:
            try:
                tf.extractall(td_path, filter="data")
            except TypeError:
                tf.extractall(td_path)
        extracted = td_path / "python"
        if not extracted.is_dir():
            raise RuntimeError(f"解压后的目录中未找到 python/：{list(td_path.iterdir())}")
        shutil.move(str(extracted), str(out_dir))


def prune_runtime(out_dir: Path, os_key: str) -> None:
    lib_dir = out_dir / ("Lib" if os_key == "win" else Path("lib") / "python3.12")
    for name in PRUNE_STDLIB_DIRS:
        p = lib_dir / name
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    # 清理编译缓存，减小安装包体积
    for root, dirs, files in os.walk(out_dir, topdown=False):
        rpath = Path(root)
        for f in files:
            if f.endswith((".pyc", ".pyo")):
                try:
                    (rpath / f).unlink()
                except OSError:
                    pass
        for d in dirs:
            if d == "__pycache__":
                shutil.rmtree(rpath / d, ignore_errors=True)


def run_cmd(cmd: list[str], env: dict[str, str] | None = None) -> None:
    print("[runtime] Running:", " ".join(cmd))
    subprocess.run(cmd, check=True, env=env)


def build_target(os_key: str, arch_key: str, pkgs: list[str]) -> None:
    key = (os_key, arch_key)
    if key not in TARGETS:
        raise ValueError(f"不支持的目标：{os_key}-{arch_key}")
    spec = TARGETS[key]
    triple = str(spec["triple"])
    site_dir = OUT_ROOT / f"{os_key}-{arch_key}" / spec["site_rel"]  # type: ignore[operator]
    exe_path = OUT_ROOT / f"{os_key}-{arch_key}" / spec["exe_rel"]  # type: ignore[operator]
    out_dir = OUT_ROOT / f"{os_key}-{arch_key}"

    url = resolve_download_url(triple)
    with tempfile.TemporaryDirectory(prefix="phynoma-dl-") as dl_dir:
        archive = Path(dl_dir) / "python.tar.gz"
        download_file(url, archive)
        extract_tarball(archive, out_dir)

    host_os, host_arch = host_os_arch()
    is_native = host_os == os_key and host_arch == arch_key

    clean_env = os.environ.copy()
    clean_env["PYTHONNOUSERSITE"] = "1"
    clean_env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"

    if is_native:
        # 本机架构：直接用打包的独立 Python 执行 pip install，并做真实 import 冒烟验证
        run_cmd(
            [str(exe_path), "-m", "pip", "install", "--no-cache-dir", "--upgrade", *pkgs],
            env=clean_env,
        )
        run_cmd(
            [
                str(exe_path),
                "-c",
                "import fastapi, uvicorn, httpx, pydantic, yaml, cryptography, sqlite3, ssl; print('RUNTIME_IMPORT_OK')",
            ],
            env=clean_env,
        )
    else:
        # 跨架构目标（如 windows-latest 上打 win-arm64、macos arm64 上打 mac-x64、ubuntu x64 上打 linux-arm64）
        site_dir.mkdir(parents=True, exist_ok=True)
        plat_args: list[str] = []
        for ptag in spec["pip_platforms"]:  # type: ignore[union-attr]
            plat_args.extend(["--platform", str(ptag)])
        run_cmd(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--ignore-installed",
                "--python-version",
                "3.12",
                "--implementation",
                "cp",
                "--only-binary=:all:",
                *plat_args,
                "--target",
                str(site_dir),
                *pkgs,
            ],
            env=clean_env,
        )

    prune_runtime(out_dir, os_key)
    total_mb = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file()) / (1024 * 1024)
    print(f"[runtime] Built {out_dir} ({total_mb:.1f} MB uncompressed)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare self-contained Python 3.12 runtimes for Phynoma Desktop")
    parser.add_argument("--os", dest="os_key", choices=["win", "mac", "linux"], required=True)
    parser.add_argument("--arches", nargs="+", choices=["x64", "arm64"], required=True)
    args = parser.parse_args()

    pkgs = read_runtime_requirements()
    print(f"[runtime] Packages to bundle: {pkgs}")
    for arch in args.arches:
        build_target(args.os_key, arch, pkgs)


if __name__ == "__main__":
    main()
