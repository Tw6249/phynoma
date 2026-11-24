请在 `lru.py` 里实现 `LRUCache` 类：一个固定容量的「最近最少使用」缓存。

接口：

- `LRUCache(capacity: int)`：`capacity` 必须是正整数，否则（0 或负数）抛出 `ValueError`。
- `get(key, default=None)`：返回 `key` 对应的值；不存在时返回 `default`。命中时把该 key 标记为「最近使用」。
- `put(key, value)`：写入或更新值，并把该 key 标记为「最近使用」。写入新 key 后如果数量超过容量，淘汰**最久未使用**的那个 key。更新已有 key 不会增加数量。
- `len(cache)`：当前保存的条目数。
- `key in cache`：是否包含该 key；**只查询、不改变**使用顺序。
- `keys()`：返回所有 key 的列表，顺序从最久未使用到最近使用。

不要安装任何第三方包。
