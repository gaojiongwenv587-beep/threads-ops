"""賬號管理 API。

★ 全部走 engine（CloakBrowser）+ 自寫 app.accounts，不碰 CDP / 老項目腳本。
⚠️ 所有驅動瀏覽器的路由都用同步 `def`（FastAPI 自動放線程池），
   絕不能用 async def 直接調用阻塞的 launch_persistent_context。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import accounts as acc
from app import ssproxy, tasks
from engine import launcher
from threads.login import check_login, get_current_username

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


class AddAccountRequest(BaseModel):
    name: str
    description: str = ""
    proxy: str = ""           # 手填 socks5/http（可選）
    ss_node_text: str = ""    # 粘貼 VPN 線路 JSON / ss:// （可選，優先）


class ProxyRequest(BaseModel):
    proxy: str = ""


class NodeRequest(BaseModel):
    node_text: str


def _apply_node(name: str, node_text: str) -> dict:
    node = ssproxy.parse_node(node_text)
    port = ssproxy.free_port()
    acc.set_account_ss_node(name, node, port)
    return node


def _require(name: str) -> dict:
    a = acc.get_account(name)
    if a is None:
        raise HTTPException(404, f"賬號 '{name}' 不存在")
    return a


@router.get("")
def list_all_accounts():
    items = acc.list_accounts()
    for a in items:
        a["browser_running"] = launcher.is_running(a["name"])
    return {"accounts": items}


@router.post("")
def add_account_endpoint(req: AddAccountRequest):
    try:
        acc.add_account(req.name, req.description, proxy=req.proxy)
        if req.ss_node_text.strip():
            _apply_node(req.name, req.ss_node_text)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"status": "success", "accounts": acc.list_accounts()}


@router.post("/test-node")
def test_node_endpoint(req: NodeRequest):
    """解析並臨時起 sslocal 測節點可用性（返回出口 IP）。"""
    try:
        node = ssproxy.parse_node(req.node_text)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"節點解析失敗：{e}") from e
    result = ssproxy.test_node(node)
    return {"node": {"title": node.get("title"), "host": node["host"],
                     "port": node["port"], "flag": node.get("flag")}, **result}


@router.put("/{name}/proxy-node")
def set_proxy_node(name: str, req: NodeRequest):
    """給賬號設置 Shadowsocks 節點（貼節點即用）。"""
    _require(name)
    try:
        node = _apply_node(name, req.node_text)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"節點設置失敗：{e}") from e
    return {"status": "success", "node": {"title": node.get("title"), "flag": node.get("flag")}}


@router.delete("/{name}")
def remove_account_endpoint(name: str):
    try:
        ssproxy.stop(name)
        acc.remove_account(name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"status": "success"}


@router.put("/{name}/proxy")
def set_proxy_endpoint(name: str, req: ProxyRequest):
    _require(name)
    acc.set_account_proxy(name, req.proxy)
    return {"status": "success"}


@router.post("/{name}/login")
def login(name: str):
    """啟動自包含登錄任務（彈出可見窗口，自動檢測登錄並抓 @username）。返回 task_id。"""
    a = _require(name)
    if launcher.is_running(name):
        raise HTTPException(400, "該賬號瀏覽器似乎正在運行，請稍後再試")
    tid = tasks.start_login_task(account=name, proxy=a.get("proxy") or None, timeout=300)
    return {"status": "started", "task_id": tid}


@router.post("/{name}/open")
def open_browser(name: str):
    """打開瀏覽器窗口並保持開著，供手動操作（發素人貼等）。返回 task_id。"""
    _require(name)
    if launcher.is_running(name):
        raise HTTPException(400, "該賬號瀏覽器已在運行（或正被任務佔用），請先關閉再試")
    tid = tasks.start_open_task(account=name)
    return {"status": "opened", "task_id": tid}


@router.get("/task/{task_id}")
def get_account_task(task_id: str):
    t = tasks.get_task(task_id)
    if t is None:
        raise HTTPException(404, "任務不存在")
    return t.to_dict()


@router.post("/{name}/verify")
def verify_account(name: str):
    """自包含驗證：新建 context→check_login→抓 username→關閉（全程同線程）。"""
    a = _require(name)
    if launcher.is_running(name):
        return {"verified": False, "message": "瀏覽器正在運行中，請等登錄任務結束後再驗證"}
    try:
        ctx = launcher.launch_account(name, proxy=a.get("proxy") or None, headless=True)
    except Exception as e:  # noqa: BLE001
        return {"verified": False, "message": f"啟動失敗：{e}"}
    try:
        page = ctx.new_page()
        info = check_login(page)
        if not info.get("logged_in"):
            return {"verified": False, "message": "未登錄，請先點「登錄」完成登錄"}
        username = get_current_username(page)
        if username:
            acc.update_account_username(name, username)
            return {"verified": True, "username": username, "message": f"驗證成功：@{username}"}
        return {"verified": False, "message": "已登錄但無法獲取用戶名，請重試"}
    finally:
        ctx.close()
