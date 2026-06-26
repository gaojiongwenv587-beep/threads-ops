"""素人種草流水線（自包含）：搜索 → 篩選 → 生成評論 → 發布。

與老項目的區別：
- 不走 cli.py 子進程，直接調 threads.search / threads.interact 模塊。
- Claude 調用走用戶設定的 api_base_url（anthropic base_url）。
- 防重複用本項目 SQLite（app.db.has_replied / record_comment）。
- skill（filter/comment 的 SKILL.md 提示詞）已複製進本項目 skills/ 目錄，完全自包含。
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from pathlib import Path
from typing import Callable

from app import db
from threads.interact import reply_thread
from threads.search import search

logger = logging.getLogger(__name__)

# ★ 自包含：用新項目自己的 skills/ 副本（已從外部複製進來），不做外部路徑引用
SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
FILTER_SKILL_DIR = SKILLS_DIR / "suren-seed-filter"
COMMENT_SKILL_DIR = SKILLS_DIR / "suren-seed-comment"
DEFAULT_PROFILE = FILTER_SKILL_DIR / "references" / "profile_schema.md"

LogFn = Callable[[str], None]


def _noop(_: str) -> None:
    pass


# ========== Claude ==========


def _call_claude(prompt: str, settings: dict, max_tokens: int = 4096) -> str:
    """調用 Claude（走用戶 api_base_url），streaming 收集輸出。"""
    from app.llm import build_client

    model = settings.get("model") or "claude-sonnet-4-6"
    client = build_client(settings)

    parts: list[str] = []
    with client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        for chunk in stream.text_stream:
            parts.append(chunk)
    return "".join(parts).strip()


def _repair_truncated_json(s: str):
    for cut in range(len(s), 0, -1):
        if s[cut - 1] not in "}]":
            continue
        chunk = s[:cut]
        stack: list[str] = []
        in_str = esc = False
        for ch in chunk:
            if esc:
                esc = False
            elif ch == "\\" and in_str:
                esc = True
            elif ch == '"':
                in_str = not in_str
            elif not in_str:
                if ch in "{[":
                    stack.append(ch)
                elif ch == "}" and stack and stack[-1] == "{":
                    stack.pop()
                elif ch == "]" and stack and stack[-1] == "[":
                    stack.pop()
        if in_str:
            continue
        closing = "".join("}" if c == "{" else "]" for c in reversed(stack))
        try:
            return json.loads(chunk + closing)
        except json.JSONDecodeError:
            continue
    return None


def _extract_json_from_text(text: str):
    candidates: list[str] = []
    m = re.search(r"```json\s*([\s\S]+?)```", text)
    if m:
        candidates.append(m.group(1))
    m2 = re.search(r"```json\s*([\s\S]+)$", text)
    if m2:
        candidates.append(m2.group(1))
    for start_char in ("{", "["):
        start = text.find(start_char)
        if start == -1:
            continue
        end = text.rfind("}" if start_char == "{" else "]")
        if end > start:
            candidates.append(text[start:end + 1])
        candidates.append(text[start:])
    for cand in candidates:
        cand = cand.strip()
        if not cand:
            continue
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            repaired = _repair_truncated_json(cand)
            if repaired is not None:
                return repaired
    return None


def _read_skill(skill_dir: Path) -> str:
    path = skill_dir / "SKILL.md"
    if not path.exists():
        raise FileNotFoundError(f"找不到 skill: {path}")
    return path.read_text(encoding="utf-8")


# ========== 流水線步驟 ==========


def step1_search(page, query: str, limit: int, search_type: str) -> list[dict]:
    result = search(page, query, search_type=search_type, max_results=limit)
    posts = [p.to_dict() for p in result.posts]
    return posts


def step2_filter(posts: list[dict], profile: str, settings: dict, log: LogFn) -> list[dict]:
    filter_skill = _read_skill(FILTER_SKILL_DIR)
    posts_input = [
        {
            "author": "@" + (p.get("author", {}).get("username") or "unknown"),
            "text": p.get("content", ""),
            "likes": p.get("likeCount", 0),
            "replies": p.get("replyCount", 0),
            "url": p.get("url", ""),
        }
        for p in posts
    ]
    prompt = f"""{filter_skill}

---

请按上述 skill 的规则，对以下帖子列表逐条判定。
Profile：
{profile}

帖子列表（JSON）：
{json.dumps(posts_input, ensure_ascii=False, indent=2)}

