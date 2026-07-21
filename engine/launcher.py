"""CloakBrowser 啟動器：每賬號一個持久化 context（指紋瀏覽器 + 自帶代理 + humanize）。

★ profile 目錄在 ~/.threads-app/profiles/<slug>/，與老項目完全隔離。

⚠️ 並發/重啟說明：
- `_live` 是內存字典，uvicorn --reload 後會丟失，但瀏覽器子進程仍持有 profile。
- `is_running()` 不只查 _live，還檢查 profile 目錄下 Chromium 的 SingletonLock
  （瀏覽器運行時存在），以便跨進程判斷。
- 因此驅動瀏覽器的驗證流程建議用 CLI（單進程）或關閉 --reload 運行，避免句柄丟失。
"""

from __future__ import annotations

import logging
import os
import sys

from app.config import browser_profile_dir
from engine.browser import Page

logger = logging.getLogger(__name__)

# name -> EngineContext（僅本進程內有效）
_live: dict[str, "EngineContext"] = {}


class EngineContext:
    """包裝 CloakBrowser 持久化 context。"""

    def __init__(self, name: str, ctx) -> None:
        self.name = name
        self._ctx = ctx

    def new_page(self) -> Page:
        return Page(self._ctx.new_page())

    def get_or_create_page(self) -> Page:
        pages = self._ctx.pages
        if pages:
            return Page(pages[0])
        return Page(self._ctx.new_page())

    def close(self) -> None:
        import contextlib

        with contextlib.suppress(Exception):
            self._ctx.close()
        _live.pop(self.name, None)
        # ⚠️ ctx.close() 偶爾無法徹底終結 Chromium 子進程（異常被 suppress 吞掉），
        # 殘留進程仍持有 SingletonLock → is_running() 會一直誤判「運行中」，卡死該賬號
        # 後續所有任務。兜底：關閉後若鎖仍指向存活進程，強制殺進程 + 清鎖。
        # （匿名 context name="_monitor" 無持久鎖，跳過）
        if self.name != "_monitor" and _lock_alive(self.name):
            logger.warning("賬號 %s close() 後瀏覽器進程仍存活，強制清理殘留鎖/進程", self.name)
            force_kill(self.name)


_SINGLETON_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket")


def _lock_owner_pid(name: str) -> int | None:
    """解析 Chromium SingletonLock 符號鏈接（host-pid）取得佔用進程 pid。

    僅 macOS/Linux 適用（SingletonLock 是 `host-pid` 符號鏈接）；
    Windows 的 Chromium 單例機制不同（無此符號鏈接），返回 None，
    由 is_running 退回只查內存 _live。
    """
    if sys.platform == "win32":
        return None
    lock = browser_profile_dir(name) / "SingletonLock"
    try:
        target = os.readlink(lock)  # 形如 "Mac-mini.local-73234"
    except OSError:
        return None
    tail = target.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else None


def _lock_alive(name: str) -> bool:
    """SingletonLock 對應的進程是否還活著（活鎖才算真在運行）。"""
    pid = _lock_owner_pid(name)
    return pid is not None and _pid_alive(pid)


def _clear_stale_lock(name: str) -> None:
    """清理過期的 Singleton* 鎖文件（進程已死時調用）。"""
    d = browser_profile_dir(name)
    for f in _SINGLETON_FILES:
        p = d / f
        try:
            if p.is_symlink() or p.exists():
                p.unlink()
                logger.info("清理過期鎖：%s", p.name)
        except OSError:
            pass


def is_running(name: str) -> bool:
    if name in _live:
        return True
    return _lock_alive(name)


