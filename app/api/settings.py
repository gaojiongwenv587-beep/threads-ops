"""設定 API（鑒權 / 模型 / 默認參數）。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.config import load_settings, save_settings
from app.llm import build_client, has_credential

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdate(BaseModel):
    api_key: str | None = None
    auth_token: str | None = None
    api_base_url: str | None = None
    model: str | None = None
    seed_delay: int | None = None
    seed_max_comments: int | None = None
    seed_search_type: str | None = None
    # 監控 + 釘釘
    monitor_enabled: bool | None = None
    monitor_interval_min: int | None = None
    monitor_jitter_sec: int | None = None
    monitor_fetch_n: int | None = None
    monitor_ai_suggest: bool | None = None
    monitor_ai_model: str | None = None
    dingtalk_webhook: str | None = None
    dingtalk_secret: str | None = None
    dingtalk_keyword: str | None = None
    dingtalk_at_mobile: str | None = None


def _mask(v: str) -> str:
    return (v[:6] + "…") if v else ""


def _masked(s: dict) -> dict:
    out = dict(s)
    out["api_key_set"] = has_credential(s)
    out["auth_token_set"] = bool(s.get("auth_token"))
    out["auth_mode"] = "auth_token" if s.get("auth_token") else ("api_key" if s.get("api_key") else "none")
    out["api_key"] = _mask(out.get("api_key") or "")
    out["auth_token"] = _mask(out.get("auth_token") or "")
    out["dingtalk_secret_set"] = bool(s.get("dingtalk_secret"))
    out["dingtalk_secret"] = _mask(out.get("dingtalk_secret") or "")
    out["monitor_node_set"] = bool(s.get("monitor_node"))
    return out


def _clean_secret(patch: dict, field: str) -> None:
    """空字符串或掩碼回填值視為「不修改」，避免清空已存的憑證。"""
    v = patch.get(field, None)
    if v in ("", None) or (isinstance(v, str) and v.endswith("…")):
        patch.pop(field, None)


@router.get("")
def get_settings():
    return _masked(load_settings())


@router.put("")
def update_settings(req: SettingsUpdate):
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    _clean_secret(patch, "api_key")
    _clean_secret(patch, "auth_token")
    _clean_secret(patch, "dingtalk_secret")
    save_settings(patch)
    return _masked(load_settings())


@router.post("/test")
def test_connection():
    """用已保存配置發一個極小測試調用，確認 AI 配置可用。同步 def（線程池）。"""
    s = load_settings()
    if not has_credential(s):
        return {"ok": False, "error": "未配置憑證（api_key 或 auth_token），請先填寫並保存"}
    model = s.get("model") or "claude-sonnet-4-6"
    try:
        client = build_client(s)
        msg = client.messages.create(
            model=model,
            max_tokens=20,
            messages=[{"role": "user", "content": "請只回覆兩個字：成功"}],
        )
        reply = "".join(
            getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text"
        ).strip()
        return {
            "ok": True,
            "model": model,
            "auth_mode": "auth_token" if s.get("auth_token") else "api_key",
            "base_url": s.get("api_base_url") or "(默認)",
            "reply": reply[:100] or "(空回覆)",
        }
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "model": model, "error": str(e)[:300]}
