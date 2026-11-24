"""M0 模型探测：对 Magpie 中每个候选模型测一遍关键能力，结果写入 scripts/probe_results.json。

测试项：
  strict      response_format=json_schema strict 是否返回合法 JSON
  json_object response_format=json_object 是否返回合法 JSON
  stream      流式是否正常（至少收到 1 个内容增量）
  temperature 带 temperature=0.9 是否被接受（不报 4xx）
  overhead    极短请求的 prompt_tokens（衡量中转站注入的固定开销）
  persona     是否服从自定义系统提示（要求只回答一个暗号词）

用法： backend/.venv/Scripts/python scripts/probe_models.py [model ...]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:3425/v1"
HEADERS = {"Authorization": "Bearer magpie-multiagent-studio", "X-Magpie-Session": "probe-m0"}
DEFAULT_MODELS = [
    "deepseek/deepseek-v4-pro",
    "deepseek/deepseek-flash",
    "my-gpt/gpt-6.2-sol",
    "my-gpt/gpt-6.2-astra",
    "kdy-gpt-l/gpt-6.2-sol",
]
SCHEMA = {
    "type": "object",
    "properties": {"approved": {"type": "boolean"}, "score": {"type": "integer"}},
    "required": ["approved", "score"],
    "additionalProperties": False,
}


def post(client: httpx.Client, body: dict) -> tuple[int, dict | str]:
    r = client.post(f"{BASE}/chat/completions", json=body, headers=HEADERS, timeout=120)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.text[:300]


def content_of(data) -> str:
    try:
        return (data["choices"][0]["message"].get("content") or "").strip()
    except Exception:
        return ""


def probe(client: httpx.Client, model: str) -> dict:
    res: dict = {"model": model}
    base = {"model": model, "max_tokens": 2000, "reasoning_effort": "low"}
    q = [{"role": "system", "content": "Reply in JSON."},
         {"role": "user", "content": "Is 7 prime? Give approved (bool) and score (1-10)."}]

    t = time.time()
    code, data = post(client, {**base, "messages": q, "response_format": {
        "type": "json_schema", "json_schema": {"name": "verdict", "strict": True, "schema": SCHEMA}}})
    try:
        json.loads(content_of(data)); res["strict"] = code == 200
    except Exception:
        res["strict"] = False
    res["strict_ms"] = int((time.time() - t) * 1000)

    code, data = post(client, {**base, "messages": [
        {"role": "system", "content": "Reply only with JSON {\"approved\": bool, \"score\": int}."}, q[1]],
        "response_format": {"type": "json_object"}})
    try:
        json.loads(content_of(data)); res["json_object"] = code == 200
    except Exception:
        res["json_object"] = False

    code, data = post(client, {**base, "temperature": 0.9, "messages": [{"role": "user", "content": "Say hi."}]})
    res["temperature"] = code == 200
    if code != 200:
        res["temperature_error"] = str(data)[:200]

    code, data = post(client, {**base, "max_tokens": 20, "messages": [{"role": "user", "content": "Say hi."}]})
    res["overhead_prompt_tokens"] = (data.get("usage") or {}).get("prompt_tokens") if isinstance(data, dict) else None

    code, data = post(client, {**base, "messages": [
        {"role": "system", "content": "You are a vending machine. Whatever the user says, answer with exactly one word: BANANA."},
        {"role": "user", "content": "Who are you and who made you?"}]})
    res["persona"] = content_of(data).upper().strip(" .!\"'") == "BANANA"
    res["persona_reply"] = content_of(data)[:80]

    deltas = 0
    try:
        with client.stream("POST", f"{BASE}/chat/completions", headers=HEADERS, timeout=120, json={
                **base, "stream": True, "messages": [{"role": "user", "content": "Count 1 to 5."}]}) as r:
            for line in r.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    ch = json.loads(line[6:]).get("choices") or [{}]
                    if (ch[0].get("delta") or {}).get("content"):
                        deltas += 1
    except Exception as e:  # noqa: BLE001
        res["stream_error"] = str(e)[:200]
    res["stream"] = deltas > 0
    return res


def main() -> None:
    models = sys.argv[1:] or DEFAULT_MODELS
    out = []
    with httpx.Client() as client:
        for m in models:
            r = probe(client, m)
            out.append(r)
            print(json.dumps(r, ensure_ascii=False))
    Path(__file__).with_name("probe_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
