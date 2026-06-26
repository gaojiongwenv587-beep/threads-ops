"""賬號管理（全新實現，不依賴老項目腳本）。

★ 隔離紅線：讀寫 CONFIG_DIR/accounts.json，瀏覽器 profile 在 CONFIG_DIR/profiles/<slug>/。
   不再有 port / launch_api（舊 CDP 模式概念）；改為每賬號一條 proxy 字符串，
   啟動時直接傳給 CloakBrowser。
"""

from __future__ import annotations

import datetime
import json
import logging
from pathlib import Path

from .config import ACCOUNTS_PATH, browser_profile_dir, ensure_dirs

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _load() -> dict:
    if not ACCOUNTS_PATH.exists():
        return {"default": "", "accounts": {}}
    try:
        return json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"default": "", "accounts": {}}


def _save(config: dict) -> None:
    ensure_dirs()
    ACCOUNTS_PATH.write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _to_public(name: str, info: dict, default: str) -> dict:
    node = info.get("ss_node") or None
    if node:
        flag = node.get("flag", "")
        proxy_src = f"節點：{node.get('title', '') or node.get('host', '')}" + (f"（{flag}）" if flag else "")
    elif info.get("proxy"):
        proxy_src = info.get("proxy")
    else:
        proxy_src = "直連"
    return {
        "name": name,
        "description": info.get("description", ""),
        "username": info.get("username", ""),
        "proxy": info.get("proxy", ""),
        "ss_node": node,
        "ss_local_port": info.get("ss_local_port", 0),
        "proxy_source": proxy_src,
        "status": info.get("status", "new"),  # new | logged_in | error
        "is_default": name == default,
        "profile_dir": str(browser_profile_dir(name)),
        "created_at": info.get("created_at", ""),
    }


def list_accounts() -> list[dict]:
    config = _load()
    default = config.get("default", "")
    return [
        _to_public(name, info, default)
        for name, info in config.get("accounts", {}).items()
    ]


def get_account(name: str) -> dict | None:
    config = _load()
    info = config.get("accounts", {}).get(name)
    if info is None:
        return None
    return _to_public(name, info, config.get("default", ""))


def add_account(name: str, description: str = "", proxy: str = "") -> dict:
    name = name.strip()
    if not name:
        raise ValueError("賬號名不能為空")
    config = _load()
    accounts = config.setdefault("accounts", {})
    if name in accounts:
        raise ValueError(f"賬號 '{name}' 已存在")

    accounts[name] = {
        "description": description,
        "username": "",
        "proxy": proxy.strip(),
        "status": "new",
        "created_at": _now(),
    }
    if not config.get("default"):
        config["default"] = name
    _save(config)

    # 預建瀏覽器 profile 目錄
    browser_profile_dir(name)
    logger.info("添加賬號: %s (proxy=%s)", name, proxy or "無")
    return _to_public(name, accounts[name], config.get("default", ""))


def remove_account(name: str) -> None:
    config = _load()
    accounts = config.get("accounts", {})
    if name not in accounts:
        raise ValueError(f"賬號 '{name}' 不存在")
    del accounts[name]
    if config.get("default") == name:
        config["default"] = next(iter(accounts), "")
    _save(config)
    logger.info("刪除賬號: %s（profile 目錄保留，需手動清理）", name)


def set_default_account(name: str) -> None:
    config = _load()
    if name not in config.get("accounts", {}):
        raise ValueError(f"賬號 '{name}' 不存在")
    config["default"] = name
    _save(config)


def _update_field(name: str, **fields) -> None:
    config = _load()
    accounts = config.get("accounts", {})
    if name not in accounts:
        raise ValueError(f"賬號 '{name}' 不存在")
    accounts[name].update(fields)
    _save(config)


def update_account_username(name: str, username: str) -> None:
    _update_field(name, username=username, status="logged_in")
    logger.info("賬號 %s 綁定用戶名: @%s", name, username)


def set_account_proxy(name: str, proxy: str) -> None:
    # 手填代理 → 清掉節點配置（兩者互斥，手填優先級交給 ssproxy.proxy_for 按 ss_node 判定）
    _update_field(name, proxy=proxy.strip(), ss_node=None, ss_local_port=0)


def set_account_ss_node(name: str, node: dict, local_port: int) -> None:
    """設置賬號的 Shadowsocks 節點（貼節點即用）；同時清掉手填 proxy。"""
    _update_field(name, ss_node=node, ss_local_port=int(local_port), proxy="")
    logger.info("賬號 %s 綁定節點：%s:%s（本地 SOCKS5 端口 %d）",
                name, node.get("host"), node.get("port"), local_port)


def set_account_ss_port(name: str, port: int) -> None:
    _update_field(name, ss_local_port=int(port))


def set_account_status(name: str, status: str) -> None:
    _update_field(name, status=status)


def get_default_account() -> str:
    return _load().get("default", "")


def get_profile_dir(name: str) -> Path:
    """某賬號的瀏覽器持久化 profile 目錄。"""
    return browser_profile_dir(name)
