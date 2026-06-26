"""全局單任務隊列 + 每日計劃執行器（取代 scheduler.py）。

為什麼單隊列：每個賬號只有一個 CloakBrowser persistent profile，不能被兩個任務同時打開。
所有種草/養號 slot 排進一條隊列，由**單一執行線程**串行執行 → 永不並發搶瀏覽器，
且所有瀏覽器操作都在同一線程（順帶免疫 Playwright sync 跨線程問題）。

運營視角：用戶只設「每日數量 daily_count + 活躍時段 windows」，系統把任務分散到時段裡
（隨機抖動、像真人），生成當天 (時刻,賬號) 計劃並持久化 daily_plan，到點順序執行。

⚠️ app 需保持運行，執行線程才會按時觸發。
"""

from __future__ import annotations

import datetime
import json
import logging
import random
import threading
import time

from app import accounts as acc
from app import db, tasks
from app.config import CAMPAIGN_PROFILES_DIR, load_settings
from campaigns.seed import DEFAULT_PROFILE
from engine import launcher

logger = logging.getLogger(__name__)

_thread: threading.Thread | None = None
_stop = threading.Event()
TICK_SEC = 20
GRACE_MIN = 20       # 錯過 slot 的補跑寬限（仍在窗口外但剛過不久也補）
MIN_GAP_MIN = 6      # 兩次自動任務之間的最小間隔（防補跑連發；手動「立即運行」除外）
MAX_SLOT_SEC = 420   # 單個 slot 最長執行時間，超時則放棄並強制清理（防卡死凍結調度）
DEFAULT_DAILY = {"seed": 2, "nurture": 3}

_last_exec_finish: datetime.datetime | None = None  # 上次任務執行完的時刻
# slot 在獨立工作線程執行，_loop 線程只負責生成計劃+派發+看門狗（卡死不凍結調度）
_worker: threading.Thread | None = None
_worker_meta: dict | None = None   # {slot_id, account, start}


# ---------------------------------------------------------------------------
# 時段 / 時間工具
# ---------------------------------------------------------------------------
def _today() -> str:
    return datetime.date.today().isoformat()


def _now() -> datetime.datetime:
    return datetime.datetime.now()


