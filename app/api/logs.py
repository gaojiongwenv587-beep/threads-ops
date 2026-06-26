"""日誌 API：運行歷史 + 評論記錄 + 統計。"""

from __future__ import annotations

from fastapi import APIRouter

from app import db, report, tasks

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.get("/tasks")
def live_tasks(type: str | None = None):
    """所有內存任務（含調度器自動觸發的），帶實時進度。"""
    return {"tasks": tasks.list_tasks(type)}


@router.get("/report")
def daily_report(date: str | None = None):
    return report.daily_report(date)


@router.get("/runs")
def list_runs(type: str | None = None, limit: int = 50):
    return {"runs": db.list_task_runs(type, limit)}


@router.get("/comments")
def list_comments(account: str | None = None, limit: int = 100):
    return {"comments": db.list_comments(account, limit)}


@router.get("/stats")
def stats():
    """今日統計：發布評論數、運行次數（按 created_at 當天）。"""
    with db.get_db() as conn:
        published_today = conn.execute(
            "SELECT COUNT(*) AS c FROM comment_history "
            "WHERE status='published' AND date(created_at)=date('now','localtime')"
        ).fetchone()["c"]
        runs_today = conn.execute(
            "SELECT COUNT(*) AS c FROM task_runs "
            "WHERE date(created_at)=date('now','localtime')"
        ).fetchone()["c"]
        published_total = conn.execute(
            "SELECT COUNT(*) AS c FROM comment_history WHERE status='published'"
        ).fetchone()["c"]
    return {
        "published_today": published_today,
        "runs_today": runs_today,
        "published_total": published_total,
    }
