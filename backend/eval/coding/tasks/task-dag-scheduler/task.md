请补全 `dagrun` 任务 DAG 调度器（`dagrun/graph.py`、`dagrun/cache.py`、`dagrun/runner.py`）：

1. **图校验与分层波次（`dagrun/graph.py`）**：
   - `TaskGraph.add_task(node)` 遇到重复任务名抛出 `DuplicateTaskError`。
   - `TaskGraph.validate()` 检查所有依赖都存在（否则抛出 `MissingTaskError`），并检测是否存在环。若存在环，抛出 `CycleError(cycle)`，其中 `cycle` 是一个列表，首尾为同一节点名，按依赖方向给出具体环路径（例如 `["a", "b", "c", "a"]`）。
   - `TaskGraph.execution_waves() -> list[list[str]]`：先校验图，再返回可并行执行的分层波次（第 0 层为所有无依赖任务，第 k 层为所有依赖已在前 k-1 层完成的任务），**每一层内按任务名字典序排序**。
2. **内容哈希缓存（`dagrun/cache.py`）**：
   - `HashCache.compute_key(name, inputs, dep_outputs)`：根据任务名、任务 `inputs`（JSON 规范化，key 排序）及上游输出映射 `dep_outputs` 计算确定性的 SHA-256 十六进制摘要，确保键顺序不同但内容等价时得到相同哈希。
   - `get(key)` / `set(key, value)` 存取缓存值（返回深拷贝防止调用方篡改缓存内部状态）。
3. **执行与失败传播（`dagrun/runner.py`）**：
   - `DagRunner.run(graph)` 按 `execution_waves()` 依次执行任务：
     - 传递给 `node.fn(inputs, dep_outputs)` 的 `dep_outputs` 是 `{dep_name: dep_result.output}` 字典。
     - 若某任务的任意上游依赖处于 `"failed"` 或 `"skipped"` 状态，则该任务**不能执行**，其状态记为 `"skipped"`（`error` 记录原因，如 `"upstream failed: ..."`），但**互不依赖的其他分支必须继续正常执行**。
     - 若 `cache` 存在且命中当前内容哈希键，则直接复用缓存输出，不调用 `node.fn`，并将 `TaskResult.cached = True`、`status = "ok"`；只有执行成功的任务才写入缓存，失败任务不写缓存。
     - 若 `node.fn` 抛出异常，捕获后记为 `status = "failed"`、`error = str(exc)`。
   - 返回 `RunSummary(results=..., waves=...)`，其中 `results` 是 `{task_name: TaskResult}`。

不要安装任何第三方包。