def _hm_to_min(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def _in_window(windows: list, dt: datetime.datetime) -> bool:
    if not windows:
        return True
    wd, cur = dt.weekday(), dt.hour * 60 + dt.minute
    for w in windows:
        days = w.get("days")
        if days and wd not in days:
            continue
        if _hm_to_min(w.get("start", "00:00")) <= cur < _hm_to_min(w.get("end", "23:59")):
            return True
    return False


def _today_window_ranges(windows: list, weekday: int) -> list[tuple[int, int]]:
    """今天（按 weekday）適用的窗口，返回 [(起分, 止分)] 分鐘區間。"""
    ranges = []
    for w in windows:
        days = w.get("days")
        if days and weekday not in days:
            continue
        ranges.append((_hm_to_min(w.get("start", "00:00")), _hm_to_min(w.get("end", "23:59"))))
    return sorted(ranges)


def _distribute(n: int, ranges: list[tuple[int, int]], jitter: int,
                rng: random.Random) -> list[int]:
    """把 n 個點均勻分散到 ranges（總時長）內，每點 ±jitter 抖動，clamp 回區間並排序。"""
    if n <= 0 or not ranges:
        return []
    total = sum(e - s for s, e in ranges)
    if total <= 0:
        return [ranges[0][0]] * n
    picks = []
    for i in range(n):
        # 第 i 個點落在總時長的 (i+0.5)/n 處，再 ±jitter
        target = total * (i + 0.5) / n + rng.uniform(-jitter, jitter)
        target = max(0, min(total - 0.01, target))
        # 把線性位置映射回具體窗口
        acc_len = 0
        for s, e in ranges:
            seg = e - s
            if target < acc_len + seg:
                picks.append(int(s + (target - acc_len)))
                break
            acc_len += seg
        else:
            picks.append(ranges[-1][1] - 1)
    return sorted(picks)


def _resolve_profile(name: str):
    if name:
        p = CAMPAIGN_PROFILES_DIR / name
        if p.exists():
            return p
    default_name = load_settings().get("default_profile") or ""
    if default_name:
        p = CAMPAIGN_PROFILES_DIR / default_name
        if p.exists():
            return p
    return DEFAULT_PROFILE


# ---------------------------------------------------------------------------
# 計劃生成
# ---------------------------------------------------------------------------
def _mk_slot(project: dict, date: str, account: str, minute: int, cfg: dict) -> dict:
    minute = max(0, min(24 * 60 - 1, int(minute)))
    h, m = divmod(minute, 60)
    return {
        "date": date, "project_id": project["id"], "type": project["type"],
        "account": account, "scheduled_at": f"{date}T{h:02d}:{m:02d}:00", "config": cfg,
    }


def generate_today_plan(project: dict, date: str | None = None) -> int:
    """為某項目生成當天計劃（已存在則不重複）。返回生成的 slot 數。"""
    date = date or _today()
    if db.has_plan_for(project["id"], date):
        return 0
    sch = project.get("schedule") or {}
    cfg = project.get("config") or {}
    accounts = cfg.get("accounts") or []
    daily = int(sch.get("daily_count") or DEFAULT_DAILY.get(project["type"], 2))
    jitter = int(sch.get("jitter_min", 15) or 15)
    if not accounts or daily <= 0:
        return 0

    weekday = datetime.date.fromisoformat(date).weekday()
    ranges = _today_window_ranges(sch.get("windows") or [], weekday)
    # ★ 只往「現在之後」排：裁掉已過去的時段，避免中途啟用時過點 slot 擠在一起補跑。
    #   （計劃在時段開始前生成時 now 很早，不影響；中途生成則分散到剩餘時段。）
    if date == _today():
        now_min = _now().hour * 60 + _now().minute + 1
        ranges = [(max(s, now_min), e) for s, e in ranges if e > now_min]
    if not ranges:
        return 0  # 今天無剩餘適用窗口

    rng = random.Random(f"{date}-{project['id']}")
    slots = []
    if project["type"] == "seed":
        for i, minute in enumerate(_distribute(daily, ranges, jitter, rng)):
            slots.append(_mk_slot(project, date, accounts[i % len(accounts)], minute, cfg))
    else:  # nurture：daily = 輪數；每輪所有賬號各跑一次，輪內錯開 3-8 分鐘
        for anchor in _distribute(daily, ranges, jitter, rng):
            off = 0
            for a in accounts:
                slots.append(_mk_slot(project, date, a, anchor + off, cfg))
                off += rng.randint(3, 8)

    db.create_plan_slots(slots)
    logger.info("項目 #%s「%s」生成今日 %d 個 slot", project["id"], project["name"], len(slots))
    return len(slots)


def ensure_plans() -> None:
    date = _today()
    for p in db.list_projects():
        if p.get("enabled") and not db.has_plan_for(p["id"], date):
            generate_today_plan(p, date)


def regenerate_project(project_id: int) -> int:
    """編輯配置/啟用後重算當天計劃。

    僅當今天**還沒有任何 slot 執行過**時才清空重排；若今天已有執行記錄，
    配置改動次日生效（避免打亂已進行的當天節奏 / 破壞去重）。
    """
    date = _today()
    plan = [s for s in db.list_plan(date) if s["project_id"] == project_id]
    if any(s["status"] in ("running", "completed", "failed") for s in plan):
        logger.info("項目 #%s 今日已有執行記錄，配置改動明日生效", project_id)
        return 0
    db.clear_project_plan(project_id, date, only_pending=False)
    p = db.get_project(project_id)
    if p and p.get("enabled"):
        return generate_today_plan(p, date)
    return 0


# ---------------------------------------------------------------------------
# 執行
# ---------------------------------------------------------------------------
def run_slot(slot: dict) -> None:
    """同步執行一個 slot（在執行線程內）。"""
    pid, date = slot["project_id"], slot["date"]
    cfg = slot["config"] or {}
    account = slot["account"]
    settings = load_settings()
    a = acc.get_account(account)
    proxy = (a or {}).get("proxy") or None

    info = tasks.register(slot["type"], account, project_id=pid)
    db.update_slot(slot["id"], status="running", task_id=info.task_id)
    db_run_id = db.create_task_run(slot["type"], account, json.dumps(cfg, ensure_ascii=False))

    def log(msg: str) -> None:
        info.progress.append(msg)
        logger.info("[slot %s/%s] %s", slot["id"], account, msg)

    try:
        if slot["type"] == "seed":
            from campaigns.seed import seed_one_slot
            cache = db.get_seed_cache(pid, date)
            result, cache = seed_one_slot(
                account=account, proxy=proxy, query=cfg.get("query", ""),
                profile_path=_resolve_profile(cfg.get("profile", "")),
                settings={**settings, "headless": cfg.get("headless", True)},
                cached=cache, dry_run=cfg.get("dry_run", True),
                limit=int(cfg.get("limit", 15)),
                cross_account_dedup=cfg.get("cross_account_dedup", True),
                db_run_id=db_run_id, log=log,
            )
            db.save_seed_cache(pid, date, cache)
        else:
            from campaigns.nurture import nurture_one
            result = nurture_one(
                account=account, proxy=proxy, settings=settings,
                scroll_rounds=int(cfg.get("scroll_rounds", 5)),
                like_count=int(cfg.get("like_count", 5)),
                comment_count=int(cfg.get("comment_count", 1)),
                do_like=bool(cfg.get("do_like", True)),
                do_comment=bool(cfg.get("do_comment", False)),
                headless=bool(cfg.get("headless", True)), log=log,
            )
        info.result = result
        info.status = "completed"
        db.update_slot(slot["id"], status="completed", result=result)
    except Exception as e:  # noqa: BLE001
        info.status = "failed"
        info.error = str(e)
        log(f"失敗：{e}")
        logger.exception("slot 執行失敗")
        db.update_slot(slot["id"], status="failed", result={"error": str(e)})
    finally:
        global _last_exec_finish
        _last_exec_finish = _now()  # 記錄執行完時刻，供最小間隔閘使用
        if pid:
            db.touch_project_run(pid)
        db.update_task_run(
            db_run_id, info.status,
            json.dumps({"progress": info.progress, "result": info.result}, ensure_ascii=False),
        )


def _pick_runnable_slot():
    """當前可執行的 slot：到點、pending、賬號未被佔用；窗口已過則順手標 skipped。

    最小間隔：距上次任務執行完不足 MIN_GAP_MIN 分鐘時，自動 slot 先不跑（防補跑連發）；
    手動「立即運行」（config._manual）不受此限。
    """
    now = _now()
    now_iso = now.isoformat(timespec="seconds")
    gap_ok = (_last_exec_finish is None
              or (now - _last_exec_finish).total_seconds() >= MIN_GAP_MIN * 60)
    for slot in db.list_pending_slots(_today()):
        if slot["scheduled_at"] > now_iso:
            break  # 已按時間排序，後面的都還沒到點
        proj = db.get_project(slot["project_id"])
        if proj is None:
            # 項目已刪 → 孤兒 slot，標 skipped
            db.update_slot(slot["id"], status="skipped", result={"reason": "項目已刪除"})
            continue
        windows = proj.get("schedule", {}).get("windows") or []
        late_min = (now - datetime.datetime.fromisoformat(slot["scheduled_at"])).total_seconds() / 60
        if not _in_window(windows, now) and late_min > GRACE_MIN:
            db.update_slot(slot["id"], status="skipped", result={"reason": "窗口已過"})
            continue
        if launcher.is_running(slot["account"]):
            continue  # 該號忙（如登錄中）→ 跳過本輪，下輪再試
        manual = bool((slot.get("config") or {}).get("_manual"))
        if not manual and not gap_ok:
            continue  # 自動任務距上次不足最小間隔 → 跳過（讓任務間有間隔）；手動不受限
        return slot
    return None


def _abandon_worker() -> None:
    """slot 執行超時：標記失敗、強制清理該賬號瀏覽器，放棄卡住的工作線程。"""
    global _worker, _worker_meta
    meta = _worker_meta or {}
    sid, name = meta.get("slot_id"), meta.get("account", "")
    logger.error("slot %s（%s）執行超時 %ds，放棄並強制清理", sid, name, MAX_SLOT_SEC)
    if sid:
        db.update_slot(sid, status="failed", result={"error": f"執行超時 {MAX_SLOT_SEC}s，已放棄"})
    try:
        import app.ssproxy as _ss
        _ss.stop(name)
    except Exception:  # noqa: BLE001
        pass
    try:
        launcher.force_kill(name)   # 殺掉卡住的瀏覽器，釋放 profile
    except Exception:  # noqa: BLE001
        pass
    _worker = None
    _worker_meta = None


def _loop() -> None:
    global _worker, _worker_meta
    logger.info("隊列執行器啟動（每 %ds 檢查；slot 獨立線程 + 看門狗 %ds）", TICK_SEC, MAX_SLOT_SEC)
    while not _stop.wait(TICK_SEC):
        try:
            ensure_plans()  # 永遠先生成/補當天計劃（不受 slot 執行卡頓影響）

            # 有 slot 在執行：檢查是否超時，否則本輪不派新的（串行，共享瀏覽器）
            if _worker is not None and _worker.is_alive():
                if time.monotonic() - _worker_meta["start"] > MAX_SLOT_SEC:
                    _abandon_worker()
                continue
            _worker = None
            _worker_meta = None

            slot = _pick_runnable_slot()
            if slot:
                db.update_slot(slot["id"], status="running")  # 先佔位，避免下輪重複挑中
                _worker_meta = {"slot_id": slot["id"], "account": slot["account"],
                                "start": time.monotonic()}
                _worker = threading.Thread(target=run_slot, args=(slot,), daemon=True)
                _worker.start()
        except Exception:  # noqa: BLE001
            logger.exception("隊列循環異常（繼續）")


def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    # 開機自愈：把上次進程遺留在 running 的 slot 標記失敗（重啟後無存活 worker，全是孤兒），
    # 否則它們會在儀表盤上永遠轉圈、看著像卡死。
    try:
        n = db.fail_stale_running(None, "服務重啟中斷，已自動標記失敗")
        if n:
            logger.warning("開機清理 %d 個重啟遺留的 running slot", n)
    except Exception:  # noqa: BLE001
        logger.exception("開機清理殘留 running slot 失敗")
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="queue")
    _thread.start()


def stop() -> None:
    _stop.set()


# ---------------------------------------------------------------------------
# 手動立即運行
# ---------------------------------------------------------------------------
def enqueue_now(project: dict) -> dict:
    """插入「現在」的 slot，由執行線程下一輪串行執行。"""
    date = _today()
    cfg = project.get("config") or {}
    accounts = cfg.get("accounts") or []
    if not accounts:
        return {"enqueued": 0, "message": "項目未選賬號"}
    now_min = _now().hour * 60 + _now().minute
    cfg_manual = {**cfg, "_manual": True}  # 手動 slot 不受最小間隔閘限制，立即執行
    slots = []
    if project["type"] == "seed":
        # 輪換：用當天已排 slot 數決定下一個賬號
        done = len([s for s in db.list_plan(date) if s["project_id"] == project["id"]])
        slots.append(_mk_slot(project, date, accounts[done % len(accounts)], now_min, cfg_manual))
    else:
        off = 0
        for a in accounts:
            slots.append(_mk_slot(project, date, a, now_min + off, cfg_manual))
            off += 1
    db.create_plan_slots(slots)
    logger.info("項目 #%s 手動入隊 %d 個 slot", project["id"], len(slots))
    return {"enqueued": len(slots)}
