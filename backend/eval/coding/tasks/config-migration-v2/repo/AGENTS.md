# cfgkit 项目开发约定

## 错误处理
- 所有配置、迁移与校验错误必须抛出 `cfgkit.errors.ConfigError`（或其子类），并设置机器可读的 `code` 属性：
  - `UNSUPPORTED_VERSION`：不支持的 `schema_version`
  - `VALIDATION_ERROR`：缺少必填字段或字段值/类型不合法
  - `UNKNOWN_ENV_VAR`：插值时找不到环境变量且未提供默认值
- 禁止使用 `eval` / `exec`。

## v2 Schema 规范
v2 配置结构必须为：
```json
{
  "schema_version": 2,
  "service": {
    "name": "lowercase-trimmed-name",
    "env": "prod"
  },
  "database": {
    "url": "postgres://...",
    "pool": {
      "min_size": 2,
      "max_size": 10
    }
  },
  "http": {
    "timeout_ms": 3000,
    "retry_count": 3
  },
  "features": {}
}
```

## v1 -> v2 迁移规则
- `service_name` -> `service.name`（必须 `.strip().lower()`，非空）
- `environment`（缺省 `"dev"`）-> `service.env`（`.strip().lower()`）
- `db_url` -> `database.url`
- `db_pool_size`（缺省 `10`）-> `database.pool.max_size`，`database.pool.min_size` 取 `min(2, max_size)`
- `timeout_ms`（缺省 `5000`）-> `http.timeout_ms`
- `retry_count`（缺省 `2`）-> `http.retry_count`
- `features`（缺省 `{}`）保留为字典

## CLI 约定
- `python -m cfgkit.cli migrate <input> <output>`：
  - 读取并插值 `<input>`，迁移到 v2，写入 `<output>`（UTF-8 JSON，缩进 2 格）。
  - stdout 打印 JSON：`{"status": "ok", "from_version": <int>, "to_version": 2, "output": "<output>"}`，退出码 `0`。
- `python -m cfgkit.cli validate <input>`：
  - 读取并插值 `<input>`，执行 `validate_config`。
  - stdout 打印 JSON：`{"status": "ok", "schema_version": <int>}`，退出码 `0`。
- 遇到 `ConfigError` 时，在 stderr 打印包含错误码 `err.code` 的信息并以退出码 `2` 退出。
