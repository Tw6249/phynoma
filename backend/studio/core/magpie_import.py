"""Magpie 配置导入与备份解包/导出：

- 完整兼容 Magpie 加密备份（.magpie-backup：PBKDF2-SHA256 + AES-256-GCM + envelope AAD）
- 支持明文 providers.json、Studio 导出 JSON 与本机 ~/.config/magpie 一键扫描导入
- 自动识别直连 API 供应商、缺 Key 供应商与 OAuth/插件供应商，并支持可选本地桥接
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import time
from typing import Any, Literal

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .gateway_config import (
    BudgetConfig,
    GatewayConfig,
    KeyAccount,
    ModelMeta,
    PROVIDER_PRESETS,
    ProviderConfig,
    RoutingGroup,
    WebSearchConfig,
    mask_secret,
    slugify_id,
)

BACKUP_FORMAT = "magpie-backup"
STUDIO_FORMAT = "studio-gateway"
BACKUP_ITERATIONS = 600_000

KNOWN_OAUTH_PROVIDERS = {
    "claude", "codex", "antigravity", "agy-cli", "kiro", "devin",
    "copilot", "github-copilot", "cursor", "windsurf", "qwen-oauth", "trae",
}


class BackupError(ValueError):
    pass


class BackupPassphraseRequired(BackupError):
    pass


class BackupWrongPassphrase(BackupError):
    pass


class BackupFormatError(BackupError):
    pass


# ---------- .magpie-backup 加解密（与 yetone/magpie internal/backup/backup.go 字节级兼容） ----------

def _strip_bom(raw: bytes) -> bytes:
    return raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw


def _envelope_aad(fmt: str, version: int, kdf: str, iterations: int, salt: bytes) -> bytes:
    return f"{fmt}/{version}/{kdf}/{iterations}/{salt.hex()}".encode("utf-8")


def is_magpie_backup(data: dict[str, Any]) -> bool:
    return isinstance(data, dict) and data.get("format") == BACKUP_FORMAT and "data" in data and "salt" in data


def open_magpie_backup(raw: bytes, passphrase: str) -> dict[str, Any]:
    """解密 Magpie 导出的 .magpie-backup 文件，返回明文 Bundle 字典。"""
    try:
        env = json.loads(_strip_bom(raw).decode("utf-8"))
    except Exception as e:
        raise BackupFormatError(f"无法解析备份文件 JSON：{e}") from e

    if not isinstance(env, dict) or env.get("format") != BACKUP_FORMAT:
        raise BackupFormatError("不是有效的 .magpie-backup 文件")
    version = env.get("version")
    kdf = env.get("kdf")
    iterations = env.get("iterations")
    if version != 1 or kdf != "pbkdf2-sha256":
        raise BackupFormatError(f"不支持的备份版本或加密算法：version={version}, kdf={kdf}")
    if not isinstance(iterations, int) or iterations < 100_000 or iterations > 10_000_000:
        raise BackupFormatError("备份文件迭代次数异常，可能已损坏")
    if not passphrase:
        raise BackupPassphraseRequired("该文件为加密的 .magpie-backup，请输入导出时设置的口令")

    try:
        salt = base64.b64decode(env["salt"])
        nonce = base64.b64decode(env["nonce"])
        ciphertext = base64.b64decode(env["data"])
    except Exception as e:
        raise BackupFormatError(f"备份文件密文字段损坏：{e}") from e

    if len(nonce) != 12 or len(salt) < 16:
        raise BackupFormatError("备份文件 nonce/salt 长度无效")

    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations, dklen=32)
    aad = _envelope_aad(BACKUP_FORMAT, version, kdf, iterations, salt)
    try:
        plain = AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as e:
        raise BackupWrongPassphrase("口令错误，或备份文件已被篡改") from e

    try:
        bundle = json.loads(plain.decode("utf-8"))
    except Exception as e:
        raise BackupFormatError(f"解密后内容不是合法 JSON：{e}") from e
    if not isinstance(bundle, dict):
        raise BackupFormatError("备份内容格式无效")
    return bundle


def seal_magpie_backup(bundle: dict[str, Any], passphrase: str, *, iterations: int = BACKUP_ITERATIONS) -> bytes:
    """按 Magpie .magpie-backup 规范加密封装 Bundle，便于跨机器备份与互通。"""
    if not passphrase:
        raise BackupPassphraseRequired("加密导出必须提供口令")
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations, dklen=32)
    aad = _envelope_aad(BACKUP_FORMAT, 1, "pbkdf2-sha256", iterations, salt)
    plain = json.dumps(bundle, ensure_ascii=False).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plain, aad)
    env = {
        "format": BACKUP_FORMAT,
        "version": 1,
        "kdf": "pbkdf2-sha256",
        "iterations": iterations,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "data": base64.b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(env, ensure_ascii=False, indent=2).encode("utf-8")


# ---------- Magpie 结构转换 ----------

def magpie_config_dir() -> Path:
    if xdg := os.getenv("XDG_CONFIG_HOME"):
        return Path(xdg) / "magpie"
    return Path.home() / ".config" / "magpie"


def _resolve_proxy(raw_proxy: str, proxies_map: dict[str, str]) -> str:
    p = (raw_proxy or "").strip()
    if p.startswith("@") and p[1:] in proxies_map:
        return proxies_map[p[1:]]
    return p


def _parse_proxies(raw: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, str) and v.strip():
                out[str(k)] = v.strip()
            elif isinstance(v, dict) and v.get("url"):
                out[str(k)] = str(v["url"]).strip()
    elif isinstance(raw, list):
        for px in raw:
            if isinstance(px, dict) and px.get("id") and px.get("url"):
                out[str(px["id"])] = str(px["url"]).strip()
    return out


def _normalize_routing(raw: str | None) -> Literal["order", "round_robin", "weighted", "random"]:
    val = (raw or "order").strip().lower().replace("-", "_")
    if val in ("round_robin", "roundrobin", "rr"):
        return "round_robin"
    if val in ("weighted", "weight"):
        return "weighted"
    if val == "random":
        return "random"
    return "order"


def _normalize_affinity(raw: str | None) -> Literal["", "session", "turn", "off", "strict"]:
    val = (raw or "session").strip().lower()
    if val in ("", "session", "turn", "off", "strict"):
        return val  # type: ignore[return-value]
    return "session"


def _normalize_period(raw: str | None) -> Literal["5h", "day", "week", "month", "total"]:
    val = (raw or "week").strip().lower()
    if val in ("5h", "day", "week", "month", "total"):
        return val  # type: ignore[return-value]
    if val.endswith("d"):
        return "day"
    if val.endswith("h"):
        return "5h"
    return "week"


def _extract_plugin_model_meta(cfg_dir: Path) -> dict[str, dict[str, ModelMeta]]:
    """尝试从本机 plugin-providers.json 提取模型上下文、推理档位与价格元数据。"""
    out: dict[str, dict[str, ModelMeta]] = {}
    path = cfg_dir / "plugin-providers.json"
    if not path.is_file():
        return out
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return out
    items = raw if isinstance(raw, list) else (list(raw.values()) if isinstance(raw, dict) else [])
    for entry in items:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("id") or "").strip()
        models = entry.get("models")
        if not pid or not isinstance(models, list):
            continue
        bucket = out.setdefault(pid, {})
        for m in models:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            mid = str(m["id"])
            pricing: dict[str, str] | None = None
            cost = m.get("cost")
            if isinstance(cost, dict):
                inp = cost.get("input") or 0
                outp = cost.get("output") or 0
                if inp or outp:
                    # plugin-providers.json 的 cost 通常是 $/1M tokens
                    pricing = {
                        "prompt": str(float(inp) / 1_000_000),
                        "completion": str(float(outp) / 1_000_000),
                    }
                    cache = cost.get("cache")
                    if isinstance(cache, dict) and cache.get("read"):
                        pricing["input_cache_read"] = str(float(cache["read"]) / 1_000_000)
            bucket[mid] = ModelMeta(
                display_name=str(m.get("name") or mid),
                context_window=int(m["context"]) if m.get("context") else None,
                max_output_tokens=int(m["output"]) if m.get("output") else None,
                reasoning_levels=["low", "medium", "high"] if m.get("reasoning") else [],
                images=bool(m.get("image")),
                pricing=pricing,
            )
    return out


def convert_magpie_provider(
    raw: dict[str, Any],
    *,
    proxies_map: dict[str, str] | None = None,
    plugin_meta: dict[str, dict[str, ModelMeta]] | None = None,
    source: str = "magpie-import",
) -> tuple[ProviderConfig, str]:
    """把单条 Magpie Provider 转成 ProviderConfig，并返回状态分类：
    ready | needs_key | oauth_plugin | disabled
    """
    proxies_map = proxies_map or {}
    pid = str(raw.get("id") or "").strip()
    if not pid:
        pid = slugify_id(str(raw.get("name") or "provider"))
    preset_key = str(raw.get("preset") or "").strip().lower()
    preset = PROVIDER_PRESETS.get(preset_key) or PROVIDER_PRESETS.get(pid.lower()) or {}

    off = bool(raw.get("off"))
    hidden = bool(raw.get("hidden"))
    api_key = str(raw.get("key") or "").strip()

    extra_keys: list[KeyAccount] = []
    for idx, kitem in enumerate(raw.get("keys") or []):
        if not isinstance(kitem, dict):
            continue
        kval = str(kitem.get("key") or "").strip()
        extra_keys.append(KeyAccount(
            name=str(kitem.get("name") or f"key-{idx + 2}"),
            key=kval,
            protocol=str(kitem.get("protocol") or ""),
            weight=max(1, int(kitem.get("weight") or 1)),
            enabled=not bool(kitem.get("off")),
        ))

    chat_url = str(raw.get("chat") or "").strip()
    responses_url = str(raw.get("responses") or "").strip()
    anthropic_url = str(raw.get("anthropic") or "").strip()
    gemini_url = str(raw.get("gemini") or "").strip()

    # 如果来自已知预设且 URL 留空，补上预设的默认端点
    if preset and not (chat_url or responses_url or anthropic_url or gemini_url):
        chat_url = str(preset.get("chat_url") or "")
        responses_url = str(preset.get("responses_url") or "")
        anthropic_url = str(preset.get("anthropic_url") or "")
        gemini_url = str(preset.get("gemini_url") or "")

    base_api_raw = str(raw.get("baseAPI") or "").strip().lower()
    if base_api_raw in ("chat", "responses", "anthropic", "gemini"):
        base_api = base_api_raw
    elif chat_url:
        base_api = "chat"
    elif responses_url:
        base_api = "responses"
    elif anthropic_url:
        base_api = "anthropic"
    elif gemini_url:
        base_api = "gemini"
    else:
        base_api = "chat"

    raw_models = raw.get("models") or []
    models = [str(m).strip() for m in raw_models if str(m).strip()]
    if not models and preset.get("models") and (api_key or extra_keys):
        models = list(preset["models"])

    headers = {str(k): str(v) for k, v in (raw.get("headers") or {}).items() if k} if isinstance(raw.get("headers"), dict) else {}
    proxy = _resolve_proxy(str(raw.get("proxy") or ""), proxies_map)
    fallback = str(raw.get("fallback") or "").strip()
    has_url = bool(chat_url or responses_url or anthropic_url or gemini_url)
    has_any_key = bool(api_key or any(k.key and k.enabled for k in extra_keys))

    is_oauth = (pid.lower() in KNOWN_OAUTH_PROVIDERS) or (not has_url and not has_any_key and bool(models))
    if is_oauth:
        status = "disabled" if (off or hidden) else "oauth_plugin"
        note = "Magpie OAuth/插件供应商（无静态 API Key，可在导入时勾选「本地 Magpie 桥接」或改用直连 API 供应商）"
    elif off or (hidden and not has_any_key):
        status = "disabled"
        note = "在 Magpie 中已禁用或隐藏"
    elif has_any_key and has_url:
        status = "ready"
        note = ""
    else:
        status = "needs_key"
        note = "缺少 API Key（备份未包含密钥或尚未填写）"

    meta = dict((plugin_meta or {}).get(pid, {}))
    provider = ProviderConfig(
        id=pid,
        name=str(raw.get("name") or preset.get("name") or pid),
        preset=preset_key,
        enabled=(status == "ready") and not off,
        api_key=api_key,
        extra_keys=extra_keys,
        base_api=base_api,  # type: ignore[arg-type]
        chat_url=chat_url,
        responses_url=responses_url,
        anthropic_url=anthropic_url,
        gemini_url=gemini_url,
        models=models,
        model_meta=meta,
        headers=headers,
        proxy=proxy,
        fallback=fallback,
        source=source,
        note=note,
    )
    return provider, status


def convert_magpie_group(raw: dict[str, Any]) -> RoutingGroup | None:
    gid = str(raw.get("id") or "").strip()
    if not gid:
        return None
    members = [str(m).strip() for m in (raw.get("members") or []) if str(m).strip()]
    weights_raw = raw.get("weights") or {}
    weights = {str(k): max(1, int(v)) for k, v in weights_raw.items() if isinstance(v, (int, float)) and v > 0} if isinstance(weights_raw, dict) else {}
    return RoutingGroup(
        id=gid,
        name=str(raw.get("name") or gid),
        members=members,
        routing=_normalize_routing(raw.get("routing")),
        weights=weights,
        affinity=_normalize_affinity(raw.get("affinity")),
        effort=str(raw.get("effort") or ""),
    )


def extract_magpie_budget(gateway_keys: list[dict[str, Any]] | None) -> BudgetConfig | None:
    """从 Magpie gatewayKeys / caller-keys.json 中提取 Multi-Agent Studio（或首个有限额 Key）的周期预算。"""
    if not gateway_keys:
        return None
    ordered = sorted(
        [k for k in gateway_keys if isinstance(k, dict)],
        key=lambda k: (0 if "studio" in str(k.get("name") or "").lower() else 1),
    )
    for item in ordered:
        lim = item.get("limit")
        if not lim and isinstance(item.get("limits"), list) and item["limits"]:
            lim = item["limits"][0]
        if not isinstance(lim, dict):
            continue
        cost = lim.get("cost") if lim.get("cost") is not None else lim.get("costLimit")
        tokens = lim.get("tokens") if lim.get("tokens") is not None else lim.get("tokenLimit")
        if cost is None and tokens is None:
            continue
        return BudgetConfig(
            enabled=True,
            period=_normalize_period(lim.get("period")),
            cost_limit_usd=float(cost) if cost is not None else None,
            token_limit=int(tokens) if tokens is not None else None,
            window_start=0.0,
        )
    return None


def extract_magpie_search(searches: list[dict[str, Any]] | None) -> WebSearchConfig | None:
    if not searches:
        return None
    for item in searches:
        if not isinstance(item, dict) or item.get("off"):
            continue
        key = str(item.get("key") or "").strip()
        kind = str(item.get("id") or item.get("provider") or item.get("preset") or "").strip().lower()
        if not key:
            continue
        for known in ("tavily", "brave", "serper", "exa"):
            if known in kind:
                return WebSearchConfig(
                    provider=known,  # type: ignore[arg-type]
                    api_key=key,
                    base_url=str(item.get("url") or item.get("baseUrl") or ""),
                )
    return None


# ---------- 统一解析与预览 ----------

def parse_import_bytes(
    raw: bytes,
    *,
    passphrase: str = "",
    plugin_meta: dict[str, dict[str, ModelMeta]] | None = None,
    extra_proxies: dict[str, str] | None = None,
    source_label: str = "file",
) -> dict[str, Any]:
    """解析任意支持的配置文件（.magpie-backup / Magpie providers.json / Studio JSON）。"""
    clean = _strip_bom(raw)
    try:
        top = json.loads(clean.decode("utf-8"))
    except Exception as e:
        raise BackupFormatError(f"无法解析 JSON 文件：{e}") from e

    detected_format = "magpie-json"
    source_app = ""
    created_at = ""
    has_keys_flag: bool | None = None
    budget: BudgetConfig | None = None
    web_search: WebSearchConfig | None = None
    proxies_map: dict[str, str] = dict(extra_proxies or {})
    providers_out: list[tuple[ProviderConfig, str]] = []
    groups_out: list[RoutingGroup] = []

    if isinstance(top, dict) and is_magpie_backup(top):
        bundle = open_magpie_backup(clean, passphrase)
        detected_format = "magpie-backup"
        source_app = str(bundle.get("app") or "magpie")
        created_at = str(bundle.get("created") or "")
        has_keys_flag = bool(bundle.get("keys", True))
        proxies_map.update(_parse_proxies(bundle.get("proxies")))
        for rp in bundle.get("providers") or []:
            if isinstance(rp, dict):
                providers_out.append(
                    convert_magpie_provider(rp, proxies_map=proxies_map, plugin_meta=plugin_meta, source="magpie-backup")
                )
        for rg in bundle.get("groups") or []:
            if isinstance(rg, dict):
                g = convert_magpie_group(rg)
                if g:
                    groups_out.append(g)
        budget = extract_magpie_budget(bundle.get("gatewayKeys"))
        web_search = extract_magpie_search(bundle.get("searches"))

    elif isinstance(top, dict) and top.get("format") == STUDIO_FORMAT:
        detected_format = STUDIO_FORMAT
        source_app = str(top.get("app") or "multiagent-studio")
        created_at = str(top.get("created") or "")
        cfg = GatewayConfig.model_validate(top.get("config") or {})
        for p in cfg.providers:
            has_key = bool(p.api_key or any(k.key and k.enabled for k in p.extra_keys))
            status = "ready" if (has_key or p.upstream_prefix) and p.available_protocols() else "needs_key"
            providers_out.append((p, status))
        groups_out = list(cfg.groups)
        if cfg.budget.enabled or cfg.budget.cost_limit_usd is not None:
            budget = cfg.budget
        if cfg.web_search.api_key:
            web_search = cfg.web_search

    elif isinstance(top, dict) and ("providers" in top or "groups" in top):
        detected_format = "magpie-providers"
        proxies_map.update(_parse_proxies(top.get("proxies")))
        for rp in top.get("providers") or []:
            if isinstance(rp, dict):
                providers_out.append(
                    convert_magpie_provider(rp, proxies_map=proxies_map, plugin_meta=plugin_meta, source=source_label)
                )
        for rg in top.get("groups") or []:
            if isinstance(rg, dict):
                g = convert_magpie_group(rg)
                if g:
                    groups_out.append(g)
        if isinstance(top.get("gatewayKeys"), list):
            budget = extract_magpie_budget(top.get("gatewayKeys"))
        if isinstance(top.get("searches"), list):
            web_search = extract_magpie_search(top.get("searches"))

    elif isinstance(top, list):
        detected_format = "provider-list"
        for rp in top:
            if isinstance(rp, dict):
                providers_out.append(
                    convert_magpie_provider(rp, plugin_meta=plugin_meta, source=source_label)
                )
    else:
        raise BackupFormatError("无法识别的配置格式：请提供 .magpie-backup、Magpie providers.json 或 Studio 导出 JSON")

    return {
        "format": detected_format,
        "app": source_app,
        "created": created_at,
        "has_keys": has_keys_flag,
        "providers": providers_out,
        "groups": groups_out,
        "budget": budget,
        "web_search": web_search,
    }


def build_import_preview(parsed: dict[str, Any]) -> dict[str, Any]:
    """生成前端可直接渲染的脱敏导入预览。"""
    providers_preview = []
    ready_ids: set[str] = set()
    oauth_ids: set[str] = set()
    for p, status in parsed["providers"]:
        if status == "ready":
            ready_ids.add(p.id)
        elif status == "oauth_plugin":
            oauth_ids.add(p.id)
        providers_preview.append({
            "id": p.id,
            "name": p.name or p.id,
            "preset": p.preset,
            "status": status,
            "enabled": p.enabled,
            "base_api": p.base_api,
            "protocols": p.available_protocols(),
            "models": p.models,
            "has_key": bool(p.api_key or any(k.key for k in p.extra_keys)),
            "key_masked": mask_secret(p.api_key),
            "extra_keys_count": len(p.extra_keys),
            "note": p.note,
            "selected_default": status == "ready",
        })

    groups_preview = []
    for g in parsed["groups"]:
        oauth_members = []
        for m in g.members:
            prefix = m.split("/", 1)[0] if "/" in m else ""
            if prefix in oauth_ids:
                oauth_members.append(m)
        groups_preview.append({
            "id": g.id,
            "name": g.name or g.id,
            "members": g.members,
            "routing": g.routing,
            "affinity": g.affinity,
            "oauth_members": oauth_members,
        })

    budget = parsed.get("budget")
    web_search = parsed.get("web_search")
    return {
        "format": parsed["format"],
        "app": parsed.get("app") or "",
        "created": parsed.get("created") or "",
        "has_keys": parsed.get("has_keys"),
        "counts": {
            "total_providers": len(providers_preview),
            "ready": sum(1 for x in providers_preview if x["status"] == "ready"),
            "needs_key": sum(1 for x in providers_preview if x["status"] == "needs_key"),
            "oauth_plugin": sum(1 for x in providers_preview if x["status"] == "oauth_plugin"),
            "disabled": sum(1 for x in providers_preview if x["status"] == "disabled"),
            "groups": len(groups_preview),
        },
        "providers": providers_preview,
        "groups": groups_preview,
        "budget": budget.model_dump() if isinstance(budget, BudgetConfig) else None,
        "web_search": {
            "provider": web_search.provider,
            "has_key": bool(web_search.api_key),
            "key_masked": mask_secret(web_search.api_key),
        } if isinstance(web_search, WebSearchConfig) else None,
    }


def load_local_magpie() -> dict[str, Any]:
    """扫描本机 ~/.config/magpie 并返回完整解析结果与运行状态。"""
    cfg_dir = magpie_config_dir()
    providers_file = cfg_dir / "providers.json"
    if not providers_file.is_file():
        return {"found": False, "config_dir": str(cfg_dir), "gateway_url": "http://127.0.0.1:3425"}

    port = 3425
    settings_file = cfg_dir / "settings.json"
    if settings_file.is_file():
        try:
            port = int(json.loads(settings_file.read_text(encoding="utf-8-sig")).get("port") or port)
        except Exception:
            pass
    gateway_url = f"http://127.0.0.1:{port}"
    gw_file = cfg_dir / "gateway.json"
    if gw_file.is_file():
        try:
            addr = json.loads(gw_file.read_text(encoding="utf-8-sig")).get("addr")
            if addr:
                gateway_url = addr if str(addr).startswith("http") else f"http://{addr}"
        except Exception:
            pass

    plugin_meta = _extract_plugin_model_meta(cfg_dir)
    extra_proxies: dict[str, str] = {}
    proxies_file = cfg_dir / "proxies.json"
    if proxies_file.is_file():
        try:
            extra_proxies = _parse_proxies(json.loads(proxies_file.read_text(encoding="utf-8-sig")))
        except Exception:
            pass
    parsed = parse_import_bytes(
        providers_file.read_bytes(),
        plugin_meta=plugin_meta,
        extra_proxies=extra_proxies,
        source_label="magpie-local",
    )

    caller_keys_file = cfg_dir / "caller-keys.json"
    if caller_keys_file.is_file():
        try:
            ck = json.loads(caller_keys_file.read_text(encoding="utf-8-sig"))
            if isinstance(ck, list):
                parsed["budget"] = extract_magpie_budget(ck)
        except Exception:
            pass

    search_file = cfg_dir / "plugin-searches.json"
    if search_file.is_file() and not parsed.get("web_search"):
        try:
            sd = json.loads(search_file.read_text(encoding="utf-8-sig"))
            if isinstance(sd, list):
                parsed["web_search"] = extract_magpie_search(sd)
        except Exception:
            pass

    return {
        "found": True,
        "config_dir": str(cfg_dir),
        "gateway_url": gateway_url.rstrip("/"),
        "parsed": parsed,
        "preview": build_import_preview(parsed),
    }


def apply_import(
    current: GatewayConfig,
    parsed: dict[str, Any],
    *,
    provider_ids: list[str] | None = None,
    include_keys: bool = True,
    import_groups: bool = True,
    import_budget: bool = True,
    import_search: bool = True,
    strategy: Literal["merge", "replace"] = "merge",
    bridge_oauth: bool = False,
    bridge_url: str = "http://127.0.0.1:3425",
    bridge_key: str = "magpie-multiagent-studio",
) -> tuple[GatewayConfig, dict[str, Any]]:
    """把解析后的配置合并或替换到当前 GatewayConfig 中。"""
    next_cfg = current.model_copy(deep=True)
    existing_by_id = {p.id: p for p in next_cfg.providers}
    if strategy == "replace":
        next_cfg.providers = []
        if import_groups:
            next_cfg.groups = []

    selected = set(provider_ids) if provider_ids is not None else None
    added_p = 0
    updated_p = 0
    bridged_p: list[str] = []
    warnings: list[str] = []

    target_providers: dict[str, ProviderConfig] = {p.id: p for p in next_cfg.providers}
    oauth_map: dict[str, ProviderConfig] = {}

    for p, status in parsed["providers"]:
        if status == "oauth_plugin":
            oauth_map[p.id] = p
        if selected is not None:
            if p.id not in selected:
                continue
        else:
            if status != "ready":
                continue

        cand = p.model_copy(deep=True)
        if status == "oauth_plugin":
            if bridge_oauth:
                root = bridge_url.rstrip("/")
                v1 = root if root.endswith("/v1") else f"{root}/v1"
                cand.base_api = "chat"
                cand.chat_url = v1
                cand.responses_url = v1
                cand.api_key = bridge_key or "magpie-multiagent-studio"
                cand.upstream_prefix = f"{cand.id}/"
                cand.enabled = True
                cand.source = "magpie-bridge"
                cand.note = f"通过本地 Magpie 桥接（{v1}）"
                bridged_p.append(cand.id)
            else:
                warnings.append(f"供应商 {cand.id} 依赖 Magpie OAuth/插件登录，已保留但默认禁用（可开启桥接或改用直连 API）")
                cand.enabled = False

        if not include_keys and cand.source != "magpie-bridge":
            cand.api_key = ""
            for ek in cand.extra_keys:
                ek.key = ""

        prev = existing_by_id.get(cand.id)
        if prev is not None:
            # 如果导入源不含密钥，尽量保留本机已填密钥
            if not cand.api_key and prev.api_key and strategy == "merge":
                cand.api_key = prev.api_key
            if not cand.extra_keys and prev.extra_keys and strategy == "merge":
                cand.extra_keys = prev.extra_keys
            updated_p += 1
        else:
            added_p += 1
        target_providers[cand.id] = cand

    # 如果勾选了 bridge_oauth，且路由组引用了某个未显式选中的 oauth 供应商，也自动建桥
    if bridge_oauth and import_groups:
        for g in parsed["groups"]:
            for m in g.members:
                prefix = m.split("/", 1)[0] if "/" in m else ""
                if prefix in oauth_map and prefix not in target_providers:
                    cand = oauth_map[prefix].model_copy(deep=True)
                    root = bridge_url.rstrip("/")
                    v1 = root if root.endswith("/v1") else f"{root}/v1"
                    cand.base_api = "chat"
                    cand.chat_url = v1
                    cand.responses_url = v1
                    cand.api_key = bridge_key or "magpie-multiagent-studio"
                    cand.upstream_prefix = f"{cand.id}/"
                    cand.enabled = True
                    cand.source = "magpie-bridge"
                    cand.note = f"通过本地 Magpie 桥接（{v1}）"
                    target_providers[cand.id] = cand
                    bridged_p.append(cand.id)
                    added_p += 1

    next_cfg.providers = list(target_providers.values())

    added_g = 0
    updated_g = 0
    if import_groups and parsed["groups"]:
        gmap = {g.id: g for g in next_cfg.groups}
        enabled_pids = {p.id for p in next_cfg.providers if p.enabled}
        for g in parsed["groups"]:
            if g.id in gmap:
                updated_g += 1
            else:
                added_g += 1
            gmap[g.id] = g.model_copy(deep=True)
            missing = [m for m in g.members if "/" in m and m.split("/", 1)[0] not in enabled_pids and not m.startswith(("group/", "auto/"))]
            if missing:
                warnings.append(f"路由组 group/{g.id} 引用了未启用的模型：{', '.join(missing)}（可在「路由组」里替换为直连模型）")
        next_cfg.groups = list(gmap.values())

    budget_imported = False
    if import_budget and isinstance(parsed.get("budget"), BudgetConfig):
        next_cfg.budget = parsed["budget"].model_copy(deep=True)
        budget_imported = True

    search_imported = False
    if import_search and isinstance(parsed.get("web_search"), WebSearchConfig):
        next_cfg.web_search = parsed["web_search"].model_copy(deep=True)
        search_imported = True

    # 导入完成后默认切到内置网关模式，彻底独立运行
    next_cfg.mode = "builtin"

    summary = {
        "providers_added": added_p,
        "providers_updated": updated_p,
        "bridged_providers": bridged_p,
        "groups_added": added_g,
        "groups_updated": updated_g,
        "budget_imported": budget_imported,
        "search_imported": search_imported,
        "warnings": warnings,
    }
    return next_cfg, summary


def build_export_payload(
    cfg: GatewayConfig,
    *,
    include_keys: bool = False,
    fmt: Literal["studio-json", "magpie-backup"] = "studio-json",
    passphrase: str = "",
) -> tuple[bytes, str, str]:
    """导出当前内置网关配置为 Studio JSON 或加密 .magpie-backup。返回 (bytes, filename, media_type)。"""
    clean = cfg.model_copy(deep=True)
    if not include_keys:
        clean.external_key = ""
        clean.web_search.api_key = ""
        for p in clean.providers:
            p.api_key = ""
            for ek in p.extra_keys:
                ek.key = ""

    if fmt == "magpie-backup":
        bundle = {
            "version": 1,
            "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "app": "multiagent-studio",
            "keys": include_keys,
            "providers": [
                {
                    "id": p.id,
                    "name": p.name,
                    "preset": p.preset,
                    "off": not p.enabled,
                    "key": p.api_key,
                    "keys": [
                        {"name": k.name, "key": k.key, "protocol": k.protocol, "weight": k.weight, "off": not k.enabled}
                        for k in p.extra_keys
                    ],
                    "baseAPI": p.base_api,
                    "chat": p.chat_url,
                    "responses": p.responses_url,
                    "anthropic": p.anthropic_url,
                    "gemini": p.gemini_url,
                    "models": p.models,
                    "headers": p.headers,
                    "proxy": p.proxy,
                    "fallback": p.fallback,
                }
                for p in clean.providers
            ],
            "groups": [
                {
                    "id": g.id,
                    "name": g.name or g.id,
                    "members": g.members,
                    "routing": g.routing.replace("_", "-"),
                    "weights": g.weights,
                    "affinity": g.affinity,
                    "effort": g.effort,
                }
                for g in clean.groups
            ],
        }
        if clean.budget.enabled and (clean.budget.cost_limit_usd is not None or clean.budget.token_limit is not None):
            lim_entry: dict[str, Any] = {"period": clean.budget.period}
            if clean.budget.cost_limit_usd is not None:
                lim_entry["costLimit"] = clean.budget.cost_limit_usd
            if clean.budget.token_limit is not None:
                lim_entry["tokenLimit"] = clean.budget.token_limit
            bundle["gatewayKeys"] = [{"name": "multiagent-studio", "limits": [lim_entry]}]
        data = seal_magpie_backup(bundle, passphrase)
        return data, "studio-gateway.magpie-backup", "application/json"

    payload = {
        "format": STUDIO_FORMAT,
        "version": 1,
        "app": "multiagent-studio",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "include_keys": include_keys,
        "config": clean.model_dump(),
    }
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return data, "studio-gateway-config.json", "application/json"
