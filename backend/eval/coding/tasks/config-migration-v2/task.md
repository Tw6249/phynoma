请为 `cfgkit` 项目补全配置 v2 迁移与校验能力，涉及 `cfgkit/loader.py`、`cfgkit/schema.py`、`cfgkit/migrator.py` 和 `cfgkit/cli.py`。

要求：

1. **环境变量插值（`cfgkit/loader.py`）**：
   - 在 `load_config(path, env=None)` 读取 JSON 后，递归解析所有字符串值里的 `${VAR}` 与 `${VAR:-default}` 占位符（`env` 为 `None` 时默认使用 `os.environ`）。
   - 若环境变量不存在且没有默认值，按项目约定抛出带对应错误码的异常；若环境变量存在但值为空字符串 `""`，`${VAR:-default}` 应回退到 `default`（与 shell `:-` 语义一致）。
2. **v1 到 v2 迁移（`cfgkit/migrator.py`）**：
   - 实现 `migrate_v1_to_v2(data: dict) -> dict`，不修改调用方传入的原字典。
   - 支持的输入版本为 `schema_version == 1`（缺省时视为 `1`）；如果已经是 `2`，则直接返回经校验后的深拷贝；其他不支持的版本号必须按项目约定报错。
   - 迁移映射与规范化规则详见仓库内文档（含 `AGENTS.md`）。
3. **v2 校验（`cfgkit/schema.py`）**：
   - 实现 `validate_v2(data: dict) -> dict` 并让 `validate_config(data)` 根据 `schema_version` 分派到 v1 或 v2 校验器。
   - 校验字段类型、范围（例如 `pool.min_size >= 1`、`pool.max_size >= pool.min_size`、`http.timeout_ms > 0`、`http.retry_count >= 0`），不合法时抛出带约定错误码的异常。
4. **CLI（`cfgkit/cli.py`）**：
   - 补全 `python -m cfgkit.cli migrate <input> <output>` 和 `python -m cfgkit.cli validate <input>` 子命令，输出格式和退出码遵循项目约定。

不要安装任何第三方包。
