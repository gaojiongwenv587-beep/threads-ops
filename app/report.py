"""每日報告：從 SQLite（task_runs + comment_history）聚合。

比老項目 gen_report.py（解析日誌文本）更準——直接讀結構化運行結果。
"""

from __future__ import annotations

import datetime
import json
from collections import defaultdict

from app import db

_WEEKDAYS = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]


def _blank() -> dict:
    return {"runs": 0, "posts_seen": 0, "liked": 0, "commented": 0,
            "published": 0, "errors": 0}


def daily_report(date_str: str | None = None) -> dict:
    """聚合某天（默認今天）的運營數據。"""
    if not date_str:
        date_str = datetime.date.today().isoformat()

    with db.get_db() as conn:
        runs = conn.execute(
            "SELECT * FROM task_runs WHERE date(created_at) = ? ORDER BY id", (date_str,)
        ).fetchall()

    by_account: dict[str, dict] = defaultdict(_blank)
    by_type: dict[str, dict] = defaultdict(_blank)
    total = _blank()

    for r in runs:
        acc = r["account"]
        rtype = r["type"]
        try:
            res = (json.loads(r["result"] or "{}") or {}).get("result") or {}
        except Exception:
            res = {}
        for bucket in (by_account[acc], by_type[rtype], total):
            bucket["runs"] += 1
            if r["status"] == "failed":
                bucket["errors"] += 1
            if rtype == "nurture":
                bucket["posts_seen"] += int(res.get("posts_seen", 0) or 0)
                bucket["liked"] += int(res.get("liked", 0) or 0)
                bucket["commented"] += int(res.get("commented", 0) or 0)
            else:  # seed
                bucket["published"] += int(res.get("published", 0) or 0)

    d = datetime.date.fromisoformat(date_str)
    return {
        "date": date_str,
        "weekday": _WEEKDAYS[d.weekday()],
        "total": total,
        "by_account": {k: v for k, v in by_account.items()},
        "by_type": {k: v for k, v in by_type.items()},
    }
