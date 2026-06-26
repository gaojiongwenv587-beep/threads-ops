"""養號流程（自包含）：瀏覽 → 點讚 → 評論。

移植自老項目 nurture_v2.py，改動：
- 瀏覽器走 engine.launcher（CloakBrowser）而非 CDP Browser。
- 打字用適配層 input_content_editable（老項目用 CDP Input.dispatchKeyEvent）。
- 去掉 cron 用的 50 分鐘錯峰 + 活躍時段限制（UI 按需觸發，順序執行）。
- Claude 評論生成走用戶 settings（api_base_url / model）。
"""

from __future__ import annotations

import json
import logging
import random
import time
from typing import Callable

from threads.human import sleep_random
from threads.login import ensure_logged_in
from threads.urls import HOME_URL
from threads.wheel_scroll import scroll_feed_human

logger = logging.getLogger(__name__)

LogFn = Callable[[str], None]


def _noop(_: str) -> None:
    pass


# ========== 瀏覽 ==========


def browse_feed(page, scroll_rounds: int, log: LogFn) -> list[dict]:
    log("瀏覽：導航首頁")
    page.navigate(HOME_URL)
    page.wait_for_load(timeout=20)
    time.sleep(random.uniform(1.0, 3.0))

    viewport_h = page.get_viewport_height()
    posts_seen: list[dict] = []
    seen_urls: set[str] = set()

    for round_i in range(scroll_rounds):
        scroll_feed_human(page, viewport_height=viewport_h, total_px=random.randint(400, 700))
        raw = page.evaluate(
            """
            (() => {
                const results = [];
                const containers = document.querySelectorAll('div[data-pressable-container="true"]');
                for (const c of containers) {
                    const postLink = c.querySelector('a[href*="/post/"]');
                    const href = postLink?.getAttribute('href') || '';
                    const url = href ? 'https://www.threads.com' + href : '';
                    const spans = c.querySelectorAll('span[dir="auto"]');
                    const content = Array.from(spans).map(s => s.textContent?.trim())
                        .filter(Boolean).join(' ');
                    if (url) results.push({url, content: content.slice(0, 100)});
                }
                return JSON.stringify(results);
            })()
            """
        )
        if raw:
            try:
                for item in json.loads(raw):
                    u = item.get("url", "")
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        posts_seen.append(item)
            except Exception:
                pass
        log(f"瀏覽 {round_i + 1}/{scroll_rounds} 輪，已見 {len(posts_seen)} 帖")

    time.sleep(random.uniform(2.0, 5.0))
    return posts_seen


# ========== 點讚 ==========


def like_posts(page, posts: list[dict], like_count: int, log: LogFn) -> int:
    if not posts:
        return 0
    sample = random.sample(posts, min(like_count, len(posts)))
    liked = 0
    viewport_h = page.get_viewport_height()
    for _post in sample:
        scroll_feed_human(page, viewport_height=viewport_h, total_px=random.randint(200, 400))
        time.sleep(random.uniform(0.5, 1.5))
        if _try_like_visible(page):
            liked += 1
            log(f"點讚 {liked}/{len(sample)}")
        sleep_random(4000, 12000)
    return liked


def _try_like_visible(page) -> bool:
    coords = page.evaluate(
        """
        (() => {
            const svgs = document.querySelectorAll('svg[aria-label="赞"], svg[aria-label="Like"]');
            for (const svg of svgs) {
                const btn = svg.closest('[role="button"]') || svg.parentElement;
                if (!btn) continue;
                const rect = btn.getBoundingClientRect();
                if (rect.top >= 0 && rect.bottom <= window.innerHeight && rect.width > 0) {
                    btn.scrollIntoView({block: 'center'});
                    const r2 = btn.getBoundingClientRect();
                    return {x: r2.left + r2.width / 2, y: r2.top + r2.height / 2};
                }
            }
            return null;
        })()
        """
    )
    if not coords:
        return False
    x = coords["x"] + random.uniform(-3, 3)
    y = coords["y"] + random.uniform(-3, 3)
    page.mouse_move(x, y)
    time.sleep(random.uniform(0.05, 0.12))
    page.mouse_click(x, y)
    sleep_random(500, 1000)
    return True


# ========== 評論 ==========


def _fetch_generic_replies(page, post_url: str) -> list[str]:
    from threads.feed import _parse_threads_json

    raw = page.evaluate(
        """
        (() => {
            const scripts = document.querySelectorAll('script[type="application/json"]');
            for (const s of scripts) {
                try {
                    const d = JSON.parse(s.textContent);
                    if (JSON.stringify(d).includes('thread_items')) return s.textContent;
                } catch(e) {}
            }
            return null;
        })()
        """
    )
    if not raw:
        return []
    try:
        posts = _parse_threads_json(json.loads(raw), max_posts=30)
    except Exception:
        return []
    if not posts:
        return []

    post_author = posts[0].author.username if posts else ""
    replies = [
        p.content.strip()
        for p in posts[1:]
        if 2 <= len(p.content.strip()) <= 20
        and "http" not in p.content
        and "www" not in p.content
        and "@" not in p.content
        and "#" not in p.content
        and p.author.username != post_author
    ]
    return replies


