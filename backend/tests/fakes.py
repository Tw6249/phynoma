"""不联网的假网关：按角色（由系统提示识别）返回预设结果，并记录每次调用的消息。"""
from __future__ import annotations

import asyncio
from typing import Any

from studio.core.contracts import ExecutionSpec, Verdict, Verification
from studio.core.gateway import CallResult, Usage


def role_of(messages: list[dict]) -> str:
    s = messages[0]["content"]
    for key, role in (("「发散者」", "explorer"), ("「评审者」", "critic"), ("「收敛者」", "converger"),
                      ("「执行者」", "executor"), ("验收员", "verifier")):
        if key in s:
            return role
    return "direct"


SPEC = ExecutionSpec(goal="写一首诗", deliverable_format="Markdown", context="", steps=["写四行"],
                     constraints=["中文"], acceptance_criteria=["四行"], unresolved_risks=[])


class FakeGateway:
    root = "http://fake"
    key = "magpie-test"

    def __init__(self, scores: list[int] | None = None, blocking: bool = False, verify_fail_first: bool = False,
                 spec: ExecutionSpec | None = None, delay: float = 0.0, cost_per_call: float = 0.001):
        self.scores = list(scores or [8])
        self.blocking = blocking
        self.verify_fail_first = verify_fail_first
        self.spec = spec or SPEC
        self.delay = delay
        self.cost_per_call = cost_per_call
        self.calls: list[tuple[str, list[dict]]] = []
        self._verifies = 0

    async def route(self, session: str, after: int | None = None, wait: float | None = None) -> dict | None:
        if wait:
            await asyncio.sleep(3600)       # 观察者会在步骤结束时被取消
        return {"route": None, "seq": 0}

    async def cost(self, model_id: str, usage: Usage) -> float | None:
        return self.cost_per_call

    async def stream(self, model: str, messages: list[dict], **kw: Any):
        role = role_of(messages)
        self.calls.append((role, messages))
        text = {"explorer": "方案草稿：写一首四行诗。", "executor": "床前明月光\n疑是地上霜\n举头望明月\n低头思故乡"}.get(
            role, "你好")
        for ch in [text[:5], text[5:]]:
            if self.delay:
                await asyncio.sleep(self.delay)
            yield "delta", ch
        yield "result", CallResult(content=text, usage=Usage(prompt=100, completion=50), model=model)

    async def structured(self, model: str, messages: list[dict], schema, **kw: Any):
        role = role_of(messages)
        self.calls.append((role, messages))
        if self.delay:
            await asyncio.sleep(self.delay)
        if schema is Verdict:
            score = self.scores.pop(0) if len(self.scores) > 1 else self.scores[0]
            issues = [{"severity": "blocking", "problem": "缺少韵脚", "fix_hint": "押韵"}] if self.blocking else []
            obj: Any = Verdict(score=score, issues=issues, strengths=["简洁"])
        elif schema is ExecutionSpec:
            obj = self.spec.model_copy(deep=True)
        elif schema is Verification:
            self._verifies += 1
            met = not (self.verify_fail_first and self._verifies == 1)
            obj = Verification(checks=[{"criterion": "四行", "met": met, "note": "" if met else "只有三行"}])
        else:
            raise AssertionError(schema)
        return obj, CallResult(content="{}", usage=Usage(prompt=200, completion=80), model=model)

    def roles_called(self) -> list[str]:
        return [r for r, _ in self.calls]
