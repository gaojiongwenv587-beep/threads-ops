"""監控 API：目標管理 / 最近動態 / 測試推送 / 立即檢查 / 監控代理節點。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import db, dingtalk, monitor, ssproxy
from app.config import load_settings, save_settings

router = APIRouter(prefix="/api/monitor", tags=["monitor"])


class AddTargetReq(BaseModel):
    username: str
    note: str = ""


class UpdateTargetReq(BaseModel):
    note: str | None = None
    enabled: bool | None = None


class NodeReq(BaseModel):
    node_text: str


class BulkReq(BaseModel):
    handles: str   # 多行/逗號分隔的 handle


@router.get("/targets")
def list_targets():
    return {"targets": db.list_monitor_targets()}


@router.post("/targets")
def add_target(req: AddTargetReq):
    u = req.username.lstrip("@").strip()
    if not u:
        raise HTTPException(400, "請填寫目標 handle")
    if any(t["username"] == u for t in db.list_monitor_targets()):
        raise HTTPException(400, f"@{u} 已在監控列表")
    tid = db.add_monitor_target(u, req.note)
    return {"status": "added", "id": tid}


@router.post("/targets/bulk")
def add_targets_bulk(req: BulkReq):
    """批量添加：handles 用換行或逗號分隔，自動去重。"""
    import re

    raw = [h.strip().lstrip("@") for h in re.split(r"[\n,，\s]+", req.handles) if h.strip()]
    existing = {t["username"] for t in db.list_monitor_targets()}
    added, skipped = [], []
    for h in raw:
        if h in existing or h in added:
            skipped.append(h)
            continue
        db.add_monitor_target(h, "")
        added.append(h)
    return {"status": "ok", "added": added, "skipped": skipped}


@router.put("/targets/{tid}")
def update_target(tid: int, req: UpdateTargetReq):
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    if "enabled" in patch:
        patch["enabled"] = int(patch["enabled"])
    db.update_monitor_target(tid, **patch)
    return {"status": "ok"}


@router.delete("/targets/{tid}")
def delete_target(tid: int):
    db.delete_monitor_target(tid)
    return {"status": "deleted"}


@router.get("/recent")
def recent(limit: int = 50):
    return {"posts": db.recent_monitor_posts(limit)}


@router.put("/node")
def set_node(req: NodeReq):
    """設置監控代理節點（貼線路 JSON / ss://）。"""
    try:
        node = ssproxy.parse_node(req.node_text)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"節點解析失敗：{e}") from e
    ssproxy.stop("_monitor")  # 換節點 → 停舊 sslocal，下輪用新端口重起
    save_settings({"monitor_node": node, "monitor_local_port": ssproxy.free_port()})
    return {"status": "success", "node": {"title": node.get("title"), "flag": node.get("flag")}}


@router.post("/test-push")
def test_push():
    s = load_settings()
    mobile = (s.get("dingtalk_at_mobile") or "").strip()
    res = dingtalk.send_text(
        "【Threads 監控】測試推送，收到並 @到你說明配置正確 ✅",
        s, at_mobiles=[mobile] if mobile else None,
    )
    if not res.get("ok"):
        raise HTTPException(400, res.get("error", "推送失敗"))
    return {"status": "sent"}


@router.post("/check-now")
def check_now():
    return monitor.check_now()


@router.get("/status")
def status():
    """實時狀態：當前階段/進度 + 距下一輪秒數（前端倒計時用）。"""
    return monitor.get_status()
