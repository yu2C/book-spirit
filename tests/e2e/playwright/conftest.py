"""Playwright 版 E2E 的設定。server 與 fake_backend 共用上一層 tests/e2e/conftest.py。

pytest-playwright 會提供 browser / context / page fixture；失敗截圖與 trace 用它內建的 CLI 參數：
    --screenshot only-on-failure --tracing retain-on-failure --output test-artifacts/playwright
"""

import os

import pytest


@pytest.fixture(scope="session")
def base_url(live_server):
    """讓 page.goto("/demo") 自動接到測試用 server。"""
    return live_server


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    # 系統已經裝好 Chromium、但版本跟 playwright 套件不同時，指向它就不用再下載
    if os.getenv("PW_CHROMIUM_PATH"):
        return {**browser_type_launch_args, "executable_path": os.environ["PW_CHROMIUM_PATH"]}
    return browser_type_launch_args
