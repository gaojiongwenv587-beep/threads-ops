"""SQLite 數據層：運行歷史 + 評論記錄（兼作防重複）。

★ 隔離紅線：DB 在 ~/.threads-app/data.db，不碰老項目的任何 JSON / DB。
"""

from __future__ import annotations

import datetime
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH, ensure_dirs


def _init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS task_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,                       -- 'seed' | 'nurture'
            account TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running',   -- running | completed | failed
            params TEXT,                              -- JSON
            result TEXT,                              -- JSON
            started_at TEXT NOT NULL,
            finished_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS comment_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_run_id INTEGER,
            account TEXT NOT NULL,
            post_url TEXT NOT NULL,
            post_content TEXT,
            comment TEXT NOT NULL,
            verdict TEXT,                             -- comment | comment_with_care
            priority TEXT,                            -- high | medium | low
            language TEXT,
            status TEXT NOT NULL DEFAULT 'published', -- published | skipped | failed
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (task_run_id) REFERENCES task_runs(id)
        );

        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            type TEXT NOT NULL,                       -- 'seed' | 'nurture'
            enabled INTEGER NOT NULL DEFAULT 0,
            config TEXT NOT NULL DEFAULT '{}',        -- JSON：賬號/query/profile/節奏等
            schedule TEXT NOT NULL DEFAULT '{}',      -- JSON：windows/interval_min/stagger_min
            last_run_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS daily_plan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,                       -- YYYY-MM-DD
            project_id INTEGER NOT NULL,
            type TEXT NOT NULL,                       -- seed | nurture
            account TEXT NOT NULL,
            scheduled_at TEXT NOT NULL,               -- ISO datetime（當天具體時刻）
            config TEXT NOT NULL DEFAULT '{}',        -- 生成時的 config 快照
            status TEXT NOT NULL DEFAULT 'pending',   -- pending|running|completed|failed|skipped
            task_id TEXT,
            result TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS seed_candidates (
            project_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            remaining TEXT NOT NULL DEFAULT '[]',     -- 已篩選待發布列表（JSON）
            updated_at TEXT NOT NULL,
            PRIMARY KEY (project_id, date)
        );

        CREATE TABLE IF NOT EXISTS monitor_targets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,            -- 目標 handle（不帶 @）
            note TEXT DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            baseline_done INTEGER NOT NULL DEFAULT 0, -- 是否已建基線（首輪不推歷史）
            last_checked_at TEXT,
            last_new_at TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS monitor_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_id INTEGER NOT NULL,
            post_code TEXT NOT NULL,                  -- threads url 裡的 code，去重用
            url TEXT,
            author TEXT,                              -- 帖子作者 handle（≠target 即轉發/引用）
            is_repost INTEGER NOT NULL DEFAULT 0,
            text TEXT,
            posted_at TEXT,
            kind TEXT NOT NULL DEFAULT 'post',        -- post | reply
            parent_author TEXT,                       -- 回覆時：原貼作者
            parent_text TEXT,                         -- 回覆時：原貼內容
            parent_url TEXT,                          -- 回覆時：原貼鏈接
            parent_posted_at TEXT,                    -- 回覆時：原貼發布時間（unix 秒）
            parent_like_count TEXT,                   -- 回覆時：原貼點讚數
            parent_reply_count TEXT,                  -- 回覆時：原貼評論數（直接回覆數）
            first_seen_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            notified INTEGER NOT NULL DEFAULT 0,
            UNIQUE(target_id, post_code)
        );

        CREATE TABLE IF NOT EXISTS report_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,             -- 要分析評論表現的賬號 handle（不帶 @）
            note TEXT DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS report_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,                    -- reports/ 下的 docx 文件名
            accounts TEXT,                             -- JSON：本次涉及的 handle 列表
            status TEXT NOT NULL DEFAULT 'running',    -- running | completed | failed
            result TEXT,                               -- JSON 摘要
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE INDEX IF NOT EXISTS idx_monitor_posts_target ON monitor_posts(target_id);
        CREATE INDEX IF NOT EXISTS idx_daily_plan_date ON daily_plan(date);
        CREATE INDEX IF NOT EXISTS idx_daily_plan_proj ON daily_plan(project_id, date);
        CREATE INDEX IF NOT EXISTS idx_task_runs_type ON task_runs(type);
        CREATE INDEX IF NOT EXISTS idx_task_runs_started ON task_runs(started_at);
        CREATE INDEX IF NOT EXISTS idx_comment_history_account ON comment_history(account);
        -- 防重複：同一賬號對同一帖子只發一次
        CREATE INDEX IF NOT EXISTS idx_comment_dedup ON comment_history(account, post_url);
        CREATE INDEX IF NOT EXISTS idx_comment_url ON comment_history(post_url);
        """
    )
    # 遷移：給既有 monitor_posts 補列（SQLite 無 ADD COLUMN IF NOT EXISTS，try/ignore）
    for col, ddl in (
        ("kind", "ALTER TABLE monitor_posts ADD COLUMN kind TEXT NOT NULL DEFAULT 'post'"),
        ("parent_author", "ALTER TABLE monitor_posts ADD COLUMN parent_author TEXT"),
        ("parent_text", "ALTER TABLE monitor_posts ADD COLUMN parent_text TEXT"),
        ("parent_url", "ALTER TABLE monitor_posts ADD COLUMN parent_url TEXT"),
        ("parent_posted_at", "ALTER TABLE monitor_posts ADD COLUMN parent_posted_at TEXT"),
        ("parent_like_count", "ALTER TABLE monitor_posts ADD COLUMN parent_like_count TEXT"),
        ("parent_reply_count", "ALTER TABLE monitor_posts ADD COLUMN parent_reply_count TEXT"),
    ):
        try:
            conn.execute(ddl)
        except sqlite3.OperationalError:
            pass  # 列已存在


@contextmanager
def get_db():
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    _init_db(conn)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# task_runs
# ---------------------------------------------------------------------------
def create_task_run(task_type: str, account: str, params: str = "") -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO task_runs (type, account, status, params, started_at) "
            "VALUES (?, ?, 'running', ?, ?)",
            (task_type, account, params, _now()),
        )
        return cur.lastrowid


def update_task_run(run_id: int, status: str, result: str = "") -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE task_runs SET status = ?, result = ?, finished_at = ? WHERE id = ?",
            (status, result, _now(), run_id),
        )


def list_task_runs(task_type: str | None = None, limit: int = 50) -> list[dict]:
    with get_db() as conn:
        if task_type:
            rows = conn.execute(
                "SELECT * FROM task_runs WHERE type = ? ORDER BY id DESC LIMIT ?",
                (task_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM task_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# comment_history（兼作防重複記錄）
# ---------------------------------------------------------------------------
def record_comment(
    account: str,
    post_url: str,
    comment: str,
    *,
    task_run_id: int | None = None,
    post_content: str = "",
    verdict: str = "",
    priority: str = "",
    language: str = "",
    status: str = "published",
) -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO comment_history "
            "(task_run_id, account, post_url, post_content, comment, verdict, "
            " priority, language, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (task_run_id, account, post_url, post_content, comment, verdict,
             priority, language, status),
        )
        return cur.lastrowid


def has_replied(account: str | None, post_url: str) -> bool:
    """是否已對此帖發布過評論（防重複）。

    account 給定 → 只查該賬號；account=None → 跨所有賬號全局查（跨號去重）。
    """
    if not post_url:
        return False
    with get_db() as conn:
        if account is None:
            row = conn.execute(
                "SELECT 1 FROM comment_history "
                "WHERE post_url = ? AND status = 'published' LIMIT 1",
                (post_url,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT 1 FROM comment_history "
                "WHERE account = ? AND post_url = ? AND status = 'published' LIMIT 1",
                (account, post_url),
            ).fetchone()
        return row is not None


import json as _json


# ---------------------------------------------------------------------------
# projects（可保存 + 可調度的運營項目）
# ---------------------------------------------------------------------------
def _row_to_project(r) -> dict:
    d = dict(r)
    d["enabled"] = bool(d["enabled"])
    d["config"] = _json.loads(d.get("config") or "{}")
    d["schedule"] = _json.loads(d.get("schedule") or "{}")
    return d


def create_project(name: str, ptype: str, config: dict, schedule: dict,
                   enabled: bool = False) -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO projects (name, type, enabled, config, schedule) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, ptype, int(enabled),
             _json.dumps(config, ensure_ascii=False),
             _json.dumps(schedule, ensure_ascii=False)),
        )
        return cur.lastrowid


def list_projects(ptype: str | None = None) -> list[dict]:
    with get_db() as conn:
        if ptype:
            rows = conn.execute(
                "SELECT * FROM projects WHERE type = ? ORDER BY id DESC", (ptype,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
        return [_row_to_project(r) for r in rows]


def get_project(project_id: int) -> dict | None:
    with get_db() as conn:
        r = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _row_to_project(r) if r else None


def update_project(project_id: int, **fields) -> None:
    if not fields:
        return
    cols, vals = [], []
    for k, v in fields.items():
        if k in ("config", "schedule"):
            v = _json.dumps(v, ensure_ascii=False)
        elif k == "enabled":
            v = int(v)
        cols.append(f"{k} = ?")
        vals.append(v)
    vals.append(project_id)
    with get_db() as conn:
        conn.execute(f"UPDATE projects SET {', '.join(cols)} WHERE id = ?", vals)


def touch_project_run(project_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE projects SET last_run_at = ? WHERE id = ?", (_now(), project_id)
        )


def delete_project(project_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))


# ---------------------------------------------------------------------------
# daily_plan（每日任務計劃，今日排程的真相來源）
# ---------------------------------------------------------------------------
def _row_to_slot(r) -> dict:
    d = dict(r)
    d["config"] = _json.loads(d.get("config") or "{}")
    if d.get("result"):
        try:
            d["result"] = _json.loads(d["result"])
        except Exception:
            pass
    return d


def create_plan_slots(slots: list[dict]) -> None:
    """slots: [{date, project_id, type, account, scheduled_at, config}]。"""
    if not slots:
        return
    with get_db() as conn:
        conn.executemany(
            "INSERT INTO daily_plan (date, project_id, type, account, scheduled_at, config) "
            "VALUES (:date, :project_id, :type, :account, :scheduled_at, :config)",
            [
                {**s, "config": _json.dumps(s.get("config", {}), ensure_ascii=False)}
                for s in slots
            ],
        )


def has_plan_for(project_id: int, date: str) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM daily_plan WHERE project_id = ? AND date = ? LIMIT 1",
            (project_id, date),
        ).fetchone()
        return row is not None


def list_plan(date: str) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_plan WHERE date = ? ORDER BY scheduled_at", (date,)
        ).fetchall()
        return [_row_to_slot(r) for r in rows]


def get_due_slot(now_iso: str) -> dict | None:
    """最早一個 pending 且已到點的 slot。"""
    with get_db() as conn:
        r = conn.execute(
            "SELECT * FROM daily_plan WHERE status = 'pending' AND scheduled_at <= ? "
            "ORDER BY scheduled_at LIMIT 1",
            (now_iso,),
        ).fetchone()
        return _row_to_slot(r) if r else None


def list_pending_slots(date: str) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_plan WHERE date = ? AND status = 'pending' "
            "ORDER BY scheduled_at",
            (date,),
        ).fetchall()
        return [_row_to_slot(r) for r in rows]


def update_slot(slot_id: int, **fields) -> None:
    if not fields:
        return
    cols, vals = [], []
    for k, v in fields.items():
        if k == "result" and not isinstance(v, str):
            v = _json.dumps(v, ensure_ascii=False)
        cols.append(f"{k} = ?")
        vals.append(v)
    vals.append(slot_id)
    with get_db() as conn:
        conn.execute(f"UPDATE daily_plan SET {', '.join(cols)} WHERE id = ?", vals)


def fail_stale_running(date: str | None, reason: str) -> int:
    """把殘留在 running 的 slot 標記為失敗（進程重啟後無存活 worker，這些都是孤兒）。

    date 為 None 時清理所有日期。返回清理條數。
    """
    res = _json.dumps({"error": reason}, ensure_ascii=False)
    with get_db() as conn:
        if date is None:
            cur = conn.execute(
                "UPDATE daily_plan SET status = 'failed', result = ? WHERE status = 'running'",
                (res,),
            )
        else:
            cur = conn.execute(
                "UPDATE daily_plan SET status = 'failed', result = ? "
                "WHERE status = 'running' AND date = ?",
                (res, date),
            )
        return cur.rowcount


def clear_project_plan(project_id: int, date: str, only_pending: bool = True) -> None:
    """清某項目當天的計劃（默認只清未執行的 pending）。"""
    with get_db() as conn:
        if only_pending:
            conn.execute(
                "DELETE FROM daily_plan WHERE project_id = ? AND date = ? AND status = 'pending'",
                (project_id, date),
            )
        else:
            conn.execute(
                "DELETE FROM daily_plan WHERE project_id = ? AND date = ?",
                (project_id, date),
            )


# ---------------------------------------------------------------------------
# seed_candidates（種草當天候選緩存，省 token）
# ---------------------------------------------------------------------------
def get_seed_cache(project_id: int, date: str) -> list:
    with get_db() as conn:
        r = conn.execute(
            "SELECT remaining FROM seed_candidates WHERE project_id = ? AND date = ?",
            (project_id, date),
        ).fetchone()
        if not r:
            return []
        try:
            return _json.loads(r["remaining"] or "[]")
        except Exception:
            return []


def save_seed_cache(project_id: int, date: str, remaining: list) -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT INTO seed_candidates (project_id, date, remaining, updated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(project_id, date) DO UPDATE SET remaining = excluded.remaining, "
            "updated_at = excluded.updated_at",
            (project_id, date, _json.dumps(remaining, ensure_ascii=False), _now()),
        )


# ---------------------------------------------------------------------------
# monitor（公開賬號監控）
# ---------------------------------------------------------------------------
def add_monitor_target(username: str, note: str = "") -> int:
    username = username.lstrip("@").strip()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO monitor_targets (username, note) VALUES (?, ?)", (username, note)
        )
        return cur.lastrowid


def list_monitor_targets(only_enabled: bool = False) -> list[dict]:
    with get_db() as conn:
        sql = "SELECT * FROM monitor_targets"
        if only_enabled:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id"
        return [dict(r) for r in conn.execute(sql).fetchall()]


def update_monitor_target(target_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with get_db() as conn:
        conn.execute(f"UPDATE monitor_targets SET {cols} WHERE id = ?",
                     [*fields.values(), target_id])


def delete_monitor_target(target_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM monitor_targets WHERE id = ?", (target_id,))
        conn.execute("DELETE FROM monitor_posts WHERE target_id = ?", (target_id,))


def set_target_checked(target_id: int, new_found: bool = False) -> None:
    with get_db() as conn:
        if new_found:
            conn.execute(
                "UPDATE monitor_targets SET last_checked_at = ?, last_new_at = ? WHERE id = ?",
                (_now(), _now(), target_id),
            )
        else:
            conn.execute("UPDATE monitor_targets SET last_checked_at = ? WHERE id = ?",
                         (_now(), target_id))


def set_baseline_done(target_id: int) -> None:
    with get_db() as conn:
        conn.execute("UPDATE monitor_targets SET baseline_done = 1 WHERE id = ?", (target_id,))


def monitor_post_exists(target_id: int, post_code: str) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM monitor_posts WHERE target_id = ? AND post_code = ? LIMIT 1",
            (target_id, post_code),
        ).fetchone()
        return row is not None


def insert_monitor_post(target_id: int, post_code: str, url: str, author: str,
                        is_repost: bool, text: str, posted_at: str, notified: bool,
                        kind: str = "post", parent_author: str = "",
                        parent_text: str = "", parent_url: str = "",
                        parent_posted_at: str = "", parent_like_count: str = "",
                        parent_reply_count: str = "") -> None:
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO monitor_posts "
            "(target_id, post_code, url, author, is_repost, text, posted_at, notified, "
            " kind, parent_author, parent_text, parent_url, parent_posted_at, "
            " parent_like_count, parent_reply_count) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (target_id, post_code, url, author, int(is_repost), text, posted_at,
             int(notified), kind, parent_author, parent_text, parent_url, parent_posted_at,
             parent_like_count, parent_reply_count),
        )


def pending_push_posts(limit: int = 30) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT mp.*, mt.username AS target_username, mt.note AS target_note "
            "FROM monitor_posts mp JOIN monitor_targets mt ON mp.target_id = mt.id "
            "WHERE mp.notified = 0 ORDER BY mp.id LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def mark_pushed(post_id: int) -> None:
    with get_db() as conn:
        conn.execute("UPDATE monitor_posts SET notified = 1 WHERE id = ?", (post_id,))


def parent_reply_pushed(parent_url: str) -> bool:
    """是否已有「回覆同一篇原貼」的記錄被推送過（notified=1）。

    用於去重：不同監控賬號回覆同一篇原貼，只推第一條。跨輪/跨賬號全局判斷。
    """
    if not parent_url:
        return False
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM monitor_posts WHERE kind = 'reply' AND notified = 1 "
            "AND parent_url = ? LIMIT 1",
            (parent_url,),
        ).fetchone()
        return row is not None


def recent_monitor_posts(limit: int = 50) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT mp.*, mt.username AS target_username FROM monitor_posts mp "
            "JOIN monitor_targets mt ON mp.target_id = mt.id "
            "ORDER BY mp.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def list_comments(account: str | None = None, limit: int = 100) -> list[dict]:
    with get_db() as conn:
        if account:
            rows = conn.execute(
                "SELECT * FROM comment_history WHERE account = ? "
                "ORDER BY id DESC LIMIT ?",
                (account, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM comment_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# report（評論表現分析：獨立賬號庫 + 報告歷史）
# ---------------------------------------------------------------------------
def add_report_account(username: str, note: str = "") -> int:
    username = username.lstrip("@").strip()
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO report_accounts (username, note) VALUES (?, ?)", (username, note)
        )
        return cur.lastrowid


def list_report_accounts(only_enabled: bool = False) -> list[dict]:
    with get_db() as conn:
        sql = "SELECT * FROM report_accounts"
        if only_enabled:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id"
        return [dict(r) for r in conn.execute(sql).fetchall()]


def update_report_account(account_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with get_db() as conn:
        conn.execute(f"UPDATE report_accounts SET {cols} WHERE id = ?",
                     [*fields.values(), account_id])


def delete_report_account(account_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM report_accounts WHERE id = ?", (account_id,))


def create_report_run(filename: str, accounts: list[str]) -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO report_runs (filename, accounts) VALUES (?, ?)",
            (filename, _json.dumps(accounts, ensure_ascii=False)),
        )
        return cur.lastrowid


def finish_report_run(run_id: int, status: str, result: dict | None = None) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE report_runs SET status = ?, result = ? WHERE id = ?",
            (status, _json.dumps(result or {}, ensure_ascii=False), run_id),
        )


def list_report_runs(limit: int = 30) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM report_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
