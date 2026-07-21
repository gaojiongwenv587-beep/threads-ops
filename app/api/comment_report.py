"""評論表現分析 API:獨立賬號庫 CRUD + 生成報告 + 進度 + 下載 + 歷史。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app import accounts as acc
from app import comment_report, db, tasks
from app.config import REPORTS_DIR, load_settings

router = APIRouter(prefix="/api/comment-report", tags=["comment-report"])

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class AddAccountReq(BaseModel):
    username: str
    note: str = ""


class UpdateAccountReq(BaseModel):
    note: str | None = None
    enabled: bool | None = None


class GenerateReq(BaseModel):
    account_ids: list[int] | None = None   # 空 = 全部啟用賬號
    range: str = "week"                    # week(本週) | month(本月)
    reader: str = ""                       # 抓取會話用的已登錄賬號名(空則用設定)


@router.get("/accounts")
def list_accounts():
    return {"accounts": db.list_report_accounts()}


@router.post("/accounts")
def add_account(req: AddAccountReq):
    u = req.username.lstrip("@").strip()
    if not u:
        raise HTTPException(400, "請填寫賬號 handle")
    if any(a["username"] == u for a in db.list_report_accounts()):
        raise HTTPException(400, f"@{u} 已在賬號庫")
    aid = db.add_report_account(u, req.note)
    return {"status": "added", "id": aid}


@router.put("/accounts/{account_id}")
def update_account(account_id: int, req: UpdateAccountReq):
    fields = {}
    if req.note is not None:
        fields["note"] = req.note
    if req.enabled is not None:
        fields["enabled"] = int(req.enabled)
    db.update_report_account(account_id, **fields)
    return {"status": "ok"}


@router.delete("/accounts/{account_id}")
def delete_account(account_id: int):
    db.delete_report_account(account_id)
    return {"status": "deleted"}


@router.get("/readers")
def readers():
    """可作抓取會話的已登錄賬號 + 當前設定的默認抓取賬號。"""
    logged_in = [a["name"] for a in acc.list_accounts() if a.get("status") == "logged_in"]
    return {"accounts": logged_in, "current": load_settings().get("report_reader_account", "")}


@router.post("/generate")
def generate(req: GenerateReq):
    task_id = comment_report.start_report_task(req.account_ids, req.range, req.reader)
    return {"status": "started", "task_id": task_id}


@router.get("/task/{task_id}")
def task_status(task_id: str):
    t = tasks.get_task(task_id)
    if t is None:
        raise HTTPException(404, "任務不存在")
    return t.to_dict()


@router.get("/download/{filename}")
def download(filename: str):
    # 防目錄穿越:只允許 reports/ 下的普通文件名
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(400, "非法文件名")
    path = (REPORTS_DIR / filename).resolve()
    if path.parent != REPORTS_DIR.resolve() or not path.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, media_type=_DOCX_MIME, filename=filename)


@router.get("/history")
def history():
    return {"runs": db.list_report_runs()}
