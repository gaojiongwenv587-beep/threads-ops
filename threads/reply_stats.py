"""抓取某賬號自己發的評論(Replies tab)及每條評論的四項互動數據 + 絕對時間。

供「評論表現分析」報告用。要點:
- **必須用登錄態抓**(調用方用 launcher.launch_account 傳入已登錄的 page):匿名有登錄牆,
  只放出頭幾條就不再懶加載;登錄後可無限滾動、看到完整歷史。
- **DOM 累積識別**:Threads replies 頁是虛擬列表(同時只渲染幾條)且滾動不新增 JSON script,
  故按 DOM 動作欄逐輪抓、按 post code 去重累積(不依賴 JSON)。
- 四項(Like/Comment/Repost/Share)語言無關(aria-label 為主、順序兜底),無數字 = 0。
- 絕對時間用 DOM `<time datetime>`(ISO),用於範圍過濾與滾動停止。
- 滾動到早於 `since_ts` 就停;`scroll_max`/`stall_max`/`hard_cap` 三重兜底防失控。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
from dataclasses import dataclass

from engine.browser import Page

from .human import sleep_random
from .profile import dismiss_login_modal
from .urls import replies_url

logger = logging.getLogger(__name__)


@dataclass
class ReplyStat:
    code: str
    url: str
    author: str
    content: str
    like: int
    comment: int
    repost: int
    share: int
    taken_at: int   # unix 秒;0 = 未知


def _norm(u: str) -> str:
    return (u or "").lstrip("@").strip().lower()


def _parse_count(s) -> int:
    """'1.2K'->1200, '1,234'->1234, '168'->168, '1.2万'->12000, ''/None->0。"""
    if s is None:
        return 0
    t = str(s).strip().replace(",", "").replace(" ", "")
    if not t:
        return 0
    m = re.match(r"^([\d.]+)\s*([KkMmBb万萬]?)", t)
    if not m:
        return 0
    try:
        num = float(m.group(1))
    except ValueError:
        return 0
    mult = {"k": 1e3, "m": 1e6, "b": 1e9, "万": 1e4, "萬": 1e4}.get(m.group(2).lower(), 1)
    return int(num * mult)


def _iso_to_ts(iso: str) -> int:
    if not iso:
        return 0
    try:
        return int(_dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())
    except Exception:  # noqa: BLE001
        return 0


# 逐容器提取:作者/code/url/正文/時間/四項(語言無關)
_DOM_JS = r"""
(() => {
    const out = [];
    const numRe = /^[\d.,]+\s*[KkMmBb万萬]?$/;
    function countInButton(btn) {
        if (!btn) return null;
        for (const el of btn.querySelectorAll('span,div')) {
            const t = (el.textContent || '').trim();
            if (numRe.test(t)) return t;
        }
        return null;
    }
    for (const c of document.querySelectorAll('div[data-pressable-container="true"]')) {
        try {
            const postLink = c.querySelector('a[href*="/post/"]');
            const href = postLink ? postLink.getAttribute('href') : '';
            if (!href) continue;
            const m = href.match(/\/@([^/]+)\/post\/([^/?#]+)/);
            if (!m) continue;
            const author = m[1], code = m[2];
            if (!code) continue;
            const timeEl = c.querySelector('time[datetime]');
            const datetime = timeEl ? timeEl.getAttribute('datetime') : '';
            const authorLink = c.querySelector('a[href^="/@"]');

            // 正文:span[dir=auto],排除作者鏈接內/時間內/按鈕內
            const spans = c.querySelectorAll('span[dir="auto"]');
            const parts = [];
            for (const s of spans) {
                if (authorLink && authorLink.contains(s)) continue;
                if (timeEl && timeEl.contains(s)) continue;
                if (s.closest('[role="button"]')) continue;
                const t = (s.textContent || '').trim();
                if (t) parts.push(t);
            }
            const content = parts.join('\n');

            // 多語言 aria-label → 動作鍵(中/繁/英/韓);非動作(關注/更多)返回 null
            function keyOf(lab) {
                lab = (lab || '').toLowerCase().trim();
                if (['like', 'unlike', '赞', '讚', '喜欢', '喜歡', '좋아요'].includes(lab)) return 'like';
                if (['comment', 'reply', '回复', '回覆', '留言', '댓글'].includes(lab)) return 'comment';
                if (['repost', 'unrepost', 'undo repost', '转发', '轉發', '轉貼', '리포스트'].includes(lab)) return 'repost';
                if (['share', '分享', '공유'].includes(lab)) return 'share';
                return null;
            }
            const counts = { like: null, comment: null, repost: null, share: null };
            let matched = 0;
            for (const svg of c.querySelectorAll('svg[aria-label]')) {
                const key = keyOf(svg.getAttribute('aria-label'));
                if (!key || counts[key] !== null) continue;
                counts[key] = countInButton(svg.closest('[role="button"]'));
                matched++;
            }
            if (matched < 3) {   // 未知語言 → 取動作欄「最後 4 個」按鈕(關注/更多在前,動作欄在末)
                const seen = new Set(), btns = [];
                for (const svg of c.querySelectorAll('svg[aria-label]')) {
                    const btn = svg.closest('[role="button"]');
                    if (btn && !seen.has(btn)) { seen.add(btn); btns.push(btn); }
                }
                const tail = btns.slice(-4);
                const order = ['like', 'comment', 'repost', 'share'];
                for (let i = 0; i < order.length && i < tail.length; i++) {
                    if (counts[order[i]] === null) counts[order[i]] = countInButton(tail[i]);
                }
            }
            out.push({
                author, code, content, datetime,
                url: 'https://www.threads.com' + href.split('?')[0],
                like: counts.like, comment: counts.comment,
                repost: counts.repost, share: counts.share,
            });
        } catch (e) {}
    }
    return JSON.stringify(out);
})()
"""


def scrape_reply_stats(
    page: Page,
    username: str,
    since_ts: int,
    *,
    scroll_max: int = 400,
    stall_max: int = 6,
    hard_cap: int = 3000,
    log=None,
) -> tuple[list[ReplyStat], bool]:
    """用**已登錄**的 page 抓 @username 自己的評論,回溯到 since_ts(unix 秒)。

    返回 (範圍內評論列表[新→舊], complete)。complete=False 表示未確認翻到 since 邊界(可能未抓全)。

    ⚠️ page 必須來自 launcher.launch_account(已登錄賬號),否則匿名登錄牆只能抓到頭幾條。
    """
    log = log or (lambda _m: None)
    target = _norm(username)

    page.navigate(replies_url(username))
    page.wait_for_load(timeout=20)
    sleep_random(1500, 2500)
    dismiss_login_modal(page)

    agg: dict[str, dict] = {}    # code -> 最新一次看到的 DOM 記錄(本人評論)
    stall = 0
    reached_boundary = False     # 是否確實翻過 since_ts(見到足夠多的舊評論)
    OLD_MARGIN = 8               # 見到 ≥8 條早於 since 才算真翻過邊界(防單條走位旧評論誤停)
    # ⚠️ Threads replies 是虛擬列表(只渲染視口附近幾條),一次滑到底會讓中間評論
    # 渲染完又被移除、從未被快照到 → 嚴重漏抓。對策:小步滾 + 每步等內容真渲染出來再滾,
    # 相鄰快照重疊,不跳過任何一條;只在"確實翻過上周界線"或"真到底"時才停。
    for i in range(scroll_max):
        try:
            items = json.loads(page.evaluate(_DOM_JS) or "[]")
        except Exception:  # noqa: BLE001
            items = []
        before = len(agg)
        for it in items:
            if _norm(it.get("author", "")) != target:
                continue   # 只要本人的評論(排除上方原貼容器)
            code = it.get("code")
            if code:
                agg[code] = it   # 覆蓋為最新一次讀數
        new = len(agg) - before

        # 統計已抓到、早於 since_ts 的條數(replies 倒序,見到足夠多舊的才算翻過邊界)
        old_count = sum(1 for v in agg.values()
                        if 0 < _iso_to_ts(v.get("datetime", "")) < since_ts)
        if i % 10 == 0 or new:
            log(f"@{username} 第 {i + 1} 輪：累計 {len(agg)} 條(+{new}，過界舊評論 {old_count})")

        if old_count >= OLD_MARGIN:
            reached_boundary = True
            break
        if len(agg) >= hard_cap:
            log(f"@{username} 達硬上限 {hard_cap} 條,停止")
            break

        # 小步滾 + 等內容渲染:滾 0.5 屏,然後輪詢直到高度變化/新容器出現(最多 ~2s)
        h_before = page.evaluate("document.body.scrollHeight")
        at_bottom = bool(page.evaluate(
            "(window.scrollY + window.innerHeight) >= (document.body.scrollHeight - 150)"))
        page.evaluate("window.scrollBy(0, Math.round(window.innerHeight * 0.5))")
        grew = False
        for _ in range(5):
            sleep_random(300, 480)
            if page.evaluate("document.body.scrollHeight") > h_before:
                grew = True
                break
        # 只有"確實在底部 + 高度不再長 + 本輪無新增"才累計 stall(中途絕不誤停)
        if at_bottom and not grew and new == 0:
            stall += 1
            if stall >= stall_max:
                break
        else:
            stall = 0
        if i % 5 == 0:
            dismiss_login_modal(page)

    # 完整性:翻過邊界 = 抓全;否則(靠 stall 到底停的)要看是不是真到底
    complete = reached_boundary or (stall >= stall_max)
    if not reached_boundary and stall < stall_max:
        log(f"@{username} ⚠️ 未確認翻到 since 邊界(可能未抓全)")

    out: list[ReplyStat] = []
    no_ts = 0
    for code, v in agg.items():
        ts = _iso_to_ts(v.get("datetime", ""))
        if not ts:
            no_ts += 1
            continue
        if ts < since_ts:
            continue
        out.append(ReplyStat(
            code=code, url=v.get("url", ""), author=target, content=v.get("content", ""),
            like=_parse_count(v.get("like")), comment=_parse_count(v.get("comment")),
            repost=_parse_count(v.get("repost")), share=_parse_count(v.get("share")),
            taken_at=ts,
        ))
    if no_ts:
        log(f"@{username} 有 {no_ts} 條無法確定時間,已忽略")
    out.sort(key=lambda s: s.taken_at, reverse=True)
    flag = "" if complete else "（⚠️ 可能未抓全）"
    log(f"@{username} 完成：範圍內 {len(out)} 條評論{flag}")
    return out, complete
