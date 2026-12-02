"""通用 Magpie / OpenCode 插件宿主端到端测试（真实 Node.js 子进程 + StudioGateway）。"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from studio.core.builtin_gateway import StudioGateway
from studio.core.gateway_config import GatewayConfig, ProviderConfig, RoutingGroup
from studio.core.plugin_host import PluginHostManager, find_node_binary
from studio.store.db import Store

pytestmark = pytest.mark.skipif(not find_node_binary(), reason="Node.js runtime not installed")

H = {"X-Studio-Client": "1"}


def _write_mock_anthropic_plugin(root: Path) -> Path:
    pdir = root / "mock-anth-plugin"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "package.json").write_text(
        json.dumps({"name": "mock-anth-plugin", "version": "1.2.3", "type": "module", "main": "./index.mjs"}),
        encoding="utf-8",
    )
    (pdir / "index.mjs").write_text(
        r"""
const ID = "mock-anth";
export const MockAnthPlugin = async ({ magpie } = {}) => ({
  config: async (cfg) => {
    cfg.provider ??= {};
    cfg.provider[ID] = {
      name: "Mock Anthropic CLI",
      npm: "@ai-sdk/anthropic",
      api: "mock-anth://local",
      models: {
        "claude-mock": { name: "Claude Mock", limit: { context: 200000, output: 8192 }, reasoning: true },
      },
    };
  },
  provider: {
    id: ID,
    async models(_provider, { auth } = {}) {
      if (!auth) return {};
      return {
        "claude-mock": { name: "Claude Mock Live", limit: { context: 256000, output: 16384 }, reasoning: true, attachment: true },
        "claude-fast": { name: "Claude Fast", limit: { context: 128000, output: 8192 } },
      };
    },
  },
  auth: {
    provider: ID,
    options: [{ key: "use-credits", label: "Use Credits", labels: { zh: "使用积分" } }],
    methods: [
      {
        type: "oauth",
        label: "Code Sign-In",
        labels: { zh: "授权码登录" },
        authorize: async () => ({
          url: "https://auth.example.test/login",
          instructions: "Paste code OK-42",
          method: "code",
          callback: async (code) => {
            if (code !== "OK-42") return { type: "failed", error: "bad code" };
            return { type: "success", key: "anth-token-42", metadata: { email: "alice@example.test" } };
          },
        }),
      },
      {
        type: "oauth",
        label: "Auto Sign-In",
        authorize: async () => ({
          url: "",
          instructions: "",
          method: "auto",
          callback: async () => ({ type: "success", key: "anth-auto", metadata: { email: "auto@example.test" } }),
        }),
      },
    ],
    async usage(getAuth) {
      const a = await getAuth();
      if (!a) return { error: "not signed in" };
      return { plan: "Pro", windows: [{ name: "5h", used_percent: 25.5, resets_at: "1h" }] };
    },
    async loader(getAuth) {
      const a = await getAuth();
      if (!a?.key) return {};
      return {
        baseURL: "mock-anth://local",
        apiKey: a.key,
        async fetch(url, init = {}) {
          const body = JSON.parse(init.body || "{}");
          const sess = new Headers(init.headers || {}).get("x-magpie-session") || "";
          const optFlag = magpie?.option?.(ID, "use-credits") ? "credits:on" : "credits:off";
          if (body.stream) {
            const sse = [
              `event: message_start\ndata: ${JSON.stringify({ type: "message_start", message: { usage: { input_tokens: 12 } } })}\n\n`,
              `event: content_block_delta\ndata: ${JSON.stringify({ type: "content_block_delta", index: 0, delta: { type: "thinking_delta", thinking: "plan-step" } })}\n\n`,
              `event: content_block_delta\ndata: ${JSON.stringify({ type: "content_block_delta", index: 1, delta: { type: "text_delta", text: `anth:${body.model}:${sess}:${optFlag}` } })}\n\n`,
              `event: message_delta\ndata: ${JSON.stringify({ type: "message_delta", delta: { stop_reason: "end_turn" }, usage: { output_tokens: 7 } })}\n\n`,
            ].join("");
            return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
          }
          return new Response(
            JSON.stringify({
              content: [{ type: "text", text: `anth-sync:${body.model}:${sess}` }],
              usage: { input_tokens: 10, output_tokens: 5 },
              stop_reason: "end_turn",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        },
      };
    },
  },
});
export default { id: ID, server: MockAnthPlugin };
""",
        encoding="utf-8",
    )
    return pdir


def _write_mock_gemini_plugin(root: Path) -> Path:
    pdir = root / "mock-gem-plugin"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "package.json").write_text(
        json.dumps({"name": "mock-gem-plugin", "version": "0.9.0", "type": "module", "main": "./index.mjs"}),
        encoding="utf-8",
    )
    (pdir / "index.mjs").write_text(
        r"""
const ID = "mock-gem";
export async function MockGemPlugin() {
  return {
    async "chat.headers"(input, output) {
      if (input?.sessionID) output.headers["x-custom-session"] = `gem-${input.sessionID}`;
    },
    async config(cfg) {
      cfg.provider ??= {};
      cfg.provider[ID] = {
        name: "Mock Gemini",
        npm: "@ai-sdk/google",
        api: "https://mock-gem.local/v1beta",
        models: { "gemini-mock": { name: "Gemini Mock", limit: { context: 1000000, output: 65536 } } },
      };
    },
    auth: {
      provider: ID,
      methods: [{ type: "api", label: "Gemini Token" }],
      async loader(getAuth) {
        const a = await getAuth();
        if (!a?.key) return {};
        return {
          baseURL: "https://mock-gem.local/v1beta",
          apiKey: a.key,
          async fetch(url, init = {}) {
            const m = /\/models\/([^/:?]+):(streamGenerateContent|generateContent)/.exec(String(url));
            if (!m) return new Response("bad url", { status: 404 });
            const h = new Headers(init.headers || {});
            const customSess = h.get("x-custom-session") || "";
            if (m[2] === "streamGenerateContent") {
              const chunk1 = { candidates: [{ content: { parts: [{ thought: true, text: "gem-think" }] } }] };
              const chunk2 = {
                candidates: [{ content: { parts: [{ text: `gem:${m[1]}:${customSess}` }] }, finishReason: "STOP" }],
                usageMetadata: { promptTokenCount: 9, candidatesTokenCount: 4 },
              };
              const sse = `data: ${JSON.stringify(chunk1)}\n\ndata: ${JSON.stringify(chunk2)}\n\n`;
              return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
            }
            return new Response(
              JSON.stringify({
                candidates: [{ content: { parts: [{ text: `gem-sync:${m[1]}` }] }, finishReason: "STOP" }],
                usageMetadata: { promptTokenCount: 6, candidatesTokenCount: 3 },
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          },
        };
      },
    },
  };
}
""",
        encoding="utf-8",
    )
    return pdir


def _write_mock_openai_plugin(root: Path) -> Path:
    pdir = root / "mock-oai-plugin"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "package.json").write_text(
        json.dumps({"name": "mock-oai-plugin", "version": "0.1.0", "type": "module", "main": "./index.mjs"}),
        encoding="utf-8",
    )
    (pdir / "index.mjs").write_text(
        r"""
const ID = "mock-oai";
export async function MockOaiPlugin() {
  return {
    async config(cfg) {
      cfg.provider ??= {};
      cfg.provider[ID] = {
        name: "Mock OpenAI",
        npm: "@ai-sdk/openai-compatible",
        api: "https://mock-oai.local/v1",
        models: { "oai-mock": { name: "OAI Mock" } },
      };
    },
    auth: {
      provider: ID,
      methods: [{ type: "api", label: "API Key" }],
      async loader(getAuth) {
        const a = await getAuth();
        if (!a?.key) return {};
        return {
          baseURL: "https://mock-oai.local/v1",
          apiKey: a.key,
          async fetch(url, init = {}) {
            if (!/\/chat\/completions$/.test(String(url))) return new Response("not found", { status: 404 });
            const body = JSON.parse(init.body || "{}");
            if (body.stream) {
              const sse =
                `data: ${JSON.stringify({ choices: [{ delta: { content: `oai:${body.model}` } }] })}\n\n` +
                `data: ${JSON.stringify({ choices: [{ delta: {}, finish_reason: "stop" }], usage: { prompt_tokens: 5, completion_tokens: 2 } })}\n\n` +
                `data: [DONE]\n\n`;
              return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
            }
            return new Response(
              JSON.stringify({
                choices: [{ message: { content: `oai-sync:${body.model}` }, finish_reason: "stop" }],
                usage: { prompt_tokens: 5, completion_tokens: 2 },
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            );
          },
        };
      },
    },
  };
}
""",
        encoding="utf-8",
    )
    return pdir


async def test_plugin_host_three_protocols_and_routing(tmp_path):
    anth_dir = _write_mock_anthropic_plugin(tmp_path)
    gem_dir = _write_mock_gemini_plugin(tmp_path)
    oai_dir = _write_mock_openai_plugin(tmp_path)

    store = Store(tmp_path / "studio.db")
    ph = PluginHostManager(tmp_path / "data", magpie_dir=tmp_path / "empty-magpie")
    gw = StudioGateway(store, plugin_host=ph)

    try:
        # 模拟用户之前有一条旧 magpie-bridge 供应商和一个引用它的路由组
        gw.save_config(
            GatewayConfig(
                providers=[
                    ProviderConfig(
                        id="mock-anth",
                        name="Old Bridge",
                        base_api="chat",
                        chat_url="http://127.0.0.1:3425/v1",
                        api_key="old-bridge-key",
                        upstream_prefix="mock-anth/",
                        models=["claude-mock"],
                        source="magpie-bridge",
                    )
                ],
                groups=[RoutingGroup(id="team", name="Team", members=["mock-anth/claude-mock", "mock-oai/oai-mock"])],
            )
        )

        await ph.install(str(anth_dir))
        await ph.install(str(gem_dir))
        state = await ph.install(str(oai_dir))

        # 登录前 test_provider 提示尚未登录
        next_cfg, upgraded = ph.sync_providers_into_config(gw.get_config(), state["providers"])
        gw.save_config(next_cfg)
        assert set(upgraded) == {"mock-anth", "mock-gem", "mock-oai"}
        anth_prov = next(p for p in gw.get_config().providers if p.id == "mock-anth")
        assert anth_prov.source == "plugin" and anth_prov.base_api == "anthropic" and anth_prov.upstream_prefix == ""
        pre_test = await gw.test_provider(anth_prov)
        assert pre_test["ok"] is False and "登录" in pre_test["error"]

        # 1) OAuth code 登录流程（mock-anth）+ 开关 option
        flow = await ph.auth_start("mock-anth", method_index=0)
        assert flow["status"] == "pending" and flow["method"] == "code"
        bad = await ph.auth_submit(flow["login_id"], "WRONG")
        assert bad["status"] == "failed"
        ok = await ph.auth_submit(flow["login_id"], "OK-42")
        assert ok["status"] == "completed"
        assert ok["provider"]["account"]["label"] == "alice@example.test"
        assert "claude-fast" in ok["provider"]["models"]
        await ph.set_options("mock-anth", {"use-credits": True})

        # 2) API Key 登录流程（mock-gem & mock-oai）
        gem_auth = await ph.auth_start("mock-gem", method_index=0, inputs={"key": "gem-k"})
        oai_auth = await ph.auth_start("mock-oai", method_index=0, inputs={"key": "oai-k"})
        assert gem_auth["status"] == "completed" and oai_auth["status"] == "completed"

        # 重新同步最新模型目录
        full_state = await ph.list_state(auto_start=True)
        next_cfg, _ = ph.sync_providers_into_config(gw.get_config(), full_state["providers"])
        gw.save_config(next_cfg)

        # 登录后 test_provider 成功
        anth_prov = next(p for p in gw.get_config().providers if p.id == "mock-anth")
        post_test = await gw.test_provider(anth_prov)
        assert post_test["ok"] is True and "claude-fast" in post_test["models"]

        # 3) Anthropic 流式（经由路由组 group/team！含 thinking + session 透传 + option 开关）
        anth_deltas, anth_reason, anth_done = [], [], None
        async for kind, val in gw.stream("group/team", [{"role": "user", "content": "hi"}], session="sess-99"):
            if kind == "delta":
                anth_deltas.append(val)
            elif kind == "reasoning":
                anth_reason.append(val)
            elif kind == "done":
                anth_done = val
        assert "".join(anth_reason) == "plan-step"
        assert "".join(anth_deltas) == "anth:claude-mock:sess-99:credits:on"
        assert anth_done is not None and anth_done.usage.prompt == 12 and anth_done.usage.completion == 7

        # 4) Gemini 流式（含 chat.headers 会话头 + thought）
        gem_deltas, gem_reason, gem_done = [], [], None
        async for kind, val in gw.stream("mock-gem/gemini-mock", [{"role": "user", "content": "hi"}], session="s7"):
            if kind == "delta":
                gem_deltas.append(val)
            elif kind == "reasoning":
                gem_reason.append(val)
            elif kind == "done":
                gem_done = val
        assert "".join(gem_reason) == "gem-think"
        assert "".join(gem_deltas) == "gem:gemini-mock:gem-s7"
        assert gem_done is not None and gem_done.usage.prompt == 9

        # 5) OpenAI Chat 流式 + 非流式
        oai_deltas = [val async for kind, val in gw.stream("mock-oai/oai-mock", [{"role": "user", "content": "hi"}]) if kind == "delta"]
        assert "".join(oai_deltas) == "oai:oai-mock"
        oai_sync = await gw.complete("mock-oai/oai-mock", [{"role": "user", "content": "hi"}])
        assert oai_sync.content == "oai-sync:oai-mock"

        # 6) 订阅配额聚合
        quotas = await gw.quotas()
        anth_q = next(q for q in quotas["data"] if q["provider"] == "mock-anth")
        assert anth_q["plan"] == "Pro" and anth_q["windows"][0]["used_percent"] == 25.5

        # 7) 退出登录并验证再次登录走 auto 模式
        await ph.auth_logout("mock-anth")
        auto_res = await ph.auth_start("mock-anth", method_index=1)
        assert auto_res["status"] == "completed" and auto_res["provider"]["account"]["label"] == "auto@example.test"
    finally:
        await gw.aclose()
        await ph.aclose()
        assert ph.running is False


def test_plugin_routes_api_roundtrip(tmp_path, monkeypatch):
    anth_dir = _write_mock_anthropic_plugin(tmp_path)
    monkeypatch.setenv("STUDIO_DATA", str(tmp_path / "data"))
    import studio.api.server as server

    server = importlib.reload(server)
    with TestClient(server.app) as client:
        r0 = client.get("/api/gateway/plugins")
        assert r0.status_code == 200 and r0.json()["node_available"] is True

        r1 = client.post("/api/gateway/plugins/install", json={"spec": str(anth_dir)}, headers=H)
        assert r1.status_code == 200, r1.text
        body1 = r1.json()
        assert any(p["id"] == "mock-anth" for p in body1["plugins_state"]["providers"])
        assert any(p["id"] == "mock-anth" and p["source"] == "plugin" for p in body1["gateway_state"]["config"]["providers"])

        # auto 登录接口
        r2 = client.post("/api/gateway/plugins/providers/mock-anth/auth/start", json={"method_index": 1}, headers=H)
        assert r2.status_code == 200 and r2.json()["status"] == "completed"

        # 额度查询接口
        r3 = client.get("/api/gateway/plugins/providers/mock-anth/usage")
        assert r3.status_code == 200 and r3.json()["plan"] == "Pro"

        # 卸载接口会同步从 GatewayConfig 清理
        r4 = client.post("/api/gateway/plugins/uninstall", json={"name": "mock-anth-plugin"}, headers=H)
        assert r4.status_code == 200
        assert not any(p["id"] == "mock-anth" for p in r4.json()["gateway_state"]["config"]["providers"])


def test_summarize_plugin_usage_magpie_formats():
    from studio.core.plugin_host import summarize_plugin_usage

    # 1) agy-cli / antigravity：含按模型窗口 + 池汇总窗口（0..100 百分制，含 <1% 小数）
    agy_payload = {
        "supported": True,
        "provider_id": "agy-cli",
        "provider_name": "Antigravity (local agy CLI)",
        "windows": [
            {
                "name": "Gemini 3.8 Flash",
                "model": "gemini-3.8-flash",
                "family": "Gemini",
                "pool": "Gemini",
                "used": 4.18654,
                "span": 604800,
                "resetsAt": "2026-11-30T03:15:01.000Z",
            },
            {
                "name": "7 days",
                "pool": "Gemini",
                "used": 4.18654,
                "span": 604800,
                "resetsAt": "2026-11-30T03:15:01.000Z",
            },
            {
                "name": "5 hours",
                "pool": "Gemini",
                "used": 0.539464,
                "span": 18000,
                "resetsAt": "2026-11-23T18:15:01.000Z",
            },
            {
                "name": "7 days",
                "pool": "Claude & GPT",
                "used": 0,
                "span": 604800,
                "resetsAt": "2026-11-30T13:37:02.000Z",
            },
            {
                "name": "5 hours",
                "pool": "Claude & GPT",
                "used": 0,
                "span": 18000,
                "resetsAt": "2026-11-23T18:37:02.000Z",
            },
        ],
    }
    agy_summary = summarize_plugin_usage("agy-cli", agy_payload)
    assert agy_summary is not None
    # 应仅保留池汇总窗口，并按 pool + span 升序排列（5h 在 7d 之前）
    assert [w["name"] for w in agy_summary["windows"]] == [
        "Claude & GPT · 5h",
        "Claude & GPT · 7d",
        "Gemini · 5h",
        "Gemini · 7d",
    ]
    # 子 1% 必须保持 0.5%，绝不能错乘 100 变成 54%
    assert agy_summary["windows"][2]["used"] == 0.5
    assert agy_summary["windows"][2]["used_percent"] == 0.5
    assert agy_summary["windows"][2]["resetsAt"] == "2026-11-23T18:15:01.000Z"
    assert agy_summary["windows"][3]["used"] == 4.2

    # 2) Devin：Unix 秒时间戳 resetsAt + balance
    devin_payload = {
        "supported": True,
        "provider_name": "Devin",
        "balance": "$12.50",
        "windows": [
            {"name": "1 day", "used": 18.4, "span": 86400, "resetsAt": 1795450000},
            {"name": "ACUs", "used": 25, "display": "2.5 / 10 ACUs"},
        ],
    }
    devin_summary = summarize_plugin_usage("devin", devin_payload)
    assert devin_summary is not None
    assert devin_summary["balance"] == "$12.50"
    assert devin_summary["windows"][0]["resetsAt"].endswith("Z")
    assert devin_summary["windows"][1]["display"] == "2.5 / 10 ACUs"

    # 3) Kiro：credits + display + runsOutAt + 兼容旧 remaining 比例
    kiro_payload = {
        "plan": "Kiro Pro",
        "windows": [
            {
                "name": "Credits",
                "used": 12.5,
                "display": "125 / 1000",
                "amount": 125,
                "limit": 1000,
                "unit": "credits",
                "runsOutAt": "2026-12-01T00:00:00.000Z",
            },
            {"name": "Legacy", "remaining": 0.75},
        ],
    }
    kiro_summary = summarize_plugin_usage("kiro", kiro_payload)
    assert kiro_summary is not None
    assert kiro_summary["plan"] == "Kiro Pro"
    assert kiro_summary["windows"][0]["used"] == 12.5
    assert kiro_summary["windows"][0]["resetsAt"] == "2026-12-01T00:00:00.000Z"
    assert kiro_summary["windows"][1]["used"] == 25.0


async def test_unauthenticated_plugins_stay_disabled_and_hidden_from_models_and_quotas(tmp_path):
    """未登录的社区插件（例如同步 Magpie 插件时附带的 Devin 95 个模型）不得自动启用或污染模型列表/配额。"""
    store = Store(tmp_path / "studio.db")
    ph = PluginHostManager(tmp_path / "data", magpie_dir=tmp_path / "empty-magpie")
    gw = StudioGateway(store, plugin_host=ph)
    try:
        base_cfg = GatewayConfig(
            providers=[
                ProviderConfig(
                    id="deepseek",
                    name="DeepSeek",
                    enabled=True,
                    base_api="chat",
                    chat_url="https://api.deepseek.com/v1",
                    api_key="sk-test",
                    models=["deepseek-chat", "deepseek-reasoner"],
                    source="manual",
                )
            ]
        )
        plugin_payload = [
            {
                "id": "devin",
                "name": "Devin",
                "pkg_name": "@magpie-community/opencode-devin-auth",
                "protocol": "chat",
                "models": [f"devin-model-{i}" for i in range(95)],
                "account": {"signed_in": False, "label": "", "type": ""},
            },
            {
                "id": "kiro",
                "name": "Kiro",
                "pkg_name": "@magpie-community/opencode-kiro-auth",
                "protocol": "anthropic",
                "models": ["claude-sonnet-4"],
                "account": {"signed_in": True, "label": "alice@example.test", "type": "oauth"},
            },
        ]
        cfg1, synced = ph.sync_providers_into_config(base_cfg, plugin_payload)
        assert set(synced) == {"devin", "kiro"}
        gw.save_config(cfg1)

        devin_p = next(p for p in gw.get_config().providers if p.id == "devin")
        kiro_p = next(p for p in gw.get_config().providers if p.id == "kiro")
        assert devin_p.enabled is False and "未登录" in devin_p.note
        assert kiro_p.enabled is True and "alice@example.test" in kiro_p.note

        # 模型目录、健康计数、配额面板均不含未登录的 Devin
        models = await gw.models()
        assert not any(m["id"].startswith("devin/") for m in models)
        assert any(m["id"] == "kiro/claude-sonnet-4" for m in models)
        hello = await gw.hello()
        assert hello is not None and hello["providers"] == 2
        quotas = await gw.quotas()
        q_ids = {q["provider"] for q in quotas["data"]}
        assert "devin" not in q_ids and {"deepseek", "kiro"} <= q_ids

        # 登录后自动启用，退出登录后自动停用
        plugin_payload[0]["account"] = {"signed_in": True, "label": "devin@example.test", "type": "oauth"}
        cfg2, _ = ph.sync_providers_into_config(gw.get_config(), plugin_payload)
        assert next(p for p in cfg2.providers if p.id == "devin").enabled is True

        plugin_payload[0]["account"] = {"signed_in": False, "label": "", "type": ""}
        cfg3, _ = ph.sync_providers_into_config(cfg2, plugin_payload)
        assert next(p for p in cfg3.providers if p.id == "devin").enabled is False
    finally:
        await gw.aclose()
        await ph.aclose()


def test_reconcile_config_auth_cleans_stale_unauthenticated_plugins_and_detects_empty_magpie_auth(tmp_path):
    """从旧版升级启动时，自动停用 studio.db 中遗留的未登录 plugin 供应商，且空凭证不误判为 has_auth。"""
    magpie_dir = tmp_path / "magpie"
    magpie_dir.mkdir(parents=True)
    (magpie_dir / "plugins.json").write_text(
        json.dumps({"plugins": [{"spec": "@magpie-community/opencode-devin-auth@latest"}]}),
        encoding="utf-8",
    )
    # 模拟 Magpie 里残留的空 OAuth 记录（无 access/refresh/key/token/metadata）
    (magpie_dir / "plugin-auth.json").write_text(
        json.dumps({"kiro": {"type": "oauth", "access": "", "refresh": "", "accountId": "old"}}),
        encoding="utf-8",
    )

    data_dir = tmp_path / "data"
    plugin_dir = data_dir / "plugins"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin-auth.json").write_text(
        json.dumps({"kiro": {"type": "oauth", "access": "", "refresh": ""}, "ok-plugin": {"type": "api", "key": "k-1"}}),
        encoding="utf-8",
    )

    ph = PluginHostManager(data_dir, magpie_dir=magpie_dir)
    info = ph.local_magpie_plugins_info()
    assert info["found"] is True
    assert info["has_auth"] is False
    assert info["signed_in_providers"] == []

    stale_cfg = GatewayConfig(
        providers=[
            ProviderConfig(id="deepseek", name="DeepSeek", enabled=True, chat_url="https://api.deepseek.com/v1", api_key="sk", models=["deepseek-chat"], source="magpie-local"),
            ProviderConfig(id="devin", name="Devin", enabled=True, plugin_id="devin", source="plugin", models=["m1", "m2"]),
            ProviderConfig(id="kiro", name="Kiro", enabled=True, plugin_id="kiro", source="plugin", models=["c1"]),
            ProviderConfig(id="ok-plugin", name="OK Plugin", enabled=True, plugin_id="ok-plugin", source="plugin", models=["o1"]),
        ]
    )
    reconciled, disabled = ph.reconcile_config_auth(stale_cfg)
    assert set(disabled) == {"devin", "kiro"}
    by_id = {p.id: p for p in reconciled.providers}
    assert by_id["deepseek"].enabled is True
    assert by_id["ok-plugin"].enabled is True
    assert by_id["devin"].enabled is False and "未登录" in by_id["devin"].note
    assert by_id["kiro"].enabled is False and "未登录" in by_id["kiro"].note
