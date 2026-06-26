"""Shadowsocks → 本地 SOCKS5 管理（內置 sslocal，讓「貼節點即用」）。

瀏覽器只認 SOCKS5/HTTP，吃不了 Shadowsocks。本模塊用內置的 shadowsocks-rust
`sslocal` 把賬號的 SS 節點轉成 `socks5://127.0.0.1:<port>`，供 CloakBrowser 使用。
用戶（同事）只需把 VPN 線路的 JSON 貼進來，無需懂代理。
"""

from __future__ import annotations

import base64
import json
import logging
import socket
import subprocess
import sys
import time
from pathlib import Path

from app.config import CONFIG_DIR

logger = logging.getLogger(__name__)

_BIN_DIR = Path(__file__).resolve().parent.parent / "bin"
_procs: dict[str, subprocess.Popen] = {}
_ports: dict[str, int] = {}   # name -> 當前 sslocal 監聽的本地端口


# ---------------------------------------------------------------------------
# 解析節點（JSON 或 ss://）
# ---------------------------------------------------------------------------
def parse_node(text: str) -> dict:
    """把 VPN 線路（JSON 或 ss:// 鏈接）解析為 {host, port, method, password, title}。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("節點內容為空")

    if text.startswith("{"):
        d = json.loads(text)
        t = str(d.get("type", "")).lower()
        if t and t not in ("shadowsocks", "ss"):
            raise ValueError(f"目前僅支持 Shadowsocks 節點（收到 type={d.get('type')}）")
        for k in ("host", "port", "method", "password"):
            if d.get(k) in (None, ""):
                raise ValueError(f"節點缺少字段：{k}")
        return {
            "host": str(d["host"]), "port": int(d["port"]),
            "method": str(d["method"]), "password": str(d["password"]),
            "title": str(d.get("title", "")), "flag": str(d.get("flag", "")),
        }

    if text.startswith("ss://"):
        body = text[5:].split("#", 1)
        tag = body[1] if len(body) > 1 else ""
        main = body[0]
        if "@" in main:  # SIP002: ss://base64(method:pwd)@host:port
            cred_b64, hostport = main.split("@", 1)
            cred = base64.urlsafe_b64decode(cred_b64 + "=" * (-len(cred_b64) % 4)).decode()
            method, password = cred.split(":", 1)
            host, port = hostport.rsplit(":", 1)
        else:  # 全 base64：method:pwd@host:port
            dec = base64.urlsafe_b64decode(main + "=" * (-len(main) % 4)).decode()
            cred, hostport = dec.split("@", 1)
            method, password = cred.split(":", 1)
            host, port = hostport.rsplit(":", 1)
        return {"host": host, "port": int(port), "method": method,
                "password": password, "title": tag, "flag": ""}

    raise ValueError("無法識別的節點格式（請貼 VPN 線路 JSON 或 ss:// 鏈接）")


# ---------------------------------------------------------------------------
# sslocal 進程管理
# ---------------------------------------------------------------------------
def binary_path() -> Path:
    if sys.platform == "win32":
        return _BIN_DIR / "sslocal-windows-x64.exe"
    if sys.platform == "darwin":
        return _BIN_DIR / "sslocal-darwin-arm64"
    return _BIN_DIR / "sslocal-linux-x64"  # 未打包，linux 需自備


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def is_running(name: str) -> bool:
    p = _procs.get(name)
    return p is not None and p.poll() is None


def ensure(name: str, node: dict, port: int) -> bool:
    """確保某賬號的 sslocal 在 127.0.0.1:port 上運行（端口變了則重啟，換節點才能生效）。"""
    if is_running(name) and _ports.get(name) == port:
        return True
    if is_running(name):  # 端口變了（換了節點）→ 停掉舊的重起
        logger.info("賬號 %s 代理端口變更 %s→%d，重啟 sslocal", name, _ports.get(name), port)
        stop(name)
    binp = binary_path()
    if not binp.exists():
        raise RuntimeError(f"未找到內置 sslocal：{binp}")
    cmd = [
        str(binp), "-b", f"127.0.0.1:{port}",
        "-s", f"{node['host']}:{node['port']}",
        "-m", node["method"], "-k", node["password"],
    ]
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    logf = open(CONFIG_DIR / "sslocal.log", "a")  # noqa: SIM115
    logger.info("啟動 sslocal[%s] 127.0.0.1:%d → %s:%s", name, port, node["host"], node["port"])
    proc = subprocess.Popen(cmd, stdout=logf, stderr=logf)
    _procs[name] = proc
    _ports[name] = port
    time.sleep(0.8)  # 等綁定
    if proc.poll() is not None:
        raise RuntimeError("sslocal 啟動失敗，請查看 ~/.threads-app/sslocal.log（節點或加密方式可能有誤）")
    return True


def proxy_for(name: str) -> str | None:
    """解析某賬號的有效代理：有 ss_node 則確保 sslocal 起來並返回本地 SOCKS5；否則用手填 proxy。"""
    from app import accounts as acc

    a = acc.get_account(name)
    if not a:
        return None
    node = a.get("ss_node")
    if node:
        port = int(a.get("ss_local_port") or 0)
        if port <= 0:
            port = free_port()
            acc.set_account_ss_port(name, port)
        ensure(name, node, port)
        return f"socks5://127.0.0.1:{port}"
    return a.get("proxy") or None


def test_node(node: dict, timeout: int = 15) -> dict:
    """臨時起一個 sslocal 測該節點是否可用（經它取出口 IP）。用 curl --socks5（mac/Win10+ 自帶）。"""
    port = free_port()
    binp = binary_path()
    if not binp.exists():
        return {"ok": False, "error": f"未找到 sslocal：{binp}"}
    cmd = [str(binp), "-b", f"127.0.0.1:{port}", "-s", f"{node['host']}:{node['port']}",
           "-m", node["method"], "-k", node["password"]]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        if proc.poll() is not None:
            return {"ok": False, "error": "sslocal 啟動失敗（節點/加密方式可能有誤）"}
        r = subprocess.run(
            ["curl", "-s", "-m", str(timeout), "--socks5-hostname",
             f"127.0.0.1:{port}", "https://api.ipify.org"],
            capture_output=True, text=True,
        )
        ip = (r.stdout or "").strip()
        if ip:
            return {"ok": True, "exit_ip": ip[:60]}
        return {"ok": False, "error": "可連本地端口但無法經節點訪問外網（節點可能不可用/超時）"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)[:200]}
    finally:
        proc.terminate()


def stop(name: str) -> None:
    _ports.pop(name, None)
    p = _procs.pop(name, None)
    if p:
        try:
            p.terminate()
        except Exception:
            pass


def stop_all() -> None:
    for name in list(_procs):
        stop(name)
