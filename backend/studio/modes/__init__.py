"""Phynoma 可插拔模式插件包。"""
from .base import ArtifactEnvelope, BaseMode, ModeOutcome, ModeRequest, ModeRuntime, RecordsHandle, ResumeRequest
from .registry import ModeRegistry, default_registry
from .spec import (
    ApprovalActionSpec,
    ModeCapabilities,
    ModeExampleSpec,
    ModeOptionSpec,
    ModeSpec,
    PanelSpec,
    RoleSlotSpec,
    StageSpec,
)

__all__ = [
    "ApprovalActionSpec",
    "ArtifactEnvelope",
    "BaseMode",
    "ModeCapabilities",
    "ModeExampleSpec",
    "ModeOptionSpec",
    "ModeOutcome",
    "ModeRegistry",
    "ModeRequest",
    "ModeRuntime",
    "ModeSpec",
    "PanelSpec",
    "RecordsHandle",
    "ResumeRequest",
    "RoleSlotSpec",
    "StageSpec",
    "default_registry",
]
