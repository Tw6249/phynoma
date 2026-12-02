"""内置网关核心、4 协议引擎、路由容灾、预算限额、Magpie 备份导入导出与本地 /v1 代理测试。"""
from __future__ import annotations

import importlib
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from studio.core.builtin_gateway import StudioGateway
from studio.core.gateway import GatewayError
from studio.core.gateway_config import BudgetConfig, GatewayConfig, ProviderConfig, RoutingGroup
from studio.core.magpie_import import (
    BackupPassphraseRequired,
    BackupWrongPassphrase,
    apply_import,
    build_export_payload,
    build_import_preview,
    load_local_magpie,
    open_magpie_backup,
    parse_import_bytes,
    seal_magpie_backup,
)
from studio.store.db import Store

H = {"X-Studio-Client": "1"}


def _store(tmp_path) -> Store:
    return Store(tmp_path / "studio.db")


# ---------- 1. .magpie-backup 加解密与多格式导入导出 ----------

def test_magpie_backup_seal_open_and_errors():
    bundle = {
        "version": 1,
        "providers": [
            {
                "id": "deepseek",
                "name": "DeepSeek",
                "key": "sk-ds-secret-123456",
                "chat": "https://api.deepseek.com/v1",
                "models": ["deepseek-chat", "deepseek-reasoner"],
            }
        ],
        "groups": [{"id": "explorer", "name": "Explorer", "members": ["deepseek/deepseek-chat"], "routing": "order"}],
        "gatewayKeys": [
            {"name": "multiagent-studio", "limits": [{"period": "week", "costLimit": 12.5}]}
        ],
    }

    sealed = seal_magpie_backup(bundle, "my-strong-pass")
    # UTF-8 BOM 兼容
    opened = open_magpie_backup(b"\xef\xbb\xbf" + sealed, "my-strong-pass")
    assert opened["providers"][0]["key"] == "sk-ds-secret-123456"
    assert opened["groups"][0]["id"] == "explorer"

    with pytest.raises(BackupPassphraseRequired):
        open_magpie_backup(sealed, "")
    with pytest.raises(BackupWrongPassphrase):
        open_magpie_backup(sealed, "wrong-pass")

    # parse_import_bytes + preview + apply
    parsed = parse_import_bytes(sealed, passphrase="my-strong-pass", source_label="test.magpie-backup")
    preview = build_import_preview(parsed)
    assert preview["counts"]["total_providers"] == 1
    assert preview["counts"]["ready"] == 1
    assert preview["counts"]["groups"] == 1
    assert preview["budget"]["cost_limit_usd"] == 12.5
    assert preview["budget"]["period"] == "week"

    cfg, summary = apply_import(GatewayConfig(), parsed, include_keys=True, import_groups=True, import_budget=True)
    assert summary["providers_added"] == 1
    assert summary["groups_added"] == 1
    assert summary["budget_imported"] is True
    assert cfg.providers[0].id == "deepseek"
    assert cfg.providers[0].api_key == "sk-ds-secret-123456"
    assert cfg.budget.enabled is True and cfg.budget.cost_limit_usd == 12.5


def test_magpie_local_dir_import_and_oauth_bridge(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    mdir = xdg / "magpie"
    mdir.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))

    (mdir / "providers.json").write_text(
        json.dumps(
            {
                "proxies": {"corp": "http://127.0.0.1:7890"},
                "providers": [
                    {
                        "id": "my-gpt",
                        "name": "My GPT",
                        "key": "sk-mygpt-999999",
                        "proxy": "@corp",
                        "responses": "https://api.example.com/v1",
                        "models": ["gpt-5.4"],
                    },
                    {
                        "id": "agy-cli",
                        "name": "Antigravity CLI",
                        "plugin": True,
                        "models": ["gemini-3-pro"],
                    },
                ],
                "groups": [
                    {"id": "critic", "name": "Critic", "members": ["agy-cli/gemini-3-pro", "my-gpt/gpt-5.4"], "routing": "order"}
                ],
            }
        ),
        encoding="utf-8",
    )
    (mdir / "settings.json").write_text(json.dumps({"port": 9900}), encoding="utf-8")
    (mdir / "caller-keys.json").write_text(
        json.dumps([{"name": "multiagent-studio", "limits": [{"period": "week", "costLimit": 5.0}]}]),
        encoding="utf-8",
    )

    info = load_local_magpie()
    assert info["found"] is True
    assert info["gateway_url"] == "http://127.0.0.1:9900"
    assert info["preview"]["counts"]["ready"] == 1
    assert info["preview"]["counts"]["oauth_plugin"] == 1

    # 开启 OAuth 桥接后，插件供应商应生成 upstream_prefix + 本地 Magpie chat_url
    cfg, summary = apply_import(
        GatewayConfig(),
        info["parsed"],
        bridge_oauth=True,
        bridge_url="http://127.0.0.1:9900",
        bridge_key="mp-bridge-key",
    )
    by_id = {p.id: p for p in cfg.providers}
    assert by_id["my-gpt"].proxy == "http://127.0.0.1:7890"
    assert by_id["my-gpt"].base_api == "responses"
    assert by_id["agy-cli"].upstream_prefix == "agy-cli/"
    assert by_id["agy-cli"].chat_url == "http://127.0.0.1:9900/v1"
    assert by_id["agy-cli"].api_key == "mp-bridge-key"
    assert summary["bridged_providers"] == ["agy-cli"]


