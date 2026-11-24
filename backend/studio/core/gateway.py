"""Magpie 网关客户端。所有与 Magpie 的交互都收在这个文件里。

- 发现：只读 ~/.config/magpie/settings.json 的 port（默认 3425），/api/hello 探活
- 目录：/v1/models（含 pricing / context / reasoning_levels / modalities）
- 调用：/v1/chat/completions，流式与结构化（strict → json_object → 提示词内嵌 三级降级）
- 观测：/v1/magpie/route（X-Magpie-Session）与 /v1/magpie/quotas
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
from pydantic import BaseModel, ValidationError

APP_ID = "multiagent-studio"
APP_KEY = f"magpie-{APP_ID}"
USER_AGENT = f"{APP_ID}/0.1"


class GatewayError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class StructuredOutputError(GatewayError):
    pass


# 上游临时故障（限流、5xx、断线、中转站转发失败）重试两次
RETRIES = 2
BACKOFF = (1.5, 4.0)
TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}


def _transient(e: Exception) -> bool:
    if isinstance(e, httpx.TransportError):
        return True
    return isinstance(e, GatewayError) and e.status in TRANSIENT_STATUS


def _as_gateway_error(e: Exception) -> GatewayError:
    return e if isinstance(e, GatewayError) else GatewayError(f"{type(e).__name__}: {e}")


PLUGIN_CONFIG = Path.home() / ".multiagent-studio" / "magpie.json"


def plugin_config() -> dict | None:
    """Agent 插件（magpie-plugin/studio.agent.js）连接后由 Magpie 写入、断开时由 Magpie 还原的配置。"""
    try:
        cfg = json.loads(PLUGIN_CONFIG.read_text(encoding="utf-8"))
        return cfg if (cfg.get("gateway") or {}).get("root_url") else None
    except (OSError, ValueError):
        return None


GATEWAY_KEY_FILE = Path.home() / ".multiagent-studio" / "gateway_key"


def discover_key(plugin: dict | None) -> tuple[str, str]:
    """网关 Key：STUDIO_GATEWAY_KEY → 带预算上限的网关 Key 文件 → 插件写入的 Key → magpie-<app-id>。
    本机网关接受任意 Key；用带上限的网关 Key 时，Magpie 会在应用层预算之外再加一道每周美元上限。"""
    if k := os.getenv("STUDIO_GATEWAY_KEY"):
        return k.strip(), "env"
    try:
        if k := GATEWAY_KEY_FILE.read_text(encoding="utf-8").strip():
            return k, "gateway-key"
    except OSError:
        pass
    if k := ((plugin or {}).get("gateway") or {}).get("api_key"):
        return k, "plugin"
    return APP_KEY, "app-id"


def discover_root() -> str:
    """找到网关地址：MAGPIE_URL 环境变量 → Agent 插件配置 → magpie settings.json 的 port → 3425。"""
    if url := os.getenv("MAGPIE_URL"):
        return url.rstrip("/")
    if cfg := plugin_config():
        return cfg["gateway"]["root_url"].rstrip("/")
    port = 3425
    cfg_dir = Path(os.environ["XDG_CONFIG_HOME"]) / "magpie" if os.getenv("XDG_CONFIG_HOME") \
        else Path.home() / ".config" / "magpie"
    try:
        port = int(json.loads((cfg_dir / "settings.json").read_text(encoding="utf-8")).get("port") or port)
    except (OSError, ValueError, TypeError):
        pass
    return f"http://127.0.0.1:{port}"


@dataclass
class Usage:
    prompt: int = 0
    completion: int = 0
    cached: int = 0

    @property
    def total(self) -> int:
        return self.prompt + self.completion

    @classmethod
    def parse(cls, u: dict | None) -> "Usage":
        if not u:
            return cls()
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0
        return cls(prompt=int(u.get("prompt_tokens") or 0), completion=int(u.get("completion_tokens") or 0),
                   cached=int(cached))

    def as_dict(self) -> dict:
        return {"prompt": self.prompt, "completion": self.completion, "cached": self.cached}


@dataclass
class CallResult:
    content: str = ""
    usage: Usage = field(default_factory=Usage)
    model: str = ""                     # 响应里报告的 model（路由组时是组名）
    tool_calls: list[dict] = field(default_factory=list)
    finish_reason: str | None = None


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    # 有些模型把推理标签混在正文里
    if "</think>" in t:
        t = t.split("</think>", 1)[1]
    return t.strip()


def _schema_for(model_cls: type[BaseModel]) -> dict:
    """生成 OpenAI strict 模式可接受的 JSON Schema（所有字段 required，禁止额外字段）。"""
    schema = model_cls.model_json_schema()

    def fix(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"].keys())
                node["additionalProperties"] = False
            for k in ("title", "default"):
                node.pop(k, None)
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(schema)
    return schema


class MagpieGateway:
    STRUCT_LEVELS = ("strict", "json_object", "prompt")

    def __init__(self, root: str | None = None, timeout: float = 600,
                 transport: httpx.AsyncBaseTransport | None = None, key: str | None = None):
        self.root = (root or discover_root()).rstrip("/")
        self.v1 = f"{self.root}/v1"
        override = key
        plugin = plugin_config() if root is None else None
        self.plugin_connected = plugin is not None
        key, self.key_source = APP_KEY, "app-id"
        if root is None:
            key, self.key_source = discover_key(plugin)
        if override:
            key, self.key_source = override, "override"
        self.key = key
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=5), transport=transport,
            headers={"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT},
        )
        self._models: list[dict] = []
        self._models_at = 0.0
        self._struct_level: dict[str, int] = {}    # model -> 已知可用的最高降级等级
        self._no_temperature: set[str] = set()     # 拒绝 temperature 的模型

    async def aclose(self) -> None:
        await self.http.aclose()

    # ---------- 发现与目录 ----------

    async def hello(self) -> dict | None:
        try:
            r = await self.http.get(f"{self.root}/api/hello", timeout=3)
            data = r.json()
            return data if data.get("name") == "magpie" else None
        except (httpx.HTTPError, ValueError):
            return None

    async def models(self, refresh: bool = False) -> list[dict]:
        if refresh or not self._models or time.time() - self._models_at > 60:
            r = await self.http.get(f"{self.v1}/models", timeout=10)
            r.raise_for_status()
            self._models = r.json().get("data", [])
            self._models_at = time.time()
        return self._models

    async def model_info(self, model_id: str) -> dict | None:
        for m in await self.models():
            if m.get("id") == model_id:
                return m
        return None

    async def context_window(self, model_id: str) -> int | None:
        """从模型目录查询上下文窗口大小（tokens），未知时返回 None。"""
        try:
            info = await self.model_info(model_id)
        except Exception:
            return None
        if not info:
            return None
        val = info.get("context_length") or info.get("context") or (info.get("limits") or {}).get("context")
        try:
            return int(val) if val else None
        except (TypeError, ValueError):
            return None

    async def cost(self, model_id: str, usage: Usage) -> float | None:
        """按目录价格估算美元成本；未知价格返回 None。"""
        info = await self.model_info(model_id)
        p = (info or {}).get("pricing")
        if not p:
            return None
        prompt = float(p.get("prompt") or 0)
        cache_read = float(p.get("input_cache_read") or prompt)
        completion = float(p.get("completion") or 0)
        uncached = max(usage.prompt - usage.cached, 0)
        return uncached * prompt + usage.cached * cache_read + usage.completion * completion

    async def limit(self) -> dict | None:
        """当前 Key 的预算上限与已用额度（只有带上限的网关 Key 才有）。"""
        try:
            r = await self.http.get(f"{self.v1}/magpie/limit", timeout=5)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def quotas(self) -> dict:
        r = await self.http.get(f"{self.v1}/magpie/quotas", timeout=15)
        r.raise_for_status()
        return r.json()

    async def route(self, session: str, after: int | None = None, wait: float | None = None) -> dict | None:
        params: dict[str, Any] = {"session": session}
        if after is not None:
            params["after"] = after
        if wait is not None:
            params["wait"] = int(wait)
        try:
            r = await self.http.get(f"{self.v1}/magpie/route", params=params,
                                    timeout=(wait or 0) + 10)
            if r.status_code != 200:
                return None
            return r.json()
        except (httpx.HTTPError, ValueError):
            return None

    # ---------- 调用 ----------

    def _body(self, model: str, messages: list[dict], *, effort: str | None, temperature: float | None,
              max_tokens: int | None, extra: dict | None) -> dict:
        body: dict[str, Any] = {"model": model, "messages": messages}
        if effort:
            body["reasoning_effort"] = effort
        if temperature is not None and model not in self._no_temperature:
            body["temperature"] = temperature
        if max_tokens:
            body["max_tokens"] = max_tokens
        if extra:
            body.update(extra)
        return body

    def _headers(self, session: str | None) -> dict:
        return {"X-Magpie-Session": session} if session else {}

    async def _post_json(self, body: dict, session: str | None) -> dict:
        for attempt in range(RETRIES + 1):
            try:
                r = await self.http.post(f"{self.v1}/chat/completions", json=body, headers=self._headers(session))
                if r.status_code >= 400 and "temperature" in body and "temperature" in r.text.lower():
                    self._no_temperature.add(body["model"])
                    body = {k: v for k, v in body.items() if k != "temperature"}
                    r = await self.http.post(f"{self.v1}/chat/completions", json=body,
                                             headers=self._headers(session))
                if r.status_code >= 400:
                    raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
                return r.json()
            except (GatewayError, httpx.TransportError) as e:
                if not _transient(e) or attempt >= RETRIES:
                    raise _as_gateway_error(e)
                await asyncio.sleep(BACKOFF[attempt])
        raise AssertionError("unreachable")

    async def complete(self, model: str, messages: list[dict], *, session: str | None = None,
                       effort: str | None = None, temperature: float | None = None,
                       max_tokens: int | None = None, extra: dict | None = None) -> CallResult:
        data = await self._post_json(self._body(model, messages, effort=effort, temperature=temperature,
                                                max_tokens=max_tokens, extra=extra), session)
        ch = (data.get("choices") or [{}])[0]
        msg = ch.get("message") or {}
        return CallResult(content=msg.get("content") or "", usage=Usage.parse(data.get("usage")),
                          model=data.get("model", model), tool_calls=msg.get("tool_calls") or [],
                          finish_reason=ch.get("finish_reason"))

    async def stream(self, model: str, messages: list[dict], *, session: str | None = None,
                     effort: str | None = None, temperature: float | None = None,
                     max_tokens: int | None = None, tools: list[dict] | None = None,
                     tool_choice: str | None = None) -> AsyncIterator[tuple[str, Any]]:
        """产出 ("delta", str) / ("reasoning", str) / ("result", CallResult)。"""
        extra: dict[str, Any] = {"stream": True, "stream_options": {"include_usage": True}}
        if tools:
            extra["tools"] = tools
            if tool_choice:
                extra["tool_choice"] = tool_choice
        body = self._body(model, messages, effort=effort, temperature=temperature,
                          max_tokens=max_tokens, extra=extra)
        attempt, temp_dropped = 0, False
        while True:
            emitted = False        # 已经把正文流给调用方之后出错就不能重试（否则会重复输出）
            try:
                async for item in self._stream_once(body, session, model):
                    if item[0] == "retry_without_temperature":
                        if temp_dropped:
                            raise GatewayError(item[1], 400)
                        temp_dropped = True
                        self._no_temperature.add(model)
                        body = {k: v for k, v in body.items() if k != "temperature"}
                        break
                    if item[0] == "delta":
                        emitted = True
                    yield item
                    if item[0] == "result":
                        return
            except (GatewayError, httpx.TransportError) as e:
                if emitted or not _transient(e) or attempt >= RETRIES:
                    raise _as_gateway_error(e)
                await asyncio.sleep(BACKOFF[attempt])
                attempt += 1

    async def _stream_once(self, body: dict, session: str | None, model: str) -> AsyncIterator[tuple[str, Any]]:
        async with self.http.stream("POST", f"{self.v1}/chat/completions", json=body,
                                    headers=self._headers(session)) as r:
            if r.status_code >= 400:
                text = (await r.aread()).decode("utf-8", "replace")
                if "temperature" in body and "temperature" in text.lower():
                    yield "retry_without_temperature", f"HTTP {r.status_code}: {text[:500]}"
                    return
                raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)
            result = CallResult(model=model)
            parts: list[str] = []
            calls: dict[int, dict] = {}
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except ValueError:
                    continue
                if chunk.get("error"):
                    # 例如中转站的「Unable to forward upstream stream」：按上游 5xx 处理，可重试
                    raise GatewayError(str(chunk["error"])[:500], 502)
                result.model = chunk.get("model") or result.model
                if chunk.get("usage"):
                    result.usage = Usage.parse(chunk["usage"])
                for ch in chunk.get("choices") or []:
                    delta = ch.get("delta") or {}
                    if ch.get("finish_reason"):
                        result.finish_reason = ch["finish_reason"]
                    if r_text := (delta.get("reasoning_content") or delta.get("reasoning")):
                        if isinstance(r_text, str):
                            yield "reasoning", r_text
                    if text := delta.get("content"):
                        parts.append(text)
                        yield "delta", text
                    for tc in delta.get("tool_calls") or []:
                        slot = calls.setdefault(tc.get("index", 0), {
                            "id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        slot["function"]["name"] += fn.get("name") or ""
                        slot["function"]["arguments"] += fn.get("arguments") or ""
            result.content = "".join(parts)
            result.tool_calls = [calls[i] for i in sorted(calls)]
            yield "result", result

    async def structured(self, model: str, messages: list[dict], schema: type[BaseModel], *,
                         session: str | None = None, effort: str | None = None,
                         ) -> tuple[BaseModel, CallResult]:
        """契约化调用。按模型记住可用的降级等级；校验失败时带错误重试一次。"""
        json_schema = _schema_for(schema)
        level = self._struct_level.get(model, 0)
        last_err: Exception | None = None
        total = Usage()
        while level < len(self.STRUCT_LEVELS):
            mode = self.STRUCT_LEVELS[level]
            msgs = [dict(m) for m in messages]
            extra: dict[str, Any] = {}
            if mode == "strict":
                extra["response_format"] = {"type": "json_schema", "json_schema": {
                    "name": schema.__name__, "strict": True, "schema": json_schema}}
            else:
                hint = ("\n\n只输出一个符合以下 JSON Schema 的 JSON 对象，不要 Markdown 代码块，不要任何解释：\n"
                        + json.dumps(json_schema, ensure_ascii=False))
                msgs[0] = {**msgs[0], "content": msgs[0]["content"] + hint}
                if mode == "json_object":
                    extra["response_format"] = {"type": "json_object"}
            for retry in range(2):
                try:
                    res = await self.complete(model, msgs, session=session, effort=effort, extra=extra)
                except GatewayError as e:
                    last_err = e
                    if e.status and 400 <= e.status < 500 and e.status != 429:
                        break                      # 该等级不被支持 → 降级
                    raise
                total.prompt += res.usage.prompt
                total.completion += res.usage.completion
                total.cached += res.usage.cached
                try:
                    obj = schema.model_validate_json(_strip_fences(res.content))
                    self._struct_level[model] = level
                    res.usage = total
                    return obj, res
                except ValidationError as e:
                    last_err = e
                    if retry == 0:
                        msgs = msgs + [
                            {"role": "assistant", "content": res.content},
                            {"role": "user", "content": f"上面的输出未通过校验：{str(e)[:800]}\n请修正后只输出合法 JSON。"},
                        ]
            level += 1
        raise StructuredOutputError(f"{model} 无法产出合法的 {schema.__name__}: {last_err}")
