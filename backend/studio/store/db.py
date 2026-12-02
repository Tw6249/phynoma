"""SQLite 持久化：会话、运行、事件日志、阵容预设。

一条用户消息 = 一次运行（runs.message → runs.final_output）。
辩论过程不另存，界面上的协作抽屉直接回放 events 表。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  message TEXT NOT NULL,
  config TEXT NOT NULL,
  status TEXT NOT NULL,            -- running | awaiting_approval | completed | failed | cancelled
  spec TEXT, draft TEXT, verdict TEXT,
  final_output TEXT, error TEXT,
  cost_usd REAL NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
  steps INTEGER NOT NULL DEFAULT 0, active_ms INTEGER NOT NULL DEFAULT 0,
  cost_unknown INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_conv ON runs(conversation_id, created_at);
CREATE TABLE IF NOT EXISTS events (
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL, ts REAL NOT NULL,
  PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS presets (
  name TEXT PRIMARY KEY, config TEXT NOT NULL, builtin INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hypotheses (
  id TEXT PRIMARY KEY,
  scope_key TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  run_id TEXT,
  title TEXT NOT NULL,
  claim TEXT NOT NULL,
  prediction TEXT NOT NULL DEFAULT '',
  baseline TEXT NOT NULL DEFAULT '',
  falsification_criteria TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'proposed',
  confidence INTEGER NOT NULL DEFAULT 0,
  evidence TEXT NOT NULL DEFAULT '[]',
  counterexamples TEXT NOT NULL DEFAULT '[]',
  confounds TEXT NOT NULL DEFAULT '[]',
  lesson_learned TEXT NOT NULL DEFAULT '',
  next_hypotheses TEXT NOT NULL DEFAULT '[]',
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS hypotheses_scope ON hypotheses(scope_key, updated_at DESC);
CREATE TABLE IF NOT EXISTS mode_records (
  id TEXT PRIMARY KEY,
  namespace TEXT NOT NULL,
  scope_key TEXT NOT NULL,
  conversation_id TEXT,
  run_id TEXT,
  kind TEXT NOT NULL DEFAULT 'record',
  status TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  payload TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS mode_records_ns_scope ON mode_records(namespace, scope_key, updated_at DESC);
CREATE TABLE IF NOT EXISTS gateway_usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  session_id TEXT,
  asked_model TEXT NOT NULL,
  actual_model TEXT NOT NULL,
  provider_id TEXT NOT NULL,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0,
  ms INTEGER NOT NULL DEFAULT 0,
  status INTEGER NOT NULL DEFAULT 200
);
CREATE INDEX IF NOT EXISTS gateway_usage_ts ON gateway_usage(ts DESC);
CREATE TABLE IF NOT EXISTS queued_messages (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  message TEXT NOT NULL,
  config TEXT NOT NULL,
  attachments TEXT NOT NULL DEFAULT '[]',
  images TEXT NOT NULL DEFAULT '[]',
  position INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS queued_messages_conv ON queued_messages(conversation_id, position, created_at);
CREATE TABLE IF NOT EXISTS remote_sessions (
  id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL DEFAULT '远程设备',
  client_ip TEXT NOT NULL DEFAULT '',
  user_agent TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  last_seen_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS remote_sessions_hash ON remote_sessions(token_hash);
"""

# 旧库升级：(表, 列, 定义)
MIGRATIONS = [
    ("conversations", "workspace", "TEXT"),
    ("conversations", "parent_id", "TEXT"),
    ("conversations", "pinned", "INTEGER NOT NULL DEFAULT 0"),
    ("conversations", "lifecycle_state", "TEXT NOT NULL DEFAULT 'active'"),
    ("conversations", "snooze_until", "REAL"),
    ("conversations", "side_parent_id", "TEXT"),
    ("conversations", "goal_text", "TEXT"),
    ("conversations", "goal_status", "TEXT"),
    ("runs", "attachments", "TEXT"),
    ("runs", "summary", "TEXT"),          # 这次运行的操作记录（读/改了哪些文件、跑了哪些命令），给下一轮当上下文
    ("runs", "engine_state", "TEXT"),     # 执行引擎的状态，例如 Codex / Claude / ACP 会话 id
    ("runs", "mode_state", "TEXT"),       # 模式暂停/续跑检查点状态（JSON）
]

TERMINAL = ("completed", "failed", "cancelled")
LIFECYCLE_STATES = ("active", "settled", "snoozed", "archived")
JSON_COLS = (
    "config", "spec", "verdict", "attachments", "images", "engine_state", "mode_state", "payload",
    "falsification_criteria", "evidence", "counterexamples", "confounds", "next_hypotheses",
)


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in JSON_COLS:
        if k in d and d[k] is not None:
            d[k] = json.loads(d[k])
    if "cost_unknown" in d:
        d["cost_unknown"] = bool(d["cost_unknown"])
    if "pinned" in d:
        d["pinned"] = bool(d["pinned"])
    if "revoked" in d:
        d["revoked"] = bool(d["revoked"])
    if "lifecycle_state" in d and not d["lifecycle_state"]:
        d["lifecycle_state"] = "active"
    return d


