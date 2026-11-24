<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/out/phynoma-lockup-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="logo/out/phynoma-lockup-light.svg" />
    <img alt="Phynoma — Natural Intelligence" src="logo/out/phynoma-lockup-light.svg" width="340" />
  </picture>

  <p><strong>Local-first multi-model collaboration and agentic coding workbench.</strong><br />Switch between direct single-model coding, multi-role critique &amp; synthesis, and hypothesis-driven research — with a built-in multi-protocol gateway, automatic file snapshots, and one-click undo.</p>

  <p>
    <a href="https://github.com/Tw6249/phynoma/releases/tag/v0.2.0"><img alt="Release v0.2.0" src="https://img.shields.io/badge/release-v0.2.0-0D9488?style=flat-square" /></a>
    <a href="#quick-start"><img alt="Platforms" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-4F46E5?style=flat-square" /></a>
    <a href="./vscode-extension/README.md"><img alt="VS Code Extension" src="https://img.shields.io/badge/VS%20Code-Extension-007ACC?style=flat-square" /></a>
    <a href="./docs/reference.md"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="./README.md">简体中文</a> · <strong>English</strong>
    &nbsp;&nbsp;|&nbsp;&nbsp;
    <a href="#quick-start">Quick Start</a> · <a href="#is-phynoma-for-you">Is It for You</a> · <a href="#documentation">Docs</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.png" />
    <img alt="Phynoma workbench preview: multi-role collaboration, KaTeX math rendering, and live diff rollback panel" src="docs/assets/hero-light.png" width="100%" />
  </picture>
</p>

<p align="center"><sub>Workspace-grouped threads, collaborative execution with KaTeX rendering, and a live diff &amp; one-click undo panel (light &amp; dark themes).</sub></p>

## Choose Your Entry Point

