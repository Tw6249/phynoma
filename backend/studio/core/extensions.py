"""Obsidian 式可扩展插件底座：官方核心插件 + 用户可安装/卸载的自定义扩展。

每个扩展通过声明式 Manifest 描述它向底座注入的能力：
- modes：向模式注册表贡献的新模式（或托管内置高级模式）
- panels：向右侧工作台注入的标签页（如 hypotheses / sidechat）
- header_actions：向顶栏注入的快捷入口
- composer_widgets：向输入框注入的控件（如 lineup / rounds / goal_bar）
- slash_commands：向输入框注入的斜杠命令（如 /side /btw /goal）
- settings_tabs：向设置中心注入的标签页（如 remote / sync）

关闭或卸载插件后，前端按已启用清单动态裁切 UI，做到“零视觉残留”。
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..modes.base import BaseMode, ModeOutcome, ModeRequest, ModeRuntime
from ..modes.registry import ModeRegistry
from ..modes.spec import ModeCapabilities, ModeExampleSpec, ModeSpec, RoleSlotSpec
from . import pipeline

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,48}$")
_CORE_MODES = frozenset({"direct", "plan"})


class ExtensionContributes(BaseModel):
    modes: list[str] = Field(default_factory=list)
    panels: list[str] = Field(default_factory=list)
    header_actions: list[str] = Field(default_factory=list)
    composer_widgets: list[str] = Field(default_factory=list)
    slash_commands: list[str] = Field(default_factory=list)
    settings_tabs: list[str] = Field(default_factory=list)


class CustomModeDef(BaseModel):
    """自定义扩展声明的可执行模式（无需修改后端代码即可安装运行）。"""
    id: str
    name: str
    short_name: str = ""
    tagline: str = ""
    icon: str = "sparkles"
    accent_light: str = "37 99 235"
    accent_dark: str = "99 155 255"
    system_prompt: str = ""
    read_only: bool = False
    examples: list[ModeExampleSpec] = Field(default_factory=list)


class ExtensionManifest(BaseModel):
    id: str
    name: str
    version: str = "1.0.0"
    author: str = "Phynoma"
    official: bool = False
    removable: bool = True
    default_enabled: bool = True
    category: Literal["workflow", "collaboration", "research", "connectivity", "custom"] = "custom"
    icon: str = "puzzle"
    tagline: str = ""
    description: str = ""
    contributes: ExtensionContributes = Field(default_factory=ExtensionContributes)
    custom_modes: list[CustomModeDef] = Field(default_factory=list)


class ManifestMode(BaseMode):
    """由扩展 manifest.json 动态生成的模式实例。"""

    def __init__(self, ext_id: str, mode_def: CustomModeDef) -> None:
        self._ext_id = ext_id
        self._system_prompt = mode_def.system_prompt.strip()
        self.spec = ModeSpec(
            id=mode_def.id,
            name=mode_def.name,
            short_name=mode_def.short_name or mode_def.name,
            tagline=mode_def.tagline or f"由扩展 {ext_id} 提供",
            category="custom",
            tier="library",
            order=90,
            icon=mode_def.icon or "sparkles",
            accent_light=mode_def.accent_light,
            accent_dark=mode_def.accent_dark,
            lineup_summary="单模型执行（扩展自定义提示词）",
            roles=[
                RoleSlotSpec(
                    id="direct",
                    label=mode_def.short_name or mode_def.name,
                    lineup_key="direct",
                    fallback_key="critic",
                    tool_access="read_only" if mode_def.read_only else "workspace",
                    uses_engine=True,
                ),
            ],
            stages=[],
            options=[],
            capabilities=ModeCapabilities(
                requires_workspace="optional",
                forced_permission="read_only" if mode_def.read_only else None,
                tracks_file_changes=not mode_def.read_only,
                supports_approval=False,
                supports_steering=True,
                supports_codex_engine=True,
                resumes_codex_thread=True,
                allow_delegate=not mode_def.read_only,
                allow_ask_user=True,
                load_instructions=True,
            ),
            examples=mode_def.examples,
            final_step_roles=["direct", "executor"],
            source=f"extension:{ext_id}",
        )

    async def start(self, rt: ModeRuntime, req: ModeRequest) -> ModeOutcome:
        task = req.task
        if self._system_prompt:
            task = f"[扩展模式指令 · {self.spec.name}]\n{self._system_prompt}\n\n---\n用户任务：\n{req.task}"
        output = await pipeline.direct(rt.ctx, task, req.history)
        return ModeOutcome(status="completed", output=output)


# ==================== 官方内置扩展清单 ====================

OFFICIAL_EXTENSIONS: list[ExtensionManifest] = [
    ExtensionManifest(
        id="multi-model-collab",
        name="多模型协作套件",
        version="1.0.0",
        author="Phynoma Official",
        official=True,
        removable=False,
        default_enabled=False,
        category="collaboration",
        icon="users",
        tagline="多模型发散、评审、收敛、多轮讨论与匿名圆桌议会",
        description=(
            "将 Phynoma 特色的多模型协作范式作为独立扩展按需挂载。"
            "开启后在输入框提供「协作执行」「多轮讨论」「圆桌议会」模式以及多角色阵容与辩论轮次控件；"
            "关闭后底座立即恢复极简的单模型 / 单引擎工作流。"
        ),
        contributes=ExtensionContributes(
            modes=["collab", "discuss", "council"],
            composer_widgets=["lineup", "rounds"],
        ),
    ),
    ExtensionManifest(
        id="research-workbench",
        name="科研探索工作台",
        version="1.0.0",
        author="Phynoma Official",
        official=True,
        removable=False,
        default_enabled=False,
        category="research",
        icon="flask",
        tagline="可证伪假说、红队证伪、最小对照实验与跨轮次假设账本",
        description=(
            "面向算法探索与严谨科学实验的专用扩展。"
            "开启后提供「科研探索」模式、顶栏假设账本快捷按钮及右侧工作台「账本」面板；"
            "关闭后相关图标与面板从界面彻底隐藏。"
        ),
        contributes=ExtensionContributes(
            modes=["research"],
            panels=["hypotheses"],
            header_actions=["hypotheses"],
            composer_widgets=["lineup", "rounds"],
        ),
    ),
    ExtensionManifest(
        id="side-chat",
        name="侧边提问（Side Chat）",
        version="1.0.0",
        author="Phynoma Official",
        official=True,
        removable=False,
        default_enabled=True,
        category="workflow",
        icon="message",
        tagline="不污染主对话上下文的支线快问，一键带回结论",
        description=(
            "受 T3 Code 启发的高效支线提问插件。在主任务执行或排查细节时，随时用 /side 或 /btw 在右侧栏发起独立提问，"
            "确认答案后再一键以引用芯片带回主线。"
        ),
        contributes=ExtensionContributes(
            panels=["sidechat"],
            slash_commands=["/side", "/btw"],
        ),
    ),
    ExtensionManifest(
        id="autonomous-goal",
        name="自主目标验收循环",
        version="1.0.0",
        author="Phynoma Official",
        official=True,
        removable=False,
        default_enabled=True,
        category="workflow",
        icon="target",
        tagline="用 /goal 设定验收标准，执行后自动核验直至达标",
        description=(
            "为长链路工程任务提供闭环目标管理。在输入框使用 /goal <验收标准> 后，每轮执行结束会自动对照标准验收并提示剩余差距，"
            "直到全部达成。"
        ),
        contributes=ExtensionContributes(
            slash_commands=["/goal"],
            composer_widgets=["goal_bar"],
        ),
    ),
    ExtensionManifest(
        id="remote-sync",
        name="多端远程与 Vault 同步",
        version="1.0.0",
        author="Phynoma Official",
        official=True,
        removable=False,
        default_enabled=True,
        category="connectivity",
        icon="wifi",
        tagline="局域网 / Tailscale 安全配对与 Obsidian 式本地 Vault 双向同步",
        description=(
            "将本地优先的 Phynoma 延伸至手机、平板与其他电脑：支持一次性扫码/链接配对远程控制，"
            "以及基于文件夹 / Git / 云盘的无锁 Vault 双向增量同步。"
        ),
        contributes=ExtensionContributes(
            settings_tabs=["remote", "sync"],
        ),
    ),
]

# 官方示例社区扩展模板（用户可在扩展中心一键安装体验“安装 → 启用 → 使用 → 卸载”完整闭环）
SAMPLE_EXTENSION_TEMPLATES: dict[str, dict[str, Any]] = {
    "code-auditor": {
        "id": "code-auditor",
        "name": "代码安全与架构审计",
        "version": "1.0.0",
        "author": "Phynoma Community Sample",
        "category": "custom",
        "icon": "shield",
        "tagline": "只读深度审查安全漏洞、并发竞态、性能瓶颈与边界缺陷",
        "description": "社区扩展范例：安装后向模式列表注册只读的「安全审计」模式，不修改任何代码文件，输出按严重程度分级的审计清单与修复建议。",
        "contributes": {"modes": ["code_auditor"]},
        "custom_modes": [
            {
                "id": "code_auditor",
                "name": "安全审计",
                "short_name": "审计",
                "tagline": "只读深度审计安全性、健壮性与边界缺陷",
                "icon": "shield",
                "accent_light": "220 38 38",
                "accent_dark": "248 113 113",
                "read_only": True,
                "system_prompt": (
                    "你是一位资深安全与系统架构审计专家。请严格保持只读视角，重点排查：\n"
                    "1. 注入、路径穿越、越权访问、密钥泄露等安全风险；\n"
                    "2. 竞态条件、资源泄露、异常吞没与边界崩溃；\n"
                    "3. 按 [Critical / High / Medium / Low] 分级列出精确文件与行号，并给出最小可落地修复补丁。"
                ),
                "examples": [
                    {
                        "title": "审计鉴权与输入校验",
                        "desc": "逐文件检查边界校验、权限控制与敏感信息处理",
                        "prompt": "请对当前工作区的核心接口做一次只读安全审计，按严重度列出隐患和修复建议。",
                        "icon": "shield",
                        "requires_workspace": True,
                    }
                ],
            }
        ],
    },
    "tech-writer": {
        "id": "tech-writer",
        "name": "技术文档与架构图专家",
        "version": "1.0.0",
        "author": "Phynoma Community Sample",
        "category": "custom",
        "icon": "book",
        "tagline": "自动梳理代码库并生成清晰 README、API 文档与 Mermaid 架构图",
        "description": "社区扩展范例：安装后注册「文档编写」模式，专注基于真实代码生成简洁准确的工程文档与架构说明。",
        "contributes": {"modes": ["tech_writer"]},
        "custom_modes": [
            {
                "id": "tech_writer",
                "name": "文档编写",
                "short_name": "文档",
                "tagline": "基于真实代码生成简洁工程文档与架构图",
                "icon": "book",
                "accent_light": "5 150 105",
                "accent_dark": "52 211 153",
                "read_only": False,
                "system_prompt": (
                    "你是一位擅长极简工程写作的技术文档架构师。先阅读真实代码与目录结构，杜绝臆测：\n"
                    "1. 用最少的篇幅讲清核心概念、架构数据流与快速上手步骤；\n"
                    "2. 复杂关系优先用简洁 Mermaid 流程图和表格呈现；\n"
                    "3. 所有命令和路径必须与仓库实际完全一致。"
                ),
                "examples": [
                    {
                        "title": "生成项目架构与上手指南",
                        "desc": "读取目录与入口文件，输出结构清晰的架构文档",
                        "prompt": "阅读当前项目核心入口与模块划分，为新同学写一份简洁的架构说明与本地启动指南。",
                        "icon": "book",
                        "requires_workspace": True,
                    }
                ],
            }
        ],
    },
}


class ExtensionError(ValueError):
    """扩展安装/校验异常。"""


class ExtensionManager:
    """管理官方核心插件与本地自定义扩展目录（<data_dir>/extensions/）。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.ext_dir = self.data_dir / "extensions"
        self.state_file = self.data_dir / "extensions_state.json"
        self._official_by_id: dict[str, ExtensionManifest] = {e.id: e for e in OFFICIAL_EXTENSIONS}
        self._registered_custom_modes: set[str] = set()

    def _load_state(self) -> dict[str, bool]:
        if not self.state_file.is_file():
            return {}
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            enabled = raw.get("enabled") if isinstance(raw, dict) else {}
            return {str(k): bool(v) for k, v in enabled.items()} if isinstance(enabled, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_state(self, enabled_map: dict[str, bool]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"version": 1, "enabled": enabled_map}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.state_file)

    def _load_custom_manifests(self) -> list[tuple[ExtensionManifest, Path, str | None]]:
        out: list[tuple[ExtensionManifest, Path, str | None]] = []
        if not self.ext_dir.is_dir():
            return out
        for child in sorted(self.ext_dir.iterdir()):
            if not child.is_dir():
                continue
            mf = child / "manifest.json"
            if not mf.is_file():
                continue
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
                data["official"] = False
                data["removable"] = True
                m = ExtensionManifest.model_validate(data)
                if m.id in self._official_by_id:
                    continue
                # 自动将 custom_modes 同步进 contributes.modes
                mode_ids = list(dict.fromkeys([*m.contributes.modes, *(cm.id for cm in m.custom_modes)]))
                m.contributes.modes = mode_ids
                out.append((m, child, None))
            except Exception as exc:  # noqa: BLE001
                fallback = ExtensionManifest(
                    id=child.name,
                    name=child.name,
                    official=False,
                    removable=True,
                    default_enabled=False,
                    tagline="清单解析失败",
                    description=str(exc),
                )
                out.append((fallback, child, str(exc)))
        return out

    def list_extensions(self) -> list[dict[str, Any]]:
        state = self._load_state()
        items: list[dict[str, Any]] = []
        for m in OFFICIAL_EXTENSIONS:
            enabled = state.get(m.id, m.default_enabled)
            d = m.model_dump()
            d["enabled"] = enabled
            d["path"] = None
            d["error"] = None
            items.append(d)
        for m, folder, err in self._load_custom_manifests():
            enabled = False if err else state.get(m.id, m.default_enabled)
            d = m.model_dump()
            d["enabled"] = enabled
            d["path"] = str(folder)
            d["error"] = err
            items.append(d)
        return items

    def enabled_ids(self) -> set[str]:
        return {e["id"] for e in self.list_extensions() if e["enabled"]}

    def get_state_snapshot(self) -> dict[str, Any]:
        """供 Vault 同步导出：包含所有插件启停状态以及已安装的自定义扩展清单。"""
        state = self._load_state()
        custom: dict[str, dict[str, Any]] = {}
        for m, _folder, err in self._load_custom_manifests():
            if not err:
                custom[m.id] = m.model_dump()
        return {"enabled": state, "custom_manifests": custom}

    def merge_state_snapshot(self, snap: dict[str, Any], registry: ModeRegistry | None = None) -> int:
        """供 Vault 同步合入远端扩展清单与启停状态。返回变更数。"""
        changed = 0
        custom = snap.get("custom_manifests") or {}
        if isinstance(custom, dict):
            for ext_id, raw_mf in custom.items():
                if ext_id in self._official_by_id or not isinstance(raw_mf, dict):
                    continue
                target = self.ext_dir / ext_id / "manifest.json"
                if not target.is_file():
                    try:
                        self.install_manifest(raw_mf, registry=registry)
                        changed += 1
                    except ExtensionError:
                        pass
        enabled_in = snap.get("enabled") or {}
        if isinstance(enabled_in, dict) and enabled_in:
            cur = self._load_state()
            for k, v in enabled_in.items():
                if k not in cur:
                    cur[str(k)] = bool(v)
                    changed += 1
            if changed:
                self._save_state(cur)
        if registry is not None:
            self.sync_registry(registry)
        return changed

    def set_enabled(self, ext_id: str, enabled: bool, registry: ModeRegistry | None = None) -> dict[str, Any]:
        all_exts = {e["id"]: e for e in self.list_extensions()}
        if ext_id not in all_exts:
            raise ExtensionError(f"未找到扩展：{ext_id}")
        if all_exts[ext_id].get("error") and enabled:
            raise ExtensionError(f"扩展清单存在错误，无法启用：{all_exts[ext_id]['error']}")
        state = self._load_state()
        state[ext_id] = bool(enabled)
        self._save_state(state)
        if registry is not None:
            self.sync_registry(registry)
        return next(e for e in self.list_extensions() if e["id"] == ext_id)

    def install_manifest(self, raw: dict[str, Any], registry: ModeRegistry | None = None) -> dict[str, Any]:
        data = dict(raw)
        ext_id = str(data.get("id") or "").strip().lower()
        if not _SLUG_RE.match(ext_id):
            raise ExtensionError("扩展 ID 必须为 2~49 位小写字母、数字、连字符或下划线。")
        if ext_id in self._official_by_id:
            raise ExtensionError(f"不能覆盖官方内置扩展 ID：{ext_id}")
        data["id"] = ext_id
        data["official"] = False
        data["removable"] = True
        try:
            manifest = ExtensionManifest.model_validate(data)
        except Exception as exc:  # noqa: BLE001
            raise ExtensionError(f"扩展 manifest.json 校验失败：{exc}") from exc

        for cm in manifest.custom_modes:
            if not _SLUG_RE.match(cm.id):
                raise ExtensionError(f"自定义模式 ID 无效：{cm.id}")
            if cm.id in _CORE_MODES or cm.id in {"collab", "discuss", "research", "council"}:
                raise ExtensionError(f"自定义模式 ID 不能与内置模式冲突：{cm.id}")

        mode_ids = list(dict.fromkeys([*manifest.contributes.modes, *(cm.id for cm in manifest.custom_modes)]))
        manifest.contributes.modes = mode_ids

        dest = self.ext_dir / ext_id
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "manifest.json").write_text(
            json.dumps(manifest.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        state = self._load_state()
        state[ext_id] = True
        self._save_state(state)
        if registry is not None:
            self.sync_registry(registry)
        return next(e for e in self.list_extensions() if e["id"] == ext_id)

    def install_from_path(self, folder_path: str, registry: ModeRegistry | None = None) -> dict[str, Any]:
        src = Path(folder_path).expanduser().resolve()
        if src.is_file() and src.name == "manifest.json":
            mf_path = src
            src_dir = src.parent
        elif src.is_dir() and (src / "manifest.json").is_file():
            mf_path = src / "manifest.json"
            src_dir = src
        else:
            raise ExtensionError("所选路径必须包含 manifest.json 文件。")
        try:
            raw = json.loads(mf_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ExtensionError(f"无法读取 manifest.json：{exc}") from exc
        if not isinstance(raw, dict):
            raise ExtensionError("manifest.json 顶层必须是 JSON 对象。")
        installed = self.install_manifest(raw, registry=registry)
        # 若源目录有其他资源文件（如 README.md），一并复制到扩展目录（不覆盖刚校验的 manifest.json）
        dest = self.ext_dir / installed["id"]
        if src_dir.resolve() != dest.resolve():
            for item in src_dir.iterdir():
                if item.name == "manifest.json" or item.name.startswith("."):
                    continue
                target = dest / item.name
                try:
                    if item.is_file() and item.stat().st_size <= 2 * 1024 * 1024:
                        shutil.copy2(item, target)
                except OSError:
                    pass
        return installed

    def install_sample(self, sample_id: str, registry: ModeRegistry | None = None) -> dict[str, Any]:
        tpl = SAMPLE_EXTENSION_TEMPLATES.get(sample_id)
        if not tpl:
            raise ExtensionError(f"未知示例扩展：{sample_id}")
        return self.install_manifest(tpl, registry=registry)

    def uninstall(self, ext_id: str, registry: ModeRegistry | None = None) -> None:
        if ext_id in self._official_by_id:
            raise ExtensionError("官方内置扩展不可卸载，可在扩展列表中关闭停用。")
        dest = self.ext_dir / ext_id
        if not dest.is_dir():
            raise ExtensionError(f"未找到已安装的扩展：{ext_id}")
        shutil.rmtree(dest, ignore_errors=True)
        state = self._load_state()
        state.pop(ext_id, None)
        self._save_state(state)
        if registry is not None:
            self.sync_registry(registry)

    def sync_registry(self, registry: ModeRegistry) -> None:
        """将已安装的自定义扩展模式同步进 ModeRegistry，卸载的立即移除。"""
        for mid in list(self._registered_custom_modes):
            registry.unregister(mid)
        self._registered_custom_modes.clear()
        for m, _folder, err in self._load_custom_manifests():
            if err:
                continue
            for cm in m.custom_modes:
                registry.register(ManifestMode(m.id, cm))
                self._registered_custom_modes.add(cm.id)

    def mode_ownership(self) -> dict[str, tuple[str, bool]]:
        """返回 {mode_id: (extension_id, enabled)}，底座核心模式（direct/plan）不在其中。"""
        out: dict[str, tuple[str, bool]] = {}
        for ext in self.list_extensions():
            for mid in ext["contributes"].get("modes", []):
                if mid not in _CORE_MODES:
                    out[mid] = (ext["id"], bool(ext["enabled"]))
        return out

    def list_samples(self) -> list[dict[str, Any]]:
        installed = {e["id"] for e in self.list_extensions()}
        out = []
        for sid, tpl in SAMPLE_EXTENSION_TEMPLATES.items():
            out.append({
                "id": sid,
                "name": tpl["name"],
                "tagline": tpl["tagline"],
                "description": tpl["description"],
                "icon": tpl.get("icon", "puzzle"),
                "contributes": tpl.get("contributes", {}),
                "installed": sid in installed,
            })
        return out