def launch_account(name: str, proxy: str | None = None, headless: bool = False) -> EngineContext:
    """啟動某賬號的 CloakBrowser 持久化 context（每次新建）。

    ⚠️ Playwright sync 對象有線程親和性——調用方必須在**同一線程**內用完並 close()，
    不要跨線程/跨任務復用（會報 cannot switch to a different thread）。
    """
    if _lock_alive(name):
        raise RuntimeError(
            f"賬號 '{name}' 的瀏覽器已在運行（另一進程持有 profile）。"
            f"請先在該窗口操作或 stop 後再重試。"
        )
    # 鎖存在但進程已死 → 過期鎖，清理後繼續
    _clear_stale_lock(name)

    # 解析有效代理：有 ss_node 則確保內置 sslocal 起來並用本地 SOCKS5；否則手填 proxy
    from app import ssproxy
    resolved_proxy = ssproxy.proxy_for(name) or proxy

    from cloakbrowser import launch_persistent_context

    profile = browser_profile_dir(name)
    logger.info("啟動 CloakBrowser: account=%s headless=%s proxy=%s",
                name, headless, resolved_proxy or "無")
    ctx = launch_persistent_context(
        str(profile),
        headless=headless,
        proxy=(resolved_proxy or None),
        humanize=True,
        human_preset="careful",
    )
    engine_ctx = EngineContext(name, ctx)
    _live[name] = engine_ctx
    return engine_ctx


def launch_anonymous(proxy: str | None = None, headless: bool = True) -> EngineContext:
    """匿名臨時瀏覽器（非持久，無 cookie/cache 累積）——供監控只讀用。

    用 cloakbrowser.launch()（非 persistent_context），每次全新匿名身份，與所有運營賬號
    profile 完全隔離，不會被 Threads 通過 cookie 指紋關聯。調用方須在自己線程內
    new_page()→用→close()（Playwright sync 線程親和）。不註冊進 _live。
    """
    import cloakbrowser

    logger.info("啟動匿名 CloakBrowser（監控）headless=%s proxy=%s", headless, proxy or "無")
    browser = cloakbrowser.launch(proxy=(proxy or None), headless=headless, humanize=True)
    return EngineContext("_monitor", browser)


def force_kill(name: str) -> None:
    """強制結束某賬號的瀏覽器（用於解卡）：殺 SingletonLock 對應進程 + 清鎖 + 清 _live。"""
    import contextlib
    import signal

    _live.pop(name, None)
    pid = _lock_owner_pid(name)  # mac/linux：解析鎖內 pid（win 返 None）
    if pid and _pid_alive(pid):
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
            logger.warning("強制結束賬號 %s 的瀏覽器進程 pid=%d", name, pid)
    _clear_stale_lock(name)


def clear_orphan_locks() -> int:
    """開機清理殘留的「活孤兒鎖」。

    進程剛啟動時 _live 必為空,任何 profile 目錄裡仍指向存活進程的 SingletonLock,
    都是上次進程遺留的孤兒瀏覽器(app 被 kill / 機器重啟 / --reload 丟句柄但子進程還在)。
    這種活鎖會讓 is_running() 永久誤判「運行中」,卡死該賬號後續所有任務。全部強制清理。
    """
    import contextlib
    import signal

    from app.config import PROFILES_BROWSER_DIR

    cleared = 0
    try:
        subdirs = [d for d in PROFILES_BROWSER_DIR.iterdir() if d.is_dir()]
    except OSError:
        return 0
    for d in subdirs:
        try:
            target = os.readlink(d / "SingletonLock")
        except OSError:
            continue  # 無鎖 → 跳過
        tail = target.rsplit("-", 1)[-1]
        pid = int(tail) if tail.isdigit() else None
        if pid and _pid_alive(pid):
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
            logger.warning("開機清理孤兒瀏覽器：profile=%s pid=%d", d.name, pid)
        for f in _SINGLETON_FILES:
            p = d / f
            with contextlib.suppress(OSError):
                if p.is_symlink() or p.exists():
                    p.unlink()
        cleared += 1
    return cleared


def stop_account(name: str) -> bool:
    """關閉某賬號在本進程內的瀏覽器句柄（若有）。"""
    ctx = _live.get(name)
    if ctx is not None:
        ctx.close()
        return True
    return False


def _pid_alive(pid: int) -> bool:
    """進程是否存活（跨平台）。

    ⚠️ Windows 上 os.kill(pid, 0) 會 TerminateProcess（殺掉進程！），
       絕不能用；改用 ctypes OpenProcess + GetExitCodeProcess。
    """
    if pid is None or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        STILL_ACTIVE = 259
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
