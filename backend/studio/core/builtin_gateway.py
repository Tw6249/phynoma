"""Studio 内置多协议网关：替代外部 Magpie 的核心路由、协议转换、容灾、预算与观测能力。

- 兼容 MagpieGateway 的全部异步方法签名（pipeline / runs / tools / server 无缝对接）
- 支持 builtin（内置直连，默认）与 external（外部 Magpie）两种模式一键切换
- 原生支持 4 种上游协议：OpenAI Chat Completions、OpenAI Responses API、Anthropic Messages、Google Gemini
- 支持路由组（group/<id>）、自动同名组（auto/<model>）、多 Key 轮换、失败冷却容灾与会话粘性
- 内置周期预算限制与用量落库，以及面向 Codex CLI 的 /v1/responses 与 /v1/chat/completions 本地代理
"""
from __future__ import annotations

import asyncio
import json
import random
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, AsyncIterator

import httpx
from pydantic import BaseModel, ValidationError

from ..store.db import Store
from .gateway import (
    APP_ID,
    CallResult,
    GatewayError,
    MagpieGateway,
    StructuredOutputError,
    USER_AGENT,
    Usage,
    _schema_for,
    _strip_fences,
)
from .gateway_config import (
    BudgetConfig,
    GatewayConfig,
    ProtocolName,
    ProviderConfig,
    RoutingGroup,
    budget_window,
    infer_model_meta,
)

if TYPE_CHECKING:
    from .plugin_host import PluginHostManager

SETTINGS_KEY = "gateway_config"
COOLDOWN_TRANSIENT_SEC = 30.0
COOLDOWN_AUTH_SEC = 120.0
FAILOVER_STATUS = {401, 402, 403, 408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}


@dataclass
class Candidate:
    provider: ProviderConfig
    model: str              # 上游请求时的模型名（含可能的 upstream_prefix）
    catalog_model: str      # 目录里的标准 ID：<provider_id>/<model_name>
    protocol: ProtocolName
    key_name: str
    api_key: str
    group_id: str | None = None
    effort_override: str | None = None


def _parse_data_url(url: str) -> tuple[str, str] | None:
    if not url.startswith("data:") or ";base64," not in url:
        return None
    head, b64 = url.split(";base64,", 1)
    media = head[5:] or "image/png"
    return media, b64


def _usage_from_responses(u: dict | None) -> Usage:
    if not u:
        return Usage()
    cached = (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(
        prompt=int(u.get("input_tokens") or u.get("prompt_tokens") or 0),
        completion=int(u.get("output_tokens") or u.get("completion_tokens") or 0),
        cached=int(cached),
    )


def _usage_from_anthropic(u: dict | None) -> Usage:
    if not u:
        return Usage()
    inp = int(u.get("input_tokens") or 0)
    cache_read = int(u.get("cache_read_input_tokens") or 0)
    cache_create = int(u.get("cache_creation_input_tokens") or 0)
    out = int(u.get("output_tokens") or 0)
    return Usage(prompt=inp + cache_read + cache_create, completion=out, cached=cache_read)


def _usage_from_gemini(u: dict | None) -> Usage:
    if not u:
        return Usage()
    return Usage(
        prompt=int(u.get("promptTokenCount") or 0),
        completion=int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0),
        cached=int(u.get("cachedContentTokenCount") or 0),
    )


# ---------- 协议请求构建器 ----------

