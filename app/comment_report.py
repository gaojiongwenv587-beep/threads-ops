"""評論表現分析(周會復盤版):抓賬號庫每個賬號自己發的評論,聚合成團隊看板 +
AI 復盤(誰最優/誰待改進/怎麼改)+ 每賬號一對一明細,生成一份 docx。

- 抓取用已登錄的「抓取會話」賬號(reader),繞過匿名登錄牆;完整性有標記(complete)。
- 範圍二選一:week(週一00:00→現在)/ month(1號00:00→現在)。
- 「誰優秀/差在哪/怎麼改」由 Claude 依數據+樣本評論自動生成(app 已配 AI)。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import threading
from dataclasses import dataclass, field

from app import db, llm, tasks
from app.config import load_settings, save_settings
from threads.reply_stats import ReplyStat, scrape_reply_stats

logger = logging.getLogger(__name__)

# 綜合互動分權重(透明可調):轉發/分享價值高於點讚
W_LIKE, W_COMMENT, W_REPOST, W_SHARE = 1, 2, 4, 4


def score(s: ReplyStat) -> int:
    return s.like * W_LIKE + s.comment * W_COMMENT + s.repost * W_REPOST + s.share * W_SHARE


@dataclass
class AccountAgg:
    username: str
    reply_count: int
    like: int
    comment: int
    repost: int
    share: int
    total_score: int
    avg_score: float           # 每條均分(質)
    avg_share: float           # 每條均分享
    daily: list                # [(MM-DD, count), ...] 週一→今天
    earliest: str              # 最早抓到(MM-DD)
    latest: str
    complete: bool             # 是否確認抓全(翻到 since 邊界)
    top5: list = field(default_factory=list)   # 該賬號自己的高分評論


def _range_start(range_key: str):
    now = _dt.datetime.now()
    if range_key == "month":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        start = (now - _dt.timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
    return now, start


def build_view(stats_by_user: dict[str, list[ReplyStat]],
               complete_by_user: dict[str, bool],
               start_dt: _dt.datetime, now_dt: _dt.datetime) -> dict:
    start_ts = int(start_dt.timestamp())
    # 範圍內的日期序列
    days = []
    d = start_dt.date()
    while d <= now_dt.date():
        days.append(d)
        d += _dt.timedelta(days=1)

    accounts: list[AccountAgg] = []
    all_pairs: list[tuple[str, ReplyStat]] = []
    for user, stats in stats_by_user.items():
        rs = [s for s in stats if s.taken_at >= start_ts]
        n = len(rs)
        tot = sum(score(s) for s in rs)
        daily_map: dict = {}
        for s in rs:
            dd = _dt.datetime.fromtimestamp(s.taken_at).date()
            daily_map[dd] = daily_map.get(dd, 0) + 1
        earliest = min((s.taken_at for s in rs), default=0)
        latest = max((s.taken_at for s in rs), default=0)
        accounts.append(AccountAgg(
            username=user, reply_count=n,
            like=sum(s.like for s in rs), comment=sum(s.comment for s in rs),
            repost=sum(s.repost for s in rs), share=sum(s.share for s in rs),
            total_score=tot,
            avg_score=(tot / n if n else 0.0),
            avg_share=(sum(s.share for s in rs) / n if n else 0.0),
            daily=[(dd.strftime("%m-%d"), daily_map.get(dd, 0)) for dd in days],
            earliest=_dt.datetime.fromtimestamp(earliest).strftime("%m-%d") if earliest else "-",
            latest=_dt.datetime.fromtimestamp(latest).strftime("%m-%d") if latest else "-",
            complete=complete_by_user.get(user, True),
            top5=sorted(rs, key=score, reverse=True)[:5],
        ))
        all_pairs.extend((user, s) for s in rs)

    accounts.sort(key=lambda a: a.total_score, reverse=True)
    top_comments = sorted(all_pairs, key=lambda p: score(p[1]), reverse=True)[:10]
    totals = {k: sum(getattr(a, k) for a in accounts)
              for k in ("reply_count", "like", "comment", "repost", "share", "total_score")}
    return {"accounts": accounts, "top_comments": top_comments, "totals": totals,
            "days": [dd.strftime("%m-%d") for dd in days]}


def _ai_analysis(view: dict, settings: dict, range_label: str, log) -> dict | None:
    """喂數據+樣本給 Claude,產出周會復盤(誰優秀/待改進/怎麼改)。失敗返回 None。"""
    if not llm.has_credential(settings):
        log("未配置 AI 憑證,跳過 AI 分析")
        return None
    accts = view["accounts"]
    if not accts:
        return None
    lines = []
    for a in accts:
        samples = " / ".join((s.content or "").replace("\n", " ")[:40] for s in a.top5[:2])
        lines.append(
            f"@{a.username}: 评论{a.reply_count}条, 综合分{a.total_score}, 每条均分{a.avg_score:.0f}, "
            f"赞{a.like} 评{a.comment} 转{a.repost} 享{a.share}, 每条均分享{a.avg_share:.1f}"
            f"{'（数据可能未抓全）' if not a.complete else ''}; 高分样本: {samples}")
    data = "\n".join(lines)
    prompt = (
        f"以下是本运营小组各账号在【{range_label}】发出的评论运营数据"
        "（综合分=赞×1+评论×2+转发×4+分享×4；'评论'指该条评论收到的回复数）。\n"
        "你是运营主管,为周会复盘输出分析。**只输出 JSON**(不要解释、不要代码块),结构:\n"
        '{"team_summary":"团队整体表现一段话(80字内)",'
        '"star":{"account":"handle","reason":"最优账号强在哪:结合具体数据+话术特点,60字内"},'
        '"weak":{"account":"handle","reason":"垫底账号差在哪,50字内","suggestions":["可执行建议1","建议2"]},'
        '"per_account":{"handle":"一句话诊断+一条改进方向(40字内)"}}\n'
        "要求:简体中文;结论要具体(引用数据或话术特点),不要空话套话;"
        "star/weak 各选一个;per_account 必须覆盖上面每一个账号。\n\n"
        f"【数据】\n{data}")
    try:
        client = llm.build_client(settings)
        resp = client.messages.create(
            model=(settings.get("model") or "claude-sonnet-4-6").strip(),
            max_tokens=2500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(getattr(b, "text", "") for b in resp.content
                       if getattr(b, "type", None) == "text").strip()
        text = re.sub(r"^```\w*\s*|\s*```$", "", text.strip()).strip()
        return json.loads(text)
    except Exception as e:  # noqa: BLE001
        log(f"AI 分析生成失败（不影响报告其余部分）：{str(e)[:120]}")
        return None


def start_report_task(account_ids: list[int] | None = None,
                      range_key: str = "week", reader: str = "") -> str:
    range_key = "month" if range_key == "month" else "week"
    reader = (reader or "").strip() or load_settings().get("report_reader_account", "")
    info = tasks.register("comment_report", account=reader)

    def log(msg: str) -> None:
        logger.info("[report:%s] %s", info.task_id, msg)
        info.progress.append(msg)

    def worker() -> None:
        from engine import launcher
        try:
            settings = load_settings()
            if not reader:
                info.status, info.error = "failed", "未選擇抓取賬號(需一個已登錄運營賬號作抓取會話)"
                log(info.error)
                return
            save_settings({"report_reader_account": reader})

            accts = db.list_report_accounts(only_enabled=True)
            if account_ids:
                ids = set(account_ids)
                accts = [a for a in accts if a["id"] in ids]
            if not accts:
                info.status, info.error = "failed", "賬號庫為空或未選啟用賬號"
                log(info.error)
                return

            now, start = _range_start(range_key)
            since_ts = int(start.timestamp())
            label = "本週" if range_key == "week" else "本月"
            log(f"範圍:{label}（{start:%Y-%m-%d} 00:00 → 現在）；抓取會話 @{reader}；共 {len(accts)} 個賬號")

            stats_by_user: dict[str, list[ReplyStat]] = {}
            complete_by_user: dict[str, bool] = {}
            try:
                ctx = launcher.launch_account(reader, headless=True)
            except Exception as e:  # noqa: BLE001
                info.status, info.error = "failed", f"抓取賬號 @{reader} 啟動失敗:{e}"
                log(info.error)
                return
            try:
                page = ctx.new_page()
                for idx, a in enumerate(accts, 1):
                    u = a["username"]
                    log(f"抓取 @{u}（{idx}/{len(accts)}）…")
                    try:
                        stats, complete = scrape_reply_stats(page, u, since_ts, log=log)
                        stats_by_user[u], complete_by_user[u] = stats, complete
                    except Exception as e:  # noqa: BLE001
                        log(f"@{u} 抓取失敗:{str(e)[:120]}")
                        stats_by_user[u], complete_by_user[u] = [], False
            finally:
                ctx.close()

            view = build_view(stats_by_user, complete_by_user, start, now)
            log("生成 AI 復盤分析…")
            ai = _ai_analysis(view, settings, label, log)

            log("生成 docx…")
            from app.docx_report import generate_docx
            meta = {
                "generated_at": now.strftime("%Y-%m-%d %H:%M"),
                "account_n": len(accts),
                "reader": reader,
                "weights": (W_LIKE, W_COMMENT, W_REPOST, W_SHARE),
                "range_label": f"{label}（{start:%m-%d} 00:00 → {now:%m-%d %H:%M}）",
                "range_key": range_key,
            }
            path = generate_docx(view, ai, meta)

            run_id = db.create_report_run(path.name, [a["username"] for a in accts])
            db.finish_report_run(run_id, "completed",
                                 {"filename": path.name, "accounts": len(accts), "range": range_key})
            info.result = {"filename": path.name}
            info.status = "completed"
            log(f"完成：{path.name}")
        except Exception as e:  # noqa: BLE001
            info.status, info.error = "failed", str(e)
            log(f"失敗：{e}")
            logger.exception("評論分析報告任務失敗")

    threading.Thread(target=worker, daemon=True).start()
    return info.task_id
