"""Playwright/CloakBrowser 適配層。

把 Playwright 的 sync `Page` 適配成與老項目 CDP `Page` 同名的方法集，
使 `threads/*.py` 自動化模塊幾乎只改 import 就能複用。

擬人化（鼠標貝塞爾曲線、鍵盤節奏、滾動）由 CloakBrowser 的 humanize=True 原生提供，
因此本適配層的點擊/輸入直接走 Playwright 高層 API 即可，無需手寫模擬。
"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any

from playwright.sync_api import Error as PWError
from playwright.sync_api import Page as PWPage
from playwright.sync_api import TimeoutError as PWTimeout

from threads.errors import ElementNotFoundError

logger = logging.getLogger(__name__)

# select-all 在 macOS 用 Meta，其它平台用 Control
_SELECT_ALL = "Meta+A" if sys.platform == "darwin" else "Control+A"


class Page:
    """包裝 Playwright Page，暴露老 cdp.Page 的方法名與語義。"""

    def __init__(self, pw_page: PWPage) -> None:
        self._page = pw_page

    # ---- 底層直通 ----
    @property
    def raw(self) -> PWPage:
        return self._page

    # ---- 導航 / 加載 ----
    def navigate(self, url: str) -> None:
        logger.info("導航到: %s", url)
        try:
            self._page.goto(url, wait_until="domcontentloaded", timeout=60000)
        except PWTimeout:
            logger.warning("導航超時（繼續）: %s", url)
        except PWError as e:
            # 代理不通(ERR_PROXY_CONNECTION_FAILED)等導航錯誤：記錄但不拋，避免上層關掉窗口
            logger.warning("導航失敗（繼續，可能是代理不通）: %s — %s", url, str(e)[:120])

    def wait_for_load(self, timeout: float = 60.0) -> None:
        try:
            self._page.wait_for_load_state("load", timeout=timeout * 1000)
        except PWTimeout:
            logger.warning("等待頁面加載超時")

    def wait_dom_stable(self, timeout: float = 10.0, interval: float = 0.5) -> None:
        last = -1
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                cur = self.evaluate("document.body ? document.body.innerHTML.length : 0")
            except PWError:
                cur = None
            if cur and cur == last:
                return
            last = cur
            time.sleep(interval)

    # ---- JS 執行 ----
    def evaluate(self, expression: str, timeout: float = 30.0) -> Any:
        return self._page.evaluate(expression)

    def evaluate_function(self, function_body: str, *args: Any) -> Any:
        return self._page.evaluate(f"({function_body})()")

    # ---- 元素查找 ----
    def query_selector(self, selector: str):
        return self._page.query_selector(selector)

    def query_selector_all(self, selector: str) -> list:
        return self._page.query_selector_all(selector)

    def has_element(self, selector: str) -> bool:
        try:
            return self._page.query_selector(selector) is not None
        except PWError:
            return False

    def wait_for_element(self, selector: str, timeout: float = 30.0):
        try:
            return self._page.wait_for_selector(selector, timeout=timeout * 1000)
        except PWTimeout as e:
            raise ElementNotFoundError(selector) from e

    def get_elements_count(self, selector: str) -> int:
        try:
            return self._page.locator(selector).count()
        except PWError:
            return 0

    # ---- 點擊 ----
    def click_element(self, selector: str) -> None:
        loc = self._page.locator(selector)
        if loc.count() == 0:
            return
        el = loc.first
        try:
            el.scroll_into_view_if_needed(timeout=5000)
        except PWError:
            pass
        el.click(timeout=15000)

    def click_element_by_text(self, tag_selector: str, text: str) -> bool:
        """在 tag_selector 範圍內，按 textContent.strip()==text 精確匹配並點擊。"""
        target = text.strip()
        for el in self._page.query_selector_all(tag_selector):
            try:
                if (el.text_content() or "").strip() == target:
                    el.scroll_into_view_if_needed(timeout=5000)
                    el.click(timeout=15000)
                    return True
            except PWError:
                continue
        return False

    # ---- 輸入 ----
    def input_text(self, selector: str, text: str) -> None:
        self._page.fill(selector, text)

    def input_content_editable(self, selector: str, text: str) -> None:
        """向 contenteditable（Threads Lexical 編輯器）輸入文本。

        ⚠️ 老項目曾出現「打到錯誤文字框」的 bug，這裡顯式點擊定位的元素來聚焦，
        並校驗 activeElement 確實是 contenteditable，再開始打字。
        """
        el = self.wait_for_element(selector, timeout=15)
        try:
            el.scroll_into_view_if_needed(timeout=5000)
        except PWError:
            pass
        el.click(timeout=15000)  # 聚焦到正確的編輯框
        time.sleep(0.15)

        active_ok = self.evaluate(
            "(() => { const a = document.activeElement;"
            " return !!a && (a.isContentEditable || a.getAttribute('contenteditable')==='true'); })()"
        )
        if not active_ok:
            logger.warning("input_content_editable: activeElement 非 contenteditable，重試聚焦")
            el.click(timeout=15000)
            time.sleep(0.15)

        # 全選清空
        self._page.keyboard.press(_SELECT_ALL)
        self._page.keyboard.press("Backspace")
        time.sleep(0.1)

        # 逐字輸入（humanize 負責節奏）；換行轉 Enter
        for ch in text:
            if ch == "\n":
                self._page.keyboard.press("Enter")
            else:
                self._page.keyboard.type(ch)

    # ---- 取值 ----
    def get_element_text(self, selector: str) -> str | None:
        try:
            return self._page.text_content(selector)
        except PWError:
            return None

    def get_element_attribute(self, selector: str, attr: str) -> str | None:
        try:
            return self._page.get_attribute(selector, attr)
        except PWError:
            return None

    # ---- 滾動 ----
    def scroll_by(self, x: int, y: int) -> None:
        self.evaluate(f"window.scrollBy({x}, {y})")

    def scroll_to(self, x: int, y: int) -> None:
        self.evaluate(f"window.scrollTo({x}, {y})")

    def scroll_to_bottom(self) -> None:
        self.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    def scroll_element_into_view(self, selector: str) -> None:
        self.evaluate(
            f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
            f" if (el) el.scrollIntoView({{behavior:'smooth', block:'center'}}); }})()"
        )

    def scroll_nth_element_into_view(self, selector: str, index: int) -> None:
        self.evaluate(
            f"(() => {{ const els = document.querySelectorAll({json.dumps(selector)});"
            f" if (els[{index}]) els[{index}].scrollIntoView("
            f"{{behavior:'smooth', block:'center'}}); }})()"
        )

    def get_scroll_top(self) -> int:
        r = self.evaluate(
            "window.pageYOffset || document.documentElement.scrollTop"
            " || document.body.scrollTop || 0"
        )
        return int(r) if r else 0

    def get_viewport_height(self) -> int:
        r = self.evaluate("window.innerHeight")
        return int(r) if r else 768

    def get_viewport_size(self) -> dict:
        try:
            return {
                "width": int(self.evaluate("window.innerWidth") or 1366),
                "height": int(self.evaluate("window.innerHeight") or 768),
            }
        except PWError:
            return {"width": 1366, "height": 768}

    def mouse_wheel(self, delta_x: float, delta_y: float) -> None:
        self._page.mouse.wheel(delta_x, delta_y)

    def scroll_wheel_human(self, delta_y: int, read_pause: bool = True) -> None:
        from threads.wheel_scroll import scroll_feed_human
        scroll_feed_human(self, viewport_height=self.get_viewport_height(), total_px=delta_y)

    def dispatch_wheel_event(self, delta_y: float) -> None:
        self.evaluate(
            f"(() => {{ const t = document.documentElement;"
            f" t.dispatchEvent(new WheelEvent('wheel', {{deltaY:{delta_y}, bubbles:true}})); }})()"
        )

    # ---- 鼠標 / 鍵盤 ----
    def mouse_move(self, x: float, y: float) -> None:
        self._page.mouse.move(x, y)

    def mouse_click(self, x: float, y: float, button: str = "left") -> None:
        self._page.mouse.click(x, y, button=button)

    def type_text(self, text: str, delay_ms: int = 50) -> None:
        self._page.keyboard.type(text, delay=delay_ms)

    def press_key(self, key: str) -> None:
        self._page.keyboard.press(key)

    # ---- 文件上傳 ----
    def set_file_input(self, selector: str, files: list[str]) -> None:
        self._page.set_input_files(selector, files)

    # ---- 雜項 ----
    def inject_stealth(self) -> None:
        # CloakBrowser 原生反檢測，無需手動注入
        pass

    def remove_element(self, selector: str) -> None:
        self.evaluate(
            f"(() => {{ const el = document.querySelector({json.dumps(selector)});"
            f" if (el) el.remove(); }})()"
        )

    def hover_element(self, selector: str) -> None:
        try:
            self._page.hover(selector, timeout=5000)
        except PWError:
            pass

    def select_all_text(self, selector: str) -> None:
        try:
            self._page.focus(selector)
            self._page.keyboard.press(_SELECT_ALL)
        except PWError:
            pass

    def screenshot_element(self, selector: str, padding: int = 0) -> bytes:
        try:
            return self._page.locator(selector).first.screenshot()
        except PWError:
            return b""

    def close(self) -> None:
        try:
            self._page.close()
        except PWError:
            pass
