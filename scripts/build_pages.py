"""建 GitHub Pages 展示版（mock）：把 /demo 頁面 + 瀏覽器內假後端 + 測試報告放進一個靜態資料夾。

    uv run python scripts/build_pages.py --out _site
    uv run python scripts/build_pages.py --out _site --reports test-reports --base-url https://<user>.github.io/book-spirit/

頁面主程式（api/static/index.html）不改一行，只在前面插入 mock-api.js 和一條說明列。
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval.golden import load_test_cases  # noqa: E402

REPO_URL = "https://github.com/yu2C/book-spirit"
SCRIPT_TAG = "    <script>\n"

BANNER = """
    <div class="mock-banner" data-testid="mock-banner">
      <strong>Mock 展示版</strong>
      <span>GitHub Pages 跑不了 FastAPI、Qdrant 和 Ollama，所以這裡的回應全部來自瀏覽器內的假後端，書本片段與分數都是示範用。
      切換情境，看看網站怎麼處理各種狀況：</span>
      <label>情境 <select data-testid="mock-scenario"></select></label>
      <a href="reports/">測試報告</a>
      <a href="__REPO__">原始碼</a>
    </div>
""".replace("__REPO__", REPO_URL)

BANNER_CSS = """
      .mock-banner { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px;
        padding: 10px 28px; background: #18303a; color: #f6f3eb; font-size: 0.88rem; line-height: 1.5; }
      .mock-banner a { color: #f3c654; font-weight: 700; }
      .mock-banner select { width: auto; height: auto; margin-left: 6px; padding: 4px 8px; border-radius: 6px; font-size: 0.88rem; }
"""


def build_demo(out: Path) -> None:
    page = (ROOT / "api" / "static" / "index.html").read_text(encoding="utf-8")
    if SCRIPT_TAG not in page or "<body>" not in page or "</style>" not in page:
        raise SystemExit("index.html 結構變了，build_pages.py 需要更新插入點")
    page = page.replace("</style>", BANNER_CSS + "    </style>", 1)
    page = page.replace("<body>", "<body>" + BANNER, 1)
    page = page.replace(SCRIPT_TAG, '    <script src="mock-api.js"></script>\n' + SCRIPT_TAG, 1)
    page = page.replace(
        '<a href="/docs">Swagger</a><a href="/health">Health</a>',
        f'<a href="reports/">Reports</a><a href="{REPO_URL}">GitHub</a>',
    )
    page = page.replace(
        "<title>Book Spirit - Evidence-first RAG</title>",
        "<title>Book Spirit - Evidence-first RAG (mock)</title>",
    )
    (out / "index.html").write_text(page, encoding="utf-8")
    shutil.copy(ROOT / "site" / "mock-api.js", out / "mock-api.js")

    # 金標選單只放 dev 題、只放題目，不放答案片段（跟 /golden/cases 一樣）
    cases = [
        {
            "id": c.get("id"),
            "category": c.get("category"),
            "split": c.get("split") or "dev",
            "question": c.get("question"),
            "book_id": c.get("book_id"),
            "expect_refusal": bool(c.get("expect_refusal")),
            "group_count": len([g for g in c.get("must_contain_groups") or [] if g]),
        }
        for c in load_test_cases(split="dev")
    ]
    (out / "golden-cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")


def build_reports(out: Path, reports: Path | None, base_url: str) -> None:
    dest = out / "reports"
    dest.mkdir(exist_ok=True)
    items = []
    if reports and reports.is_dir():
        shutil.copytree(reports, dest, dirs_exist_ok=True)
        for report in sorted(dest.glob("*.html")):
            if report.name != "index.html":
                items.append(f'<li><a href="{report.name}">{html.escape(report.stem)}</a></li>')
        traces = sorted(dest.rglob("trace.zip"))
        if traces:
            items.append(
                "<li>Playwright traces（在 trace.playwright.dev 回放每一步的 DOM、網路、console）<ul>"
            )
            for trace in traces:
                rel = trace.relative_to(out).as_posix()
                link = (
                    f"https://trace.playwright.dev/?trace={quote(base_url.rstrip('/') + '/' + rel, safe='')}"
                    if base_url
                    else trace.relative_to(dest).as_posix()
                )
                name = trace.parent.name.removeprefix("tests-e2e-playwright-").removesuffix("-chromium")
                label = html.escape(name.replace("-py-test-", " · ").replace("-", " "))
                items.append(f'<li><a href="{link}">{label}</a></li>')
            items.append("</ul></li>")
    body = "\n".join(items) or "<li>這次建置沒有附報告（本機建置時正常）。</li>"
    (dest / "index.html").write_text(
        f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Book Spirit test reports</title>
<style>body{{font-family:system-ui,sans-serif;max-width:52rem;margin:40px auto;padding:0 16px;line-height:1.7;color:#18303a;background:#f6f3eb}}a{{color:#087f83}}</style>
</head><body>
<h1>Book Spirit 測試報告</h1>
<p>由 GitHub Actions 在部署這個網站時產生。測試對的是真的 FastAPI 程式，後端（Qdrant、Ollama）用 mock 取代；
說明見 <a href="{REPO_URL}/blob/main/docs/TESTING.md">docs/TESTING.md</a>。</p>
<ul>
{body}
</ul>
<p><a href="../">← 回到展示頁</a></p>
</body></html>
""",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "_site")
    parser.add_argument(
        "--reports", type=Path, default=None, help="pytest-html 報告與 trace 的資料夾"
    )
    parser.add_argument("--base-url", default="", help="網站的公開網址，用來組 trace viewer 連結")
    args = parser.parse_args()

    if args.out.exists():
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True)
    build_demo(args.out)
    build_reports(args.out, args.reports, args.base_url)
    print(f"✅ Pages 網站建置完成：{args.out}")


if __name__ == "__main__":
    main()