def test_export_studio_json_and_magpie_backup_roundtrip():
    cfg = GatewayConfig(
        providers=[
            ProviderConfig(
                id="openai",
                name="OpenAI",
                api_key="sk-real-secret-abcdef",
                base_api="chat",
                chat_url="https://api.openai.com/v1",
                models=["gpt-4.1"],
            )
        ],
        groups=[RoutingGroup(id="fast", name="Fast", members=["openai/gpt-4.1"])],
        budget=BudgetConfig(enabled=True, period="week", cost_limit_usd=20.0),
    )

    raw_redacted, fn1, _ = build_export_payload(cfg, include_keys=False, fmt="studio-json")
    assert fn1.endswith(".json")
    assert "sk-real-secret-abcdef" not in raw_redacted.decode("utf-8")

    raw_backup, fn2, _ = build_export_payload(cfg, include_keys=True, fmt="magpie-backup", passphrase="export-pw")
    assert fn2.endswith(".magpie-backup")
    parsed = parse_import_bytes(raw_backup, passphrase="export-pw")
    reimported, _ = apply_import(GatewayConfig(), parsed, include_keys=True)
    assert reimported.providers[0].api_key == "sk-real-secret-abcdef"
    assert reimported.groups[0].id == "fast"
    assert reimported.budget.cost_limit_usd == 20.0


# ---------- 2. 四协议引擎（complete + stream + tool calls + structured） ----------

