"""App 配置與路徑。

★ 隔離紅線：所有用戶數據都在 CONFIG_DIR（~/.threads-app）下。
   老項目使用各自獨立的配置目錄，本項目絕不讀寫它，兩者完全隔離。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# 路徑（全部位於隔離目錄 ~/.threads-app/）
# ---------------------------------------------------------------------------
CONFIG_DIR = Path.home() / ".threads-app"

ACCOUNTS_PATH = CONFIG_DIR / "accounts.json"
PROFILES_BROWSER_DIR = CONFIG_DIR / "profiles"   # 每賬號的瀏覽器持久化 profile
DB_PATH = CONFIG_DIR / "data.db"
SETTINGS_PATH = CONFIG_DIR / "settings.json"
REPORTS_DIR = CONFIG_DIR / "reports"             # 生成的 docx 報告存放處
LOGS_DIR = CONFIG_DIR / "logs"                   # 運行日誌（放用戶數據目錄，抗重啟；按天輪轉）

# 項目內路徑（代碼 / campaign profiles）
PROJECT_ROOT = Path(__file__).parent.parent
CAMPAIGN_PROFILES_DIR = PROJECT_ROOT / "profiles"
WEB_DIST_DIR = PROJECT_ROOT / "web" / "dist"

# FastAPI
APP_HOST = "0.0.0.0"
APP_PORT = 5678

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
DEFAULT_SETTINGS = {
    "api_key": "",
    "auth_token": "",   # Bearer 鑒權（第三方網關用），優先於 api_key
    "api_base_url": "",
    "model": "claude-sonnet-4-6",
    "default_profile": "",
    "seed_delay": 30,
    "seed_max_comments": 10,
    "seed_search_type": "recent",
    "nurture_scroll_rounds": 5,
    "nurture_like_count": 5,
    "nurture_comment_count": 1,
    # 監控（公開賬號 + 釘釘推送）
    "monitor_enabled": False,
    "monitor_node": None,          # 監控代理節點（解析後的 dict）
    "monitor_local_port": 0,       # 監控 sslocal 本地端口
    "monitor_interval_min": 4,
    "monitor_jitter_sec": 90,
    "monitor_fetch_n": 15,
    "monitor_ai_suggest": True,     # 監控到「回覆」時，額外推一條 賬號風格建議評論
    "monitor_ai_model": "claude-haiku-4-5-20251001",  # 建議評論用的模型（留空則用全局 model）
    "dingtalk_webhook": "",
    "dingtalk_secret": "",
    "dingtalk_keyword": "",
    "dingtalk_at_mobile": "",       # @我的釘釘手機號
    # 評論表現分析:默認抓取會話賬號(已登錄運營賬號,用於繞過匿名登錄牆)
    "report_reader_account": "",
}


def ensure_dirs() -> None:
    """確保隔離目錄與子目錄存在。"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_BROWSER_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def slug(name: str) -> str:
    """把賬號名轉成安全的目錄名（用於瀏覽器 profile 目錄）。"""
    s = re.sub(r"[^\w\-]+", "_", name.strip(), flags=re.UNICODE)
    return s.strip("_") or "account"


def browser_profile_dir(name: str) -> Path:
    """某賬號的 CloakBrowser 持久化 profile 目錄。"""
    d = PROFILES_BROWSER_DIR / slug(name)
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_settings() -> dict:
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            return {**DEFAULT_SETTINGS, **saved}
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)


def save_settings(data: dict) -> None:
    ensure_dirs()
    merged = {**load_settings(), **data}
    SETTINGS_PATH.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )
