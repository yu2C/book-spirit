"""E2E 共用 fixture：真的 uvicorn server + 真的 Chrome，backend 換成 MagicMock。

- live_server 整個 session 只開一次（開 server 要時間）。
- fake_backend 每個測試重新建立，避免上一個測試設的 side_effect 漏到下一個（順序相依是 flaky 的常見來源）。
"""

import os
import socket
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import uvicorn

SOURCE_DOC = {
    "text": "專長無法被教授，但能透過實作與師徒傳承學習。",
    "score": 0.91,
    "chapter": "第一章　積累財富",
    "heading": "累積專長",
    "page": 13,
    "book_title": "納瓦爾寶典",
    "chunk_id": 37,
}


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.fixture(scope="session")
def live_server(app_module):
    app_module.query_logger.enabled = False
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app_module.app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 8
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        server.should_exit = True
        thread.join(timeout=2)
        pytest.fail("FastAPI test server did not start")

    yield f"http://127.0.0.1:{port}"

    server.should_exit = True
    thread.join(timeout=5)


GOLDEN_CASES = {
    "version": 2,
    "cases": [
        {
            "id": "g-single",
            "category": "單點事實",
            "split": "dev",
            "question": "什么是专长？",
            "book_id": "naval-almanac",
            "must_contain_any": ["专长指的是无法通过培训获得"],
        },
        {
            "id": "g-multi",
            "category": "跨章節",
            "split": "dev",
            "question": "杠杆和判断力有什么关系？",
            "book_id": "naval-almanac",
            "must_contain_any": ["杠杆是判断力的倍增器", "判断力来自经验"],
            "must_contain_groups": [["杠杆是判断力的倍增器"], ["判断力来自经验"]],
        },
        {
            "id": "g-refuse",
            "category": "拒答",
            "split": "dev",
            "question": "今天台北天气怎么样？",
            "book_id": "naval-almanac",
            "must_contain_any": [],
            "expect_refusal": True,
        },
    ],
}


def golden_doc(text: str, chunk_id: int = 1) -> dict:
    return {"text": text, "score": 0.8, "chapter": "第一章", "page": 1, "chunk_id": chunk_id}


@pytest.fixture
def golden_files(app_module, tmp_path, monkeypatch):
    """題庫指向測試用的 3 題；報告路徑指向空的 tmp 目錄（測試要報告時自己寫檔）。"""
    import json

    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(GOLDEN_CASES, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(app_module, "GOLDEN_CASES_PATH", cases)
    monkeypatch.setattr(app_module, "GOLDEN_REPORT_PATH", tmp_path / "report.json")
    monkeypatch.setattr(app_module, "GOLDEN_COMPARE_PATH", tmp_path / "compare.json")
    return tmp_path


@pytest.fixture
def fake_backend(app_module, live_server):
    """每個測試一個乾淨的 mock backend；測試自己改 return_value / side_effect。"""
    backend = MagicMock()
    backend.check_ollama_health.return_value = True
    backend.retrieve.return_value = [dict(SOURCE_DOC)]
    backend.ask.return_value = {
        "question": "什麼是專長？",
        "answer": "專長是無法被教授、但可以透過實作學到的能力。[1]",
        "sources": [
            {
                "title": SOURCE_DOC["book_title"],
                "chapter": SOURCE_DOC["chapter"],
                "heading": SOURCE_DOC["heading"],
                "page": SOURCE_DOC["page"],
                "score": SOURCE_DOC["score"],
                "text_preview": SOURCE_DOC["text"],
                "chunk_id": SOURCE_DOC["chunk_id"],
            }
        ],
        "time_elapsed": 0.2,
        "llm_time": 0.1,
        "backend": "native",
        "token_usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        "stage_timings": {
            "retrieve_seconds": 0.05,
            "prompt_build_seconds": 0.05,
            "llm_seconds": 0.1,
            "total_seconds": 0.2,
        },
    }
    previous = app_module.backends
    app_module.backends = {"native": backend}
    yield backend
    app_module.backends = previous


ARTIFACT_DIR = Path(os.getenv("E2E_ARTIFACT_DIR", "test-artifacts"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """測試失敗時存截圖 + HTML，CI 上下載 artifact 就能看到失敗當下的畫面。"""
    outcome = yield
    report = outcome.get_result()
    driver = item.funcargs.get("driver") if hasattr(item, "funcargs") else None
    if report.when == "call" and report.failed and driver is not None:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        stem = ARTIFACT_DIR / item.name.replace("/", "_")
        driver.save_screenshot(f"{stem}.png")
        Path(f"{stem}.html").write_text(driver.page_source, encoding="utf-8")


@pytest.fixture
def driver():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,1000")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    if os.getenv("CHROME_BIN"):  # 本機 Chrome 不在預設路徑時用
        options.binary_location = os.environ["CHROME_BIN"]
    driver = webdriver.Chrome(options=options)
    try:
        yield driver
    finally:
        driver.quit()
