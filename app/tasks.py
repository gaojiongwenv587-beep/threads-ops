"""後台任務管理：種草/養號 worker，異步執行（threading）。

⚠️ 任務在 uvicorn 主進程內跑（與 engine._live 同進程），所以服務要以
   非 --reload 模式運行，否則瀏覽器句柄會丟。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app import db

logger = logging.getLogger(__name__)

_tasks: dict[str, "TaskInfo"] = {}


@dataclass
class TaskInfo:
    task_id: str
    task_type: str               # 'seed' | 'nurture'
    account: str = ""
    status: str = "running"      # running | completed | failed
    progress: list[str] = field(default_factory=list)
    result: Any = None
    error: str = ""
    db_run_id: int | None = None
    project_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id, "type": self.task_type, "account": self.account,
            "status": self.status, "progress": self.progress,
            "result": self.result, "error": self.error, "db_run_id": self.db_run_id,
            "project_id": self.project_id,
        }


def get_task(task_id: str) -> TaskInfo | None:
    return _tasks.get(task_id)


def register(task_type: str, account: str, project_id: int | None = None) -> TaskInfo:
    """註冊一個 TaskInfo（供隊列執行器同步執行時記錄進度，不另起線程）。"""
    info = TaskInfo(task_id=uuid.uuid4().hex[:8], task_type=task_type, account=account)
    info.project_id = project_id
    _tasks[info.task_id] = info
    return info


def project_running(project_id: int) -> bool:
    """該項目是否有任務正在運行（用於調度防重疊）。"""
    return any(
        t.project_id == project_id and t.status == "running" for t in _tasks.values()
    )


def list_tasks(task_type: str | None = None) -> list[dict]:
    items = [t for t in _tasks.values() if not task_type or t.task_type == task_type]
    return [t.to_dict() for t in sorted(items, key=lambda x: x.task_id, reverse=True)]


def start_seed_task(*, account: str, proxy: str | None, query: str, profile_path: Path,
                    settings: dict, limit: int, search_type: str, max_comments: int,
                    delay: float, dry_run: bool, headless: bool,
                    cross_account_dedup: bool = False, project_id: int | None = None) -> str:
    task_id = uuid.uuid4().hex[:8]
    params = json.dumps({"query": query, "limit": limit, "type": search_type,
                         "max_comments": max_comments, "dry_run": dry_run}, ensure_ascii=False)
    db_run_id = db.create_task_run("seed", account, params)
    info = TaskInfo(task_id=task_id, task_type="seed", account=account, db_run_id=db_run_id)
    info.project_id = project_id
    _tasks[task_id] = info

    def log(msg: str) -> None:
        logger.info("[seed:%s] %s", task_id, msg)
        info.progress.append(msg)

    def worker() -> None:
        from campaigns.seed import run_seed
        try:
            log("流水線啟動")
            result = run_seed(
                account=account, proxy=proxy, query=query, profile_path=profile_path,
                settings=settings, limit=limit, search_type=search_type,
                max_comments=max_comments, delay=delay, dry_run=dry_run,
                headless=headless, cross_account_dedup=cross_account_dedup,
                db_run_id=db_run_id, log=log,
            )
            info.result = result
            info.status = "completed"
        except Exception as e:  # noqa: BLE001
            info.status = "failed"
            info.error = str(e)
            log(f"失敗：{e}")
            logger.exception("種草任務失敗")
        finally:
            db.update_task_run(
                db_run_id, info.status,
                json.dumps({"progress": info.progress, "result": info.result},
                           ensure_ascii=False),
            )
            # 間隔從「完成」算：跑完才記運行時間（下次 = 完成 + interval）
            if project_id:
                db.touch_project_run(project_id)

    threading.Thread(target=worker, daemon=True).start()
    return task_id


def start_login_task(*, account: str, proxy: str | None, timeout: int = 300) -> str:
    """自包含登錄任務：開可見窗口→輪詢直到登錄→抓 @username 寫回→關閉。

    全程在同一線程內完成（Playwright sync 線程親和），避免跨請求復用。
    """
    import time as _time

    task_id = uuid.uuid4().hex[:8]
    info = TaskInfo(task_id=task_id, task_type="login", account=account)
    _tasks[task_id] = info

    def log(msg: str) -> None:
        logger.info("[login:%s] %s", task_id, msg)
        info.progress.append(msg)

    def worker() -> None:
        from engine import launcher
        from threads.login import get_current_username, is_logged_in_now
        from threads.urls import LOGIN_URL
        from app import accounts as acc

        try:
            ctx = launcher.launch_account(account, proxy=proxy, headless=False)
        except Exception as e:  # noqa: BLE001
            info.status = "failed"
            info.error = str(e)
            log(f"啟動瀏覽器失敗：{e}")
            return
        try:
            page = ctx.new_page()
            page.navigate(LOGIN_URL)
            page.wait_for_load(timeout=15)
            log("已打開登錄頁，請在彈出的瀏覽器窗口完成 Instagram 登錄…")
            deadline = _time.monotonic() + timeout
            while _time.monotonic() < deadline:
                _time.sleep(4)
                try:
                    logged = is_logged_in_now(page)  # 被動檢查，不導航不刷新
                except Exception as e:  # noqa: BLE001
                    if "closed" in str(e).lower():
                        info.status = "failed"
                        info.error = "瀏覽器被手動關閉"
                        log("瀏覽器被關閉，已退出")
                        return
                    continue
                if logged:
                    username = get_current_username(page)
                    if username:
                        acc.update_account_username(account, username)
                        info.result = {"username": username}
                        info.status = "completed"
                        log(f"登錄成功並綁定：@{username}")
                    else:
                        info.status = "completed"
                        log("已登錄但未抓到用戶名，可稍後點驗證重試")
                    return
                log(f"尚未登錄，繼續等待…（剩餘約 {int(deadline - _time.monotonic())}s）")
            info.status = "failed"
            info.error = "登錄超時"
            log("等待登錄超時")
        finally:
            ctx.close()

    threading.Thread(target=worker, daemon=True).start()
    return task_id


def start_open_task(*, account: str, proxy: str | None = None, timeout_min: int = 240) -> str:
    """打開某賬號的瀏覽器窗口並**保持開著**，供手動操作（發素人貼/瀏覽等）。

    開 headed 窗口→導航首頁→輪詢探活（不導航）；用戶關閉窗口即結束。
    期間該賬號被佔用，調度器/其它操作會自動跳過（is_running 守衛）。
    """
    import time as _time

    task_id = uuid.uuid4().hex[:8]
    info = TaskInfo(task_id=task_id, task_type="open", account=account)
    _tasks[task_id] = info

    def log(msg: str) -> None:
        logger.info("[open:%s] %s", task_id, msg)
        info.progress.append(msg)

    def worker() -> None:
        from engine import launcher
        from threads.profile import dismiss_login_modal
        from threads.urls import HOME_URL

        try:
            ctx = launcher.launch_account(account, proxy=proxy, headless=False)
        except Exception as e:  # noqa: BLE001
            info.status = "failed"
            info.error = str(e)
            log(f"打開失敗：{e}")
            return
        try:
            page = ctx.new_page()
            page.navigate(HOME_URL)
            page.wait_for_load(timeout=15)
            dismiss_login_modal(page)  # 自動關掉登錄彈窗，省得手動找關閉
            log("瀏覽器已打開，可手動發帖/操作；完成後直接關閉該瀏覽器窗口即可。")
            deadline = _time.monotonic() + timeout_min * 60
            while _time.monotonic() < deadline:
                _time.sleep(3)
                try:
                    page.evaluate("1")  # 探活，不導航不刷新
                except Exception as e:  # noqa: BLE001
                    if "closed" in str(e).lower():
                        log("窗口已關閉，結束")
                        break
                    continue
            info.status = "completed"
        finally:
            ctx.close()

    threading.Thread(target=worker, daemon=True).start()
    return task_id


def start_nurture_task(*, account: str, proxy: str | None, settings: dict,
                       scroll_rounds: int, like_count: int, comment_count: int,
                       do_like: bool, do_comment: bool, headless: bool,
                       project_id: int | None = None) -> str:
    task_id = uuid.uuid4().hex[:8]
    params = json.dumps({"scroll_rounds": scroll_rounds, "like_count": like_count,
                         "comment_count": comment_count, "do_like": do_like,
                         "do_comment": do_comment}, ensure_ascii=False)
    db_run_id = db.create_task_run("nurture", account, params)
    info = TaskInfo(task_id=task_id, task_type="nurture", account=account, db_run_id=db_run_id)
    info.project_id = project_id
    _tasks[task_id] = info

    def log(msg: str) -> None:
        logger.info("[nurture:%s] %s", task_id, msg)
        info.progress.append(msg)

    def worker() -> None:
        from campaigns.nurture import nurture_one
        try:
            log(f"養號啟動：{account}")
            result = nurture_one(
                account=account, proxy=proxy, settings=settings,
                scroll_rounds=scroll_rounds, like_count=like_count,
                comment_count=comment_count, do_like=do_like, do_comment=do_comment,
                headless=headless, log=log,
            )
            info.result = result
            info.status = "completed"
            log(f"完成：看 {result['posts_seen']} 帖，讚 {result['liked']}，評 {result['commented']}")
        except Exception as e:  # noqa: BLE001
            info.status = "failed"
            info.error = str(e)
            log(f"失敗：{e}")
            logger.exception("養號任務失敗")
        finally:
            db.update_task_run(
                db_run_id, info.status,
                json.dumps({"progress": info.progress, "result": info.result},
                           ensure_ascii=False),
            )
            # 間隔從「完成」算：跑完才記運行時間（下次 = 完成 + interval）
            if project_id:
                db.touch_project_run(project_id)

    threading.Thread(target=worker, daemon=True).start()
    return task_id
