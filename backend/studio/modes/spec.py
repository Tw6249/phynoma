"""ModeSpec 声明式协议：后端单一真相源，经 /api/modes 下发给前端与 CLI。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..core.contracts import Permission, RoleConfig


class RoleSlotSpec(BaseModel):
    """声明模式使用的角色槽位；前端 RoleBar 直接按此渲染，不再按模式名硬编码。"""
    id: str
    label: str
    lineup_key: str
    fallback_key: str | None = None
    default: RoleConfig | None = None
    tool_access: Literal["none", "read_only", "workspace", "verify"] = "none"
    uses_engine: bool = False
    optional: bool = False
    description: str = ""


class ModeOptionSpec(BaseModel):
    """声明模式暴露给前端设置菜单的可调项。"""
    key: str                              # 顶层字段如 "max_rounds"，或 "mode_params.<name>"
    label: str
    kind: Literal["bool", "int", "float", "select", "string"]
    default: Any
    min: float | None = None
    max: float | None = None
    choices: list[dict[str, Any]] = Field(default_factory=list)
    help: str = ""


class ApprovalActionSpec(BaseModel):
    """审批闸门动作按钮。"""
    id: str
    label: str
    primary: bool = False
    requires_workspace: bool = False


class StageSpec(BaseModel):
    """过程进度条节点（用于 WorkLog 顶部步骤条）。"""
    role: str
    label: str


class PanelSpec(BaseModel):
    """该模式推荐关联的辅助侧栏面板。"""
    id: str
    label: str
    record_namespace: str | None = None


class ModeExampleSpec(BaseModel):
    """欢迎页示例卡片（可选）。"""
    title: str
    desc: str
    prompt: str
    icon: str = "sparkles"
    requires_workspace: bool | None = None  # None=通用；True=仅工作区；False=仅无工作区


class ModeCapabilities(BaseModel):
    """模式运行期能力声明，驱动 runs.py 权限、快照、审批与引擎行为。"""
    requires_workspace: Literal["no", "optional", "required"] = "optional"
    forced_permission: Permission | None = None
    tracks_file_changes: bool = True
    supports_approval: bool = False
    supports_steering: bool = True
    supports_codex_engine: bool = True
    resumes_codex_thread: bool = False
    supports_worktree_isolation: bool = False
    allow_delegate: bool = True
    allow_ask_user: bool = True
    load_instructions: bool = True
    long_running: bool = False


class ModeSpec(BaseModel):
    """一个可插拔模式的完整元数据。"""
    id: str
    name: str
    short_name: str
    tagline: str
    category: Literal["coding", "deliberation", "research", "audit", "custom"] = "coding"
    tier: Literal["primary", "library"] = "library"
    order: int = 100
    icon: str = "sparkles"
    accent_light: str | None = None      # RGB 三元组，如 "217 119 6"
    accent_dark: str | None = None       # RGB 三元组，如 "251 191 36"
    lineup_summary: str = ""
    roles: list[RoleSlotSpec] = Field(default_factory=list)
    stages: list[StageSpec] = Field(default_factory=list)
    options: list[ModeOptionSpec] = Field(default_factory=list)
    capabilities: ModeCapabilities = Field(default_factory=ModeCapabilities)
    artifact_kinds: list[str] = Field(default_factory=list)
    panels: list[PanelSpec] = Field(default_factory=list)
    final_step_roles: list[str] = Field(default_factory=lambda: ["executor", "direct"])
    default_overrides: dict[str, Any] = Field(default_factory=dict)
    examples: list[ModeExampleSpec] = Field(default_factory=list)
    source: Literal["builtin", "local_yaml", "local_py"] = "builtin"
