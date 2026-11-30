# 測試說明

這份文件說明 book-spirit 的測試怎麼分層、每一層在保護什麼，以及 flaky test（時好時壞的測試）怎麼產生、怎麼修。

## 分層

| 層 | 位置 | 測什麼 | 需要什麼 | CI |
|----|------|--------|----------|----|
| Unit | `tests/test_*.py`（API 以外） | chunker、RRF、fallback 梯子、query planner 等純邏輯 | 無 | ✓ |
| API | `tests/test_api.py`、`tests/test_api_validation.py` | HTTP 契約：狀態碼、回應欄位、輸入驗證、錯誤碼 | 無（backend 用 `MagicMock`） | ✓ |
| E2E（瀏覽器） | `tests/e2e/`（Selenium）、`tests/e2e/playwright/`（Playwright） | 使用者在 `/demo` 看到的東西 | Chrome / Chromium；backend 仍是 mock | ✓ |
| Golden eval | `scripts/eval.py --golden` | 真實檢索品質 | Qdrant 索引、embedding 模型 | ✗（本機） |

越下面越貴、越慢、越容易壞，所以數量刻意越少。LLM 與向量庫在 CI 一律 mock：測試要驗的是「程式對各種回應的處理是否正確」，不是「模型今天回答得好不好」，後者交給 golden eval。

## 怎麼跑

```bash
# Unit + API（不需要 Ollama）
RAG_SKIP_INIT=1 CHUNKER_MODE=native USE_RERANK=false uv run pytest -q -m "not e2e"

# 瀏覽器 E2E（需要 Chrome；Selenium Manager 會自動抓對應版本的 chromedriver）
RUN_SELENIUM=1 RAG_SKIP_INIT=1 uv run pytest -q tests/e2e -m e2e

# Chrome 不在預設路徑時
CHROME_BIN=/path/to/chrome RUN_SELENIUM=1 RAG_SKIP_INIT=1 uv run pytest -q tests/e2e --ignore=tests/e2e/playwright

# Playwright 版（第一次先下載瀏覽器）
uv run playwright install chromium
RUN_PLAYWRIGHT=1 RAG_SKIP_INIT=1 uv run pytest -q tests/e2e/playwright

# 想看瀏覽器實際操作
RUN_PLAYWRIGHT=1 RAG_SKIP_INIT=1 uv run pytest tests/e2e/playwright --headed --slowmo 300
```

失敗時的證據：

- Selenium：conftest 的 hook 把截圖與 HTML 存到 `test-artifacts/`，CI 上下載 `e2e-failure-artifacts`。
- Playwright：`--screenshot only-on-failure --tracing retain-on-failure` 會存 trace，CI 上下載 `playwright-failure-artifacts`，本機用 `uv run playwright show-trace <trace.zip>` 打開，可以逐步看每個動作前後的 DOM、網路請求與 console。

## E2E 情境

`tests/e2e/test_demo_flows.py`（Selenium）與 `tests/e2e/playwright/test_demo_flows_pw.py`（Playwright）是同一組情境。每個測試只改 `fake_backend` 的行為，就能在瀏覽器裡重現一種真實狀況：

| 情境 | 怎麼造出來 | 驗證 |
|------|-----------|------|
| 檢索 + 生成 | 預設 mock | 顯示回答與來源；送出的 `temperature` 是 0 |
| 找不到證據 | `retrieve.return_value = []` | 顯示「沒有找到相關證據」 |
| 向量庫掛掉 | `retrieve.side_effect = RuntimeError` | 錯誤狀態 + 可讀訊息，不留舊結果 |
| Ollama 沒開 | `check_ollama_health = False` | 提示 `ollama serve`，且沒呼叫 LLM |
| 422 驗證錯誤 | 用 JS 塞一個 `top_k=0` 選項（模擬被竄改的 client） | 顯示 `top_k: ...`，不是 `[object Object]` |
| 空白問題 | 只輸入空白 | 前端直接擋下，請求沒送出 |
| XSS | 來源文字含 `<img onerror>`、`<script>` | 當純文字顯示，DOM 裡沒有被插入的標籤 |
| 重複送出 | 後端卡住時再送一次表單 | 按鈕停用；後端只被呼叫一次 |
| 反向代理回 502 HTML（僅 Playwright） | `page.route()` 攔截請求，回 HTML | 顯示「伺服器回傳非 JSON 內容」 |
| 網路斷線（僅 Playwright） | `route.abort("connectionrefused")` | 顯示「連不上伺服器」 |
| 請求內容契約（僅 Playwright） | `page.expect_request()` | 送出的 JSON 跟表單一致 |

### 這次修掉的 bug（先寫紅燈測試，再修）

把 `api/` 換回修改前的版本再跑 Playwright 版：13 個測試裡 6 個失敗（驗證錯誤、空白問題、重複送出、陣列 detail、502 HTML、斷線），修完後 13 個全過。