@pytest.mark.asyncio
async def test_four_protocols_complete_and_stream(tmp_path):
    seen_requests: list[tuple[str, dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        seen_requests.append((url, body))

        # 1) OpenAI Chat Completions
        if url.endswith("/chat/completions"):
            if body.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"reasoning_content":"step1"}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"hello "}}]}\n\n'
                    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"read_file","arguments":"{\\"path\\":"}}]}}]}\n\n'
                    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"a.py\\"}"}}]}}]}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}],"usage":{"prompt_tokens":12,"completion_tokens":8}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "chat-ok",
                                "reasoning_content": "chat-think",
                                "tool_calls": [
                                    {"id": "c1", "type": "function", "function": {"name": "ping", "arguments": "{}"}}
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )

        # 2) OpenAI Responses API
        if url.endswith("/responses"):
            if body.get("stream"):
                sse = (
                    'event: response.reasoning_summary_text.delta\ndata: {"type":"response.reasoning_summary_text.delta","delta":"think-r"}\n\n'
                    'event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"resp-hi"}\n\n'
                    'event: response.output_item.added\ndata: {"type":"response.output_item.added","output_index":1,"item":{"type":"function_call","call_id":"fc_1","name":"ls","arguments":""}}\n\n'
                    'event: response.function_call_arguments.delta\ndata: {"type":"response.function_call_arguments.delta","output_index":1,"delta":"{\\"dir\\":\\".\\"}"}\n\n'
                    'event: response.completed\ndata: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":15,"output_tokens":9}}}\n\n'
                )
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "r-sum"}]},
                        {"type": "message", "content": [{"type": "output_text", "text": "resp-ok"}]},
                        {"type": "function_call", "call_id": "fc_2", "name": "ls", "arguments": '{"dir":"src"}'},
                    ],
                    "usage": {"input_tokens": 20, "output_tokens": 11},
                },
            )

        # 3) Anthropic Messages API
        if url.endswith("/v1/messages") or url.endswith("/messages"):
            if body.get("stream"):
                sse = (
                    'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":14}}}\n\n'
                    'event: content_block_start\ndata: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}\n\n'
                    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"anth-think"}}\n\n'
                    'event: content_block_start\ndata: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}\n\n'
                    'event: content_block_delta\ndata: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"anth-hi"}}\n\n'
                    'event: content_block_start\ndata: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"tu_1","name":"grep","input":{}}}\n\n'
                    'event: content_block_delta\ndata: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"q\\":\\"foo\\"}"}}\n\n'
                    'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":7}}\n\n'
                )
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "content": [
                        {"type": "thinking", "thinking": "a-think"},
                        {"type": "text", "text": "anth-ok"},
                        {"type": "tool_use", "id": "tu_0", "name": "grep", "input": {"q": "bar"}},
                    ],
                    "stop_reason": "tool_use",
                    "usage": {"input_tokens": 18, "output_tokens": 6},
                },
            )

        # 4) Google Gemini API
        if ":generateContent" in url:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "g-think", "thought": True},
                                    {"text": "gem-ok"},
                                    {"functionCall": {"name": "search", "args": {"q": "ai"}}},
                                ]
                            },
                            "finishReason": "STOP",
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4},
                },
            )
        if ":streamGenerateContent" in url:
            sse = (
                'data: {"candidates":[{"content":{"parts":[{"text":"gem-t","thought":true},{"text":"gem-hi"}]}}]}\n\n'
                'data: {"candidates":[{"content":{"parts":[{"functionCall":{"name":"search","args":{"q":"x"}}}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":11,"candidatesTokenCount":6}}\n\n'
            )
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

        return httpx.Response(404, text=f"unexpected {url}")

    store = _store(tmp_path)
    gw = StudioGateway(store, transport=httpx.MockTransport(handler))
    gw.save_config(
        GatewayConfig(
            providers=[
                ProviderConfig(id="p-chat", name="Chat", api_key="k1", base_api="chat", chat_url="https://mock.chat/v1", models=["m-chat"]),
                ProviderConfig(id="p-resp", name="Resp", api_key="k2", base_api="responses", responses_url="https://mock.resp/v1", models=["m-resp"]),
                ProviderConfig(id="p-anth", name="Anth", api_key="k3", base_api="anthropic", anthropic_url="https://mock.anth", models=["claude-sonnet-4-5"]),
                ProviderConfig(id="p-gem", name="Gem", api_key="k4", base_api="gemini", gemini_url="https://mock.gem/v1beta", models=["gemini-2.5-pro"]),
            ]
        )
    )

    tools = [{"type": "function", "function": {"name": "read_file", "description": "read", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}}]
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]

    # Non-streaming complete for all 4 protocols
    r_chat = await gw.complete("p-chat/m-chat", msgs, extra={"tools": tools})
    assert r_chat.content == "chat-ok" and r_chat.tool_calls[0]["function"]["name"] == "ping"

    r_resp = await gw.complete("p-resp/m-resp", msgs, extra={"tools": tools})
    assert r_resp.content == "resp-ok" and r_resp.tool_calls[0]["function"]["name"] == "ls"

    r_anth = await gw.complete("p-anth/claude-sonnet-4-5", msgs, extra={"tools": tools})
    assert r_anth.content == "anth-ok" and r_anth.tool_calls[0]["function"]["name"] == "grep"

    r_gem = await gw.complete("p-gem/gemini-2.5-pro", msgs, extra={"tools": tools})
    assert r_gem.content == "gem-ok" and r_gem.tool_calls[0]["function"]["name"] == "search"

    # Streaming for all 4 protocols
    async def collect(model: str):
        deltas = []
        reasoning = []
        done = None
        async for kind, val in gw.stream(model, msgs, extra={"tools": tools}):
            if kind == "done":
                done = val
            elif kind == "reasoning":
                reasoning.append(val)
            else:
                deltas.append((kind, val))
        return deltas, "".join(reasoning), done

    _, rs_chat, d_chat = await collect("p-chat/m-chat")
    assert d_chat.content == "hello " and rs_chat == "step1"
    assert json.loads(d_chat.tool_calls[0]["function"]["arguments"]) == {"path": "a.py"}

    _, rs_resp, d_resp = await collect("p-resp/m-resp")
    assert d_resp.content == "resp-hi" and rs_resp == "think-r"
    assert json.loads(d_resp.tool_calls[0]["function"]["arguments"]) == {"dir": "."}

    _, rs_anth, d_anth = await collect("p-anth/claude-sonnet-4-5")
    assert d_anth.content == "anth-hi" and rs_anth == "anth-think"
    assert json.loads(d_anth.tool_calls[0]["function"]["arguments"]) == {"q": "foo"}

    _, rs_gem, d_gem = await collect("p-gem/gemini-2.5-pro")
    assert d_gem.content == "gem-hi" and rs_gem == "gem-t"
    assert json.loads(d_gem.tool_calls[0]["function"]["arguments"]) == {"q": "x"}

    # Native Responses SSE passthrough
    passthrough_chunks = [c async for c in gw.proxy_responses_sse({"model": "p-resp/m-resp", "input": "hi", "stream": True}, session="s-pass")]
    assert any("resp-hi" in c for c in passthrough_chunks)

    # Usage recorded in SQLite
    totals = store.gateway_usage_totals(0)
    assert totals["calls"] >= 9
    await gw.aclose()


