"""運營項目 API：可保存的種草/養號項目（運營視角：每日數量 + 活躍時段）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import db, queue

router = APIRouter(prefix="/api/projects", tags=["projects"])

# 默認調度（運營視角：daily_count + 時段 + 抖動；參照老項目時段）
DEFAULT_SCHEDULE = {
    "seed": {
        "windows": [
            {"days": [0, 1, 2, 3, 4], "start": "14:00", "end": "17:30"},
            {"days": [5, 6], "start": "10:00", "end": "12:30"},
        ],
        "daily_count": 2,      # 每天總評論數（所有賬號合計，輪換用號）
        "jitter_min": 15,
    },
    "nurture": {
        "windows": [
            {"days": [0, 1, 2, 3, 4], "start": "12:00", "end": "13:30"},
            {"days": [0, 1, 2, 3, 4], "start": "18:00", "end": "23:30"},
            {"days": [5, 6], "start": "13:00", "end": "23:30"},
        ],
        "daily_count": 3,      # 每天養號輪數（每輪所有賬號各跑一次）
        "jitter_min": 20,
    },
}


class ProjectCreate(BaseModel):
    name: str
    type: str
    config: dict = {}
    schedule: dict | None = None
    enabled: bool = False


class ProjectUpdate(BaseModel):
    name: str | None = None
    config: dict | None = None
    schedule: dict | None = None
    enabled: bool | None = None


@router.get("")
def list_all(type: str | None = None):
    return {"projects": db.list_projects(type), "default_schedules": DEFAULT_SCHEDULE}


@router.post("")
def create(req: ProjectCreate):
    if req.type not in ("seed", "nurture"):
        raise HTTPException(400, "type 必須是 seed 或 nurture")
    schedule = req.schedule if req.schedule is not None else DEFAULT_SCHEDULE[req.type]
    pid = db.create_project(req.name, req.type, req.config, schedule, enabled=req.enabled)
    if req.enabled:
        queue.regenerate_project(pid)
    return {"status": "created", "project": db.get_project(pid)}


@router.put("/{pid}")
def update(pid: int, req: ProjectUpdate):
    if db.get_project(pid) is None:
        raise HTTPException(404, "項目不存在")
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    db.update_project(pid, **patch)
    # 配置/時段/啟用變動 → 重算當天計劃（今日已有執行記錄則明日生效）
    queue.regenerate_project(pid)
    return {"status": "updated", "project": db.get_project(pid)}


@router.delete("/{pid}")
def remove(pid: int):
    if db.get_project(pid) is None:
        raise HTTPException(404, "項目不存在")
    db.clear_project_plan(pid, queue._today(), only_pending=True)
    db.delete_project(pid)
    return {"status": "deleted"}


@router.post("/{pid}/run")
def run_now(pid: int):
    p = db.get_project(pid)
    if p is None:
        raise HTTPException(404, "項目不存在")
    return queue.enqueue_now(p)


@router.post("/{pid}/toggle")
def toggle(pid: int):
    p = db.get_project(pid)
    if p is None:
        raise HTTPException(404, "項目不存在")
    new_enabled = not p["enabled"]
    db.update_project(pid, enabled=new_enabled)
    if new_enabled:
        queue.regenerate_project(pid)               # 啟用 → 生成當天計劃
    else:
        db.clear_project_plan(pid, queue._today(), only_pending=True)  # 停用 → 清未執行的
    return {"status": "ok", "enabled": new_enabled}
