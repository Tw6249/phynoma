请升级 `minisql` 内存 SQL 查询引擎（`minisql/lexer.py`、`minisql/parser.py`、`minisql/executor.py`、`minisql/table.py`、`minisql/errors.py`），使其支持以下完整查询能力：

1. **词法器（`minisql/lexer.py`）**：
   - 字符串字面量使用单引号 `'...'`，支持 SQL 标准的双单引号转义（例如 `'O''Brien'` 解析为 `O'Brien`）；未闭合的字符串应抛出 `SqlSyntaxError`。
   - 支持整数、浮点数与负数字面量，以及操作符 `=`、`!=`、`<`、`<=`、`>`、`>=`、`(`、`)`、`,`、`*`。
   - 关键字不区分大小写：`SELECT`、`FROM`、`WHERE`、`AND`、`OR`、`NOT`、`IS`、`NULL`、`ORDER`、`BY`、`ASC`、`DESC`、`GROUP`、`LIMIT`、`AS`、`COUNT`。
2. **语法解析（`minisql/parser.py`）**：
   - `SELECT` 列表支持 `*`、列名、`COUNT(*)` 以及可选别名 `AS <alias>`（`COUNT(*)` 无别名时输出列名默认为 `"COUNT(*)"`）。
   - `WHERE` 表达式遵循标准优先级：`括号 ()` > `NOT` > `AND` > `OR`；支持 `col IS NULL` 与 `col IS NOT NULL` 以及常规比较运算。
   - 支持 `GROUP BY <col1>[, <col2>...]`、`ORDER BY <col1> [ASC|DESC][, ...]`（默认 `ASC`）以及 `LIMIT <n>`（`n >= 0`）。
   - 语法错误抛出 `SqlSyntaxError`。
3. **执行器（`minisql/executor.py`）**：
   - SQL 三值/空值比较约定：当普通比较（`=`、`!=`、`<`、`<=`、`>`、`>=`）任一侧为 `None` 时结果为 `False`；空值判断必须通过 `IS NULL` / `IS NOT NULL`。
   - 未知表名或未知列名抛出 `SqlExecutionError`。
   - `ORDER BY` 多列排序支持按原表列名（即使未出现在 `SELECT` 列表中）或 `SELECT` 别名排序，`None` 值始终排在最后（无论是 `ASC` 还是 `DESC`）。
   - 支持全局聚合（如 `SELECT COUNT(*) FROM users`）以及带 `GROUP BY` 的分组聚合（如 `SELECT dept, COUNT(*) AS cnt FROM emp GROUP BY dept ORDER BY cnt DESC, dept ASC`）。
   - 返回 `list[dict[str, Any]]`，行顺序遵循 `ORDER BY` 和 `LIMIT`。

不要安装任何第三方包。
