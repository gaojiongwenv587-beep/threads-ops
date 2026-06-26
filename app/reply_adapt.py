"""把 adapt-reply 技能接進監控推送：原貼 + 對方回覆 → 賬號風格建議評論。

技能本體在 skills/adapt-reply/（SKILL.md + references/），整段當 system prompt。
復用 app.llm 的客戶端（沿用 threads-app 已配的網關/憑證），不依賴技能自帶的 console key。
"""

from __future__ import annotations

import functools
import logging
import re
from pathlib import Path

from app.config import PROJECT_ROOT
from app.llm import build_client, has_credential

logger = logging.getLogger(__name__)

SKILL_DIR = PROJECT_ROOT / "skills" / "adapt-reply"
# 監控建議默認用便宜快的 haiku（高頻批量）；可在設定 monitor_ai_model 覆蓋。
DEFAULT_MODEL = "claude-haiku-4-5-20251001"


@functools.lru_cache(maxsize=1)
def _system_prompt() -> str:
    """SKILL.md（去 YAML 頭）+ 三個參考文件 → 一段 system prompt。"""
    parts: list[str] = []
    skill = SKILL_DIR / "SKILL.md"
    if skill.exists():
        md = re.sub(r"^---.*?---\s*", "", skill.read_text(encoding="utf-8"), count=1, flags=re.S)
        parts.append(md)
    for ref in ("voice-guide.md", "catalog.md", "examples.md"):
        p = SKILL_DIR / "references" / ref
        if p.exists():
            parts.append(f"\n\n# ===== references/{ref} =====\n\n" + p.read_text(encoding="utf-8"))
    return "\n".join(parts)


# 價格兜底正則（技能本身已會把金額換成 xxxx，這裡再保險一道）。
# 只動「金額」；規格數字（300發 / 40kj / 50u / 2cc / 9折）一律保留。
_PRICE_RES = [
    re.compile(r"\d[\d.,]*\s*(?=(台幣|台币|元|人民幣|人民币|rmb|RMB|韓元|韩元|塊|块))"),
    re.compile(r"(?<=💰)\s*\d[\d.,]*"),
    re.compile(r"(?<=NT\$)\s*\d[\d.,]*"),
    re.compile(r"(?<=\$)\s*\d[\d.,]*"),
    re.compile(r"\b\d{1,3}(?:,\d{3})+\b"),  # 逗號千分位（19,800 / 8,800），基本都是價格
]


def _strip_prices(text: str) -> str:
    for rx in _PRICE_RES:
        text = rx.sub("xxxx", text)
    return text


def available(settings: dict) -> bool:
    """有憑證且技能文件齊全才可用。"""
    return has_credential(settings) and (SKILL_DIR / "SKILL.md").exists()


def generate_comment(post: str, comment: str, settings: dict, max_tokens: int = 1024) -> str:
    """原貼 + 對方回覆 → 一條 @your_clinic 風格、可直接複製發布的建議評論。

    所有具體金額已替換為 xxxx。失敗會拋異常，由調用方兜住（不阻斷推送）。
    """
    model = (settings.get("monitor_ai_model") or DEFAULT_MODEL).strip()
    user = (
        "下面是监控抓到的【原贴】和一条【原评论】（通常是同行/竞品的营销评论）。\n"
        "请按技能要求：吸取原评论的优点，用 @your_clinic 的风格重写成一条评论，"
        "所有具体金额一律用 xxxx 代替。\n"
        "只输出可直接发布的评论正文本身——不要代码块、不要『借鉴点』那一行、不要任何解释。\n\n"
        f"【原贴】\n{post}\n\n【原评论】\n{comment}"
    )
    client = build_client(settings)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=[{
            "type": "text",
            "text": _system_prompt(),
            # 技能內容固定 → 開 prompt 緩存，重複調用幾乎不再為這段付費
            "cache_control": {"type": "ephemeral"},
        }],
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(getattr(b, "text", "") for b in resp.content
                   if getattr(b, "type", None) == "text").strip()
    text = text.strip("`").strip()   # 去掉可能殘留的 ``` 代碼圍欄
    return _strip_prices(text)
