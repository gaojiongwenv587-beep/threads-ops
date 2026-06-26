"""公開賬號監控：定時匿名抓目標主頁 → 新帖/轉發推釘釘。

獨立後台線程，與 app/queue.py 並列。匿名非持久瀏覽器（launch_anonymous）+ 監控代理，
不登錄、不碰任何運營賬號 profile。Playwright sync 句柄只在本線程用、用完即關。
"""

from __future__ import annotations

import datetime
import json
import logging
import random
import threading
import time

from app import db, reply_adapt, dingtalk, ssproxy
from app.config import load_settings, save_settings
from engine import launcher
from threads.feed import _parse_single_post
from threads.profile import get_user_profile
from threads.urls import replies_url

logger = logging.getLogger(__name__)

_thread: threading.Thread | None = None
_stop = threading.Event()
_round_lock = threading.Lock()   # 保證同一時刻只跑一輪（loop 與 check-now 互斥）

# 實時狀態（供前端倒計時 + 進度顯示）。GIL 下簡單賦值即可，無需鎖。
_status: dict = {
    "running": False,       # 是否正在跑一輪
    "phase": "idle",        # idle | opening | scraping | pushing
    "current": 0,           # 已抓目標數
    "total": 0,             # 本輪目標總數
    "next_run_ts": None,    # 下一輪預定的 epoch 秒（loop 設定）
}

_PHASE_LABEL = {"idle": "閒置", "opening": "打開瀏覽器", "scraping": "抓取", "pushing": "推送中"}


def get_status() -> dict:
    """供 API：當前階段/進度 + 距下一輪秒數。"""
    s = load_settings()
    enabled = bool(s.get("monitor_enabled"))
    nrt = _status.get("next_run_ts")
    next_in = max(0, int(nrt - time.time())) if (enabled and nrt) else None
    return {
        "enabled": enabled,
        "running": _status["running"],
        "phase": _status["phase"],
        "phase_label": _PHASE_LABEL.get(_status["phase"], _status["phase"]),
        "current": _status["current"],
        "total": _status["total"],
        "next_run_in_sec": next_in,
    }


def _post_code(url: str) -> str:
    url = (url or "").rstrip("/")
    return url.split("/post/")[-1] if "/post/" in url else ""


def _fmt_time(taken_at: str) -> str:
    """taken_at（unix 秒）→ 可讀時間；非數字原樣返回。"""
    s = str(taken_at or "").strip()
    if s.isdigit():
        try:
            return datetime.datetime.fromtimestamp(int(s)).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return s
    return s


def _norm(u: str) -> str:
    return (u or "").lstrip("@").lower()


def _scrape_replies(page, username: str, max_n: int) -> list[dict]:
    """抓目標「回覆」Tab：按 thread 分組配對「原貼 ↔ 目標的回覆」。

    匿名態可能抓不到（返回空），調用方據此退化為只監控帖子。
    返回 [{code,url,author,text,posted_at, parent_author,parent_text,parent_url}]。
    """
    from threads.human import sleep_random

    from threads.profile import dismiss_login_modal

    page.navigate(replies_url(username))
    page.wait_for_load(timeout=20)
    sleep_random(1200, 2000)
    dismiss_login_modal(page)
    raw = page.evaluate(
        """
        (() => {
            const out = [];
            for (const s of document.querySelectorAll('script[type="application/json"]')) {
                const t = s.textContent || '';
                if (t.length > 500 && t.includes('thread_items')) out.push(t);
            }
            out.sort((a, b) => b.length - a.length);
            return JSON.stringify(out);
        })()
        """
    )
    if not raw:
        return []
    try:
        scripts = json.loads(raw)
    except Exception:
        return []

    pairs: list[dict] = []
    seen: set[str] = set()
    tnorm = _norm(username)

    def _walk(obj):
        if len(pairs) >= max_n:
            return
        if isinstance(obj, dict):
            items = obj.get("thread_items")
            if isinstance(items, list) and items:
                posts = []
                for it in items:
                    if isinstance(it, dict) and "post" in it:
                        p = _parse_single_post(it["post"])
                        if p:
                            posts.append(p)
                if posts:
                    root = posts[0]  # 會話根帖 = 被回覆的原貼
                    root_is_target = _norm(root.author.username) == tnorm
                    for p in posts:
                        if _norm(p.author.username) != tnorm:
                            continue
                        if p.post_id == root.post_id:
                            continue  # 自己就是根帖，不算「回覆別人」
                        if root_is_target:
                            continue  # 整組都是目標自己（自串），跳過
                        code = _post_code(p.url or "") or p.post_id
                        if not code or code in seen:
                            continue
                        seen.add(code)
                        pairs.append({
                            "code": code, "url": p.url or "", "author": _norm(p.author.username),
                            "text": p.content or "", "posted_at": p.created_at or "",
                            "parent_author": _norm(root.author.username),
                            "parent_text": root.content or "", "parent_url": root.url or "",
                            "parent_posted_at": root.created_at or "",
                            "parent_like_count": root.like_count or "",
                            "parent_reply_count": root.reply_count or "",
                        })
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for it in obj:
                _walk(it)

    for sc in scripts:
        try:
            _walk(json.loads(sc))
        except Exception:
            continue
    return pairs[:max_n]