请直接输出 JSON 格式结果（包含 summary 和 results 数组）。"""

    raw = _call_claude(prompt, settings, max_tokens=32000)
    parsed = _extract_json_from_text(raw)
    if not parsed or not isinstance(parsed, dict):
        log("篩選結果解析失敗")
        return []

    results = parsed.get("results", [])
    summary = parsed.get("summary", {})
    log(f"篩選完成：comment={summary.get('comment', 0)} "
        f"care={summary.get('comment_with_care', 0)} skip={summary.get('skip', 0)}")

    url_to_post = {p.get("url", ""): p for p in posts}
    actionable = []
    for r in results:
        if r.get("verdict") in ("comment", "comment_with_care"):
            actionable.append({**r, "_post": url_to_post.get(r.get("post_ref", ""), {})})

    priority_order = {"high": 0, "medium": 1, "low": 2}
    actionable.sort(key=lambda x: priority_order.get(x.get("priority", "low"), 2))
    return actionable


def step3_generate_comment(item: dict, profile: str, recent: list[str], settings: dict) -> str | None:
    comment_skill = _read_skill(COMMENT_SKILL_DIR)
    post = item.get("_post", {})
    angle = item.get("suggested_angle", [])
    cautions = item.get("cautions", [])
    language = item.get("language", "zh-Hant")

    post_input = {
        "author": "@" + (post.get("author", {}).get("username") or "unknown"),
        "text": post.get("content", ""),
        "likes": post.get("likeCount", 0),
        "replies": post.get("replyCount", 0),
        "url": post.get("url", ""),
    }
    caution_note = f"\n特别注意：{'; '.join(cautions)}" if cautions else ""

    prompt = f"""{comment_skill}

---

请按上述 skill 的规则，为以下帖子生成一条评论。
Profile：
{profile}

目标帖子（JSON）：
{json.dumps(post_input, ensure_ascii=False, indent=2)}

angle（主打卖点）：{json.dumps(angle, ensure_ascii=False)}
language：{language}
recent_comments（本批已发，用于去重）：{json.dumps(recent, ensure_ascii=False)}{caution_note}

