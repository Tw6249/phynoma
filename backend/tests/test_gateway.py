import json

import httpx

from studio.core.contracts import Verdict
from studio.core.gateway import MagpieGateway, Usage, _schema_for, _strip_fences


def gw_with(handler) -> MagpieGateway:
    return MagpieGateway(root="http://fake", transport=httpx.MockTransport(handler))


def reply(content: str, usage=None) -> httpx.Response:
    return httpx.Response(200, json={"model": "m", "choices": [{"message": {"content": content}}],
                                     "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5}})


VERDICT = {"score": 8, "issues": [], "strengths": ["ok"]}


def test_schema_is_strict_compatible():
    s = _schema_for(Verdict)
    assert s["additionalProperties"] is False and set(s["required"]) == {"score", "issues", "strengths"}
    issue = s["$defs"]["Issue"]
    assert issue["additionalProperties"] is False and "title" not in issue


def test_strip_fences_and_think_tags():
    assert _strip_fences('```json\n{"a":1}\n```') == '{"a":1}'
    assert _strip_fences('<think>hmm</think>\n{"a":1}') == '{"a":1}'


async def test_structured_downgrades_from_strict_and_remembers():
    seen = []

    def handler(req: httpx.Request):
        body = json.loads(req.content)
        rf = (body.get("response_format") or {}).get("type")
        seen.append(rf)
        if rf == "json_schema":
            return httpx.Response(400, json={"error": "response_format json_schema unsupported"})
        return reply("```json\n" + json.dumps(VERDICT) + "\n```")

    gw = gw_with(handler)
    obj, res = await gw.structured("m", [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
                                   Verdict)
    assert obj.score == 8 and seen == ["json_schema", "json_object"]
    await gw.structured("m", [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}], Verdict)
    assert seen[-1] == "json_object", "第二次应直接使用记住的降级等级"
    await gw.aclose()


async def test_structured_retries_once_with_validation_error():
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        if n["i"] == 1:
            return reply('{"score": 99, "issues": [], "strengths": []}')   # 超出 1-10
        msgs = json.loads(req.content)["messages"]
        assert "未通过校验" in msgs[-1]["content"]
        return reply(json.dumps(VERDICT))

    gw = gw_with(handler)
    obj, res = await gw.structured("m", [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}],
                                   Verdict)
    assert obj.score == 8 and res.usage.prompt == 20, "两次调用的用量要累加"
    await gw.aclose()


async def test_temperature_rejected_is_dropped_and_remembered():
    bodies = []

    def handler(req):
        b = json.loads(req.content)
        bodies.append(b)
        if "temperature" in b:
            return httpx.Response(400, json={"error": "Unsupported parameter: temperature"})
        return reply("hi")

    gw = gw_with(handler)
    r = await gw.complete("m", [{"role": "user", "content": "x"}], temperature=0.9)
    assert r.content == "hi"
    await gw.complete("m", [{"role": "user", "content": "x"}], temperature=0.9)
    assert "temperature" not in bodies[-1]
    await gw.aclose()


async def test_stream_parses_deltas_usage_and_tool_calls():
    sse = "\n".join([
        'data: {"model":"group/x","choices":[{"delta":{"content":"he"}}]}',
        'data: {"choices":[{"delta":{"reasoning_content":"think"}}]}',
        'data: {"choices":[{"delta":{"content":"llo"}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"web_search","arguments":"{\\"q"}}]}}]}',
        'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"uery\\":\\"x\\"}"}}]},"finish_reason":"tool_calls"}]}',
        'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":3,"prompt_tokens_details":{"cached_tokens":2}}}',
        "data: [DONE]", ""])

    gw = gw_with(lambda req: httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"}))
    out = [x async for x in gw.stream("m", [{"role": "user", "content": "x"}])]
    deltas = [v for k, v in out if k == "delta"]
    result = out[-1][1]
    assert deltas == ["he", "llo"] and ("reasoning", "think") in out
    assert result.content == "hello" and result.usage.cached == 2
    assert result.tool_calls[0]["function"] == {"name": "web_search", "arguments": '{"query":"x"}'}
    await gw.aclose()


async def test_stream_retries_transient_error_before_output(monkeypatch):
    import studio.core.gateway as g
    monkeypatch.setattr(g, "BACKOFF", (0, 0))
    n = {"i": 0}
    ok = "\n".join(['data: {"choices":[{"delta":{"content":"hi"}}]}', "data: [DONE]", ""])
    bad = "\n".join(['data: {"error":{"message":"Unable to forward upstream stream"}}', ""])

    def handler(req):
        n["i"] += 1
        return httpx.Response(200, text=bad if n["i"] == 1 else ok, headers={"content-type": "text/event-stream"})

    gw = gw_with(handler)
    out = [x async for x in gw.stream("m", [{"role": "user", "content": "x"}])]
    assert n["i"] == 2 and out[-1][1].content == "hi"
    await gw.aclose()


async def test_stream_does_not_retry_after_output(monkeypatch):
    import pytest
    import studio.core.gateway as g
    monkeypatch.setattr(g, "BACKOFF", (0, 0))
    n = {"i": 0}
    half = "\n".join(['data: {"choices":[{"delta":{"content":"partial"}}]}',
                      'data: {"error":{"message":"boom"}}', ""])

    def handler(req):
        n["i"] += 1
        return httpx.Response(200, text=half, headers={"content-type": "text/event-stream"})

    gw = gw_with(handler)
    with pytest.raises(g.GatewayError):
        _ = [x async for x in gw.stream("m", [{"role": "user", "content": "x"}])]
    assert n["i"] == 1, "已经输出过正文时不能重试，否则会重复"
    await gw.aclose()


async def test_complete_retries_503_then_succeeds(monkeypatch):
    import studio.core.gateway as g
    monkeypatch.setattr(g, "BACKOFF", (0, 0))
    n = {"i": 0}

    def handler(req):
        n["i"] += 1
        return httpx.Response(503, text="busy") if n["i"] < 3 else reply("ok")

    gw = gw_with(handler)
    assert (await gw.complete("m", [{"role": "user", "content": "x"}])).content == "ok" and n["i"] == 3
    await gw.aclose()


async def test_cost_uses_cache_read_price():
    def handler(req):
        return httpx.Response(200, json={"data": [{"id": "m", "pricing": {
            "prompt": "0.000001", "completion": "0.000002", "input_cache_read": "0.0000001"}}]})

    gw = gw_with(handler)
    c = await gw.cost("m", Usage(prompt=1000, completion=500, cached=400))
    assert abs(c - (600 * 1e-6 + 400 * 1e-7 + 500 * 2e-6)) < 1e-12
    assert await gw.cost("unknown", Usage(prompt=1)) is None
    await gw.aclose()
