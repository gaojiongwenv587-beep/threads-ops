"""統一構造 anthropic 客戶端。

支持兩種鑒權：
- auth_token（Authorization: Bearer）—— 第三方網關（Claude Code 用的就是 ANTHROPIC_AUTH_TOKEN）
- api_key（x-api-key）—— 官方 Anthropic / DeepSeek Anthropic 端點

優先用 auth_token；都沒設則裸構造（讓 SDK 讀環境變量 ANTHROPIC_* 兜底）。
"""

from __future__ import annotations


def build_client(settings: dict):
    import anthropic

    kwargs = {}
    if settings.get("auth_token"):
        kwargs["auth_token"] = settings["auth_token"]
    elif settings.get("api_key"):
        kwargs["api_key"] = settings["api_key"]
    if settings.get("api_base_url"):
        kwargs["base_url"] = settings["api_base_url"]
    return anthropic.Anthropic(**kwargs)


def has_credential(settings: dict) -> bool:
    return bool(settings.get("auth_token") or settings.get("api_key"))
