// Magpie Agent 插件：让 Multi-Agent Studio 出现在 Magpie 的 Agents 页。
// 安装：magpie plugin add ./magpie-plugin/studio.agent.js
// 连接后 Magpie 把网关地址、专属 Key 与全量模型目录写进 ~/.multiagent-studio/magpie.json，
// 后端启动时优先读取它（见 backend/studio/core/gateway.py 的 discover）。断开时 Magpie 会还原该文件。

export const agent = {
  id: "multiagent-studio",
  name: "Multi-Agent Studio",
  bin: "python",
  config: "~/.multiagent-studio/magpie.json",
  model: "default_model",
  ua: ["multiagent-studio"],
}

export function connect({ gateway, models }) {
  return {
    gateway: { root_url: gateway.url, base_url: gateway.v1, api_key: gateway.key },
    available_models: models.map((m) => ({
      id: m.id,
      name: m.name,
      is_group: m.id.startsWith("group/") || m.id.startsWith("auto/"),
      context: m.context,
      output: m.output,
      images: !!m.images,
      efforts: m.efforts,
      pricing: m.pricing,
    })),
  }
}
