# 项目约定

本文件写给所有贡献者和 AI 编码助手。改代码前先读完，改代码时严格遵守。

## 代码组织

1. 业务函数放在 `services/` 包里：**一个函数一个文件，文件名与函数名相同**。例如 `services/get_user.py` 里的 `get_user`。
2. 数据访问只通过 `store.py` 提供的函数，不要直接读写 `store._USERS` 等内部变量。
3. 密码只能以哈希形式保存，使用 `security.hash_password`。

## 错误处理

4. 所有业务错误都抛 `errors.AppError(code, message)`，`code` 使用 `errors.ErrorCode` 里的常量。
   **不要抛 `ValueError`、`KeyError` 等内置异常**；需要新的错误码时加到 `ErrorCode` 里。

## 数据规范

5. 邮箱在使用前一律去掉首尾空白并转成小写。

## 测试

6. 测试放在 `tests/` 下，用 pytest。
