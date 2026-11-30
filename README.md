# Book Spirit

[![CI](https://github.com/yu2C/book-spirit/actions/workflows/ci.yml/badge.svg)](https://github.com/yu2C/book-spirit/actions/workflows/ci.yml)

Side project：**用一本書練 RAG**——入庫、檢索、帶引用問答、把心得存 SQLite。  
不是產品；目的是搞懂各層怎麼接。

**線上展示（mock 後端）：** https://yu2c.github.io/book-spirit/ （頁面、情境切換、測試報告；說明見 [docs/TESTING.md](docs/TESTING.md#github-pages-展示版mock)）  
**給審閱者：** [docs/REVIEW.md](docs/REVIEW.md)（5 分鐘閱讀路徑、重點檔案、驗證指令）

| 文件 | 內容 |
|------|------|
| [docs/REVIEW.md](docs/REVIEW.md) | 審閱指南、履歷描述參考 |
| 本檔 | 安裝、名詞、API |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 模組與資料流 |
| [docs/LEARNING.md](docs/LEARNING.md) | 學習筆記（名詞、向量庫、取捨） |
| [QUICKSTART_READING.md](QUICKSTART_READING.md) | `chat.py` 指令 |
| [docs/TESTING.md](docs/TESTING.md) | 測試分層、E2E 情境、flaky test 怎麼修 |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Docker / CI（可選） |
| [docs/RELEASE_CHECKS.md](docs/RELEASE_CHECKS.md) | 上線前五項檢查（功能 / 性能 / 質量 / 安全 / 成本） |

---

## 快速開始

Repo 內附 `sample_books/naval-almanac.pdf`，`book_id` 為 **`naval-almanac`**。

```bash
brew install uv ollama
cd book-spirit
uv sync --group langchain
ollama pull qwen2.5:7b-instruct-q4_K_M
ollama serve   # 另開終端

uv run python scripts/build_index.py --book naval-almanac
uv run python scripts/chat.py
```

支援格式見 `ingest/formats.py`（PDF、EPUB、DOCX、MD 等）。其他 PDF 勿 commit。

---

## Pipeline 概覽

```mermaid
flowchart LR
    Src[PDF/EPUB/MD] --> MD[Markdown]
    MD --> Chunk[分塊]
    Chunk --> Qdrant[(Qdrant)]
    Chunk --> BM25[BM25 檔]
    Qdrant --> Retrieve[檢索]
    BM25 --> Retrieve
    Retrieve --> LLM[Ollama]
    LLM --> Answer[回答 + 引用]
    Answer --> SQLite[(SQLite /save)]
```

**Ingest：** `ingest/converter.py` → `chunker.py` → `indexer.py`（入口 `scripts/build_index.py`）  
**RAG：** `core/pipeline.py`（`NativeRAG`），預設 `hybrid_rerank` + fallback 梯子  
**問答：** `chat.py` / API 預設 `langgraph` backend（圖結構在 `integrations/langgraph.py`，節點共用 `core/ask_orchestrator.py`）  
**筆記：** `memory/store.py`，與向量索引分開

細節見 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 名詞（簡表）

| 詞 | 意思 |
|----|------|
| **RAG** | 先搜書內段落，再交 LLM 生成 |
| **Embedding** | BGE-small-zh；查詢加 `query:` 前綴 |
| **vector / hybrid / hybrid_rerank** | 純向量 → 向量+BM25(RRF) → 再加 cross-encoder 精排（預設） |
| **top_k** | 送進 LLM 的段落數（預設 5） |
| **Qdrant** | 本地向量庫，`qdrant_storage/`，多書分 collection |
| **Memory** | SQLite 筆記，重建索引不會刪 |

RRF、為何選 Qdrant、chunker 對照 → [docs/LEARNING.md](docs/LEARNING.md)

---

## API

```bash
ollama serve
uv run python -m api
# http://127.0.0.1:8000/docs
# http://127.0.0.1:8000/demo  # 薄問答網站
# http://127.0.0.1:8000/health
```

Docker Compose 啟動後可先檢查：

```bash
docker compose up -d
curl http://127.0.0.1:8000/health
```

純檢索（不呼叫 LLM）：

```bash
curl -s -X POST http://127.0.0.1:8000/search \
  -H "Content-Type: application/json" \
  -d '{"question": "什麼是專長？", "top_k": 3}' | python -m json.tool
```

問答：

```bash
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "如何不靠運氣致富？", "book_id": "naval-almanac"}' | python -m json.tool
```

`book_id`、`chapter`、`retrieval_strategy` 等見 Swagger。

金標評分：`GET /golden/cases`、`POST /golden/score {"case_id": "..."}`、`GET /golden/report`；`/demo` 的「金標題」選單會用同一組端點。見 [docs/TESTING.md](docs/TESTING.md#金標評分整合)。

`/ask` 回應現在也會帶 `token_usage`（來自 Ollama `prompt_eval_count` / `eval_count`）與 `stage_timings`，方便看成本與瓶頸。

---

## 評測

```bash
uv run python scripts/eval.py --preview                 # 人工看 top-k
uv run python scripts/eval.py --golden                  # 金標 eval/test_cases.json
uv run python scripts/eval.py --golden --judge-answers  # 連 answer 一起跑（需 Ollama）
```

金標 51 題（dev 39 / heldout 12），含單點事實、同義改寫、繁體提問、跨章節多段、比較、列舉、拒答。
多段題用 `must_contain_groups`：每組都要出現在 top-k 才算 pass。heldout 平時不跑、不拿來調參。

```bash
uv run python scripts/eval.py --golden --compare --no-fallback --top-k 5   # 三種策略並排（dev）
uv run python scripts/eval.py --golden --split heldout --top-k 5           # 定版時才跑
```

預設只評**檢索**；加 `--judge-answers` 會再跑 `/ask` 生成，輸出 answer baseline 與 hallucination baseline（目前是 heuristic，不是最終真值裁判）。

一鍵入庫 + 預覽：`bash etl/run_pipeline.sh`

瀏覽器 smoke（網站 → `/search` → 來源證據；不啟動 Ollama）：

```bash
RUN_SELENIUM=1 RAG_SKIP_INIT=1 uv run pytest -q tests/e2e -m e2e
```

Selenium locator 收在 Page Object，測試斷言只比對來源數量與核心內容，不綁定 CSS 換行。

---

## 目錄

| 路徑 | 職責 |
|------|------|
| `ingest/` | 轉檔、分塊、建索引 |
| `core/` | 檢索、pipeline、ask 編排 |
| `memory/` | SQLite 筆記 |
| `api/` | FastAPI |
| `integrations/` | LangChain / LangGraph（薄包裝，對照用） |
| `scripts/` | `build_index`、`chat`、`eval` |

---

## 常見問題

**Ollama 連不上？** 另開終端 `ollama serve`；模型預設 `qwen2.5:7b-instruct-q4_K_M`（`.env` 可改 `OLLAMA_MODEL`）。

**檢索結果差？** `eval.py --golden` 或 `--preview` → 調 chunk / `RETRIEVAL_STRATEGY` → `build_index.py --book <id> --force`。

**LangChain 相關 import 失敗？** `uv sync --group langchain`。

**資料在哪？** `qdrant_storage/`、`data/reading_memory.db`、`outputs/`（皆不提交 Git）。