【强制要求】评论必须使用与 OP 相同的文字：language={language}。
- zh-Hant → 必须用繁体字（如：醫、韓、藥、薦、們、這、說、實、時），严禁出现简体字
- zh-Hans → 必须用简体字
- yue → 粤语口语
请输出 JSON 格式结果（comment 字段包含可直接发布的评论正文）。"""

    raw = _call_claude(prompt, settings, max_tokens=1024)
    parsed = _extract_json_from_text(raw)
    if parsed and isinstance(parsed, dict) and parsed.get("comment"):
        return parsed["comment"]
    text = raw.strip()
    if text and len(text) < 300:
        return text
    return None


# ========== 主流程 ==========


def run_seed(
    *,
    account: str,
    proxy: str | None,
    query: str,
    profile_path: Path,
    settings: dict,
    limit: int = 30,
    search_type: str = "recent",
    max_comments: int = 10,
    delay: float = 30,
    dry_run: bool = False,
    headless: bool = True,
    cross_account_dedup: bool = False,
    db_run_id: int | None = None,
    log: LogFn | None = None,
) -> dict:
    """執行種草流水線。返回 {published, candidates, comments:[...]}。"""
    from engine import launcher

    log = log or _noop
    profile = profile_path.read_text(encoding="utf-8")
    log(f"使用 profile：{profile_path.name}")

    # 本任務在自己的線程內新建 context，用完即關（Playwright sync 不可跨線程復用）
    ctx = launcher.launch_account(account, proxy=proxy, headless=headless)
    try:
        page = ctx.new_page()

        log(f"① 搜索「{query}」（{search_type}, limit={limit}）")
        posts = step1_search(page, query, limit, search_type)
        log(f"  抓到 {len(posts)} 條帖子")
        if not posts:
            return {"published": 0, "candidates": 0, "comments": []}

        log(f"② 篩選（共 {len(posts)} 條）")
        actionable = step2_filter(posts, profile, settings, log)[:max_comments]
        log(f"  可評論 {len(actionable)} 條")
        if not actionable:
            return {"published": 0, "candidates": 0, "comments": []}

        recent: list[str] = []
        published = 0
        out_comments = []

        for i, item in enumerate(actionable):
            url = item.get("post_ref") or item.get("_post", {}).get("url", "")
            post_content = item.get("_post", {}).get("content", "")[:80]
            if not url:
                continue

            # 防重複（cross_account_dedup=True 時跨所有賬號查）
            if db.has_replied(None if cross_account_dedup else account, url):
                log(f"[{i+1}/{len(actionable)}] 已評論過，跳過：{url}")
                continue

            log(f"[{i+1}/{len(actionable)}] {item.get('verdict')} | {item.get('priority')} | {url}")
            comment = step3_generate_comment(item, profile, recent, settings)
            if not comment:
                log("  評論生成失敗，跳過")
                continue
            log(f"  評論：{comment}")

            if dry_run:
                log("  [DRY-RUN] 不實際發布")
                out_comments.append({"url": url, "comment": comment, "status": "dry_run"})
                recent.append(comment)
                continue

            result = reply_thread(page, url, comment)
            status = "published" if result.success else "failed"
            db.record_comment(
                account, url, comment,
                task_run_id=db_run_id, post_content=post_content,
                verdict=item.get("verdict", ""), priority=item.get("priority", ""),
                language=item.get("language", ""), status=status,
            )
            out_comments.append({"url": url, "comment": comment, "status": status})
            if result.success:
                published += 1
                recent.append(comment)
                log("  發布成功 ✓")
            else:
                log(f"  發布失敗：{result.message}")

            if i < len(actionable) - 1 and not dry_run:
                wait = max(5, delay + random.uniform(-5, 5))
                log(f"  等待 {wait:.0f}s…")
                time.sleep(wait)

        log(f"完成：發布 {published}/{len(actionable)} 條")
        return {"published": published, "candidates": len(actionable), "comments": out_comments}
    finally:
        ctx.close()


def seed_one_slot(
    *,
    account: str,
    proxy: str | None,
    query: str,
    profile_path: Path,
    settings: dict,
    cached: list,
    dry_run: bool = True,
    limit: int = 15,
    search_type: str = "recent",
    cross_account_dedup: bool = True,
    db_run_id: int | None = None,
    log: LogFn | None = None,
) -> tuple[dict, list]:
    """發布「一條」種草評論，當天同項目多 slot 共享搜索+篩選結果（省 token）。

    cached 非空 → 直接取下一條（已評過則跳過），只調一次生成評論。
    cached 空 → 完整搜索+篩選一次，發首條，其餘存回緩存返回。

    返回 (result, updated_cache)；result = {published, comment, url, status, candidates}。
    自帶 launch+close，須在單一線程（隊列執行器）內調用。
    """
    from engine import launcher

    log = log or _noop
    profile = profile_path.read_text(encoding="utf-8")
    dedup_acc = None if cross_account_dedup else account
    cache = list(cached or [])

    ctx = launcher.launch_account(account, proxy=proxy, headless=settings.get("headless", True))
    try:
        page = ctx.new_page()

        # 1. 取一條未評過的候選；緩存空或全已評 → 重新搜索+篩選
        def _next_from_cache():
            while cache:
                it = cache.pop(0)
                u = it.get("post_ref") or it.get("_post", {}).get("url", "")
                if u and not db.has_replied(dedup_acc, u):
                    return it, u
            return None, ""

        item, url = _next_from_cache()
        if item is None:
            log(f"① 搜索「{query}」（緩存空，重新搜索+篩選）")
            posts = step1_search(page, query, limit, search_type)
            log(f"  抓到 {len(posts)} 條帖子")
            actionable = step2_filter(posts, profile, settings, log)
            # 去掉已評過的
            cache = [
                a for a in actionable
                if (a.get("post_ref") or a.get("_post", {}).get("url", ""))
                and not db.has_replied(dedup_acc, a.get("post_ref") or a.get("_post", {}).get("url", ""))
            ]
            log(f"  可評論候選 {len(cache)} 條（已緩存供後續 slot 復用）")
            item, url = _next_from_cache()
        else:
            log(f"使用緩存候選（剩餘 {len(cache) + 1} 條），不重複搜索")

        if item is None:
            log("無可評論候選")
            return {"published": 0, "comment": "", "url": "", "status": "no_candidate",
                    "candidates": 0}, cache

        # 2. 生成評論
        comment = step3_generate_comment(item, profile, [], settings)
        if not comment:
            log("評論生成失敗")
            return {"published": 0, "comment": "", "url": url, "status": "gen_failed",
                    "candidates": len(cache)}, cache
        log(f"評論：{comment}")

        # 3. 發布
        if dry_run:
            log("[DRY-RUN] 不實際發布")
            return {"published": 0, "comment": comment, "url": url, "status": "dry_run",
                    "candidates": len(cache)}, cache

        result = reply_thread(page, url, comment)
        status = "published" if result.success else "failed"
        db.record_comment(
            account, url, comment, task_run_id=db_run_id,
            post_content=item.get("_post", {}).get("content", "")[:80],
            verdict=item.get("verdict", ""), priority=item.get("priority", ""),
            language=item.get("language", ""), status=status,
        )
        if result.success:
            log("發布成功 ✓")
        else:
            log(f"發布失敗：{result.message}")
        return {"published": 1 if result.success else 0, "comment": comment, "url": url,
                "status": status, "candidates": len(cache)}, cache
    finally:
        ctx.close()