def _monitor_port(settings: dict) -> int:
    port = int(settings.get("monitor_local_port") or 0)
    if port <= 0:
        port = ssproxy.free_port()
        save_settings({"monitor_local_port": port})
    return port


def _run_round(settings: dict) -> dict:
    """跑一輪：抓所有 enabled 目標 → 入庫新帖 → 推釘釘。返回統計。"""
    fetch_n = int(settings.get("monitor_fetch_n", 15) or 15)
    targets = db.list_monitor_targets(only_enabled=True)
    if not targets:
        return {"checked": 0, "new": 0, "pushed": 0, "msg": "無啟用的監控目標"}
    node = settings.get("monitor_node")
    if not node:
        logger.warning("監控未配置代理節點，跳過本輪")
        return {"checked": 0, "new": 0, "pushed": 0, "msg": "未配置監控代理節點"}

    port = _monitor_port(settings)
    try:
        ssproxy.ensure("_monitor", node, port)
    except Exception as e:  # noqa: BLE001
        logger.warning("監控代理啟動失敗：%s", e)
        return {"checked": 0, "new": 0, "pushed": 0, "msg": f"代理啟動失敗：{e}"}
    proxy = f"socks5://127.0.0.1:{port}"

    new_count = 0
    checked = 0
    pushed = 0
    _status.update({"running": True, "phase": "opening", "current": 0, "total": len(targets)})
    ctx = None
    try:
        try:
            ctx = launcher.launch_anonymous(proxy=proxy, headless=True)
            page = ctx.new_page()
            _status["phase"] = "scraping"
            for idx, t in enumerate(targets, 1):
                _status["current"] = idx
                try:
                    baseline = not t["baseline_done"]
                    found_new = False
                    tnorm = _norm(t["username"])

                    # 1) 帖子（主頁）
                    prof = get_user_profile(page, t["username"], max_posts=fetch_n)
                    for p in prof.posts:
                        code = _post_code(p.url or "")
                        if not code or db.monitor_post_exists(t["id"], code):
                            continue
                        author = _norm(p.author.username if p.author else "") or tnorm
                        db.insert_monitor_post(
                            t["id"], code, p.url or "", author, author != tnorm,
                            p.content or "", p.created_at or "", notified=baseline, kind="post",
                        )
                        if not baseline:
                            new_count += 1
                            found_new = True

                    # 2) 回覆（ta 回覆別人，帶原貼）
                    for r in _scrape_replies(page, t["username"], fetch_n):
                        if db.monitor_post_exists(t["id"], r["code"]):
                            continue
                        db.insert_monitor_post(
                            t["id"], r["code"], r["url"], r["author"], False,
                            r["text"], r["posted_at"], notified=baseline, kind="reply",
                            parent_author=r["parent_author"], parent_text=r["parent_text"],
                            parent_url=r["parent_url"], parent_posted_at=r.get("parent_posted_at", ""),
                            parent_like_count=r.get("parent_like_count", ""),
                            parent_reply_count=r.get("parent_reply_count", ""),
                        )
                        if not baseline:
                            new_count += 1
                            found_new = True

                    if baseline:
                        db.set_baseline_done(t["id"])
                    db.set_target_checked(t["id"], new_found=found_new)
                    checked += 1
                except Exception as e:  # noqa: BLE001
                    logger.warning("監控 @%s 抓取失敗：%s", t["username"], str(e)[:120])
        finally:
            if ctx is not None:
                try:
                    ctx.close()
                except Exception:  # noqa: BLE001
                    pass

        _status["phase"] = "pushing"
        pushed = _push_pending(settings)
    finally:
        _status.update({"running": False, "phase": "idle", "current": 0, "total": 0})

    logger.info("監控一輪完成：檢查 %d 目標，新帖 %d，推送 %d", checked, new_count, pushed)
    return {"checked": checked, "new": new_count, "pushed": pushed}