def _generate_comment(generic_replies: list[str], settings: dict, log: LogFn) -> str:
    if not generic_replies:
        log("無水評，跳過本輪評論")
        return ""
    try:
        from app.llm import build_client

        client = build_client(settings)
        samples = random.sample(generic_replies, min(5, len(generic_replies)))
        prompt = (
            f"以下是一則 Threads 帖子評論區裡，真實路人留下的短評：\n{samples}\n\n"
            "請模仿這些評論的語氣和長度，寫一條新的短評（2-15字，繁體中文，不要複製原文）。"
            "只輸出評論本身。"
        )
        msg = client.messages.create(
            model=settings.get("model") or "claude-sonnet-4-6",
            max_tokens=60,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    except Exception as e:  # noqa: BLE001
        log(f"AI 生成評論失敗：{e}，跳過")
        return ""


def comment_posts(page, posts: list[dict], comment_count: int, settings: dict, log: LogFn) -> int:
    if not posts:
        return 0
    sample = random.sample(posts, min(comment_count, len(posts)))
    commented = 0
    for post in sample:
        post_url = post.get("url", "")
        if not post_url:
            continue
        log(f"評論帖子：{post_url}")
        page.navigate(post_url)
        page.wait_for_load(timeout=15)
        sleep_random(1500, 2500)

        text = _generate_comment(_fetch_generic_replies(page, post_url), settings, log)
        if not text:
            continue
        if _type_and_submit_comment(page, text, log):
            commented += 1
            log(f"評論成功 {commented}/{len(sample)}：{text}")
        sleep_random(8000, 20000)
    return commented


def _type_and_submit_comment(page, text: str, log: LogFn) -> bool:
    """點視口內可見的回復按鈕 → 在 dialog 編輯框打字（適配層）→ 提交。"""
    btn = page.evaluate(
        """
        (() => {
            const svgs = document.querySelectorAll('svg[aria-label="回复"], svg[aria-label="Reply"]');
            for (const svg of svgs) {
                const b = svg.closest('[role="button"]') || svg.parentElement;
                if (!b) continue;
                const rect = b.getBoundingClientRect();
                if (rect.width > 0 && rect.height > 0 && rect.top >= 0 && rect.bottom <= window.innerHeight)
                    return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
            }
            return null;
        })()
        """
    )
    if not btn:
        log("未找到可見回復按鈕")
        return False
    page.mouse_move(btn["x"] + random.uniform(-3, 3), btn["y"] + random.uniform(-3, 3))
    time.sleep(random.uniform(0.05, 0.1))
    page.mouse_click(btn["x"], btn["y"])

    dialog_editor = 'div[role="dialog"] div[contenteditable="true"]'
    ready = False
    for _ in range(12):
        time.sleep(0.5)
        if page.has_element(dialog_editor):
            ready = True
            break
    if not ready:
        log("回復對話框未出現")
        return False

    # 用適配層輸入（會聚焦正確的 dialog 編輯框並校驗 activeElement，避免打錯框）
    page.input_content_editable(dialog_editor, text)
    time.sleep(random.uniform(1.0, 3.0))

    submit = page.evaluate(
        """
        (() => {
            const container = document.querySelector('div[role="dialog"]') || document;
            for (const el of container.querySelectorAll('[role="button"]')) {
                const t = (el.textContent || '').trim();
                if (t === '回复' || t === 'Reply' || t === '发布' || t === 'Post') {
                    el.scrollIntoView({block: 'center'});
                    const rect = el.getBoundingClientRect();
                    return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2};
                }
            }
            return null;
        })()
        """
    )
    if not submit:
        log("對話框內未找到提交按鈕")
        return False
    page.mouse_move(submit["x"] + random.uniform(-3, 3), submit["y"] + random.uniform(-3, 3))
    time.sleep(random.uniform(0.05, 0.1))
    page.mouse_click(submit["x"], submit["y"])
    time.sleep(10)
    return True


# ========== 編排 ==========


def nurture_one(
    *, account: str, proxy: str | None, settings: dict,
    scroll_rounds: int = 5, like_count: int = 5, comment_count: int = 1,
    do_like: bool = True, do_comment: bool = True, headless: bool = True,
    log: LogFn | None = None,
) -> dict:
    from engine import launcher

    log = log or _noop
    # 本任務在自己的線程內新建 context，用完即關（Playwright sync 不可跨線程復用）
    ctx = launcher.launch_account(account, proxy=proxy, headless=headless)
    try:
        page = ctx.new_page()
        ensure_logged_in(page)

        posts = browse_feed(page, scroll_rounds, log)
        log(f"瀏覽完成，收集 {len(posts)} 帖")

        liked = like_posts(page, posts, like_count, log) if (do_like and posts) else 0
        commented = comment_posts(page, posts, comment_count, settings, log) if (do_comment and posts) else 0
        return {"posts_seen": len(posts), "liked": liked, "commented": commented}
    finally:
        ctx.close()