def compact_events(events: list[dict]) -> list[dict]:
    """合并严格相邻且同 (type, step_id, role) 的 token / reasoning 事件，保留最后一条的 seq/ts。
    遇到 tool_call 等其它事件会自动断开合并，从而完整保留 textOffset 位置。
    """
    out: list[dict] = []
    for ev in events:
        t = ev.get("type")
        if t in ("token", "reasoning") and out and out[-1].get("type") == t:
            prev_d = out[-1].get("data") or {}
            cur_d = ev.get("data") or {}
            if prev_d.get("step_id") == cur_d.get("step_id") and prev_d.get("role") == cur_d.get("role"):
                merged_d = {**prev_d, "delta": f"{prev_d.get('delta') or ''}{cur_d.get('delta') or ''}"}
                out[-1] = {"seq": ev["seq"], "type": t, "data": merged_d, "ts": ev["ts"]}
                continue
        out.append(ev)
    return out


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self._seq: dict[str, int] = {}
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("PRAGMA temp_store=MEMORY")
            self.db.execute("PRAGMA cache_size=-16000")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(SCHEMA)
            for table, col, decl in MIGRATIONS:
                cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
                if col not in cols:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            self.db.commit()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [_row(r) for r in self.db.execute(sql, args).fetchall()]  # type: ignore[misc]

    def _one(self, sql: str, args: tuple = ()) -> dict | None:
        with self.lock:
            return _row(self.db.execute(sql, args).fetchone())

    # ---------- 会话 ----------

    def create_conversation(
        self,
        title: str,
        workspace: str | None = None,
        *,
        side_parent_id: str | None = None,
    ) -> dict:
        now = time.time()
        cid = uuid.uuid4().hex[:12]
        self._exec(
            """INSERT INTO conversations
               (id, title, created_at, updated_at, workspace, side_parent_id, lifecycle_state, pinned)
               VALUES (?,?,?,?,?,?,?,?)""",
            (cid, title[:60] or "新会话", now, now, workspace, side_parent_id, "active", 0),
        )
        return self.get_conversation(cid)  # type: ignore[return-value]

    def set_conversation_workspace(self, cid: str, workspace: str | None) -> None:
        self._exec("UPDATE conversations SET workspace=? WHERE id=?", (workspace, cid))

    def set_conversation_pinned(self, cid: str, pinned: bool) -> None:
        self._exec("UPDATE conversations SET pinned=? WHERE id=?", (1 if pinned else 0, cid))

    def set_conversation_lifecycle(
        self,
        cid: str,
        state: str,
        *,
        snooze_until: float | None = None,
    ) -> None:
        if state not in LIFECYCLE_STATES:
            raise ValueError(f"无效的会话状态：{state}")
        su = snooze_until if state == "snoozed" else None
        self._exec(
            "UPDATE conversations SET lifecycle_state=?, snooze_until=? WHERE id=?",
            (state, su, cid),
        )
        # 归档父线程时同步归档其侧边提问；重新激活父线程时恢复侧聊
        if state == "archived":
            self._exec("UPDATE conversations SET lifecycle_state='archived' WHERE side_parent_id=?", (cid,))
        elif state == "active":
            self._exec(
                "UPDATE conversations SET lifecycle_state='active' WHERE side_parent_id=? AND lifecycle_state='archived'",
                (cid,),
            )

    def set_conversation_goal(self, cid: str, goal_text: str | None, goal_status: str | None = None) -> None:
        self._exec(
            "UPDATE conversations SET goal_text=?, goal_status=? WHERE id=?",
            (goal_text, goal_status, cid),
        )

    def wake_due_snoozed(self, now: float | None = None) -> int:
        ts = time.time() if now is None else float(now)
        cur = self._exec(
            """UPDATE conversations SET lifecycle_state='active', snooze_until=NULL
               WHERE lifecycle_state='snoozed' AND snooze_until IS NOT NULL AND snooze_until > 0 AND snooze_until <= ?""",
            (ts,),
        )
        return cur.rowcount

    def get_conversation(self, cid: str) -> dict | None:
        return self._one("SELECT * FROM conversations WHERE id=?", (cid,))

    def list_conversations(self, limit: int = 200, *, include_side_chats: bool = False) -> list[dict]:
        self.wake_due_snoozed()
        where = "" if include_side_chats else "WHERE c.side_parent_id IS NULL"
        return self._all(
            f"""SELECT c.*,
                       (SELECT status FROM runs WHERE conversation_id=c.id ORDER BY created_at DESC LIMIT 1) AS last_status,
                       (SELECT COUNT(*) FROM queued_messages WHERE conversation_id=c.id) AS queued_count,
                       (SELECT COUNT(*) FROM conversations sc WHERE sc.side_parent_id=c.id) AS side_chat_count
                FROM conversations c
                {where}
                ORDER BY c.pinned DESC, c.updated_at DESC
                LIMIT ?""",
            (limit,),
        )

    def list_side_chats(self, parent_cid: str) -> list[dict]:
        return self._all(
            """SELECT c.*,
                      (SELECT status FROM runs WHERE conversation_id=c.id ORDER BY created_at DESC LIMIT 1) AS last_status
               FROM conversations c
               WHERE c.side_parent_id=?
               ORDER BY c.updated_at DESC""",
            (parent_cid,),
        )

    def search_conversations(self, query: str, *, include_archived: bool = False, limit: int = 30) -> list[dict]:
        """全文搜索会话：同时匹配标题、工作区路径及历史消息/交付正文。"""
        self.wake_due_snoozed()
        q = (query or "").strip()
        if not q:
            return self.list_conversations(limit=limit)
        like = f"%{q}%"
        arch_clause = "" if include_archived else "AND COALESCE(c.lifecycle_state, 'active') != 'archived'"
        rows = self._all(
            f"""SELECT c.*,
                       (SELECT status FROM runs WHERE conversation_id=c.id ORDER BY created_at DESC LIMIT 1) AS last_status,
                       (SELECT message FROM runs WHERE conversation_id=c.id
                        AND (message LIKE ? OR COALESCE(final_output, '') LIKE ?)
                        ORDER BY created_at DESC LIMIT 1) AS matched_message
                FROM conversations c
                WHERE c.side_parent_id IS NULL
                  {arch_clause}
                  AND (
                    c.title LIKE ?
                    OR COALESCE(c.workspace, '') LIKE ?
                    OR EXISTS (
                      SELECT 1 FROM runs r
                      WHERE r.conversation_id = c.id
                        AND (r.message LIKE ? OR COALESCE(r.final_output, '') LIKE ?)
                    )
                  )
                ORDER BY c.pinned DESC, c.updated_at DESC
                LIMIT ?""",
            (like, like, like, like, like, like, limit),
        )
        return rows

    def rename_conversation(self, cid: str, title: str) -> None:
        self._exec("UPDATE conversations SET title=? WHERE id=?", (title[:60], cid))

    def delete_conversation(self, cid: str) -> None:
        # 级联清理该线程下的侧边提问
        self._exec("DELETE FROM conversations WHERE side_parent_id=?", (cid,))
        self._exec("DELETE FROM conversations WHERE id=?", (cid,))

    def touch_conversation(self, cid: str) -> None:
        self._exec("UPDATE conversations SET updated_at=? WHERE id=?", (time.time(), cid))

    # ---------- 运行 ----------

    def create_run(self, conversation_id: str, message: str, config: dict,
                   attachments: list[str] | None = None) -> dict:
        now = time.time()
        rid = f"run-{uuid.uuid4().hex[:12]}"
        self._exec("""INSERT INTO runs (id, conversation_id, message, config, status, created_at, updated_at,
                                        attachments) VALUES (?,?,?,?,?,?,?,?)""",
                   (rid, conversation_id, message, json.dumps(config, ensure_ascii=False), "running", now, now,
                    json.dumps(attachments or [], ensure_ascii=False)))
        self.touch_conversation(conversation_id)
        return self.get_run(rid)  # type: ignore[return-value]

    def get_run(self, rid: str) -> dict | None:
        return self._one("SELECT * FROM runs WHERE id=?", (rid,))

    def update_run(self, rid: str, **fields: Any) -> None:
        if not fields:
            return
        for k in JSON_COLS:
            if k in fields and fields[k] is not None and not isinstance(fields[k], str):
                fields[k] = json.dumps(fields[k], ensure_ascii=False)
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), rid))

    def runs_of(self, cid: str) -> list[dict]:
        return self._all("SELECT * FROM runs WHERE conversation_id=? ORDER BY created_at", (cid,))

    def delete_runs(self, rids: list[str]) -> int:
        if not rids:
            return 0
        with self.lock:
            for rid in rids:
                self.db.execute("DELETE FROM events WHERE run_id=?", (rid,))
                self.db.execute("DELETE FROM runs WHERE id=?", (rid,))
                self._seq.pop(rid, None)
            self.db.commit()
        return len(rids)

    def fork_conversation(
        self,
        cid: str,
        up_to_run_id: str,
        *,
        include_run: bool = True,
        workspace: str | None = None,
        title: str | None = None,
    ) -> tuple[dict, list[tuple[str, str]]]:
        """从指定轮次分叉出一条新会话，复制截止该轮（或之前）的历史运行与事件回放。"""
        src = self.get_conversation(cid)
        if not src:
            raise KeyError(cid)
        runs = self.runs_of(cid)
        idx = next((i for i, r in enumerate(runs) if r["id"] == up_to_run_id), -1)
        if idx < 0:
            raise KeyError(up_to_run_id)
        kept = runs[: idx + 1] if include_run else runs[:idx]
        now = time.time()
        new_cid = uuid.uuid4().hex[:12]
        base_title = (src.get("title") or "新会话").rstrip()
        new_title = (title or f"{base_title} · 分支")[:60]
        target_ws = src.get("workspace") if workspace is None else workspace
        id_pairs: list[tuple[str, str]] = []
        with self.lock:
            self.db.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at, workspace, parent_id) VALUES (?,?,?,?,?,?)",
                (new_cid, new_title, now, now, target_ws, cid),
            )
            for r in kept:
                old_rid = r["id"]
                new_rid = f"r-{uuid.uuid4().hex[:12]}"
                id_pairs.append((old_rid, new_rid))
                eng = dict(r["engine_state"]) if isinstance(r.get("engine_state"), dict) else None
                if eng:
                    eng.pop("codex_thread", None)
                self.db.execute(
                    """INSERT INTO runs
                       (id, conversation_id, message, config, status, spec, draft, verdict,
                        final_output, error, cost_usd, tokens, steps, active_ms, cost_unknown,
                        created_at, updated_at, attachments, summary, engine_state)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        new_rid,
                        new_cid,
                        r["message"],
                        json.dumps(r["config"], ensure_ascii=False),
                        r["status"],
                        json.dumps(r["spec"], ensure_ascii=False) if r.get("spec") is not None else None,
                        r.get("draft"),
                        json.dumps(r["verdict"], ensure_ascii=False) if r.get("verdict") is not None else None,
                        r.get("final_output"),
                        r.get("error"),
                        r.get("cost_usd", 0),
                        r.get("tokens", 0),
                        r.get("steps", 0),
                        r.get("active_ms", 0),
                        int(bool(r.get("cost_unknown"))),
                        r["created_at"],
                        r["updated_at"],
                        json.dumps(r["attachments"], ensure_ascii=False) if r.get("attachments") is not None else None,
                        r.get("summary"),
                        json.dumps(eng, ensure_ascii=False) if eng else None,
                    ),
                )
                ev_rows = self.db.execute(
                    "SELECT seq, type, data, ts FROM events WHERE run_id=? ORDER BY seq", (old_rid,)
                ).fetchall()
                for ev in ev_rows:
                    self.db.execute(
                        "INSERT INTO events VALUES (?,?,?,?,?)",
                        (new_rid, ev["seq"], ev["type"], ev["data"], ev["ts"]),
                    )
                if ev_rows:
                    self._seq[new_rid] = ev_rows[-1]["seq"]
            self.db.commit()
        new_conv = self.get_conversation(new_cid)
        assert new_conv is not None
        return new_conv, id_pairs

    def history_before(self, rid: str, turns: int) -> list[dict]:
        """该运行之前、同一会话里已完成运行的「提问 + 最终交付」，从不含辩论记录。"""
        run = self.get_run(rid)
        if not run or turns <= 0:
            return []
        rows = self._all("""SELECT message, final_output, summary FROM runs
                            WHERE conversation_id=? AND created_at < ? AND status='completed'
                            ORDER BY created_at DESC LIMIT ?""", (run["conversation_id"], run["created_at"], turns))
        return [{"user": r["message"], "assistant": r["final_output"] or "", "summary": r["summary"] or ""}
                for r in reversed(rows)]

    def last_codex_thread(self, rid: str) -> str | None:
        """同一会话里上一次用 Codex 执行的会话 id（智能体模式续接用）。"""
        state = self.last_engine_state(rid)
        return (state or {}).get("codex_thread") if state else None

    def last_engine_state(self, rid: str) -> dict | None:
        """同一会话里上一轮已记录的执行引擎状态（含 engine 标识及 codex/claude/acp 原生会话 id）。"""
        run = self.get_run(rid)
        if not run:
            return None
        rows = self._all(
            """SELECT engine_state, config FROM runs WHERE conversation_id=? AND created_at < ?
               ORDER BY created_at DESC LIMIT 1""",
            (run["conversation_id"], run["created_at"]),
        )
        if not rows:
            return None
        eng = dict(rows[0]["engine_state"]) if isinstance(rows[0].get("engine_state"), dict) else {}
        if "engine" not in eng:
            cfg = rows[0].get("config") if isinstance(rows[0].get("config"), dict) else {}
            if cfg.get("engine") == "acp":
                aid = str(cfg.get("engine_id") or "").removeprefix("acp:").strip()
                eng["engine"] = f"acp:{aid}" if aid else "acp"
            elif cfg.get("engine"):
                eng["engine"] = str(cfg["engine"])
            else:
                eng["engine"] = "builtin"
        return eng

    def orphaned_runs(self) -> list[dict]:
        return self._all("SELECT * FROM runs WHERE status='running'")

    # ---------- 事件 ----------

    def append_event_record(self, rid: str, type_: str, data: dict) -> dict:
        with self.lock:
            last = self._seq.get(rid)
            if last is None:
                last = self.db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE run_id=?", (rid,)).fetchone()[0]
            seq = last + 1
            self._seq[rid] = seq
            ts = time.time()
            self.db.execute("INSERT INTO events VALUES (?,?,?,?,?)",
                            (rid, seq, type_, json.dumps(data, ensure_ascii=False), ts))
            self.db.commit()
            return {"seq": seq, "type": type_, "data": data, "ts": ts}

    def append_event(self, rid: str, type_: str, data: dict) -> int:
        return int(self.append_event_record(rid, type_, data)["seq"])

    def events(self, rid: str, after: int = 0, *, compact: bool = False) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT seq, type, data, ts FROM events WHERE run_id=? AND seq>? ORDER BY seq",
                                   (rid, after)).fetchall()
        out = [{"seq": r["seq"], "type": r["type"], "data": json.loads(r["data"]), "ts": r["ts"]} for r in rows]
        return compact_events(out) if compact else out

    def events_for_runs(self, rids: list[str], *, compact: bool = True) -> dict[str, list[dict]]:
        if not rids:
            return {}
        placeholders = ",".join("?" for _ in rids)
        with self.lock:
            rows = self.db.execute(
                f"SELECT run_id, seq, type, data, ts FROM events WHERE run_id IN ({placeholders}) ORDER BY run_id, seq",
                tuple(rids),
            ).fetchall()
        grouped: dict[str, list[dict]] = {rid: [] for rid in rids}
        for r in rows:
            grouped.setdefault(r["run_id"], []).append(
                {"seq": r["seq"], "type": r["type"], "data": json.loads(r["data"]), "ts": r["ts"]}
            )
        if compact:
            return {rid: compact_events(evs) for rid, evs in grouped.items()}
        return grouped

    def step_count(self, rid: str) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM events WHERE run_id=? AND type='step_start'",
                                   (rid,)).fetchone()[0]

    # ---------- 设置 / 工作区列表 ----------

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.lock:
            r = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def set_setting(self, key: str, value: Any) -> None:
        self._exec("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (key, json.dumps(value, ensure_ascii=False)))

    def workspaces(self) -> list[str]:
        return self.get_setting("workspaces", [])

    def touch_workspace(self, path: str) -> None:
        """登记 / 提到最前；最多保留 30 个。"""
        items = [p for p in self.workspaces() if p != path]
        self.set_setting("workspaces", [path, *items][:30])

    def forget_workspace(self, path: str) -> None:
        self.set_setting("workspaces", [p for p in self.workspaces() if p != path])

    # ---------- 预设 ----------

    def list_presets(self) -> list[dict]:
        return self._all("SELECT * FROM presets ORDER BY builtin DESC, name")

    def put_preset(self, name: str, config: dict, builtin: bool = False) -> None:
        self._exec("""INSERT INTO presets VALUES (?,?,?,?) ON CONFLICT(name) DO UPDATE
                      SET config=excluded.config, updated_at=excluded.updated_at""",
                   (name, json.dumps(config, ensure_ascii=False), int(builtin), time.time()))

    def delete_preset(self, name: str) -> None:
        self._exec("DELETE FROM presets WHERE name=? AND builtin=0", (name,))

    # ---------- 科研假说账本（Hypothesis Ledger） ----------

    def list_hypotheses(self, scope_key: str, limit: int = 50) -> list[dict]:
        return self._all(
            "SELECT * FROM hypotheses WHERE scope_key=? ORDER BY updated_at DESC LIMIT ?",
            (scope_key, limit),
        )

    def get_hypothesis(self, hid: str) -> dict | None:
        return self._one("SELECT * FROM hypotheses WHERE id=?", (hid,))

    def create_hypothesis(
        self,
        scope_key: str,
        conversation_id: str,
        *,
        title: str,
        claim: str,
        run_id: str | None = None,
        prediction: str = "",
        baseline: str = "",
        falsification_criteria: list[str] | None = None,
        status: str = "proposed",
        confidence: int = 0,
        evidence: list[str] | None = None,
        counterexamples: list[str] | None = None,
        confounds: list[str] | None = None,
        lesson_learned: str = "",
        next_hypotheses: list[str] | None = None,
    ) -> dict:
        now = time.time()
        hid = f"hyp-{uuid.uuid4().hex[:10]}"
        self._exec(
            """INSERT INTO hypotheses
               (id, scope_key, conversation_id, run_id, title, claim, prediction, baseline,
                falsification_criteria, status, confidence, evidence, counterexamples, confounds,
                lesson_learned, next_hypotheses, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                hid, scope_key, conversation_id, run_id, title, claim, prediction, baseline,
                json.dumps(falsification_criteria or [], ensure_ascii=False),
                status, int(confidence),
                json.dumps(evidence or [], ensure_ascii=False),
                json.dumps(counterexamples or [], ensure_ascii=False),
                json.dumps(confounds or [], ensure_ascii=False),
                lesson_learned,
                json.dumps(next_hypotheses or [], ensure_ascii=False),
                now, now,
            ),
        )
        return self.get_hypothesis(hid)  # type: ignore[return-value]

    def update_hypothesis(self, hid: str, **fields: Any) -> dict | None:
        if not fields:
            return self.get_hypothesis(hid)
        allowed = {
            "title", "claim", "prediction", "baseline", "falsification_criteria",
            "status", "confidence", "evidence", "counterexamples", "confounds",
            "lesson_learned", "next_hypotheses",
        }
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return self.get_hypothesis(hid)
        clean["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in clean)
        vals = [json.dumps(v, ensure_ascii=False) if k in JSON_COLS and v is not None else v
                for k, v in clean.items()]
        self._exec(f"UPDATE hypotheses SET {cols} WHERE id=?", (*vals, hid))
        return self.get_hypothesis(hid)

    def delete_hypothesis(self, hid: str) -> None:
        self._exec("DELETE FROM hypotheses WHERE id=?", (hid,))

    # ---------- 通用模式记录（mode_records，供扩展模式沉淀结构化状态） ----------

    def list_mode_records(
        self,
        namespace: str,
        scope_key: str,
        *,
        kind: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        if kind:
            return self._all(
                "SELECT * FROM mode_records WHERE namespace=? AND scope_key=? AND kind=? "
                "ORDER BY updated_at DESC LIMIT ?",
                (namespace, scope_key, kind, limit),
            )
        return self._all(
            "SELECT * FROM mode_records WHERE namespace=? AND scope_key=? "
            "ORDER BY updated_at DESC LIMIT ?",
            (namespace, scope_key, limit),
        )

    def get_mode_record(self, rec_id: str) -> dict | None:
        return self._one("SELECT * FROM mode_records WHERE id=?", (rec_id,))

    def create_mode_record(
        self,
        namespace: str,
        scope_key: str,
        *,
        conversation_id: str | None = None,
        run_id: str | None = None,
        kind: str = "record",
        status: str = "",
        title: str = "",
        payload: dict[str, Any] | None = None,
    ) -> dict:
        rec_id = f"mr_{uuid.uuid4().hex[:10]}"
        now = time.time()
        self._exec(
            """INSERT INTO mode_records
               (id, namespace, scope_key, conversation_id, run_id, kind, status, title, payload, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rec_id, namespace, scope_key, conversation_id, run_id,
                kind, status, title, json.dumps(payload or {}, ensure_ascii=False), now, now,
            ),
        )
        return self.get_mode_record(rec_id)  # type: ignore[return-value]

    def update_mode_record(self, rec_id: str, **fields: Any) -> dict | None:
        if not fields:
            return self.get_mode_record(rec_id)
        allowed = {"kind", "status", "title", "payload"}
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return self.get_mode_record(rec_id)
        clean["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in clean)
        vals = [json.dumps(v, ensure_ascii=False) if k == "payload" and v is not None else v
                for k, v in clean.items()]
        self._exec(f"UPDATE mode_records SET {cols} WHERE id=?", (*vals, rec_id))
        return self.get_mode_record(rec_id)

    def delete_mode_record(self, rec_id: str) -> None:
        self._exec("DELETE FROM mode_records WHERE id=?", (rec_id,))

    # ---------- 内置网关用量与预算统计 ----------

    def record_gateway_usage(
        self,
        *,
        session_id: str | None,
        asked_model: str,
        actual_model: str,
        provider_id: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cached_tokens: int = 0,
        cost_usd: float = 0.0,
        ms: int = 0,
        status: int = 200,
        ts: float | None = None,
    ) -> None:
        self._exec(
            """INSERT INTO gateway_usage
               (ts, session_id, asked_model, actual_model, provider_id,
                prompt_tokens, completion_tokens, cached_tokens, cost_usd, ms, status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                time.time() if ts is None else float(ts),
                session_id,
                asked_model,
                actual_model,
                provider_id,
                int(prompt_tokens),
                int(completion_tokens),
                int(cached_tokens),
                float(cost_usd),
                int(ms),
                int(status),
            ),
        )

    def gateway_usage_totals(self, since_ts: float = 0.0) -> dict:
        row = self._one(
            """SELECT COUNT(*) AS calls,
                      COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                      COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                      COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
                      COALESCE(SUM(cost_usd), 0.0) AS cost_usd
               FROM gateway_usage WHERE ts >= ?""",
            (float(since_ts),),
        )
        if not row:
            return {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0, "cost_usd": 0.0, "tokens": 0}
        prompt = int(row["prompt_tokens"] or 0)
        completion = int(row["completion_tokens"] or 0)
        return {
            "calls": int(row["calls"] or 0),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cached_tokens": int(row["cached_tokens"] or 0),
            "tokens": prompt + completion,
            "cost_usd": float(row["cost_usd"] or 0.0),
        }

    def gateway_usage_breakdown(self, since_ts: float = 0.0, limit: int = 50) -> list[dict]:
        return self._all(
            """SELECT provider_id, actual_model,
                      COUNT(*) AS calls,
                      COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                      COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                      COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
                      COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
                      COALESCE(AVG(ms), 0) AS avg_ms,
                      MAX(ts) AS last_ts
               FROM gateway_usage
               WHERE ts >= ?
               GROUP BY provider_id, actual_model
               ORDER BY cost_usd DESC, calls DESC
               LIMIT ?""",
            (float(since_ts), int(limit)),
        )

    # ---------- 服务端消息队列（Prompt Queue） ----------

    def list_queue(self, conversation_id: str) -> list[dict]:
        return self._all(
            "SELECT * FROM queued_messages WHERE conversation_id=? ORDER BY position ASC, created_at ASC",
            (conversation_id,),
        )

    def get_queued_message(self, qid: str) -> dict | None:
        return self._one("SELECT * FROM queued_messages WHERE id=?", (qid,))

    def enqueue_message(
        self,
        conversation_id: str,
        message: str,
        config: dict,
        attachments: list[str] | None = None,
        images: list[dict] | None = None,
    ) -> dict:
        qid = f"qmsg-{uuid.uuid4().hex[:10]}"
        now = time.time()
        with self.lock:
            row = self.db.execute(
                "SELECT COALESCE(MAX(position), -1) FROM queued_messages WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
            pos = int(row[0]) + 1 if row else 0
            self.db.execute(
                """INSERT INTO queued_messages
                   (id, conversation_id, message, config, attachments, images, position, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    qid,
                    conversation_id,
                    message,
                    json.dumps(config, ensure_ascii=False),
                    json.dumps(attachments or [], ensure_ascii=False),
                    json.dumps(images or [], ensure_ascii=False),
                    pos,
                    now,
                ),
            )
            self.db.commit()
        return self.get_queued_message(qid)  # type: ignore[return-value]

    def update_queued_message(self, qid: str, *, message: str | None = None, config: dict | None = None) -> dict | None:
        fields: dict[str, Any] = {}
        if message is not None:
            fields["message"] = message
        if config is not None:
            fields["config"] = json.dumps(config, ensure_ascii=False)
        if not fields:
            return self.get_queued_message(qid)
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE queued_messages SET {cols} WHERE id=?", (*fields.values(), qid))
        return self.get_queued_message(qid)

    def delete_queued_message(self, qid: str) -> bool:
        cur = self._exec("DELETE FROM queued_messages WHERE id=?", (qid,))
        return cur.rowcount > 0

    def pop_next_queued(self, conversation_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM queued_messages WHERE conversation_id=? ORDER BY position ASC, created_at ASC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if not row:
                return None
            item = _row(row)
            self.db.execute("DELETE FROM queued_messages WHERE id=?", (row["id"],))
            self.db.commit()
            return item

    # ---------- 远程设备配对会话（Remote Access） ----------

    def create_remote_session(
        self,
        *,
        token_hash: str,
        label: str,
        client_ip: str = "",
        user_agent: str = "",
        ttl_seconds: int = 30 * 86400,
    ) -> dict:
        now = time.time()
        sid = f"rs-{uuid.uuid4().hex[:10]}"
        self._exec(
            """INSERT INTO remote_sessions
               (id, token_hash, label, client_ip, user_agent, created_at, last_seen_at, expires_at, revoked)
               VALUES (?,?,?,?,?,?,?,?,0)""",
            (sid, token_hash, label[:80] or "远程设备", client_ip[:64], user_agent[:240], now, now, now + ttl_seconds),
        )
        return self._one("SELECT * FROM remote_sessions WHERE id=?", (sid,))  # type: ignore[return-value]

    def get_remote_session_by_hash(self, token_hash: str) -> dict | None:
        return self._one(
            "SELECT * FROM remote_sessions WHERE token_hash=? AND revoked=0 AND expires_at>?",
            (token_hash, time.time()),
        )

    def touch_remote_session(self, sid: str, client_ip: str = "") -> None:
        if client_ip:
            self._exec("UPDATE remote_sessions SET last_seen_at=?, client_ip=? WHERE id=?", (time.time(), client_ip[:64], sid))
        else:
            self._exec("UPDATE remote_sessions SET last_seen_at=? WHERE id=?", (time.time(), sid))

    def list_remote_sessions(self) -> list[dict]:
        return self._all(
            """SELECT id, label, client_ip, user_agent, created_at, last_seen_at, expires_at, revoked
               FROM remote_sessions WHERE revoked=0 AND expires_at>? ORDER BY last_seen_at DESC""",
            (time.time(),),
        )

    def revoke_remote_session(self, sid: str) -> bool:
        cur = self._exec("UPDATE remote_sessions SET revoked=1 WHERE id=?", (sid,))
        return cur.rowcount > 0

    def revoke_all_remote_sessions(self) -> int:
        cur = self._exec("UPDATE remote_sessions SET revoked=1 WHERE revoked=0")
        return cur.rowcount

    # ---------- Vault 同步导入 / 导出（按单会话粒度无锁合并） ----------

    def export_conversation_bundle(self, cid: str) -> dict | None:
        conv = self.get_conversation(cid)
        if not conv:
            return None
        runs = self.runs_of(cid)
        events_by_run: dict[str, list[dict]] = {}
        for r in runs:
            events_by_run[r["id"]] = self.events(r["id"], compact=True)
        return {
            "version": 1,
            "conversation": conv,
            "runs": runs,
            "events_by_run": events_by_run,
        }

    def import_conversation_bundle(self, bundle: dict) -> str:
        """合并单条会话快照：返回 'inserted' | 'updated' | 'skipped'。"""
        conv = bundle.get("conversation")
        if not isinstance(conv, dict) or not conv.get("id"):
            return "skipped"
        cid = str(conv["id"])
        remote_upd = float(conv.get("updated_at") or 0)
        existing = self.get_conversation(cid)
        if existing and float(existing.get("updated_at") or 0) >= remote_upd - 1e-6:
            return "skipped"

        with self.lock:
            now = time.time()
            self.db.execute(
                """INSERT INTO conversations
                   (id, title, created_at, updated_at, workspace, pinned, lifecycle_state, snooze_until,
                    side_parent_id, goal_text, goal_status)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title,
                     updated_at=excluded.updated_at,
                     pinned=excluded.pinned,
                     lifecycle_state=excluded.lifecycle_state,
                     snooze_until=excluded.snooze_until,
                     side_parent_id=excluded.side_parent_id,
                     goal_text=excluded.goal_text,
                     goal_status=excluded.goal_status""",
                (
                    cid,
                    str(conv.get("title") or "新会话")[:80],
                    float(conv.get("created_at") or now),
                    remote_upd or now,
                    conv.get("workspace"),
                    1 if conv.get("pinned") else 0,
                    str(conv.get("lifecycle_state") or "active"),
                    conv.get("snooze_until"),
                    conv.get("side_parent_id"),
                    conv.get("goal_text"),
                    conv.get("goal_status"),
                ),
            )
            runs = bundle.get("runs") or []
            events_by_run = bundle.get("events_by_run") or {}
            for r in runs:
                if not isinstance(r, dict) or not r.get("id"):
                    continue
                rid = str(r["id"])
                cfg_val = r.get("config")
                cfg_json = cfg_val if isinstance(cfg_val, str) else json.dumps(cfg_val or {}, ensure_ascii=False)
                spec_val = r.get("spec")
                spec_json = None if spec_val is None else (spec_val if isinstance(spec_val, str) else json.dumps(spec_val, ensure_ascii=False))
                verdict_val = r.get("verdict")
                verdict_json = None if verdict_val is None else (verdict_val if isinstance(verdict_val, str) else json.dumps(verdict_val, ensure_ascii=False))
                self.db.execute(
                    """INSERT INTO runs
                       (id, conversation_id, message, config, status, spec, draft, verdict,
                        final_output, error, cost_usd, tokens, steps, active_ms, cost_unknown,
                        created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET
                         status=excluded.status,
                         spec=excluded.spec,
                         draft=excluded.draft,
                         verdict=excluded.verdict,
                         final_output=excluded.final_output,
                         error=excluded.error,
                         cost_usd=excluded.cost_usd,
                         tokens=excluded.tokens,
                         steps=excluded.steps,
                         active_ms=excluded.active_ms,
                         updated_at=excluded.updated_at""",
                    (
                        rid,
                        cid,
                        str(r.get("message") or ""),
                        cfg_json,
                        str(r.get("status") or "completed"),
                        spec_json,
                        r.get("draft"),
                        verdict_json,
                        r.get("final_output"),
                        r.get("error"),
                        float(r.get("cost_usd") or 0.0),
                        int(r.get("tokens") or 0),
                        int(r.get("steps") or 0),
                        int(r.get("active_ms") or 0),
                        1 if r.get("cost_unknown") else 0,
                        float(r.get("created_at") or now),
                        float(r.get("updated_at") or now),
                    ),
                )
                evs = events_by_run.get(rid) or []
                if evs:
                    for ev in evs:
                        if not isinstance(ev, dict):
                            continue
                        d = ev.get("data")
                        d_json = d if isinstance(d, str) else json.dumps(d or {}, ensure_ascii=False)
                        self.db.execute(
                            """INSERT OR IGNORE INTO events (run_id, seq, type, data, ts)
                               VALUES (?,?,?,?,?)""",
                            (rid, int(ev.get("seq") or 0), str(ev.get("type") or ""), d_json, float(ev.get("ts") or now)),
                        )
            self.db.commit()
        return "updated" if existing else "inserted"