def _push_pending(settings: dict) -> int:
    import time

    mobile = (settings.get("dingtalk_at_mobile") or "").strip()
    at = [mobile] if mobile else None
    pushed = 0
    seen_parents: set[str] = set()   # 本輪已推過的原貼，避免同一原貼重複推
    last_send = [0.0]
    GAP = 3.2  # 釘釘限流 20 條/分 → 每條消息間隔 ≥3.2s，安全且能一次把隊列推完

    def paced(content: str, at_mobiles=None):
        wait = GAP - (time.time() - last_send[0])
        if wait > 0:
            time.sleep(wait)
        r = dingtalk.send_text(content, settings, at_mobiles=at_mobiles)
        last_send[0] = time.time()
        return r

    # 一條事件 = 2~3 條消息（賬號 + 內容 + 回覆才額外一條 建議評論）。
    # 賬號單獨一條方便複製：回覆推「原貼賬號」（去找原貼回帖），新帖推發帖賬號。
    # 按 GAP 限速，一次性把待推隊列全部推完；50 為防呆上限。
    for p in db.pending_push_posts(limit=50):
        tgt = p["target_username"]

        # 回覆去重：不同賬號回覆「同一篇原貼」，只推第一條；其餘標記已處理但不推送
        if p["kind"] == "reply":
            pkey = (p.get("parent_url") or "").strip()
            if pkey and (pkey in seen_parents or db.parent_reply_pushed(pkey)):
                db.mark_pushed(p["id"])
                logger.info("跳過重複原貼回覆（@%s 回 %s）", tgt, pkey)
                continue
            if pkey:
                seen_parents.add(pkey)

        # 消息①：賬號單獨一條（純文本，方便複製）。回覆→原貼賬號；新帖→發帖賬號
        acct = (p.get("parent_author") if p["kind"] == "reply" else "") or tgt
        res0 = paced(acct)
        if not res0.get("ok"):
            logger.warning("釘釘推送失敗（賬號條，保留下輪重試）：%s", res0.get("error"))
            break

        # 消息②：內容 + 連結 + @我
        if p["kind"] == "reply":
            ptime = _fmt_time(p.get("parent_posted_at"))
            plikes = (p.get("parent_like_count") or "").strip()
            preplies = (p.get("parent_reply_count") or "").strip()
            counts = "，".join(x for x in (
                f"👍{plikes}" if plikes else "",
                f"💬{preplies}" if preplies else "",
            ) if x)
            head = "\n".join(x for x in (ptime, counts) if x)   # 時間一行、讚評一行
            ptitle = f"📌 原貼（{head}）：" if head else "📌 原貼："
            text = (
                f"【新回覆】@{tgt} 回 @{p['parent_author']}\n\n"
                f"{ptitle}\n"
                f"{(p['parent_text'] or '')[:200]}\n"
                f"{p['parent_url'] or ''}\n\n"
                f"💬 回覆：{(p['text'] or '')[:240]}\n"
                f"{p['url'] or ''}"
            )
        else:
            text = (
                f"【新帖】@{tgt}\n{(p['text'] or '')[:280]}\n"
                f"{p['url'] or ''}"
            )
        res = paced(text, at_mobiles=at)
        if not res.get("ok"):
            logger.warning("釘釘推送失敗（保留下輪重試）：%s", res.get("error"))
            break

        # 消息③：只對「回覆」生成 賬號風格建議評論（純正文，方便直接複製去回帖）。
        # 失敗只記日誌、不阻斷主推送。受 monitor_ai_suggest 開關控制。
        if (p["kind"] == "reply" and settings.get("monitor_ai_suggest", True)
                and (p.get("parent_text") or "").strip() and (p.get("text") or "").strip()
                and reply_adapt.available(settings)):
            try:
                sug = reply_adapt.generate_comment(p["parent_text"], p["text"], settings)
                if sug:
                    paced(sug)
            except Exception as e:  # noqa: BLE001
                logger.warning("生成 建議評論失敗（跳過，不影響推送）：%s", str(e)[:150])

        db.mark_pushed(p["id"])
        pushed += 1
    return pushed


def check_now() -> dict:
    """手動觸發一輪：立刻返回，後台執行（一輪可能要幾分鐘，避免前端超時）。"""
    if _round_lock.locked():
        return {"ok": True, "running": True, "message": "監控正在運行中，稍候刷新查看"}

    def _bg() -> None:
        if not _round_lock.acquire(blocking=False):
            return
        try:
            _run_round(load_settings())
        except Exception:  # noqa: BLE001
            logger.exception("監控 check-now 失敗")
        finally:
            _round_lock.release()

    threading.Thread(target=_bg, daemon=True).start()
    return {"ok": True, "started": True,
            "message": "已觸發後台檢查（headless 無窗口），約幾分鐘，完成後刷新看『最近動態』與目標的最近檢查時間"}


def _loop() -> None:
    logger.info("監控線程啟動")
    while True:
        s = load_settings()
        interval = int(s.get("monitor_interval_min", 4) or 4) * 60
        jitter = int(s.get("monitor_jitter_sec", 90) or 0)
        wait = max(30, interval + random.randint(-jitter, jitter))
        _status["next_run_ts"] = time.time() + wait
        if _stop.wait(wait):
            break
        s = load_settings()
        if not s.get("monitor_enabled"):
            continue
        if not _round_lock.acquire(blocking=False):
            continue
        try:
            _run_round(s)
        except Exception:  # noqa: BLE001
            logger.exception("監控循環異常（繼續）")
        finally:
            _round_lock.release()


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="monitor")
    _thread.start()


def stop() -> None:
    _stop.set()
    ssproxy.stop("_monitor")