def _build_responses_payload(
    model: str,
    messages: list[dict],
    *,
    stream: bool,
    effort: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra: dict | None = None,
) -> dict[str, Any]:
    instructions_parts: list[str] = []
    input_items: list[dict[str, Any]] = []

    for msg in messages:
        role = msg.get("role") or "user"
        content = msg.get("content")
        if role in ("system", "developer"):
            if isinstance(content, str) and content:
                instructions_parts.append(content)
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                        instructions_parts.append(str(part["text"]))
            continue

        if role == "tool":
            call_id = str(msg.get("tool_call_id") or f"call_{uuid.uuid4().hex[:8]}")
            output_text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            input_items.append({"type": "function_call_output", "call_id": call_id, "output": output_text})
            continue

        if role == "assistant":
            text_blocks: list[dict[str, Any]] = []
            if isinstance(content, str) and content:
                text_blocks.append({"type": "output_text", "text": content})
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                        text_blocks.append({"type": "output_text", "text": str(part["text"])})
            if text_blocks:
                input_items.append({"type": "message", "role": "assistant", "content": text_blocks})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                input_items.append({
                    "type": "function_call",
                    "call_id": str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                    "name": str(fn.get("name") or ""),
                    "arguments": str(fn.get("arguments") or "{}"),
                })
            continue

        # user
        parts: list[dict[str, Any]] = []
        if isinstance(content, str):
            parts.append({"type": "input_text", "text": content})
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = part.get("type")
                if ptype == "text":
                    parts.append({"type": "input_text", "text": str(part.get("text") or "")})
                elif ptype == "image_url":
                    img = part.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else str(img or "")
                    if url:
                        parts.append({"type": "input_image", "image_url": url})
        if parts:
            input_items.append({"type": "message", "role": "user", "content": parts})

    payload: dict[str, Any] = {"model": model, "input": input_items, "stream": stream}
    if instructions_parts:
        payload["instructions"] = "\n\n".join(instructions_parts)
    if effort:
        payload["reasoning"] = {"effort": effort}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens:
        payload["max_output_tokens"] = max_tokens

    if extra:
        tools = extra.get("tools")
        if tools:
            r_tools = []
            for t in tools:
                if t.get("type") == "function" and isinstance(t.get("function"), dict):
                    fn = t["function"]
                    r_tools.append({
                        "type": "function",
                        "name": fn.get("name"),
                        "description": fn.get("description") or "",
                        "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                    })
                else:
                    r_tools.append(t)
            payload["tools"] = r_tools
        if "tool_choice" in extra:
            payload["tool_choice"] = extra["tool_choice"]
        rf = extra.get("response_format")
        if isinstance(rf, dict):
            rtype = rf.get("type")
            if rtype == "json_schema" and isinstance(rf.get("json_schema"), dict):
                js = rf["json_schema"]
                payload["text"] = {
                    "format": {
                        "type": "json_schema",
                        "name": js.get("name") or "schema",
                        "strict": bool(js.get("strict", True)),
                        "schema": js.get("schema") or {},
                    }
                }
            elif rtype == "json_object":
                payload["text"] = {"format": {"type": "json_object"}}
    return payload


def _build_anthropic_payload(
    model: str,
    messages: list[dict],
    *,
    stream: bool,
    effort: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra: dict | None = None,
) -> dict[str, Any]:
    system_parts: list[str] = []
    conv: list[dict[str, Any]] = []

    def append_turn(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if conv and conv[-1]["role"] == role:
            conv[-1]["content"].extend(blocks)
        else:
            conv.append({"role": role, "content": blocks})

    for msg in messages:
        role = msg.get("role") or "user"
        content = msg.get("content")
        if role in ("system", "developer"):
            if isinstance(content, str) and content:
                system_parts.append(content)
            elif isinstance(content, list):
                for p in content:
                    if isinstance(p, dict) and p.get("type") == "text" and p.get("text"):
                        system_parts.append(str(p["text"]))
            continue

        if role == "tool":
            call_id = str(msg.get("tool_call_id") or f"call_{uuid.uuid4().hex[:8]}")
            out_str = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            append_turn("user", [{"type": "tool_result", "tool_use_id": call_id, "content": out_str}])
            continue

        if role == "assistant":
            blocks: list[dict[str, Any]] = []
            if isinstance(content, str) and content:
                blocks.append({"type": "text", "text": content})
            elif isinstance(content, list):
                for p in content:
                    if isinstance(p, dict) and p.get("type") == "text" and p.get("text"):
                        blocks.append({"type": "text", "text": str(p["text"])})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except ValueError:
                    parsed_args = {}
                blocks.append({
                    "type": "tool_use",
                    "id": str(tc.get("id") or f"toolu_{uuid.uuid4().hex[:8]}"),
                    "name": str(fn.get("name") or ""),
                    "input": parsed_args if isinstance(parsed_args, dict) else {},
                })
            append_turn("assistant", blocks)
            continue

        # user
        blocks = []
        if isinstance(content, str):
            blocks.append({"type": "text", "text": content})
        elif isinstance(content, list):
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    blocks.append({"type": "text", "text": str(p.get("text") or "")})
                elif p.get("type") == "image_url":
                    img = p.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else str(img or "")
                    parsed = _parse_data_url(url)
                    if parsed:
                        blocks.append({
                            "type": "image",
                            "source": {"type": "base64", "media_type": parsed[0], "data": parsed[1]},
                        })
                    elif url:
                        blocks.append({"type": "image", "source": {"type": "url", "url": url}})
        append_turn("user", blocks)

    if not conv:
        conv.append({"role": "user", "content": [{"type": "text", "text": ""}]})

    payload: dict[str, Any] = {
        "model": model,
        "messages": conv,
        "max_tokens": max_tokens or 8192,
        "stream": stream,
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if temperature is not None:
        payload["temperature"] = temperature
    if extra and extra.get("tools"):
        a_tools = []
        for t in extra["tools"]:
            if t.get("type") == "function" and isinstance(t.get("function"), dict):
                fn = t["function"]
                a_tools.append({
                    "name": fn.get("name"),
                    "description": fn.get("description") or "",
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                })
        if a_tools:
            payload["tools"] = a_tools
    return payload


def _build_gemini_payload(
    messages: list[dict],
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    extra: dict | None = None,
) -> dict[str, Any]:
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []
    call_id_to_name: dict[str, str] = {}

    def append_content(role: str, parts: list[dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    for msg in messages:
        role = msg.get("role") or "user"
        content = msg.get("content")
        if role in ("system", "developer"):
            if isinstance(content, str) and content:
                system_parts.append(content)
            continue
        if role == "tool":
            cid = str(msg.get("tool_call_id") or "")
            name = str(msg.get("name") or call_id_to_name.get(cid) or "tool")
            out_val = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            append_content("user", [{"functionResponse": {"name": name, "response": {"result": out_val}}}])
            continue
        if role == "assistant":
            parts: list[dict[str, Any]] = []
            if isinstance(content, str) and content:
                parts.append({"text": content})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "")
                cid = str(tc.get("id") or "")
                if cid and name:
                    call_id_to_name[cid] = name
                raw_args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except ValueError:
                    args = {}
                parts.append({"functionCall": {"name": name, "args": args if isinstance(args, dict) else {}}})
            append_content("model", parts)
            continue
        # user
        parts = []
        if isinstance(content, str):
            parts.append({"text": content})
        elif isinstance(content, list):
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    parts.append({"text": str(p.get("text") or "")})
                elif p.get("type") == "image_url":
                    img = p.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else str(img or "")
                    parsed = _parse_data_url(url)
                    if parsed:
                        parts.append({"inlineData": {"mimeType": parsed[0], "data": parsed[1]}})
        append_content("user", parts)

    payload: dict[str, Any] = {"contents": contents or [{"role": "user", "parts": [{"text": ""}]}]}
    if system_parts:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
    gen_cfg: dict[str, Any] = {}
    if temperature is not None:
        gen_cfg["temperature"] = temperature
    if max_tokens:
        gen_cfg["maxOutputTokens"] = max_tokens
    if extra:
        rf = extra.get("response_format")
        if isinstance(rf, dict) and rf.get("type") in ("json_object", "json_schema"):
            gen_cfg["responseMimeType"] = "application/json"
        if extra.get("tools"):
            decls = []
            for t in extra["tools"]:
                if t.get("type") == "function" and isinstance(t.get("function"), dict):
                    fn = t["function"]
                    decls.append({
                        "name": fn.get("name"),
                        "description": fn.get("description") or "",
                        "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                    })
            if decls:
                payload["tools"] = [{"functionDeclarations": decls}]
    if gen_cfg:
        payload["generationConfig"] = gen_cfg
    return payload


def _responses_input_to_messages(body: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """把 OpenAI Responses API 请求体转成标准 Chat Completions messages + extra（供非 Responses 上游降级）。"""
    msgs: list[dict[str, Any]] = []
    if body.get("instructions"):
        msgs.append({"role": "system", "content": str(body["instructions"])})
    inp = body.get("input")
    if isinstance(inp, str):
        msgs.append({"role": "user", "content": inp})
    elif isinstance(inp, list):
        pending_calls: list[dict[str, Any]] = []

        def flush_calls() -> None:
            if pending_calls:
                msgs.append({"role": "assistant", "content": "", "tool_calls": list(pending_calls)})
                pending_calls.clear()

        for item in inp:
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "function_call":
                pending_calls.append({
                    "id": str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                    "type": "function",
                    "function": {"name": str(item.get("name") or ""), "arguments": str(item.get("arguments") or "{}")},
                })
                continue
            flush_calls()
            if itype == "function_call_output":
                msgs.append({
                    "role": "tool",
                    "tool_call_id": str(item.get("call_id") or ""),
                    "content": str(item.get("output") or ""),
                })
                continue
            role = str(item.get("role") or "user")
            content = item.get("content")
            if isinstance(content, str):
                msgs.append({"role": role, "content": content})
            elif isinstance(content, list):
                parts = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    pt = part.get("type")
                    if pt in ("input_text", "output_text", "text"):
                        parts.append({"type": "text", "text": str(part.get("text") or "")})
                    elif pt == "input_image" and part.get("image_url"):
                        parts.append({"type": "image_url", "image_url": {"url": str(part["image_url"])}})
                if len(parts) == 1 and parts[0]["type"] == "text":
                    msgs.append({"role": role, "content": parts[0]["text"]})
                elif parts:
                    msgs.append({"role": role, "content": parts})
        flush_calls()

    extra: dict[str, Any] = {}
    if body.get("tools"):
        c_tools = []
        for t in body["tools"]:
            if not isinstance(t, dict):
                continue
            if t.get("type") == "function":
                if "function" in t:
                    c_tools.append(t)
                else:
                    c_tools.append({
                        "type": "function",
                        "function": {
                            "name": t.get("name"),
                            "description": t.get("description") or "",
                            "parameters": t.get("parameters") or {"type": "object", "properties": {}},
                        },
                    })
        if c_tools:
            extra["tools"] = c_tools
    if "tool_choice" in body:
        extra["tool_choice"] = body["tool_choice"]
    return msgs, extra


# ---------- 主网关类 ----------

class StudioGateway:
    """Phynoma 统一网关：内置多协议路由器 + 可选外部 Magpie 兼容模式。"""

    STRUCT_LEVELS = ("strict", "json_object", "prompt")

    def __init__(
        self,
        store: Store,
        *,
        local_root: str = "http://127.0.0.1:8765",
        timeout: float = 600,
        transport: httpx.AsyncBaseTransport | None = None,
        plugin_host: PluginHostManager | None = None,
    ):
        self.store = store
        self.local_root = local_root.rstrip("/")
        self.local_token = f"studio-local-{secrets.token_hex(16)}"
        self._timeout = timeout
        self._transport = transport
        self.plugin_host = plugin_host
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10),
            transport=transport,
            headers={"User-Agent": USER_AGENT},
        )
        self._proxy_clients: dict[str, httpx.AsyncClient] = {}
        self._external: MagpieGateway | None = None
        self._cfg_cache: GatewayConfig | None = None
        self._struct_level: dict[str, int] = {}
        self._no_temperature: set[str] = set()
        self._no_stream_options: set[str] = set()
        self._cooldowns: dict[tuple[str, str, str], float] = {}
        self._affinity: dict[tuple[str, str], tuple[str, str, str]] = {}
        self._rr_cursor: dict[str, int] = {}
        # 实时路由观测（供 pipeline._watch_route 零轮询唤醒）
        self._route_seq = 0
        self._session_routes: dict[str, dict[str, Any]] = {}
        self._route_events: dict[str, list[asyncio.Event]] = {}

    def get_config(self) -> GatewayConfig:
        if self._cfg_cache is None:
            raw = self.store.get_setting(SETTINGS_KEY)
            if isinstance(raw, dict):
                try:
                    self._cfg_cache = GatewayConfig.model_validate(raw)
                except Exception:
                    self._cfg_cache = GatewayConfig()
            else:
                self._cfg_cache = GatewayConfig()
        return self._cfg_cache

    def save_config(self, cfg: GatewayConfig) -> GatewayConfig:
        self.store.set_setting(SETTINGS_KEY, cfg.model_dump())
        self._cfg_cache = cfg
        # 刷新外部客户端句柄（下一次按需重建）
        if self._external is not None:
            old = self._external
            self._external = None
            try:
                asyncio.get_running_loop().create_task(old.aclose())
            except RuntimeError:
                pass
        return cfg

    def _get_external(self) -> MagpieGateway:
        cfg = self.get_config()
        if self._external is None:
            self._external = MagpieGateway(
                root=cfg.external_url.strip() or None,
                timeout=self._timeout,
                transport=self._transport,
                key=cfg.external_key.strip() or None,
            )
        return self._external

    def _client_for(self, proxy: str) -> httpx.AsyncClient:
        p = (proxy or self.get_config().default_proxy or "").strip()
        if not p or self._transport is not None:
            return self.http
        if p not in self._proxy_clients:
            self._proxy_clients[p] = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout, connect=10),
                proxy=p,
                headers={"User-Agent": USER_AGENT},
            )
        return self._proxy_clients[p]

    async def _resolve_endpoint(
        self,
        cand: Candidate,
        protocol: ProtocolName,
        session: str | None = None,
    ) -> tuple[httpx.AsyncClient, str, dict[str, str], bool]:
        """解析候选上游的 HTTP 客户端、基础地址与额外鉴权头。
        插件供应商自动走本机 127.0.0.1 环回插件宿主，不经外部代理，并透传会话 ID。
        """
        if cand.provider.is_plugin():
            if self.plugin_host is None:
                raise GatewayError(
                    f"插件供应商「{cand.provider.name or cand.provider.id}」需要启用内置插件宿主。",
                    status=503,
                )
            await self.plugin_host.ensure_started()
            pid = cand.provider.plugin_id or cand.provider.id
            extra_headers = dict(self.plugin_host.auth_headers())
            if session:
                extra_headers["x-magpie-session"] = session
            return self.plugin_host.proxy_client(), self.plugin_host.proxy_base_url(pid), extra_headers, True
        return self._client_for(cand.provider.proxy), cand.provider.url_for(protocol), {}, False

    @property
    def mode(self) -> str:
        return self.get_config().mode

    @property
    def root(self) -> str:
        if self.mode == "external":
            return self._get_external().root
        return self.local_root

    @property
    def key(self) -> str:
        if self.mode == "external":
            return self._get_external().key
        return self.local_token

    @property
    def plugin_connected(self) -> bool:
        return self._get_external().plugin_connected if self.mode == "external" else False

    @property
    def key_source(self) -> str:
        return self._get_external().key_source if self.mode == "external" else "builtin"

    async def aclose(self) -> None:
        await self.http.aclose()
        for c in list(self._proxy_clients.values()):
            await c.aclose()
        self._proxy_clients.clear()
        if self._external is not None:
            await self._external.aclose()
            self._external = None

    # ---------- 健康、目录、额度与预算 ----------

    async def hello(self) -> dict | None:
        if self.mode == "external":
            return await self._get_external().hello()
        cfg = self.get_config()
        enabled = [p for p in cfg.providers if p.enabled]
        return {
            "name": "studio-gateway",
            "version": "1.0.0",
            "builtin": True,
            "providers": len(enabled),
            "groups": len(cfg.groups),
            "plugins": len([p for p in enabled if p.is_plugin()]),
        }

    def _build_builtin_models(self) -> list[dict[str, Any]]:
        cfg = self.get_config()
        direct_entries: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        bare_to_providers: dict[str, list[tuple[ProviderConfig, str, dict[str, Any]]]] = {}

        for p in cfg.providers:
            if not p.enabled:
                continue
            if not p.available_protocols():
                continue
            for m in p.models:
                m_clean = m.strip()
                if not m_clean:
                    continue
                full_id = f"{p.id}/{m_clean}"
                meta = infer_model_meta(m_clean, p.model_meta.get(m_clean))
                entry = {
                    "id": full_id,
                    "object": "model",
                    "display_name": meta.display_name or m_clean,
                    "owned_by": p.name or p.id,
                    "provider_id": p.id,
                    "protocol": p.base_api,
                    "context_window": meta.context_window,
                    "max_output_tokens": meta.max_output_tokens,
                    "reasoning_levels": meta.reasoning_levels,
                    "modalities": {"input": ["text", "image"] if meta.images else ["text"]},
                    "pricing": meta.pricing,
                }
                direct_entries.append(entry)
                by_id[full_id] = entry
                bare_to_providers.setdefault(m_clean, []).append((p, full_id, entry))

        auto_entries: list[dict[str, Any]] = []
        for bare, items in bare_to_providers.items():
            if len(items) < 2:
                continue
            first = items[0][2]
            auto_id = f"auto/{bare}"
            entry = {
                "id": auto_id,
                "object": "model",
                "display_name": f"{first['display_name']}（自动聚合 {len(items)} 源）",
                "owned_by": "auto",
                "context_window": first["context_window"],
                "max_output_tokens": first["max_output_tokens"],
                "reasoning_levels": first["reasoning_levels"],
                "modalities": first["modalities"],
                "pricing": first["pricing"],
                "members": [x[1] for x in items],
            }
            auto_entries.append(entry)
            by_id[auto_id] = entry

        group_entries: list[dict[str, Any]] = []
        for g in cfg.groups:
            sample = None
            for mem in g.members:
                if mem in by_id:
                    sample = by_id[mem]
                    break
            gid = f"group/{g.id}"
            entry = {
                "id": gid,
                "object": "model",
                "display_name": g.name or g.id,
                "owned_by": "group",
                "context_window": sample["context_window"] if sample else 128_000,
                "max_output_tokens": sample["max_output_tokens"] if sample else 16_384,
                "reasoning_levels": sample["reasoning_levels"] if sample else ["low", "medium", "high"],
                "modalities": sample["modalities"] if sample else {"input": ["text"]},
                "pricing": sample["pricing"] if sample else None,
                "members": list(g.members),
                "routing": g.routing,
            }
            group_entries.append(entry)
            by_id[gid] = entry

        return group_entries + auto_entries + direct_entries

    async def models(self, refresh: bool = False) -> list[dict]:
        if self.mode == "external":
            return await self._get_external().models(refresh=refresh)
        return self._build_builtin_models()

    async def model_info(self, model_id: str) -> dict | None:
        for m in await self.models():
            if m.get("id") == model_id:
                return m
        return None

    async def context_window(self, model_id: str) -> int | None:
        if self.mode == "external":
            return await self._get_external().context_window(model_id)
        info = await self.model_info(model_id)
        if not info:
            return None
        val = info.get("context_window") or info.get("context_length")
        return int(val) if val else None

    async def cost(self, model_id: str, usage: Usage) -> float | None:
        if self.mode == "external":
            return await self._get_external().cost(model_id, usage)
        info = await self.model_info(model_id)
        p = (info or {}).get("pricing")
        if not p:
            bare = model_id.split("/", 1)[-1]
            p = infer_model_meta(bare).pricing
        if not p:
            return None
        prompt = float(p.get("prompt") or 0)
        cache_read = float(p.get("input_cache_read") or prompt)
        completion = float(p.get("completion") or 0)
        uncached = max(usage.prompt - usage.cached, 0)
        return uncached * prompt + usage.cached * cache_read + usage.completion * completion

    def _budget_snapshot(self, cfg: GatewayConfig | None = None) -> dict[str, Any]:
        cfg = cfg or self.get_config()
        b: BudgetConfig = cfg.budget
        since, reset_iso = budget_window(b.period, manual_start=b.window_start)
        totals = self.store.gateway_usage_totals(since)
        cost_spent = totals["cost_usd"]
        tok_spent = totals["tokens"]
        spent_over = False
        if b.enabled:
            if b.cost_limit_usd is not None and cost_spent >= b.cost_limit_usd:
                spent_over = True
            if b.token_limit is not None and tok_spent >= b.token_limit:
                spent_over = True
        return {
            "enabled": b.enabled,
            "period": b.period,
            "cost": round(cost_spent, 6),
            "cost_limit": b.cost_limit_usd,
            "tokens": tok_spent,
            "token_limit": b.token_limit,
            "calls": totals["calls"],
            "reset": reset_iso,
            "since": since,
            "spent": spent_over,
        }

    def check_budget(self) -> None:
        if self.mode != "builtin":
            return
        snap = self._budget_snapshot()
        if snap["enabled"] and snap["spent"]:
            lim = snap["cost_limit"]
            if lim is not None:
                raise GatewayError(
                    f"已达到内置网关周期预算上限（${snap['cost']:.2f} / ${lim:.2f}），请在「网关与模型 → 预算与用量」中调高或重置",
                    status=429,
                )
            raise GatewayError(
                f"已达到内置网关周期 Token 上限（{snap['tokens']:,} / {snap['token_limit']:,}），请在「网关与模型 → 预算与用量」中调高或重置",
                status=429,
            )

    async def limit(self) -> dict | None:
        if self.mode == "external":
            return await self._get_external().limit()
        snap = self._budget_snapshot()
        if not snap["enabled"] and snap["cost_limit"] is None and snap["token_limit"] is None:
            return {"limited": False, "limits": []}
        return {
            "limited": bool(snap["enabled"]),
            "limits": [{
                "period": snap["period"],
                "cost": snap["cost"],
                "costLimit": snap["cost_limit"],
                "tokens": snap["tokens"],
                "tokenLimit": snap["token_limit"],
                "reset": snap["reset"],
                "spent": snap["spent"],
            }],
        }

    async def quotas(self) -> dict:
        if self.mode == "external":
            return await self._get_external().quotas()
        cfg = self.get_config()
        snap = self._budget_snapshot(cfg)
        rows = self.store.gateway_usage_breakdown(snap["since"], limit=20)
        by_provider: dict[str, dict[str, Any]] = {}
        for r in rows:
            pid = r["provider_id"]
            cur = by_provider.setdefault(pid, {"cost": 0.0, "calls": 0, "tokens": 0})
            cur["cost"] += float(r["cost_usd"] or 0.0)
            cur["calls"] += int(r["calls"] or 0)
            cur["tokens"] += int(r["prompt_tokens"] or 0) + int(r["completion_tokens"] or 0)
        data = []
        plugin_quotas: dict[str, dict[str, Any]] = {}
        if self.plugin_host is not None and self.plugin_host.running:
            try:
                for item in await self.plugin_host.all_usages():
                    pid = str(item.get("provider") or "")
                    if pid:
                        plugin_quotas[pid] = item
            except Exception:
                pass
        for p in cfg.providers:
            if not p.enabled:
                continue
            if p.id in plugin_quotas:
                data.append(plugin_quotas[p.id])
                continue
            stat = by_provider.get(p.id, {"cost": 0.0, "calls": 0, "tokens": 0})
            data.append({
                "provider": p.id,
                "name": p.name or p.id,
                "kind": "plugin" if p.is_plugin() else "builtin",
                "balance": f"${stat['cost']:.2f} · {stat['calls']} 次" if stat["calls"] else f"{len(p.models)} 个模型",
            })
        return {"data": data}

    # ---------- 实时路由观测 ----------

    def _publish_route(self, session: str | None, route_obj: dict[str, Any]) -> None:
        if not session:
            return
        self._route_seq += 1
        self._session_routes[session] = {"seq": self._route_seq, "route": route_obj}
        for ev in list(self._route_events.get(session, [])):
            ev.set()

    async def route(self, session: str, after: int | None = None, wait: float | None = None) -> dict | None:
        if self.mode == "external":
            return await self._get_external().route(session, after=after, wait=wait)
        cur = self._session_routes.get(session)
        if after is None:
            return cur or {"seq": self._route_seq, "route": None}
        if cur and int(cur.get("seq") or 0) > after:
            return cur
        if not wait or wait <= 0:
            return cur
        ev = asyncio.Event()
        waiters = self._route_events.setdefault(session, [])
        waiters.append(ev)
        try:
            await asyncio.wait_for(ev.wait(), timeout=float(wait))
        except asyncio.TimeoutError:
            return None
        finally:
            if ev in waiters:
                waiters.remove(ev)
        return self._session_routes.get(session)

    # ---------- 路由解析与容灾 ----------

    def _expand_ref(
        self,
        ref: str,
        cfg: GatewayConfig,
        *,
        preferred_protocol: ProtocolName | None = None,
        visited_groups: set[str] | None = None,
        top_group: str | None = None,
    ) -> tuple[list[Candidate], str]:
        """解析单个模型引用，返回 (候选列表, affinity_mode)。"""
        visited_groups = visited_groups or set()
        providers_by_id = {p.id: p for p in cfg.providers if p.enabled and p.available_protocols()}
        groups_by_id = {g.id: g for g in cfg.groups}

        if ref.startswith("group/"):
            gid = ref[len("group/"):]
            if gid in visited_groups or gid not in groups_by_id:
                return [], "session"
            visited_groups = visited_groups | {gid}
            g = groups_by_id[gid]
            ordered_members = self._order_group_members(g)
            cands: list[Candidate] = []
            for mem in ordered_members:
                sub, _ = self._expand_ref(
                    mem, cfg,
                    preferred_protocol=preferred_protocol,
                    visited_groups=visited_groups,
                    top_group=top_group or gid,
                )
                for c in sub:
                    if g.effort and not c.effort_override:
                        c.effort_override = g.effort
                cands.extend(sub)
            return cands, g.affinity

        if ref.startswith("auto/"):
            bare = ref[len("auto/"):]
            cands = []
            for p in providers_by_id.values():
                if bare in p.models:
                    cands.extend(self._provider_candidates(p, bare, preferred_protocol, top_group))
            return cands, "session"

        if "/" in ref:
            pid, bare = ref.split("/", 1)
            p = providers_by_id.get(pid)
            if p is not None:
                cands = self._provider_candidates(p, bare, preferred_protocol, top_group)
                if p.fallback and p.fallback != ref:
                    fb_cands, _ = self._expand_ref(
                        p.fallback, cfg,
                        preferred_protocol=preferred_protocol,
                        visited_groups=visited_groups,
                        top_group=top_group,
                    )
                    cands.extend(fb_cands)
                return cands, "session"

        # 裸模型名兜底：按顺序匹配第一个列出该模型的启用供应商
        cands = []
        for p in providers_by_id.values():
            if ref in p.models:
                cands.extend(self._provider_candidates(p, ref, preferred_protocol, top_group))
        return cands, "session"

    def _order_group_members(self, g: RoutingGroup) -> list[str]:
        members = list(g.members)
        if len(members) <= 1:
            return members
        if g.routing == "round_robin":
            cur = self._rr_cursor.get(g.id, 0) % len(members)
            self._rr_cursor[g.id] = cur + 1
            return members[cur:] + members[:cur]
        if g.routing == "random":
            random.shuffle(members)
            return members
        if g.routing == "weighted":
            pool = [(m, max(1, int(g.weights.get(m, 1)))) for m in members]
            out: list[str] = []
            while pool:
                total = sum(w for _, w in pool)
                pick = random.uniform(0, total)
                acc = 0.0
                chosen_idx = 0
                for idx, (_, w) in enumerate(pool):
                    acc += w
                    if acc >= pick:
                        chosen_idx = idx
                        break
                out.append(pool.pop(chosen_idx)[0])
            return out
        return members

    def _provider_candidates(
        self,
        p: ProviderConfig,
        bare_model: str,
        preferred_protocol: ProtocolName | None,
        top_group: str | None,
    ) -> list[Candidate]:
        protos = p.available_protocols()
        if not protos:
            return []
        proto = preferred_protocol if (preferred_protocol and preferred_protocol in protos) else protos[0]
        keys = p.all_keys(proto)
        if not keys:
            # 允许本地无 Key 端点（如 Ollama / 本地代理）
            keys = [("default", "", 1)]
        upstream_model = f"{p.upstream_prefix}{bare_model}" if p.upstream_prefix and not bare_model.startswith(p.upstream_prefix) else bare_model
        catalog_model = f"{p.id}/{bare_model}"
        return [
            Candidate(
                provider=p,
                model=upstream_model,
                catalog_model=catalog_model,
                protocol=proto,
                key_name=kname,
                api_key=kval,
                group_id=top_group,
            )
            for kname, kval, _ in keys
        ]

    def resolve_candidates(
        self,
        asked_model: str,
        session: str | None = None,
        *,
        preferred_protocol: ProtocolName | None = None,
    ) -> list[Candidate]:
        cfg = self.get_config()
        cands, affinity = self._expand_ref(asked_model, cfg, preferred_protocol=preferred_protocol)
        if not cands:
            raise GatewayError(
                f"内置网关找不到可用模型「{asked_model}」。请在「网关与模型」中添加/导入供应商或修正路由组成员。",
                status=400,
            )
        now = time.monotonic()
        healthy: list[Candidate] = []
        resting: list[Candidate] = []
        for c in cands:
            until = self._cooldowns.get((c.provider.id, c.key_name, c.model), 0.0)
            if until > now:
                resting.append(c)
            else:
                healthy.append(c)
        ordered = healthy + resting

        if session and affinity not in ("off", "turn"):
            sticky = self._affinity.get((session, asked_model))
            if sticky:
                for idx, c in enumerate(ordered):
                    if (c.provider.id, c.key_name, c.model) == sticky:
                        if affinity == "strict" or c in healthy:
                            ordered.insert(0, ordered.pop(idx))
                        break
        return ordered

    def _mark_cooldown(self, cand: Candidate, status: int | None) -> None:
        sec = COOLDOWN_AUTH_SEC if status in (401, 402, 403) else COOLDOWN_TRANSIENT_SEC
        self._cooldowns[(cand.provider.id, cand.key_name, cand.model)] = time.monotonic() + sec

    def _should_failover(self, err: Exception) -> bool:
        if isinstance(err, httpx.TransportError):
            return True
        return isinstance(err, GatewayError) and (err.status is None or err.status in FAILOVER_STATUS)

    async def _record_usage(
        self,
        cand: Candidate,
        asked: str,
        session: str | None,
        usage: Usage,
        ms: int,
        status: int = 200,
    ) -> None:
        cost = await self.cost(cand.catalog_model, usage) or 0.0
        self.store.record_gateway_usage(
            session_id=session,
            asked_model=asked,
            actual_model=cand.catalog_model,
            provider_id=cand.provider.id,
            prompt_tokens=usage.prompt,
            completion_tokens=usage.completion,
            cached_tokens=usage.cached,
            cost_usd=cost,
            ms=ms,
            status=status,
        )

    # ---------- 单候选协议执行（非流式） ----------

    async def _call_candidate_complete(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> CallResult:
        client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, cand.protocol, session)
        eff = effort or cand.effort_override
        temp = None if cand.catalog_model in self._no_temperature else temperature

        if cand.protocol == "chat":
            body: dict[str, Any] = {"model": cand.model, "messages": messages, "stream": False}
            if eff:
                body["reasoning_effort"] = eff
            if temp is not None:
                body["temperature"] = temp
            if max_tokens:
                body["max_tokens"] = max_tokens
            if extra:
                body.update(extra)
            headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
            if cand.api_key and not is_plugin:
                headers["Authorization"] = f"Bearer {cand.api_key}"
            r = await client.post(f"{base}/chat/completions", json=body, headers=headers)
            if r.status_code >= 400 and "temperature" in body and "temperature" in r.text.lower():
                self._no_temperature.add(cand.catalog_model)
                body.pop("temperature", None)
                r = await client.post(f"{base}/chat/completions", json=body, headers=headers)
            if r.status_code >= 400:
                raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            return CallResult(
                content=msg.get("content") or "",
                usage=Usage.parse(data.get("usage")),
                model=cand.catalog_model,
                tool_calls=msg.get("tool_calls") or [],
                finish_reason=choice.get("finish_reason"),
            )

        if cand.protocol == "responses":
            body = _build_responses_payload(
                cand.model, messages, stream=False, effort=eff, temperature=temp, max_tokens=max_tokens, extra=extra
            )
            headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
            if cand.api_key and not is_plugin:
                headers["Authorization"] = f"Bearer {cand.api_key}"
            r = await client.post(f"{base}/responses", json=body, headers=headers)
            if r.status_code >= 400 and "temperature" in body and "temperature" in r.text.lower():
                self._no_temperature.add(cand.catalog_model)
                body.pop("temperature", None)
                r = await client.post(f"{base}/responses", json=body, headers=headers)
            if r.status_code >= 400:
                raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
            data = r.json()
            return self._parse_responses_json(data, cand.catalog_model)

        if cand.protocol == "anthropic":
            body = _build_anthropic_payload(
                cand.model, messages, stream=False, effort=eff, temperature=temp, max_tokens=max_tokens, extra=extra
            )
            headers = {
                "Content-Type": "application/json",
                "anthropic-version": "2023-06-01",
                **cand.provider.headers,
                **host_headers,
            }
            if cand.api_key and not is_plugin:
                headers["x-api-key"] = cand.api_key
            url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"
            r = await client.post(url, json=body, headers=headers)
            if r.status_code >= 400:
                raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
            data = r.json()
            texts: list[str] = []
            tcalls: list[dict[str, Any]] = []
            for blk in data.get("content") or []:
                if blk.get("type") == "text":
                    texts.append(str(blk.get("text") or ""))
                elif blk.get("type") == "tool_use":
                    tcalls.append({
                        "id": str(blk.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                        "type": "function",
                        "function": {
                            "name": str(blk.get("name") or ""),
                            "arguments": json.dumps(blk.get("input") or {}, ensure_ascii=False),
                        },
                    })
            return CallResult(
                content="".join(texts),
                usage=_usage_from_anthropic(data.get("usage")),
                model=cand.catalog_model,
                tool_calls=tcalls,
                finish_reason="tool_calls" if tcalls else data.get("stop_reason"),
            )

        # gemini
        body = _build_gemini_payload(messages, temperature=temp, max_tokens=max_tokens, extra=extra)
        headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
        if cand.api_key and not is_plugin:
            headers["x-goog-api-key"] = cand.api_key
        r = await client.post(f"{base}/models/{cand.model}:generateContent", json=body, headers=headers)
        if r.status_code >= 400:
            raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
        data = r.json()
        texts = []
        tcalls = []
        cand0 = (data.get("candidates") or [{}])[0]
        for part in (cand0.get("content") or {}).get("parts") or []:
            if part.get("thought"):
                continue
            if "text" in part:
                texts.append(str(part["text"]))
            elif "functionCall" in part:
                fc = part["functionCall"]
                tcalls.append({
                    "id": f"call_{uuid.uuid4().hex[:8]}",
                    "type": "function",
                    "function": {
                        "name": str(fc.get("name") or ""),
                        "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                    },
                })
        return CallResult(
            content="".join(texts),
            usage=_usage_from_gemini(data.get("usageMetadata")),
            model=cand.catalog_model,
            tool_calls=tcalls,
            finish_reason="tool_calls" if tcalls else cand0.get("finishReason"),
        )

    @staticmethod
    def _parse_responses_json(data: dict[str, Any], catalog_model: str) -> CallResult:
        texts: list[str] = []
        tcalls: list[dict[str, Any]] = []
        if data.get("output_text"):
            texts.append(str(data["output_text"]))
        for item in data.get("output") or []:
            itype = item.get("type")
            if itype == "message" and not texts:
                for part in item.get("content") or []:
                    if part.get("type") in ("output_text", "text") and part.get("text"):
                        texts.append(str(part["text"]))
            elif itype == "function_call":
                tcalls.append({
                    "id": str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                    "type": "function",
                    "function": {
                        "name": str(item.get("name") or ""),
                        "arguments": str(item.get("arguments") or "{}"),
                    },
                })
        return CallResult(
            content="".join(texts),
            usage=_usage_from_responses(data.get("usage")),
            model=catalog_model,
            tool_calls=tcalls,
            finish_reason="tool_calls" if tcalls else data.get("status"),
        )

    # ---------- 单候选协议执行（流式） ----------

    async def _call_candidate_stream(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> AsyncIterator[tuple[str, Any]]:
        if cand.protocol == "chat":
            async for ev in self._stream_chat(cand, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra):
                yield ev
        elif cand.protocol == "responses":
            async for ev in self._stream_responses(cand, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra):
                yield ev
        elif cand.protocol == "anthropic":
            async for ev in self._stream_anthropic(cand, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra):
                yield ev
        else:
            async for ev in self._stream_gemini(cand, messages, session=session, temperature=temperature, max_tokens=max_tokens, extra=extra):
                yield ev

    async def _stream_chat(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> AsyncIterator[tuple[str, Any]]:
        client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "chat", session)
        eff = effort or cand.effort_override
        temp = None if cand.catalog_model in self._no_temperature else temperature

        def make_body(include_stream_opts: bool, with_temp: bool) -> dict[str, Any]:
            b: dict[str, Any] = {"model": cand.model, "messages": messages, "stream": True}
            if include_stream_opts and cand.catalog_model not in self._no_stream_options:
                b["stream_options"] = {"include_usage": True}
            if eff:
                b["reasoning_effort"] = eff
            if with_temp and temp is not None:
                b["temperature"] = temp
            if max_tokens:
                b["max_tokens"] = max_tokens
            if extra:
                b.update(extra)
            return b

        headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
        if cand.api_key and not is_plugin:
            headers["Authorization"] = f"Bearer {cand.api_key}"

        with_temp = temp is not None
        with_so = True
        for _ in range(3):
            body = make_body(with_so, with_temp)
            async with client.stream("POST", f"{base}/chat/completions", json=body, headers=headers) as r:
                if r.status_code >= 400:
                    text = (await r.aread()).decode("utf-8", "replace")
                    low = text.lower()
                    if with_temp and "temperature" in low:
                        self._no_temperature.add(cand.catalog_model)
                        with_temp = False
                        continue
                    if with_so and "stream_options" in low:
                        self._no_stream_options.add(cand.catalog_model)
                        with_so = False
                        continue
                    raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)

                content_parts: list[str] = []
                usage = Usage()
                finish: str | None = None
                tcalls: dict[int, dict[str, Any]] = {}
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(raw)
                    except ValueError:
                        continue
                    if "error" in chunk:
                        err = chunk["error"]
                        msg = err.get("message") if isinstance(err, dict) else str(err)
                        raise GatewayError(f"流式响应错误：{msg}", status=502)
                    if chunk.get("usage"):
                        usage = Usage.parse(chunk["usage"])
                    for ch in chunk.get("choices") or []:
                        delta = ch.get("delta") or {}
                        if rc := delta.get("reasoning_content") or delta.get("reasoning"):
                            yield "reasoning", rc
                        if txt := delta.get("content"):
                            content_parts.append(txt)
                            yield "delta", txt
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            slot = tcalls.setdefault(idx, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["function"]["arguments"] += fn["arguments"]
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
                ordered_tc = [tcalls[i] for i in sorted(tcalls)]
                yield "done", CallResult(
                    content="".join(content_parts),
                    usage=usage,
                    model=cand.catalog_model,
                    tool_calls=ordered_tc,
                    finish_reason=finish,
                )
                return

    async def _stream_responses(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> AsyncIterator[tuple[str, Any]]:
        client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "responses", session)
        eff = effort or cand.effort_override
        temp = None if cand.catalog_model in self._no_temperature else temperature
        headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
        if cand.api_key and not is_plugin:
            headers["Authorization"] = f"Bearer {cand.api_key}"

        with_temp = temp is not None
        for _ in range(2):
            body = _build_responses_payload(
                cand.model, messages, stream=True, effort=eff,
                temperature=temp if with_temp else None, max_tokens=max_tokens, extra=extra,
            )
            async with client.stream("POST", f"{base}/responses", json=body, headers=headers) as r:
                if r.status_code >= 400:
                    text = (await r.aread()).decode("utf-8", "replace")
                    if with_temp and "temperature" in text.lower():
                        self._no_temperature.add(cand.catalog_model)
                        with_temp = False
                        continue
                    raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)

                content_parts: list[str] = []
                usage = Usage()
                finish: str | None = None
                tcalls_by_id: dict[str, dict[str, Any]] = {}
                tcall_by_index: dict[int, str] = {}
                tcall_order: list[str] = []

                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    etype = ev.get("type") or ""
                    if etype == "response.output_text.delta":
                        delta = ev.get("delta") or ""
                        if delta:
                            content_parts.append(delta)
                            yield "delta", delta
                    elif etype in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
                        delta = ev.get("delta") or ""
                        if delta:
                            yield "reasoning", delta
                    elif etype == "response.output_item.added":
                        item = ev.get("item") or {}
                        if item.get("type") == "function_call":
                            iid = str(item.get("id") or item.get("call_id") or f"fc_{len(tcall_order)}")
                            cid = str(item.get("call_id") or iid)
                            if isinstance(ev.get("output_index"), int):
                                tcall_by_index[ev["output_index"]] = iid
                            if iid not in tcalls_by_id:
                                tcall_order.append(iid)
                                tcalls_by_id[iid] = {
                                    "id": cid,
                                    "type": "function",
                                    "function": {"name": str(item.get("name") or ""), "arguments": str(item.get("arguments") or "")},
                                }
                    elif etype == "response.function_call_arguments.delta":
                        iid = str(ev.get("item_id") or "")
                        if iid not in tcalls_by_id and isinstance(ev.get("output_index"), int):
                            iid = tcall_by_index.get(ev["output_index"], "")
                        if iid in tcalls_by_id:
                            tcalls_by_id[iid]["function"]["arguments"] += str(ev.get("delta") or "")
                    elif etype == "response.function_call_arguments.done":
                        iid = str(ev.get("item_id") or "")
                        if iid not in tcalls_by_id and isinstance(ev.get("output_index"), int):
                            iid = tcall_by_index.get(ev["output_index"], "")
                        if iid in tcalls_by_id and ev.get("arguments"):
                            tcalls_by_id[iid]["function"]["arguments"] = str(ev["arguments"])
                    elif etype == "response.output_item.done":
                        item = ev.get("item") or {}
                        if item.get("type") == "function_call":
                            iid = str(item.get("id") or item.get("call_id") or f"fc_{len(tcall_order)}")
                            cid = str(item.get("call_id") or iid)
                            if isinstance(ev.get("output_index"), int):
                                tcall_by_index[ev["output_index"]] = iid
                            if iid not in tcalls_by_id:
                                tcall_order.append(iid)
                            tcalls_by_id[iid] = {
                                "id": cid,
                                "type": "function",
                                "function": {"name": str(item.get("name") or ""), "arguments": str(item.get("arguments") or "{}")},
                            }
                    elif etype == "response.completed":
                        resp = ev.get("response") or {}
                        usage = _usage_from_responses(resp.get("usage"))
                        finish = "tool_calls" if tcall_order else (resp.get("status") or "stop")
                    elif etype in ("response.failed", "error"):
                        err = ev.get("error") or (ev.get("response") or {}).get("error") or ev
                        msg = err.get("message") if isinstance(err, dict) else str(err)
                        raise GatewayError(f"Responses 流式错误：{msg}", status=502)

                ordered_tc = [tcalls_by_id[iid] for iid in tcall_order]
                yield "done", CallResult(
                    content="".join(content_parts),
                    usage=usage,
                    model=cand.catalog_model,
                    tool_calls=ordered_tc,
                    finish_reason=finish or ("tool_calls" if ordered_tc else "stop"),
                )
                return

    async def _stream_anthropic(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> AsyncIterator[tuple[str, Any]]:
        client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "anthropic", session)
        temp = None if cand.catalog_model in self._no_temperature else temperature
        body = _build_anthropic_payload(
            cand.model, messages, stream=True, effort=effort or cand.effort_override,
            temperature=temp, max_tokens=max_tokens, extra=extra,
        )
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            **cand.provider.headers,
            **host_headers,
        }
        if cand.api_key and not is_plugin:
            headers["x-api-key"] = cand.api_key
        url = f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"

        async with client.stream("POST", url, json=body, headers=headers) as r:
            if r.status_code >= 400:
                text = (await r.aread()).decode("utf-8", "replace")
                raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)
            content_parts: list[str] = []
            usage = Usage()
            finish: str | None = None
            tcalls: dict[int, dict[str, Any]] = {}
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                etype = ev.get("type") or ""
                if etype == "message_start":
                    u = (ev.get("message") or {}).get("usage")
                    if u:
                        usage = _usage_from_anthropic(u)
                elif etype == "content_block_start":
                    idx = int(ev.get("index", 0))
                    blk = ev.get("content_block") or {}
                    if blk.get("type") == "tool_use":
                        tcalls[idx] = {
                            "id": str(blk.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
                            "type": "function",
                            "function": {"name": str(blk.get("name") or ""), "arguments": ""},
                        }
                elif etype == "content_block_delta":
                    idx = int(ev.get("index", 0))
                    delta = ev.get("delta") or {}
                    dtype = delta.get("type")
                    if dtype == "text_delta" and delta.get("text"):
                        content_parts.append(delta["text"])
                        yield "delta", delta["text"]
                    elif dtype == "thinking_delta" and delta.get("thinking"):
                        yield "reasoning", delta["thinking"]
                    elif dtype == "input_json_delta" and idx in tcalls:
                        tcalls[idx]["function"]["arguments"] += str(delta.get("partial_json") or "")
                elif etype == "message_delta":
                    u = ev.get("usage")
                    if u and u.get("output_tokens") is not None:
                        usage.completion = int(u["output_tokens"])
                    sr = (ev.get("delta") or {}).get("stop_reason")
                    if sr:
                        finish = "tool_calls" if sr == "tool_use" else sr
                elif etype == "error":
                    err = ev.get("error") or ev
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise GatewayError(f"Anthropic 流式错误：{msg}", status=502)

            ordered_tc = [tcalls[i] for i in sorted(tcalls)]
            for tc in ordered_tc:
                if not tc["function"]["arguments"]:
                    tc["function"]["arguments"] = "{}"
            yield "done", CallResult(
                content="".join(content_parts),
                usage=usage,
                model=cand.catalog_model,
                tool_calls=ordered_tc,
                finish_reason=finish or ("tool_calls" if ordered_tc else "stop"),
            )

    async def _stream_gemini(
        self,
        cand: Candidate,
        messages: list[dict],
        *,
        session: str | None = None,
        temperature: float | None,
        max_tokens: int | None,
        extra: dict | None,
    ) -> AsyncIterator[tuple[str, Any]]:
        client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "gemini", session)
        temp = None if cand.catalog_model in self._no_temperature else temperature
        body = _build_gemini_payload(messages, temperature=temp, max_tokens=max_tokens, extra=extra)
        headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
        if cand.api_key and not is_plugin:
            headers["x-goog-api-key"] = cand.api_key
        url = f"{base}/models/{cand.model}:streamGenerateContent?alt=sse"

        async with client.stream("POST", url, json=body, headers=headers) as r:
            if r.status_code >= 400:
                text = (await r.aread()).decode("utf-8", "replace")
                raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)
            content_parts: list[str] = []
            usage = Usage()
            finish: str | None = None
            tcalls: list[dict[str, Any]] = []
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw:
                    continue
                try:
                    chunk = json.loads(raw)
                except ValueError:
                    continue
                if chunk.get("usageMetadata"):
                    usage = _usage_from_gemini(chunk["usageMetadata"])
                cand0 = (chunk.get("candidates") or [{}])[0]
                for part in (cand0.get("content") or {}).get("parts") or []:
                    if part.get("thought") and part.get("text"):
                        yield "reasoning", str(part["text"])
                    elif "text" in part and part["text"]:
                        txt = str(part["text"])
                        content_parts.append(txt)
                        yield "delta", txt
                    elif "functionCall" in part:
                        fc = part["functionCall"]
                        tcalls.append({
                            "id": f"call_{uuid.uuid4().hex[:8]}",
                            "type": "function",
                            "function": {
                                "name": str(fc.get("name") or ""),
                                "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                            },
                        })
                if cand0.get("finishReason"):
                    finish = cand0["finishReason"]
            yield "done", CallResult(
                content="".join(content_parts),
                usage=usage,
                model=cand.catalog_model,
                tool_calls=tcalls,
                finish_reason="tool_calls" if tcalls else (finish or "stop"),
            )

    # ---------- 公开调用接口（含路由、容灾、观测、计费） ----------

    async def complete(
        self,
        model: str,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        extra: dict | None = None,
    ) -> CallResult:
        if self.mode == "external":
            return await self._get_external().complete(
                model, messages, session=session, effort=effort,
                temperature=temperature, max_tokens=max_tokens, extra=extra,
            )
        self.check_budget()
        cands = self.resolve_candidates(model, session)
        route_id = f"rt-{uuid.uuid4().hex[:10]}"
        tries: list[dict[str, Any]] = []
        last_err: Exception | None = None

        for cand in cands:
            t0 = time.monotonic()
            self._publish_route(session, {
                "id": route_id, "asked": model, "model": cand.catalog_model,
                "group": cand.group_id, "tries": list(tries),
            })
            try:
                res = await self._call_candidate_complete(
                    cand, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra
                )
                ms = int((time.monotonic() - t0) * 1000)
                tries.append({"model": cand.catalog_model, "status": 200, "ms": ms})
                self._publish_route(session, {
                    "id": route_id, "asked": model, "model": cand.catalog_model,
                    "group": cand.group_id, "tries": list(tries),
                })
                if session:
                    self._affinity[(session, model)] = (cand.provider.id, cand.key_name, cand.model)
                await self._record_usage(cand, model, session, res.usage, ms, 200)
                return res
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                st = e.status if isinstance(e, GatewayError) else 502
                tries.append({"model": cand.catalog_model, "status": st, "ms": ms})
                last_err = e
                if self._should_failover(e):
                    self._mark_cooldown(cand, st)
                    continue
                raise
        raise last_err if isinstance(last_err, GatewayError) else GatewayError(str(last_err or "所有上游候选均失败"))

    async def stream(
        self,
        model: str,
        messages: list[dict],
        *,
        session: str | None = None,
        effort: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tools: list[dict] | None = None,
        tool_choice: str | None = None,
        extra: dict | None = None,
    ) -> AsyncIterator[tuple[str, Any]]:
        eff_extra = dict(extra or {})
        if tools:
            eff_extra["tools"] = tools
            if tool_choice:
                eff_extra["tool_choice"] = tool_choice
        if self.mode == "external":
            async for ev in self._get_external().stream(
                model, messages, session=session, effort=effort,
                temperature=temperature, max_tokens=max_tokens,
                tools=eff_extra.get("tools"), tool_choice=eff_extra.get("tool_choice"),
            ):
                yield ev
            return

        self.check_budget()
        cands = self.resolve_candidates(model, session)
        route_id = f"rt-{uuid.uuid4().hex[:10]}"
        tries: list[dict[str, Any]] = []
        last_err: Exception | None = None

        for cand in cands:
            t0 = time.monotonic()
            emitted = False
            self._publish_route(session, {
                "id": route_id, "asked": model, "model": cand.catalog_model,
                "group": cand.group_id, "tries": list(tries),
            })
            try:
                async for kind, val in self._call_candidate_stream(
                    cand, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=eff_extra or None
                ):
                    if kind in ("delta", "reasoning"):
                        emitted = True
                        yield kind, val
                    elif kind == "done":
                        ms = int((time.monotonic() - t0) * 1000)
                        tries.append({"model": cand.catalog_model, "status": 200, "ms": ms})
                        self._publish_route(session, {
                            "id": route_id, "asked": model, "model": cand.catalog_model,
                            "group": cand.group_id, "tries": list(tries),
                        })
                        if session:
                            self._affinity[(session, model)] = (cand.provider.id, cand.key_name, cand.model)
                        await self._record_usage(cand, model, session, val.usage, ms, 200)
                        yield "done", val
                        return
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                st = e.status if isinstance(e, GatewayError) else 502
                tries.append({"model": cand.catalog_model, "status": st, "ms": ms})
                last_err = e
                if not emitted and self._should_failover(e):
                    self._mark_cooldown(cand, st)
                    continue
                raise
        raise last_err if isinstance(last_err, GatewayError) else GatewayError(str(last_err or "所有上游候选均失败"))

    async def structured(
        self,
        model: str,
        messages: list[dict],
        schema: type[BaseModel],
        *,
        session: str | None = None,
        effort: str | None = None,
    ) -> tuple[BaseModel, CallResult]:
        if self.mode == "external":
            return await self._get_external().structured(model, messages, schema, session=session, effort=effort)

        json_schema = _schema_for(schema)
        level = self._struct_level.get(model, 0)
        total = Usage()
        last_err: Exception | None = None

        while level < len(self.STRUCT_LEVELS):
            mode = self.STRUCT_LEVELS[level]
            extra: dict[str, Any] = {}
            msgs = list(messages)
            if mode == "strict":
                extra["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": schema.__name__, "strict": True, "schema": json_schema},
                }
            elif mode == "json_object":
                extra["response_format"] = {"type": "json_object"}
                msgs = msgs + [{"role": "system", "content": f"必须只输出一个 JSON 对象，严格匹配以下 schema：\n{json.dumps(json_schema, ensure_ascii=False)}"}]
            else:
                msgs = msgs + [{"role": "system", "content": f"只输出纯 JSON（不要任何解释或代码块），严格匹配以下 schema：\n{json.dumps(json_schema, ensure_ascii=False)}"}]

            for retry in range(2):
                try:
                    res = await self.complete(model, msgs, session=session, effort=effort, extra=extra)
                except GatewayError as e:
                    last_err = e
                    if mode != "prompt" and e.status in (400, 422):
                        break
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

    # ---------- 供应商探活与拉取模型 ----------

    async def test_provider(self, p: ProviderConfig) -> dict[str, Any]:
        """向供应商拉取模型列表以验证连通性与 API Key 有效性。"""
        t0 = time.monotonic()
        if p.is_plugin():
            if self.plugin_host is None:
                return {"ok": False, "latency_ms": 0, "models": [], "error": "内置插件宿主未初始化"}
            try:
                res = await self.plugin_host.refresh_models(p.plugin_id or p.id)
                ms = int((time.monotonic() - t0) * 1000)
                prov = res.get("provider") or {}
                acct = prov.get("account") or {}
                models = [str(m) for m in (prov.get("models") or [])]
                if not acct.get("signed_in"):
                    return {
                        "ok": False,
                        "latency_ms": ms,
                        "models": models,
                        "error": "插件已加载但尚未授权登录，请在「插件」页点击登录。",
                    }
                return {"ok": True, "latency_ms": ms, "models": models, "error": ""}
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                return {"ok": False, "latency_ms": ms, "models": [], "error": str(e)}
        protos = p.available_protocols()
        if not protos:
            return {"ok": False, "latency_ms": 0, "models": [], "error": "未配置任何 API 端点 URL"}
        proto = protos[0]
        base = p.url_for(proto)
        client = self._client_for(p.proxy)
        headers = dict(p.headers)
        try:
            if proto in ("chat", "responses"):
                if p.api_key:
                    headers["Authorization"] = f"Bearer {p.api_key}"
                r = await client.get(f"{base}/models", headers=headers, timeout=15)
            elif proto == "anthropic":
                headers["anthropic-version"] = "2023-06-01"
                if p.api_key:
                    headers["x-api-key"] = p.api_key
                url = f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"
                r = await client.get(url, headers=headers, timeout=15)
            else:
                if p.api_key:
                    headers["x-goog-api-key"] = p.api_key
                r = await client.get(f"{base}/models", headers=headers, timeout=15)

            ms = int((time.monotonic() - t0) * 1000)
            if r.status_code >= 400:
                return {"ok": False, "latency_ms": ms, "models": [], "error": f"HTTP {r.status_code}: {r.text[:300]}"}
            data = r.json()
            found: list[str] = []
            if isinstance(data, dict) and isinstance(data.get("data"), list):
                for item in data["data"]:
                    if isinstance(item, dict) and item.get("id"):
                        found.append(str(item["id"]))
            elif isinstance(data, dict) and isinstance(data.get("models"), list):
                for item in data["models"]:
                    if isinstance(item, dict) and item.get("name"):
                        found.append(str(item["name"]).removeprefix("models/"))
            return {"ok": True, "latency_ms": ms, "models": sorted(set(found)), "error": None}
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            return {"ok": False, "latency_ms": ms, "models": [], "error": f"{type(e).__name__}: {e}"}

    # ---------- 本地 OpenAI 兼容代理（供 Codex CLI 与第三方工具直连内置网关） ----------

    async def proxy_chat_sse(self, body: dict[str, Any], session: str | None) -> AsyncIterator[str]:
        model = str(body.get("model") or "")
        messages = body.get("messages") or []
        effort = body.get("reasoning_effort")
        temperature = body.get("temperature")
        max_tokens = body.get("max_tokens") or body.get("max_completion_tokens")
        extra = {k: v for k, v in body.items() if k not in ("model", "messages", "stream", "stream_options", "reasoning_effort", "temperature", "max_tokens", "max_completion_tokens")}
        cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        async for kind, val in self.stream(
            model, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra
        ):
            if kind == "delta":
                chunk = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                         "choices": [{"index": 0, "delta": {"content": val}, "finish_reason": None}]}
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            elif kind == "reasoning":
                chunk = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model,
                         "choices": [{"index": 0, "delta": {"reasoning_content": val}, "finish_reason": None}]}
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            elif kind in ("done", "result"):
                res: CallResult = val
                if res.tool_calls:
                    tc_delta = [{"index": i, **tc} for i, tc in enumerate(res.tool_calls)]
                    chunk = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": res.model or model,
                             "choices": [{"index": 0, "delta": {"tool_calls": tc_delta}, "finish_reason": None}]}
                    yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                final = {
                    "id": cid, "object": "chat.completion.chunk", "created": created, "model": res.model or model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": res.finish_reason or "stop"}],
                    "usage": {
                        "prompt_tokens": res.usage.prompt,
                        "completion_tokens": res.usage.completion,
                        "total_tokens": res.usage.total,
                        "prompt_tokens_details": {"cached_tokens": res.usage.cached},
                    },
                }
                yield f"data: {json.dumps(final, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"

    async def proxy_chat_json(self, body: dict[str, Any], session: str | None) -> dict[str, Any]:
        model = str(body.get("model") or "")
        messages = body.get("messages") or []
        effort = body.get("reasoning_effort")
        temperature = body.get("temperature")
        max_tokens = body.get("max_tokens") or body.get("max_completion_tokens")
        extra = {k: v for k, v in body.items() if k not in ("model", "messages", "stream", "stream_options", "reasoning_effort", "temperature", "max_tokens", "max_completion_tokens")}
        res = await self.complete(
            model, messages, session=session, effort=effort, temperature=temperature, max_tokens=max_tokens, extra=extra
        )
        msg: dict[str, Any] = {"role": "assistant", "content": res.content}
        if res.tool_calls:
            msg["tool_calls"] = res.tool_calls
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": res.model or model,
            "choices": [{"index": 0, "message": msg, "finish_reason": res.finish_reason or "stop"}],
            "usage": {
                "prompt_tokens": res.usage.prompt,
                "completion_tokens": res.usage.completion,
                "total_tokens": res.usage.total,
                "prompt_tokens_details": {"cached_tokens": res.usage.cached},
            },
        }

    async def proxy_responses_sse(self, body: dict[str, Any], session: str | None) -> AsyncIterator[str]:
        """处理 Codex CLI 发来的流式 /v1/responses 请求：
        支持 Responses 协议的上游直通透传；否则自动翻译为 Chat/Anthropic/Gemini 再包装回 Responses SSE。"""
        self.check_budget()
        asked = str(body.get("model") or "")
        cands = self.resolve_candidates(asked, session, preferred_protocol="responses")
        route_id = f"rt-{uuid.uuid4().hex[:10]}"
        tries: list[dict[str, Any]] = []
        last_err: Exception | None = None

        for cand in cands:
            t0 = time.monotonic()
            self._publish_route(session, {
                "id": route_id, "asked": asked, "model": cand.catalog_model,
                "group": cand.group_id, "tries": list(tries),
            })
            if cand.protocol == "responses":
                emitted = False
                try:
                    fwd = {**body, "model": cand.model, "stream": True}
                    client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "responses", session)
                    headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
                    if cand.api_key and not is_plugin:
                        headers["Authorization"] = f"Bearer {cand.api_key}"
                    usage = Usage()
                    async with client.stream("POST", f"{base}/responses", json=fwd, headers=headers) as r:
                        if r.status_code >= 400:
                            text = (await r.aread()).decode("utf-8", "replace")
                            raise GatewayError(f"HTTP {r.status_code}: {text[:500]}", r.status_code)
                        async for line in r.aiter_lines():
                            emitted = True
                            if line.startswith("data:"):
                                raw = line[5:].strip()
                                if raw and raw != "[DONE]":
                                    try:
                                        ev = json.loads(raw)
                                        if ev.get("type") == "response.completed":
                                            usage = _usage_from_responses((ev.get("response") or {}).get("usage"))
                                    except ValueError:
                                        pass
                            yield line + "\n"
                    ms = int((time.monotonic() - t0) * 1000)
                    tries.append({"model": cand.catalog_model, "status": 200, "ms": ms})
                    self._publish_route(session, {
                        "id": route_id, "asked": asked, "model": cand.catalog_model,
                        "group": cand.group_id, "tries": list(tries),
                    })
                    if session:
                        self._affinity[(session, asked)] = (cand.provider.id, cand.key_name, cand.model)
                    await self._record_usage(cand, asked, session, usage, ms, 200)
                    return
                except Exception as e:
                    ms = int((time.monotonic() - t0) * 1000)
                    st = e.status if isinstance(e, GatewayError) else 502
                    tries.append({"model": cand.catalog_model, "status": st, "ms": ms})
                    last_err = e
                    if not emitted and self._should_failover(e):
                        self._mark_cooldown(cand, st)
                        continue
                    raise
            else:
                # 翻译桥接：非 Responses 上游 → Responses SSE
                msgs, extra = _responses_input_to_messages(body)
                eff = (body.get("reasoning") or {}).get("effort") if isinstance(body.get("reasoning"), dict) else None
                resp_id = f"resp_{uuid.uuid4().hex[:12]}"
                msg_id = f"msg_{uuid.uuid4().hex[:12]}"
                yield f"event: response.created\ndata: {json.dumps({'type': 'response.created', 'response': {'id': resp_id, 'status': 'in_progress', 'model': cand.catalog_model}}, ensure_ascii=False)}\n\n"
                text_started = False
                async for kind, val in self.stream(
                    cand.catalog_model, msgs, session=session, effort=eff,
                    temperature=body.get("temperature"), max_tokens=body.get("max_output_tokens"), extra=extra
                ):
                    if kind == "delta":
                        if not text_started:
                            text_started = True
                            yield f"event: response.output_item.added\ndata: {json.dumps({'type': 'response.output_item.added', 'output_index': 0, 'item': {'id': msg_id, 'type': 'message', 'role': 'assistant', 'status': 'in_progress', 'content': []}}, ensure_ascii=False)}\n\n"
                        yield f"event: response.output_text.delta\ndata: {json.dumps({'type': 'response.output_text.delta', 'item_id': msg_id, 'output_index': 0, 'content_index': 0, 'delta': val}, ensure_ascii=False)}\n\n"
                    elif kind in ("done", "result"):
                        res: CallResult = val
                        out_items: list[dict[str, Any]] = []
                        if res.content:
                            mitem = {"id": msg_id, "type": "message", "role": "assistant", "status": "completed",
                                     "content": [{"type": "output_text", "text": res.content}]}
                            out_items.append(mitem)
                            yield f"event: response.output_item.done\ndata: {json.dumps({'type': 'response.output_item.done', 'output_index': 0, 'item': mitem}, ensure_ascii=False)}\n\n"
                        for idx, tc in enumerate(res.tool_calls, start=len(out_items)):
                            fn = tc.get("function") or {}
                            fc = {"id": f"fc_{uuid.uuid4().hex[:8]}", "type": "function_call", "call_id": tc.get("id"),
                                  "name": fn.get("name"), "arguments": fn.get("arguments") or "{}", "status": "completed"}
                            out_items.append(fc)
                            yield f"event: response.output_item.added\ndata: {json.dumps({'type': 'response.output_item.added', 'output_index': idx, 'item': fc}, ensure_ascii=False)}\n\n"
                            yield f"event: response.output_item.done\ndata: {json.dumps({'type': 'response.output_item.done', 'output_index': idx, 'item': fc}, ensure_ascii=False)}\n\n"
                        completed = {
                            "type": "response.completed",
                            "response": {
                                "id": resp_id,
                                "status": "completed",
                                "model": res.model or cand.catalog_model,
                                "output": out_items,
                                "output_text": res.content,
                                "usage": {
                                    "input_tokens": res.usage.prompt,
                                    "output_tokens": res.usage.completion,
                                    "input_tokens_details": {"cached_tokens": res.usage.cached},
                                },
                            },
                        }
                        yield f"event: response.completed\ndata: {json.dumps(completed, ensure_ascii=False)}\n\n"
                        return
        raise last_err if isinstance(last_err, GatewayError) else GatewayError(str(last_err or "Responses 代理失败"))

    async def proxy_responses_json(self, body: dict[str, Any], session: str | None) -> dict[str, Any]:
        self.check_budget()
        asked = str(body.get("model") or "")
        cands = self.resolve_candidates(asked, session, preferred_protocol="responses")
        last_err: Exception | None = None
        for cand in cands:
            t0 = time.monotonic()
            if cand.protocol == "responses":
                try:
                    fwd = {**body, "model": cand.model, "stream": False}
                    client, base, host_headers, is_plugin = await self._resolve_endpoint(cand, "responses", session)
                    headers = {"Content-Type": "application/json", **cand.provider.headers, **host_headers}
                    if cand.api_key and not is_plugin:
                        headers["Authorization"] = f"Bearer {cand.api_key}"
                    r = await client.post(f"{base}/responses", json=fwd, headers=headers)
                    if r.status_code >= 400:
                        raise GatewayError(f"HTTP {r.status_code}: {r.text[:500]}", r.status_code)
                    data = r.json()
                    ms = int((time.monotonic() - t0) * 1000)
                    await self._record_usage(cand, asked, session, _usage_from_responses(data.get("usage")), ms, 200)
                    return data
                except Exception as e:
                    last_err = e
                    if self._should_failover(e):
                        self._mark_cooldown(cand, e.status if isinstance(e, GatewayError) else 502)
                        continue
                    raise
            else:
                msgs, extra = _responses_input_to_messages(body)
                eff = (body.get("reasoning") or {}).get("effort") if isinstance(body.get("reasoning"), dict) else None
                res = await self.complete(
                    cand.catalog_model, msgs, session=session, effort=eff,
                    temperature=body.get("temperature"), max_tokens=body.get("max_output_tokens"), extra=extra,
                )
                out_items: list[dict[str, Any]] = []
                if res.content:
                    out_items.append({"id": f"msg_{uuid.uuid4().hex[:8]}", "type": "message", "role": "assistant",
                                      "status": "completed", "content": [{"type": "output_text", "text": res.content}]})
                for tc in res.tool_calls:
                    fn = tc.get("function") or {}
                    out_items.append({"id": f"fc_{uuid.uuid4().hex[:8]}", "type": "function_call",
                                      "call_id": tc.get("id"), "name": fn.get("name"),
                                      "arguments": fn.get("arguments") or "{}", "status": "completed"})
                return {
                    "id": f"resp_{uuid.uuid4().hex[:12]}",
                    "object": "response",
                    "status": "completed",
                    "model": res.model or cand.catalog_model,
                    "output": out_items,
                    "output_text": res.content,
                    "usage": {
                        "input_tokens": res.usage.prompt,
                        "output_tokens": res.usage.completion,
                        "input_tokens_details": {"cached_tokens": res.usage.cached},
                    },
                }
        raise last_err if isinstance(last_err, GatewayError) else GatewayError(str(last_err or "Responses 代理失败"))
