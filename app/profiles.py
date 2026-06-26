"""種草 Campaign Profile 管理 + AI 生成。

profile 是「換診所只換它」的核心：診所菜單/賣點/@賬號/人設語氣全在裡面，
種草的 filter/comment skill 完全照它走。本模塊提供 CRUD + 用 AI 依 schema 從
輸入的診所信息生成新 profile。
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.config import CAMPAIGN_PROFILES_DIR
from app.llm import build_client, has_credential

logger = logging.getLogger(__name__)

# schema 與示例（用於指導 AI 生成；隨項目自包含的 skills/ 副本）
_SKILLS = Path(__file__).resolve().parent.parent / "skills"
_SCHEMA = _SKILLS / "suren-seed-filter" / "references" / "profile_schema.md"
_EXAMPLE = CAMPAIGN_PROFILES_DIR / "example.md"  # 真實高質量示例
_EXAMPLE_FALLBACK = _SKILLS / "suren-seed-filter" / "references" / "profile_schema.md"


def _safe_name(name: str) -> str:
    name = (name or "").strip()
    if not name.endswith(".md"):
        name += ".md"
    # 防目錄穿越
    return Path(name).name


def list_profiles() -> list[dict]:
    CAMPAIGN_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in sorted(CAMPAIGN_PROFILES_DIR.glob("*.md")):
        text = p.read_text(encoding="utf-8", errors="ignore")
        first = next((ln.strip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
        out.append({"name": p.name, "title": first[:60], "size": len(text)})
    return out


def read_profile(name: str) -> str | None:
    p = CAMPAIGN_PROFILES_DIR / _safe_name(name)
    return p.read_text(encoding="utf-8") if p.exists() else None


def save_profile(name: str, content: str) -> str:
    CAMPAIGN_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    fname = _safe_name(name)
    (CAMPAIGN_PROFILES_DIR / fname).write_text(content, encoding="utf-8")
    return fname


def delete_profile(name: str) -> None:
    p = CAMPAIGN_PROFILES_DIR / _safe_name(name)
    if p.exists():
        p.unlink()


def _example_text() -> str:
    for f in (_EXAMPLE, _EXAMPLE_FALLBACK):
        if f.exists():
            return f.read_text(encoding="utf-8")
    return ""


def generate_profile(name: str, clinic_info: str, settings: dict) -> str:
    """用 AI 依 schema + 示例 + 診所信息生成完整 profile，存盤並返回內容。"""
    if not has_credential(settings):
        raise RuntimeError("未配置 AI 憑證（api_key / auth_token），請先在設定中填寫")
    if not clinic_info.strip():
        raise RuntimeError("診所信息不能為空")

    schema = _SCHEMA.read_text(encoding="utf-8") if _SCHEMA.exists() else ""
    example = _example_text()
    model = settings.get("model") or "claude-sonnet-4-6"

    prompt = f"""你是素人種草運營專家。請依據下方「Profile Schema」的字段規範，參照「示例 Profile」的結構與風格，
把用戶提供的「診所/品牌信息」整理成一份**完整、可直接使用**的 Campaign Profile（Markdown）。

要求：
- 必須覆蓋 schema 的所有區塊（A platform、B persona、C clinic、D service_menu、E selling_points、
  F concern_to_angle、G discovery_framings、H authenticity_tactics、I constraints）。
- 信息不足的字段，依品類與常識**合理補全**（如真實感技巧、紅線、痛點→賣點映射），但診所名/＠賬號/地點/菜單必須忠於用戶輸入，不可杜撰核心事實。
- 人設語氣參照示例（真實素人、口語、台式繁體為默認，語言隨 OP 自適應），賣點庫附「真實措辭變體」便於輪換。
- 直接輸出 Markdown 正文，**不要**用 ```markdown 代碼塊包裹，不要任何額外解釋。

# Profile Schema（字段規範）
{schema}

# 示例 Profile（結構與風格參照）
{example}

# 用戶提供的診所/品牌信息
{clinic_info}
"""

    client = build_client(settings)
    parts: list[str] = []
    with client.messages.stream(
        model=model, max_tokens=8000,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        for chunk in stream.text_stream:
            parts.append(chunk)
    content = "".join(parts).strip()
    # 去掉可能殘留的代碼塊圍欄
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()

    fname = save_profile(name, content)
    logger.info("AI 生成 profile：%s（%d 字）", fname, len(content))
    return content