@pytest.mark.asyncio
async def test_structured_downgrade_three_tiers(tmp_path):
    class Answer(BaseModel):
        verdict: str
        score: int

    attempts: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        rf = body.get("response_format")
        attempts.append(rf or {})
        if rf and rf.get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "json_schema unsupported"}})
        if rf and rf.get("type") == "json_object":
            return httpx.Response(400, json={"error": {"message": "json_object unsupported"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '```json\n{"verdict": "pass", "score": 9}\n```'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    gw = StudioGateway(_store(tmp_path), transport=httpx.MockTransport(handler))
    gw.save_config(
        GatewayConfig(
            providers=[
                ProviderConfig(id="p1", name="P1", api_key="k", base_api="chat", chat_url="https://mock.p1/v1", models=["m1"])
            ]
        )
    )
    obj, res = await gw.structured("p1/m1", [{"role": "user", "content": "rate"}], Answer)
    assert obj.verdict == "pass" and obj.score == 9
    assert [a.get("type") for a in attempts] == ["json_schema", "json_object", None]
    assert res.content
    await gw.aclose()


# ---------- 3. 路由组容灾、冷却、会话亲和、auto/* 与实时 route() ----------

@pytest.mark.asyncio
async def test_routing_group_failover_affinity_auto_and_route(tmp_path):
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        host = req.url.host
        calls.append(host)
        if host == "p1.mock":
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": f"from-{host}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 6, "completion_tokens": 4},
            },
        )

    gw = StudioGateway(_store(tmp_path), transport=httpx.MockTransport(handler))
    gw.save_config(
        GatewayConfig(
            providers=[
                ProviderConfig(id="p1", name="Primary", api_key="k1", base_api="chat", chat_url="https://p1.mock/v1", models=["shared-m"]),
                ProviderConfig(id="p2", name="Backup", api_key="k2", base_api="chat", chat_url="https://p2.mock/v1", models=["shared-m"]),
                ProviderConfig(id="p3", name="Third", api_key="k3", base_api="chat", chat_url="https://p3.mock/v1", models=["shared-m"]),
            ],
            groups=[
                RoutingGroup(id="team", name="Team", routing="order", affinity="session", members=["p1/shared-m", "p2/shared-m"]),
                RoutingGroup(id="rr", name="RR", routing="round_robin", affinity="session", members=["p2/shared-m", "p3/shared-m"]),
            ],
        )
    )

    # 目录中应包含直连、group/* 以及跨供应商同名模型聚合的 auto/*
    catalog_ids = {m["id"] for m in await gw.models()}
    assert "group/team" in catalog_ids
    assert "auto/shared-m" in catalog_ids

    # 第一次调用 group/team：p1 429 -> 自动冷却并故障转移到 p2
    r1 = await gw.complete("group/team", [{"role": "user", "content": "hi"}], session="sess-1")
    assert r1.content == "from-p2.mock"
    assert calls == ["p1.mock", "p2.mock"]

    # 实时 route() 立刻可查到本次实际命中的供应商
    rt = await gw.route("sess-1", after=0, wait=0.1)
    assert rt is not None and rt["route"]["model"] == "p2/shared-m" and rt["route"]["group"] == "team"

    # 第二次调用：p1 仍在冷却期内，应直接命中 p2
    calls.clear()
    r2 = await gw.complete("group/team", [{"role": "user", "content": "hi2"}], session="sess-2")
    assert r2.content == "from-p2.mock"
    assert calls == ["p2.mock"]

    # 会话亲和：同一 session 下 round_robin 应始终黏着到同一成员
    calls.clear()
    ra = await gw.complete("group/rr", [{"role": "user", "content": "a"}], session="sticky-sess")
    rb = await gw.complete("group/rr", [{"role": "user", "content": "b"}], session="sticky-sess")
    assert ra.content == rb.content

    # auto/shared-m 同样跳过冷却中的 p1 并成功返回
    r_auto = await gw.complete("auto/shared-m", [{"role": "user", "content": "auto"}])
    assert r_auto.content in ("from-p2.mock", "from-p3.mock")
    await gw.aclose()


# ---------- 4. 周期预算限制与重置 ----------

@pytest.mark.asyncio
async def test_budget_enforcement_and_window_reset(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            },
        )

    store = _store(tmp_path)
    gw = StudioGateway(store, transport=httpx.MockTransport(handler))
    gw.save_config(
        GatewayConfig(
            providers=[ProviderConfig(id="p1", name="P1", api_key="k", base_api="chat", chat_url="https://p1.mock/v1", models=["m1"])],
            budget=BudgetConfig(enabled=True, period="week", cost_limit_usd=1.0),
        )
    )

    # 先写一条 $1.20 的用量记录，超过 $1.00 周预算
    store.record_gateway_usage(
        session_id="budget-test",
        asked_model="p1/m1",
        actual_model="p1/m1",
        provider_id="p1",
        prompt_tokens=1000,
        completion_tokens=500,
        cost_usd=1.20,
    )

    lim = await gw.limit()
    assert lim["limited"] is True and lim["limits"][0]["spent"] is True

    with pytest.raises(GatewayError) as exc:
        await gw.complete("p1/m1", [{"role": "user", "content": "blocked"}])
    assert exc.value.status == 429

    # 重置周期窗口后，应立即恢复调用
    cfg = gw.get_config().model_copy(deep=True)
    cfg.budget.window_start = time.time() + 0.01
    gw.save_config(cfg)
    r = await gw.complete("p1/m1", [{"role": "user", "content": "allowed"}])
    assert r.content == "ok"
    await gw.aclose()


# ---------- 5. FastAPI /api/gateway/* 与 /v1/* 鉴权代理 ----------

@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    import studio.api.server as server

    server = importlib.reload(server)
    with TestClient(server.app) as client:
        yield client


