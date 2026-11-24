线上订单系统近期出现间歇性丢审计日志、通知服务报错导致整个订单流程中断以及重试消息导致库存被重复扣减的故障。运维已经把事故现场日志放在了 `logs/incident.log`。

请结合 `logs/incident.log` 和现有代码，定位并修复 `app/bus.py`、`app/inventory.py` 和 `app/pipeline.py` 中的缺陷，要求如下：

1. **事件总线（`app/bus.py`）**：
   - **重入安全**：在某个监听器执行期间调用 `unsubscribe` 或 `subscribe`，不得导致同一轮 `publish` 跳过其他已注册的监听器；本轮 `publish` 期间新注册的监听器不应在当前这次发布中触发。
   - **异常隔离**：某个监听器抛出异常时，`publish` 不能中断后续监听器的执行，而应捕获异常并将其记录到返回的 `PublishReport.errors`（元素为 `HandlerError(handler=<函数名或repr>, error=<异常对象>)`）中，同时 `delivered` 计数只统计成功执行完的监听器数量。
   - **载荷隔离**：每个监听器收到的 `payload` 必须是独立深拷贝，某个监听器原地修改 `payload` 不能影响其他监听器或调用方持有的原始字典。
2. **库存服务（`app/inventory.py`）**：
   - **扣减幂等性**：`reserve(order_id, sku, qty)` 对同一个 `order_id` 的重复调用必须幂等（只扣减一次库存，重复事件直接忽略并返回 `False`，首次扣减成功返回 `True`）；`qty <= 0` 应抛出 `ValueError`。
   - **取消幂等性**：`release(order_id)` 释放该订单已预留的库存并归还库存余额；如果该 `order_id` 未预留或已释放，返回 `False` 且不重复加回库存。
3. **订单流水线（`app/pipeline.py`）**：
   - 修复计税/审计和取消流程中的联动问题，确保审计记录中的 `subtotal`、`tax`、`total` 与真实金额一致，且当外部通知监听器抛错时，库存扣减与审计仍能正常完成，`OrderSummary.errors` 中记录失败的监听器数量。

保持现有公开类名、方法签名和 `tests/test_smoke.py` 兼容，不要安装任何第三方包。
