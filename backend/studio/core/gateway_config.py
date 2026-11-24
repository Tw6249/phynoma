"""内置网关配置模型、供应商预设、模型元数据推断与密钥脱敏。"""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

KEEP_SECRET = "__KEEP_EXISTING__"

ProtocolName = Literal["chat", "responses", "anthropic", "gemini"]
RoutingMode = Literal["order", "round_robin", "weighted", "random"]
AffinityMode = Literal["", "session", "turn", "off", "strict"]
BudgetPeriod = Literal["5h", "day", "week", "month", "total"]
GatewayMode = Literal["builtin", "external"]
SearchProvider = Literal["duckduckgo", "tavily", "brave", "serper", "exa", "magpie"]


class KeyAccount(BaseModel):
    name: str = ""
    key: str = ""
    protocol: str = ""          # 可选：限定此 Key 只用于 chat / responses / anthropic / gemini
    weight: int = Field(default=1, ge=1, le=100)
    enabled: bool = True


class ModelMeta(BaseModel):
    display_name: str = ""
    context_window: int | None = None
    max_output_tokens: int | None = None
    reasoning_levels: list[str] = Field(default_factory=list)
    images: bool = False
    pricing: dict[str, str] | None = None   # prompt / completion / input_cache_read（美元/token）


class ProviderConfig(BaseModel):
    id: str = Field(min_length=1)
    name: str = ""
    preset: str = ""
    enabled: bool = True
    api_key: str = ""
    extra_keys: list[KeyAccount] = Field(default_factory=list)
    base_api: ProtocolName = "chat"
    chat_url: str = ""
    responses_url: str = ""
    anthropic_url: str = ""
    gemini_url: str = ""
    models: list[str] = Field(default_factory=list)
    model_meta: dict[str, ModelMeta] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    proxy: str = ""
    fallback: str = ""
    upstream_prefix: str = ""   # 桥接上游（如 Magpie 桥接 agy-cli）时，请求上游前自动补上的前缀
    plugin_id: str = ""         # 内置插件宿主托管的供应商 ID（source='plugin'）
    source: str = "manual"
    note: str = ""

    def is_plugin(self) -> bool:
        return self.source == "plugin" or bool(self.plugin_id)

    def all_keys(self, protocol: str | None = None) -> list[tuple[str, str, int]]:
        """返回 [(key_name, secret, weight)]，优先包含主 Key，随后附加启用的备用 Key。"""
        out: list[tuple[str, str, int]] = []
        if self.api_key:
            out.append(("default", self.api_key, 1))
        for idx, item in enumerate(self.extra_keys):
            if not item.enabled or not item.key:
                continue
            if protocol and item.protocol and item.protocol != protocol:
                continue
            out.append((item.name or f"key-{idx + 2}", item.key, max(1, item.weight)))
        return out

    def available_protocols(self) -> list[ProtocolName]:
        """按优先级返回该供应商配置了 URL 的协议列表。"""
        if self.is_plugin():
            return [self.base_api]
        mapping: dict[ProtocolName, str] = {
            "chat": self.chat_url,
            "responses": self.responses_url,
            "anthropic": self.anthropic_url,
            "gemini": self.gemini_url,
        }
        order: list[ProtocolName] = []
        if mapping.get(self.base_api):
            order.append(self.base_api)
        for proto in ("chat", "responses", "anthropic", "gemini"):
            if mapping[proto] and proto not in order:
                order.append(proto)  # type: ignore[arg-type]
        return order

    def url_for(self, protocol: ProtocolName) -> str:
        return {
            "chat": self.chat_url,
            "responses": self.responses_url,
            "anthropic": self.anthropic_url,
            "gemini": self.gemini_url,
        }[protocol].strip().rstrip("/")


class RoutingGroup(BaseModel):
    id: str = Field(min_length=1)
    name: str = ""
    members: list[str] = Field(default_factory=list)
    routing: RoutingMode = "order"
    weights: dict[str, int] = Field(default_factory=dict)
    affinity: AffinityMode = "session"
    effort: str = ""


class BudgetConfig(BaseModel):
    enabled: bool = False
    period: BudgetPeriod = "week"
    cost_limit_usd: float | None = Field(default=None, ge=0)
    token_limit: int | None = Field(default=None, ge=0)
    window_start: float = 0.0


class WebSearchConfig(BaseModel):
    provider: SearchProvider = "duckduckgo"
    api_key: str = ""
    base_url: str = ""


class GatewayConfig(BaseModel):
    mode: GatewayMode = "builtin"
    external_url: str = ""
    external_key: str = ""
    default_proxy: str = ""
    providers: list[ProviderConfig] = Field(default_factory=list)
    groups: list[RoutingGroup] = Field(default_factory=list)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    web_search: WebSearchConfig = Field(default_factory=WebSearchConfig)


# ---------- 供应商预设 ----------

PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_api": "chat",
        "chat_url": "https://api.deepseek.com/v1",
        "responses_url": "https://api.deepseek.com/v1",
        "anthropic_url": "https://api.deepseek.com/anthropic",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "website": "https://platform.deepseek.com",
    },
    "openai": {
        "id": "openai",
        "name": "OpenAI",
        "base_api": "responses",
        "chat_url": "https://api.openai.com/v1",
        "responses_url": "https://api.openai.com/v1",
        "models": ["gpt-5.4", "gpt-5.4-mini", "gpt-4o"],
        "website": "https://platform.openai.com",
    },
    "anthropic": {
        "id": "anthropic",
        "name": "Anthropic",
        "base_api": "anthropic",
        "anthropic_url": "https://api.anthropic.com",
        "models": ["claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5"],
        "website": "https://console.anthropic.com",
    },
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini",
        "base_api": "gemini",
        "gemini_url": "https://generativelanguage.googleapis.com/v1beta",
        "chat_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
        "website": "https://aistudio.google.com",
    },
    "openrouter": {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_api": "chat",
        "chat_url": "https://openrouter.ai/api/v1",
        "models": ["openai/gpt-4o", "anthropic/claude-sonnet-4", "google/gemini-2.5-pro"],
        "website": "https://openrouter.ai",
    },
    "moonshot": {
        "id": "moonshot",
        "name": "Moonshot (Kimi)",
        "base_api": "chat",
        "chat_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-k2-0905-preview", "moonshot-v1-128k"],
        "website": "https://platform.moonshot.cn",
    },
    "zhipu": {
        "id": "zhipu",
        "name": "智谱 AI (GLM)",
        "base_api": "chat",
        "chat_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4.5", "glm-4.5-air"],
        "website": "https://open.bigmodel.cn",
    },
    "qwen": {
        "id": "qwen",
        "name": "通义千问 (DashScope)",
        "base_api": "chat",
        "chat_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen3-max", "qwen3-coder-plus", "qwen-plus"],
        "website": "https://dashscope.console.aliyun.com",
    },
    "volcengine": {
        "id": "volcengine",
        "name": "火山方舟 (Ark)",
        "base_api": "chat",
        "chat_url": "https://ark.cn-beijing.volces.com/api/v3",
        "models": ["doubao-seed-1-6-250615", "deepseek-v3-250324"],
        "website": "https://console.volcengine.com/ark",
    },
    "minimax": {
        "id": "minimax",
        "name": "MiniMax",
        "base_api": "chat",
        "chat_url": "https://api.minimaxi.com/v1",
        "models": ["MiniMax-M1", "MiniMax-Text-01"],
        "website": "https://platform.minimaxi.com",
    },
    "custom_chat": {
        "id": "custom",
        "name": "自定义 OpenAI Chat",
        "base_api": "chat",
        "chat_url": "https://api.example.com/v1",
        "models": [],
        "website": "",
    },
    "custom_responses": {
        "id": "custom-responses",
        "name": "自定义 OpenAI Responses",
        "base_api": "responses",
        "responses_url": "https://api.example.com/v1",
        "models": [],
        "website": "",
    },
    "magpie_bridge": {
        "id": "magpie-bridge",
        "name": "本地 Magpie 桥接",
        "base_api": "chat",
        "chat_url": "http://127.0.0.1:3425/v1",
        "responses_url": "http://127.0.0.1:3425/v1",
        "models": [],
        "website": "",
    },
}


# ---------- 常见模型默认元数据（上下文、推理档位、多模态、估算定价 $/token） ----------

def _price(prompt_per_m: float, completion_per_m: float, cache_per_m: float | None = None) -> dict[str, str]:
    out = {
        "prompt": f"{prompt_per_m / 1_000_000:.10f}".rstrip("0").rstrip("."),
        "completion": f"{completion_per_m / 1_000_000:.10f}".rstrip("0").rstrip("."),
    }
    if cache_per_m is not None:
        out["input_cache_read"] = f"{cache_per_m / 1_000_000:.10f}".rstrip("0").rstrip(".")
    return out


def infer_model_meta(model_name: str, existing: ModelMeta | None = None) -> ModelMeta:
    """为未显式提供元数据的模型补充合理的上下文窗口、推理档位、视觉与参考价格。"""
    low = model_name.lower()
    inferred = ModelMeta(display_name=model_name, context_window=128_000, max_output_tokens=16_384)

    if "deepseek" in low:
        inferred.context_window = 128_000
        inferred.max_output_tokens = 32_768
        inferred.reasoning_levels = ["low", "medium", "high"]
        if "pro" in low or "reasoner" in low or "r1" in low:
            inferred.pricing = _price(0.55, 2.19, 0.14)
        else:
            inferred.pricing = _price(0.27, 1.10, 0.07)
    elif re.search(r"\b(gpt-5|gpt-6|o1|o3|o4|codex)", low):
        inferred.context_window = 400_000 if ("gpt-5" in low or "gpt-6" in low) else 200_000
        inferred.max_output_tokens = 65_536
        inferred.reasoning_levels = ["low", "medium", "high", "xhigh"]
        inferred.images = True
        if "mini" in low or "nano" in low or "astra" in low:
            inferred.pricing = _price(0.40, 1.60, 0.10)
        else:
            inferred.pricing = _price(2.00, 8.00, 0.50)
    elif "gpt-4o" in low:
        inferred.context_window = 128_000
        inferred.max_output_tokens = 16_384
        inferred.images = True
        inferred.pricing = _price(2.50, 10.00, 1.25) if "mini" not in low else _price(0.15, 0.60, 0.075)
    elif "claude" in low:
        inferred.context_window = 200_000
        inferred.max_output_tokens = 32_768
        inferred.reasoning_levels = ["low", "medium", "high"]
        inferred.images = True
        if "opus" in low:
            inferred.pricing = _price(15.0, 75.0, 1.5)
        elif "haiku" in low:
            inferred.pricing = _price(0.80, 4.0, 0.08)
        else:
            inferred.pricing = _price(3.0, 15.0, 0.30)
    elif "gemini" in low:
        inferred.context_window = 1_000_000
        inferred.max_output_tokens = 65_536
        inferred.reasoning_levels = ["low", "medium", "high"]
        inferred.images = True
        if "flash" in low or "lite" in low or "hydrogen" in low:
            inferred.pricing = _price(0.15, 0.60, 0.04)
        else:
            inferred.pricing = _price(1.25, 10.0, 0.31)
    elif "qwen" in low or "kimi" in low or "glm" in low or "minimax" in low or "doubao" in low:
        inferred.context_window = 128_000
        inferred.max_output_tokens = 16_384
        inferred.reasoning_levels = ["low", "medium", "high"]
        inferred.pricing = _price(0.50, 2.00, 0.15)

    if existing is None:
        return inferred
    return ModelMeta(
        display_name=existing.display_name or inferred.display_name,
        context_window=existing.context_window or inferred.context_window,
        max_output_tokens=existing.max_output_tokens or inferred.max_output_tokens,
        reasoning_levels=existing.reasoning_levels if existing.reasoning_levels else inferred.reasoning_levels,
        images=existing.images or inferred.images,
        pricing=existing.pricing or inferred.pricing,
    )


# ---------- 密钥脱敏与安全合并 ----------

def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    s = secret.strip()
    if len(s) <= 8:
        return "•" * len(s)
    return f"{s[:4]}…{s[-4:]}"


def is_masked_or_keep(val: str) -> bool:
    if val == KEEP_SECRET:
        return True
    return "…" in val or val.startswith("••")


def redact_provider(p: ProviderConfig) -> dict[str, Any]:
    d = p.model_dump()
    d["has_key"] = bool(p.api_key)
    d["api_key_masked"] = mask_secret(p.api_key)
    d["api_key"] = ""
    redacted_extra = []
    for item in p.extra_keys:
        ed = item.model_dump()
        ed["has_key"] = bool(item.key)
        ed["key_masked"] = mask_secret(item.key)
        ed["key"] = ""
        redacted_extra.append(ed)
    d["extra_keys"] = redacted_extra
    return d


def redact_config(cfg: GatewayConfig) -> dict[str, Any]:
    d = cfg.model_dump()
    d["external_key_masked"] = mask_secret(cfg.external_key)
    d["has_external_key"] = bool(cfg.external_key)
    d["external_key"] = ""
    d["providers"] = [redact_provider(p) for p in cfg.providers]
    ws = d["web_search"]
    ws["has_key"] = bool(cfg.web_search.api_key)
    ws["api_key_masked"] = mask_secret(cfg.web_search.api_key)
    ws["api_key"] = ""
    return d


def slugify_id(raw: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", (raw or "").strip().lower()).strip("-")
    return s or "provider"


# ---------- 周期预算时间窗口 ----------

def budget_window(period: BudgetPeriod, now_ts: float | None = None, manual_start: float = 0.0) -> tuple[float, str | None]:
    """计算当前周期的起点时间戳与下次重置 ISO 时间。"""
    now = datetime.fromtimestamp(now_ts) if now_ts is not None else datetime.now().astimezone()
    if now.tzinfo is None:
        now = now.astimezone()
    if period == "total":
        return max(0.0, float(manual_start or 0.0)), None
    if period == "5h":
        start_hour = (now.hour // 5) * 5
        start = now.replace(hour=start_hour, minute=0, second=0, microsecond=0)
        reset = start + timedelta(hours=5)
    elif period == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        reset = start + timedelta(days=1)
    elif period == "week":
        monday = now - timedelta(days=now.weekday())
        start = monday.replace(hour=0, minute=0, second=0, microsecond=0)
        reset = start + timedelta(days=7)
    else:  # month
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if start.month == 12:
            reset = start.replace(year=start.year + 1, month=1)
        else:
            reset = start.replace(month=start.month + 1)
    since = max(start.timestamp(), float(manual_start or 0.0))
    return since, reset.isoformat()