1. **422 顯示 `[object Object]`**：FastAPI 驗證錯誤的 `detail` 是陣列，前端直接 `new Error(detail)`。改成 `readError()`，字串、陣列、非 JSON 三種都處理。
2. **API 接受空白問題和 `top_k <= 0`**：空字串會一路送進 retriever 和 LLM。`SearchRequest` / `AskRequest` 加上 `strip_whitespace + min_length=1` 與 `1 <= top_k <= 50`。
3. **可以繞過停用的按鈕重複送出**：`disabled` 只擋滑鼠點按鈕，`form.requestSubmit()` 照樣觸發 submit。handler 開頭加上 `if (submit.disabled) return;`。拿掉這行再跑，後端會被呼叫兩次。

## 金標評分整合

金標題庫（`eval/test_cases.json`，格式與題目由 eval 端維護）同時接到 API、網站與 CI：

| 位置 | 做什麼 |
|------|--------|
| `eval/schema.py` + `tests/test_golden_schema.py` | 契約測試：欄位型別、split 只能 dev/heldout、拒答題不能有證據、heldout 佔 15～35%、id 不重複。vault 題（`gold_file_groups`、`quadrant`）也用同一套檢查，象限要跟 familiarity / grounding 一致；書本題可以沒有象限 |
| `GET /golden/cases` | 列題目，不含答案片段；預設只給 dev，`?split=heldout` 要明確指定 |
| `POST /golden/score` | 對一題跑檢索，直接呼叫 `eval/golden.py` 的 `score_case`，跟 `scripts/eval.py --golden` 同一套規則；用全文比對，不是 100 字的 `text_preview` |
| `GET /golden/report` | 讀 `scripts/eval.py --golden` / `--compare` 寫出的 JSON 報告 |
| `/demo` | 「金標題」選單 → 自動帶入問題並切到評分模式 → 顯示 PASS/FAIL、證據排名、證據組命中數，命中的來源卡片加框；下方顯示報告的各題型通過率與策略比較 |

CI 沒有向量索引和 embedding 模型（也連不到 Hugging Face），所以真正的檢索品質只能在有索引的機器上跑 `scripts/eval.py`；CI 驗的是「評分規則與畫面對各種結果的處理是否正確」，用 mock retriever 造出命中、漏掉、部分命中、拒答四種情況（`tests/test_golden_api.py`、`tests/e2e/playwright/test_golden_pw.py`、`tests/e2e/test_golden.py`）。

heldout 不放進網站選單是刻意的：網站是拿來邊看邊調的，heldout 留到最後驗收才跑，避免不知不覺對著它調參。

## GitHub Pages 展示版（mock）

`.github/workflows/pages.yml` 在 main 更新時部署一個靜態展示站：

- 首頁就是 `/demo`，頁面程式一行沒改，前面多載入 `site/mock-api.js`：它把 `window.fetch` 換掉，打到 `/search`、`/ask`、`/golden/*` 的請求改由瀏覽器內的假後端回應。這等於把測試裡的 `MagicMock` backend 搬進瀏覽器。
- 上方的「情境」選單可以切換正常、找不到證據、500、Ollama 沒開、422、502 HTML、斷線、慢速，親手看到 E2E 測試涵蓋的每一種狀況。情境會寫進網址（`?scenario=proxy502`），方便分享。
- `reports/` 放同一次建置跑出來的 pytest-html 報告，以及每個 Playwright 測試的 trace，可以在 trace.playwright.dev 逐步回放。
- 部署前會先對建好的靜態站跑 `tests/e2e/playwright/test_pages_site_pw.py`（掛在 `/book-spirit/` 子路徑，跟 github.io 一樣），沒過就不部署。PR 的 CI 也會跑這一步。

本機預覽：

```bash
uv run python scripts/build_pages.py --out _site
python -m http.server -d _site 8080   # 開 http://127.0.0.1:8080/
```

## Selenium 與 Playwright 對照

同一組情境兩邊都寫了一次。以下是寫的時候實際感受到的差別，數字來自 2026-11-30 在 Linux 雲端容器（4 CPU、headless Chromium）的實測。

| 面向 | Selenium | Playwright |
|------|----------|------------|
| 等待 | 自己寫 `WebDriverWait(...).until(條件)`；`find_element` 拿到的是當下的元素 | 動作（`click`、`fill`）會先等元素可操作；`expect(...)` 斷言會重試到成立 |
| 斷言 | 普通 `assert`，讀的是當下快照 | `expect(locator).to_have_text/count/class(...)`，斷言本身就是等待 |
| 元素參照 | `WebElement` 會過期（DOM 重繪後 `StaleElementReferenceException`） | `Locator` 是查詢描述，每次用都重新找，不會過期 |
| 網路層 | Selenium 4 要另接 CDP / BiDi 才能攔截請求 | `page.route()`、`expect_request()` 內建，502、斷線、請求內容都能測 |
| 失敗除錯 | 自己寫 hook 存截圖、HTML | 內建 trace：每一步的 DOM、網路、console 都能回放 |
| 瀏覽器驅動 | 需要跟瀏覽器版本對上的 chromedriver（Selenium Manager 會自動下載） | 套件版本綁定自己的瀏覽器版本，`playwright install` 一次裝好 |
| 生態與職缺 | 歷史長、語言多、Grid / Appium（行動裝置）都是同一套 WebDriver 協定 | 較新；行動裝置只有瀏覽器模擬，原生 App 仍要 Appium |
| 速度（本 repo 實測） | 雲端無法執行（見下） | 13 個情境約 5 秒，連跑 5 次都全過 |