def test_gateway_rest_crud_import_export_and_v1_auth(api_client):
    # 1) /api/health 报告内置网关状态
    h = api_client.get("/api/health").json()
    assert h["ok"] is True
    assert h["gateway_mode"] == "builtin"
    assert h["providers_count"] == 0
    assert h["magpie"]["builtin"] is True

    # 2) 创建供应商，编辑时提交脱敏密钥不覆盖原密钥
    p_payload = {
        "provider": {
            "id": "demo",
            "name": "Demo Provider",
            "api_key": "sk-super-secret-xyz987",
            "base_api": "chat",
            "chat_url": "https://demo.mock/v1",
            "models": ["demo-1"],
        }
    }
    r = api_client.post("/api/gateway/providers", json=p_payload, headers=H)
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["config"]["providers"][0]["id"] == "demo"
    masked = state["config"]["providers"][0]["api_key"]
    assert masked != "sk-super-secret-xyz987"

    # 用脱敏字符串更新名称，真实密钥必须保留
    p_edit = dict(state["config"]["providers"][0])
    p_edit["name"] = "Demo Renamed"
    r2 = api_client.put("/api/gateway/providers/demo", json={"provider": p_edit}, headers=H)
    assert r2.status_code == 200
    gw: StudioGateway = api_client.app.state.gateway
    assert gw.get_config().providers[0].api_key == "sk-super-secret-xyz987"
    assert gw.get_config().providers[0].name == "Demo Renamed"

    # 3) 路由组 CRUD
    rg = api_client.post(
        "/api/gateway/groups",
        json={"id": "exp", "name": "Explorer", "routing": "order", "affinity": "session", "members": ["demo/demo-1"]},
        headers=H,
    )
    assert rg.status_code == 200
    assert [g["id"] for g in rg.json()["config"]["groups"]] == ["exp"]

    # 4) 预算设置与重置
    rb = api_client.put(
        "/api/gateway/budget",
        json={"enabled": True, "period": "week", "cost_limit_usd": 15.0},
        headers=H,
    )
    assert rb.status_code == 200
    assert rb.json()["budget_status"]["cost_limit"] == 15.0
    rr = api_client.post("/api/gateway/budget/reset", headers=H)
    assert rr.status_code == 200

    # 5) 加密导出 -> 缺口令预览返回 401 need_passphrase -> 正确口令预览并导入
    exp = api_client.post(
        "/api/gateway/export",
        json={"include_keys": True, "format": "magpie-backup", "passphrase": "pw123"},
        headers=H,
    )
    assert exp.status_code == 200
    backup_text = exp.json()["content"]

    need_pw = api_client.post("/api/gateway/import/preview", json={"content": backup_text}, headers=H)
    assert need_pw.status_code == 401 and need_pw.json().get("need_passphrase") is True

    ok_prev = api_client.post("/api/gateway/import/preview", json={"content": backup_text, "passphrase": "pw123"}, headers=H)
    assert ok_prev.status_code == 200 and ok_prev.json()["preview"]["counts"]["total_providers"] == 1

    # 6) /v1/* 鉴权：无 local_token 时 POST 被 403 拦截；带 Bearer local_token 放行
    no_auth = api_client.post("/v1/chat/completions", json={"model": "demo/demo-1", "messages": [{"role": "user", "content": "hi"}]})
    assert no_auth.status_code == 403

    # 挂载 MockTransport 到应用内的 gateway，测试 /v1/models 与 /v1/chat/completions
    def mock_upstream(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "proxied-ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 3},
            },
        )

    gw.http = httpx.AsyncClient(transport=httpx.MockTransport(mock_upstream))
    auth_h = {"Authorization": f"Bearer {gw.local_token}"}

    m_res = api_client.get("/v1/models", headers=auth_h)
    assert m_res.status_code == 200
    ids = {m["id"] for m in m_res.json()["data"]}
    assert "demo/demo-1" in ids and "group/exp" in ids

    c_res = api_client.post(
        "/v1/chat/completions",
        json={"model": "group/exp", "messages": [{"role": "user", "content": "ping"}]},
        headers=auth_h,
    )
    assert c_res.status_code == 200, c_res.text
    assert c_res.json()["choices"][0]["message"]["content"] == "proxied-ok"


@pytest.mark.asyncio
async def test_studio_gateway_stream_accepts_tools_and_runs_pipeline(tmp_path):
    """回归测试：StudioGateway.stream() 必须兼容 pipeline._stream_step 传入的 tools / tool_choice 并交付结果。"""
    from studio.api.runs import RunManager
    from studio.core.contracts import Lineup, RoleConfig, RunConfig

    seen_tools: list[list[dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        seen_tools.append(body.get("tools") or [])
        sse = (
            'data: {"choices":[{"delta":{"content":"内置网关工具流式正常"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":12,"completion_tokens":8}}\n\n'
            'data: [DONE]\n\n'
        )
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    store = Store(tmp_path / "studio.db")
    gw = StudioGateway(store, transport=httpx.MockTransport(handler))
    gw.save_config(
        GatewayConfig(
            mode="builtin",
            providers=[
                ProviderConfig(
                    id="demo",
                    name="Demo",
                    enabled=True,
                    api_key="sk-demo",
                    base_api="chat",
                    chat_url="https://api.demo.test/v1",
                    models=["m1"],
                )
            ],
        )
    )
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.txt").write_text("hi\n", encoding="utf-8")

    mgr = RunManager(store, gw, tmp_path / "snaps")  # type: ignore[arg-type]
    conv = store.create_conversation("stream-tools-test", str(proj.resolve()))
    cfg = RunConfig(
        mode="direct",
        engine="builtin",
        lineup=Lineup(direct=RoleConfig(model="demo/m1")),
    )
    run = mgr.start(conv["id"], "打个招呼", cfg)
    _ = [e async for e in mgr.stream(run["id"], 0) if e is not None]
    final = store.get_run(run["id"])
    assert final["status"] == "completed", final.get("error")
    assert "内置网关工具流式正常" in (final["final_output"] or "")
    assert len(seen_tools) == 1 and len(seen_tools[0]) > 0
    await gw.aclose()
