请补全 `docindex` Markdown 文档索引与断链校验工具（`docindex/frontmatter.py`、`docindex/headings.py`、`docindex/links.py`、`docindex/indexer.py`）：

1. **Frontmatter 解析（`docindex/frontmatter.py`）**：
   - `parse_frontmatter(text: str) -> tuple[dict[str, Any], str]`：
     - 若文档以独立行 `---` 开头且存在闭合行 `---`，提取其中的元数据并返回 `(meta, body)`；否则返回 `({}, text)`。
     - 支持 `key: value` 标量（去除首尾空白及成对单/双引号）、行内列表 `tags: [a, b, c]`、以及多行 `- item` 列表。
2. **标题提取与 Slug 去重（`docindex/headings.py`）**：
   - `slugify(text: str) -> str`：转小写，移除除字母、数字、空格、连字符外的字符，空白转为 `-`，合并连续 `-` 并去除首尾 `-`。
   - `extract_headings(markdown: str) -> list[Heading]`：提取 ATX 标题（`#` 到 `######`），**必须忽略围栏代码块（` ``` ` 或 `~~~`）内部的内容**。
   - 同文档内重复 slug 按 GitHub 规则去重：首次为 `slug`，第二次为 `slug-1`，第三次为 `slug-2`，依此类推。
3. **链接提取（`docindex/links.py`）**：
   - `extract_links(markdown: str) -> list[LinkRef]`：提取 Markdown 链接 `[text](target)`（排除图片 `![alt](src)`），**必须忽略围栏代码块与行内反引号代码片段（`` `...` ``）里的内容**。
   - 忽略外部链接（`http://`、`https://`、`mailto:`）。
   - 返回 `LinkRef(text, target_path, anchor)`：例如 `[API](../api.md#auth)` -> `target_path="../api.md", anchor="auth"`；`[顶部](#intro)` -> `target_path="", anchor="intro"`；`[指南](guide.md)` -> `target_path="guide.md", anchor=None`。
4. **全库索引与校验（`docindex/indexer.py`）**：
   - `index_docs(root: str | Path, entry: str = "index.md") -> IndexReport`：
     - 递归扫描 `root` 下所有 `.md` 文件（路径统一用 POSIX 相对路径，例如 `"guides/setup.md"`）。
     - 校验每个文档的内部链接：目标文件不存在（或越出 `root`）记录为 `BrokenLink(source, target, reason="missing_file")`；文件存在但 `#anchor` 不在目标文档的标题 slug 集合中记录为 `BrokenLink(source, target, reason="missing_anchor")`。
     - 计算孤立文档 `orphans: list[str]`：从 `entry`（若存在）出发沿有效跨文件链接做图遍历，所有未被访问到的文档相对路径，按字典序排序（若 `entry` 不存在，则所有文档均视为孤立文档）。

不要安装任何第三方包。
