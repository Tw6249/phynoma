"""模式注册表：集中管理所有内置与扩展模式。"""
from __future__ import annotations

from .base import BaseMode
from .collab import CollabMode
from .council import CouncilMode
from .direct import DirectMode
from .discuss import DiscussMode
from .plan import PlanMode
from .research import ResearchMode
from .spec import ModeSpec


class ModeRegistry:
    def __init__(self) -> None:
        self._modes: dict[str, BaseMode] = {}

    def register(self, mode: BaseMode) -> None:
        self._modes[mode.spec.id] = mode

    def unregister(self, mode_id: str) -> None:
        self._modes.pop(mode_id, None)

    def get(self, mode_id: str) -> BaseMode | None:
        return self._modes.get(mode_id)

    def require(self, mode_id: str) -> BaseMode:
        mode = self._modes.get(mode_id)
        if mode is None:
            known = ", ".join(self.ids())
            raise KeyError(f"未知模式 {mode_id!r}（已注册：{known}）")
        return mode

    def ids(self) -> list[str]:
        return [m.spec.id for m in self.list_modes()]

    def list_modes(self) -> list[BaseMode]:
        return sorted(self._modes.values(), key=lambda m: (0 if m.spec.tier == "primary" else 1, m.spec.order, m.spec.id))

    def list_specs(self) -> list[ModeSpec]:
        return [m.spec for m in self.list_modes()]


def default_registry() -> ModeRegistry:
    reg = ModeRegistry()
    for mode in (
        ResearchMode(),
        DiscussMode(),
        CollabMode(),
        PlanMode(),
        DirectMode(),
        CouncilMode(),
    ):
        reg.register(mode)
    return reg