| Form Factor | Best For | Where to Get It |
| --- | --- | --- |
| **Desktop App (Windows / macOS / Linux)** | Native standalone window with file tree, diff rollback, hypothesis ledger, HTML sandbox, and terminal | Download installers from [Releases](https://github.com/Tw6249/phynoma/releases/tag/v0.2.0) |
| **VS Code Extension (`.vsix`)** | Sidebar + full-screen editor tab, send code selections directly, jump back to native editor, works over SSH / WSL | Install `phynoma-0.2.0.vsix` (see [`vscode-extension/README.md`](./vscode-extension/README.md)) |
| **CLI & Source Build** | Scripted runs, model evaluation benchmarks, or local hacking | See [`docs/development.md`](./docs/development.md) |

## Is Phynoma for You

**Phynoma is a strong fit if you:**
- Mix models across multiple providers (OpenAI, Anthropic, Gemini, DeepSeek, or custom endpoints) and want to assign different models to explorer, critic, synthesizer, and executor roles in one place.
- Want cost discipline: run straightforward coding tasks with a single fast model, and reserve multi-role critique & verification for open-ended architecture, tricky refactors, and research experiments.
- Care about local safety and reversibility: automatic snapshots before every edit, explicit command approval (or Codex OS sandboxing), and zero cloud lock-in.

**You probably don't need it if you:**
- Only use one provider's official terminal CLI (staying with `codex` or `claude` directly is lighter).
- Need a cloud-hosted team collaboration SaaS (Phynoma runs strictly on your machine with no cloud sync).

## Quick Start

> **Prerequisite**: **Python 3.10+** installed locally (**3.11+** recommended; Debian/Ubuntu requires `python3-venv`). On first launch, Phynoma creates an isolated `.venv` inside its own app data directory and installs backend dependencies (~20–60s).

### 1. Download & Install (`v0.2.0`)

| Platform | Recommended Installer | Other Builds |
| --- | --- | --- |
| **Windows** | [x64 Setup `.exe`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-x64-setup.exe) | [ARM64 Setup](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-arm64-setup.exe) · [x64 Portable](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-win-x64-portable.exe) |
| **macOS** | [Apple Silicon `.dmg`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-arm64.dmg) | [Intel `.dmg`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-x64.dmg) · [arm64 `.zip`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-arm64.zip) · [x64 `.zip`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-mac-x64.zip) |
| **Linux** | [x86_64 `.AppImage`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-x86_64.AppImage) · [amd64 `.deb`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-amd64.deb) | [arm64 `.AppImage`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.AppImage) · [arm64 `.deb`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.deb) · [x64 `.tar.gz`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-x64.tar.gz) · [arm64 `.tar.gz`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/Phynoma-0.2.0-linux-arm64.tar.gz) |
| **VS Code** | [`phynoma-0.2.0.vsix`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/phynoma-0.2.0.vsix) | SHA-256 Checksums: [`SHA256SUMS.txt`](https://github.com/Tw6249/phynoma/releases/download/v0.2.0/SHA256SUMS.txt) |

- **Install the VS Code extension**:
  ```bash
  code --install-extension phynoma-0.2.0.vsix --force
  ```
- **macOS unsigned app notice**: After dragging to `Applications`, run `xattr -cr /Applications/Phynoma.app` once.
- **Linux AppImage**: Run `chmod +x Phynoma-0.2.0-linux-x86_64.AppImage && ./Phynoma-0.2.0-linux-x86_64.AppImage` (pass `--native-frame` on tiling WMs such as Hyprland, i3, or Sway).

### 2. First Run in 60 Seconds

1. Launch **Phynoma** (or open the Phynoma icon in the VS Code Activity Bar), open **Gateway Settings** in the bottom-left, and add any provider API key — or import your existing local [Magpie](https://github.com/yetone/magpie) config in one click.
2. Bind a local project folder from the top bar. Default **Workspace** permission snapshots file edits automatically and asks before running shell commands.
3. Send your first task:
   - Use `/direct` for well-defined coding (e.g., `Add edge-case tests for @src/rate_limiter.py and run pytest`).
   - Use `/collab` for open-ended design or complex refactors so explorer, critic, synthesizer, and executor roles verify the plan before changing files.

<details>
<summary>Run from source instead? (Requires Python 3.11+ &amp; Node.js 18+)</summary>

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\launch.ps1
```

```bash
# macOS / Linux
./scripts/launch.sh
```

See [`docs/development.md`](./docs/development.md) for dev mode, offline tests, and Electron / `.vsix` packaging.

</details>

## Core Capabilities

- **Five Task-Matched Modes**: Switch seamlessly between `Agent /direct`, `Plan /plan`, `Discuss /discuss`, `Collaborate /collab`, and `Research /research`. Benchmarks show single-model direct runs solve clear coding tasks ~10× cheaper and faster, while multi-role synthesis wins open-ended planning tasks (details in [`docs/architecture.md`](./docs/architecture.md)).
- **Built-in 4-Protocol Gateway & 3 Budget Guardrails**: Native support for OpenAI Chat, OpenAI Responses, Anthropic Messages, and Gemini with multi-key failover and optional external Magpie import. Protected by max rounds, per-run budget cap (`$1.00` default), and global periodic spending limits.
- **Automatic Snapshots & One-Click Undo**: Backs up files before every edit and captures a workspace baseline before the first command; inspect line-by-line diffs and roll back an entire turn from the **Changes** panel. Automatically loads repository `AGENTS.md` / `CLAUDE.md` rules.
- **Pluggable Execution Engines & Workbench**: Use the built-in tool loop with per-command approval, or toggle to **OpenAI Codex CLI** for OS-level sandboxing (isolated inside `data/codex-home` so `~/.codex` stays untouched). Right-hand workbench includes a file viewer, CSP-sandboxed HTML preview, hypothesis ledger, and terminal.
- **Deep VS Code Integration**: Available as both a sidebar view and a full editor tab. The Node extension host proxies `127.0.0.1` API/SSE traffic directly without relaxing CORS, supports right-click code selection transfer and native file jump-back, and works over Remote SSH / WSL / Dev Containers.

## Local Trust and Clean Uninstall

- **Loopback-Only & Zero Telemetry**: The backend binds exclusively to `127.0.0.1`, validates `Host` and `X-Studio-Client` headers against cross-site and DNS rebinding attacks, and serves HTML previews with `Content-Security-Policy: sandbox`. No cloud backend, no analytics, and model calls go straight to the providers you configure.
- **Transparent Local Footprint**: All SQLite history, file snapshots, logs, and the auto-bootstrapped `.venv` live inside one application data directory, with no global daemons or system PATH mutations:

| Form Factor | Data &amp; `.venv` Directory | Clean Uninstall |
| --- | --- | --- |
| **Windows Desktop** | `%APPDATA%\Phynoma\data\` | Uninstall from Windows Installed Apps (or delete portable `.exe`), then remove `%APPDATA%\Phynoma\` if desired |
| **macOS Desktop** | `~/Library/Application Support/Phynoma/data/` | Move `/Applications/Phynoma.app` to Trash, then remove that directory if desired |
| **Linux Desktop** | `~/.config/Phynoma/data/` | `sudo apt remove phynoma` (or delete AppImage/folder), then remove `~/.config/Phynoma/` if desired |
| **VS Code Extension** | `.../globalStorage/phynoma.phynoma/data/` | `code --uninstall-extension phynoma.phynoma`, then remove that directory if desired |

> `~/.multiagent-studio/` is read only when external Magpie compatibility or a global `AGENTS.md` is used. Full details in [`docs/reference.md`](./docs/reference.md).

## Documentation

| Document | Scope |
| --- | --- |
| [`docs/reference.md`](./docs/reference.md) | Modes, keyboard shortcuts, workspace permissions, Codex engine, gateway &amp; Magpie config, CLI, and FAQ *(Chinese)* |
| [`docs/architecture.md`](./docs/architecture.md) | Pipeline &amp; JSON contracts, M1 &amp; coding benchmark results, model probe, and known limitations *(Chinese)* |
| [`docs/development.md`](./docs/development.md) | Running from source, offline unit tests, Electron builds, and `.vsix` packaging *(Chinese)* |
| [`docs/api-v2.md`](./docs/api-v2.md) | Local HTTP / SSE v2 API contract |
| [`vscode-extension/README.md`](./vscode-extension/README.md) | VS Code extension settings, shortcuts, and `F5` debugging |
| [`logo/README.md`](./logo/README.md) | Phynoma brand guidelines, interactive previewer (`logo/studio.html`), and parametric logo generator |

---

<sub>Phynoma · Natural Intelligence — Found a bug or have an idea? Open an <a href="https://github.com/Tw6249/phynoma/issues">Issue</a> or see <a href="./docs/development.md">Development Guide</a>.</sub>
