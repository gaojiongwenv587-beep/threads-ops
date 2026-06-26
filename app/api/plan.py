"""今日排程 API：查看 / 重算每日計劃。"""

from __future__ import annotations

import datetime

from fastapi import APIRouter

from app import db, queue, tasks

router = APIRouter(prefix="/api/plan", tags=["plan"])


@router.get("")
def get_plan(date: str | None = None):
    """某天的排程（默認今天）。附帶運行中 slot 的實時進度。"""
    date = date or datetime.date.today().isoformat()
    slots = db.list_plan(date)
    # 補上實時進度（running slot 從內存 TaskInfo 取末條進度）
    for s in slots:
        if s.get("status") == "running" and s.get("task_id"):
            t = tasks.get_task(s["task_id"])
            if t and t.progress:
                s["progress_last"] = t.progress[-1]
    return {"date": date, "slots": slots}


@router.post("/regenerate")
def regenerate(date: str | None = None):
    """重算今天所有啟用項目的計劃（未執行的清掉重排）。"""
    n = 0
    for p in db.list_projects():
        if p.get("enabled"):
            n += queue.regenerate_project(p["id"])
    return {"status": "ok", "generated": n}
