"""釘釘群機器人推送（自定義機器人 webhook）。

支持兩種安全模式（用戶在設定裡配）：
- 關鍵詞：消息文案需含某關鍵詞（拼進 text）。
- 加簽：HMAC-SHA256(timestamp + "\\n" + secret) → base64 → urlencode，拼 &timestamp=&sign=。
兩者可同時配；webhook 必填。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
import urllib.parse

import requests

logger = logging.getLogger(__name__)


def _signed_url(webhook: str, secret: str) -> str:
    ts = str(round(time.time() * 1000))
    sign = urllib.parse.quote_plus(
        base64.b64encode(
            hmac.new(secret.encode("utf-8"), f"{ts}\n{secret}".encode("utf-8"),
                     hashlib.sha256).digest()
        )
    )
    sep = "&" if "?" in webhook else "?"
    return f"{webhook}{sep}timestamp={ts}&sign={sign}"


def send_text(content: str, settings: dict, at_mobiles: list | None = None,
              timeout: int = 10) -> dict:
    """推一條 text 消息（@ 只在 text 類型生效）。@手機號會拼進 content 且列入 at.atMobiles。"""
    webhook = (settings.get("dingtalk_webhook") or "").strip()
    if not webhook:
        return {"ok": False, "error": "未配置釘釘 webhook"}
    secret = (settings.get("dingtalk_secret") or "").strip()
    keyword = (settings.get("dingtalk_keyword") or "").strip()

    url = _signed_url(webhook, secret) if secret else webhook
    body = content
    if keyword:
        body += f"\n{keyword}"
    mobiles = [m for m in (at_mobiles or []) if m]
    if mobiles:
        body += "\n" + " ".join(f"@{m}" for m in mobiles)
    payload = {
        "msgtype": "text",
        "text": {"content": body},
        "at": {"atMobiles": mobiles, "isAtAll": False},
    }
    try:
        r = requests.post(url, json=payload, timeout=timeout)
        data = r.json() if r.content else {}
        if data.get("errcode") == 0:
            return {"ok": True}
        return {"ok": False, "error": f"釘釘返回 {data.get('errcode')}: {data.get('errmsg')}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}


def send_markdown(title: str, text: str, settings: dict, at_mobiles: list | None = None,
                  timeout: int = 10) -> dict:
    """推一條 markdown 消息。at_mobiles 非空時 @對應手機號。返回 {ok, error?}。"""
    webhook = (settings.get("dingtalk_webhook") or "").strip()
    if not webhook:
        return {"ok": False, "error": "未配置釘釘 webhook"}
    secret = (settings.get("dingtalk_secret") or "").strip()
    keyword = (settings.get("dingtalk_keyword") or "").strip()

    url = _signed_url(webhook, secret) if secret else webhook
    body_text = text
    if keyword:
        body_text += f"\n\n{keyword}"
    # 釘釘 markdown @：需把 @{手機號} 也拼進正文，且在 at.atMobiles 列出
    mobiles = [m for m in (at_mobiles or []) if m]
    if mobiles:
        body_text += "\n\n" + " ".join(f"@{m}" for m in mobiles)
    payload = {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": body_text},
        "at": {"atMobiles": mobiles, "isAtAll": False},
    }
    try:
        r = requests.post(url, json=payload, timeout=timeout)
        data = r.json() if r.content else {}
        if data.get("errcode") == 0:
            return {"ok": True}
        return {"ok": False, "error": f"釘釘返回 {data.get('errcode')}: {data.get('errmsg')}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
