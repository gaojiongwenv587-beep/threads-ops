"""人類滾輪模擬（Playwright 版）。

老項目用 CDP Input.dispatchMouseEvent(mouseWheel)，這裡改用適配層的 page.mouse_wheel()
（底層 Playwright page.mouse.wheel）。CloakBrowser humanize 額外提供物理擬真。
"""

from __future__ import annotations

import logging
import random
import time

logger = logging.getLogger(__name__)


def scroll_feed_human(page, viewport_height: int, total_px: int) -> None:
    """模擬人類滾動 Feed：ease-in-out 分步、隨機停讀、偶爾回滾。

    Args:
        page: 適配層 Page（需有 mouse_wheel 方法）。
        viewport_height: 視口高度（保留參數，行為節奏用）。
        total_px: 目標滾動總像素（向下為正）。
    """
    if total_px == 0:
        return

    direction = 1 if total_px > 0 else -1
    abs_px = abs(total_px)
    n_steps = random.randint(8, 15)

    raw_weights = []
    for i in range(n_steps):
        t_mid = ((i / n_steps) + ((i + 1) / n_steps)) / 2.0
        raw_weights.append(6 * t_mid * (1 - t_mid) + random.uniform(-0.05, 0.05))
    total_weight = sum(raw_weights)
    deltas = [max(1, int(abs_px * w / total_weight)) for w in raw_weights]
    deltas[-1] += abs_px - sum(deltas)

    steps_since_pause = 0
    pause_threshold = random.randint(2, 4)

    for i, delta in enumerate(deltas):
        try:
            page.mouse_wheel(0, direction * delta)
        except Exception as e:
            logger.debug("mouse_wheel 發送失敗: %s", e)
            return

        steps_since_pause += 1
        time.sleep(random.uniform(0.016, 0.050))

        if steps_since_pause >= pause_threshold and random.random() < 0.30:
            time.sleep(random.uniform(1.0, 4.0))
            steps_since_pause = 0
            pause_threshold = random.randint(2, 4)

        if i < n_steps - 2 and random.random() < 0.15:
            try:
                page.mouse_wheel(0, -direction * random.randint(60, 150))
            except Exception:
                pass
            time.sleep(random.uniform(0.5, 1.5))
