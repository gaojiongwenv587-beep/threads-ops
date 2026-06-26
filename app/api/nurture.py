"""養號 API。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import accounts as acc
from app import tasks
from app.config import load_settings
from app.llm import has_credential

router = APIRouter(prefix="/api/nurture", tags=["nurture"])


class RunNurtureRequest(BaseModel):
    accounts: list[str]
    scroll_rounds: int = 5
    like_count: int = 5
    comment_count: int = 1
    do_like: bool = True
    do_comment: bool = False    # 評論需 api_key，默認只瀏覽+點讚
    headless: bool = True


@router.post("/run")
def run_nurture_endpoint(req: RunNurtureRequest):
    if not req.accounts:
        raise HTTPException(400, "請至少選擇一個賬號")
    settings = load_settings()
    if req.do_comment and not has_credential(settings):
        raise HTTPException(400, "評論需要憑證，請先在設定中填寫（或關閉「評論」）")

    started = []
    for name in req.accounts:
        a = acc.get_account(name)
        if a is None:
            continue
        tid = tasks.start_nurture_task(
            account=name, proxy=a.get("proxy") or None, settings=settings,
            scroll_rounds=req.scroll_rounds, like_count=req.like_count,
            comment_count=req.comment_count, do_like=req.do_like,
            do_comment=req.do_comment, headless=req.headless,
        )
        started.append({"account": name, "task_id": tid})
    return {"status": "started", "tasks": started}


@router.get("/tasks")
def list_nurture_tasks():
    return {"tasks": tasks.list_tasks("nurture")}


@router.get("/task/{task_id}")
def get_nurture_task(task_id: str):
    t = tasks.get_task(task_id)
    if t is None:
        raise HTTPException(404, "任務不存在")
    return t.to_dict()