實際踩到的對照點：

- **雲端容器裡 Selenium 跑不起來**：系統內的 chromedriver 是 147 版，Chromium 是 158 版，major 版本不同就拒絕連線，而容器又不能自動下載新版 driver。Playwright 只要指向已安裝的 Chromium（`PW_CHROMIUM_PATH`）就能跑。這正是 WebDriver 架構多一層 driver 的代價；Selenium 版改由 GitHub Actions（ubuntu-latest 內建對應版本）驗證。
- **失敗時的速度**：修改前的程式碼跑 Playwright 版，6 個失敗測試讓整包從 5 秒拉長到 30 秒。原因是 `expect` 要重試到預設 5 秒逾時才放棄。斷言自動重試的代價是：紅燈會變慢。
- **Playwright 不會自動救你**：`locator.count()`、`text_content()` 這類方法讀的是當下快照，不會等。flaky 示範的壞寫法就是用它們。

選哪個：要測行動 App、或團隊已有 Selenium Grid / Appium 基礎建設，用 Selenium（WebDriver）系；新的 Web 專案、需要攔截網路或要好除錯，用 Playwright。面試時能講出「等待模型」與「driver 版本綁定」這兩個差別，比背 API 有用。

## Flaky test

### 直覺

Flaky test 指的是程式碼沒改，測試卻有時過、有時不過。它的成本比「一直紅」還高：大家學會「紅了就重跑」，真的 bug 混在雜訊裡就被忽略了。

### 最常見的原因

| 原因 | 例子 | 解法 |
|------|------|------|
| 用時間猜狀態 | `click(); sleep(0.3); assert ...` | 等**條件**：`WebDriverWait(...).until(狀態完成)` |
| 測試之間共用狀態 | 上一個測試設的 `side_effect` 沒清掉 | 每個測試建新的 fixture（本 repo 的 `fake_backend`） |
| 依賴執行順序 | 單跑會過、整包跑會壞 | 用 `pytest-randomly` 打亂順序跑，把相依找出來 |
| 外部服務 | 真的打 Ollama、網路、時間 `now()` | mock 掉；把時間、亂數當參數注入 |
| 資源搶奪 | 固定 port、共用暫存檔 | `_free_port()`、`tmp_path` |
| 隱性的 retry 行為 | 回空結果時 fallback 會多呼叫 `retrieve` | 斷言前先搞清楚被測系統本身的呼叫次數 |

最後一列是這次寫測試時實際踩到的：重複送出測試一開始讓慢速 mock 回 `[]`，結果 `retrieve` 被呼叫兩次。原因不是重複送出，而是 fallback 梯子看到空結果又試了一次。

### 親眼看一次

`tests/e2e/test_flaky_demo.py`（Selenium）與 `tests/e2e/playwright/test_flaky_demo_pw.py`（Playwright）讓後端延遲在 0 到 0.6 秒之間隨機跳動，同一個情境寫兩種版本：

```bash
RUN_PLAYWRIGHT=1 RUN_FLAKY_DEMO=1 FLAKY_ATTEMPTS=20 RAG_SKIP_INIT=1 \
  uv run pytest tests/e2e/playwright/test_flaky_demo_pw.py -q
RUN_SELENIUM=1 RUN_FLAKY_DEMO=1 RAG_SKIP_INIT=1 uv run pytest tests/e2e/test_flaky_demo.py -q
```

- 壞寫法：固定等 0.3 秒再讀快照。延遲超過 0.3 秒的機率約一半（0～0.6 秒均勻分布），所以約一半失敗。
- 好寫法：等條件成立（Selenium 的 `WebDriverWait`、Playwright 的 `expect`）。

Playwright 版實測（每種各 20 次，跑三輪）：壞寫法失敗 10/20、11/20、13/20，好寫法 60/60 通過。Selenium 版因上述 driver 版本問題，在雲端尚未執行。

### 遇到 flaky 時的流程

1. **先重現**：同一個測試連跑 20～50 次（`FLAKY_ATTEMPTS=50` 或 shell 迴圈），算出失敗率。
2. **看失敗當下**：截圖、HTML、log（本 repo E2E 失敗會自動存）。
3. **分類**：對照上表，是時間、狀態、順序，還是外部依賴。
4. **修根因**，不要只加 retry。`pytest-rerunfailures` 這類自動重跑只能當暫時止血，而且要記錄是哪個測試、為什麼。
5. **暫時隔離**：真的修不了時，標成 quarantine（另一個 marker、不擋 merge），開 issue 追蹤，不要讓它無限期留在那裡。

## 沒有覆蓋的部分

- 反向代理回非 JSON（例如 502 HTML 頁）：`readError()` 有處理，但 E2E 沒有對應測試，因為 FastAPI 本身一定回 JSON。
- 真實 LLM 回答品質與幻覺：交給 `scripts/eval.py --golden --judge-answers`，需要本機 Ollama。
- 效能與負載：沒有測。
