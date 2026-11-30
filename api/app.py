"""Book Spirit REST API：/search、/ask、筆記。啟動：uv run python -m api"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from api.query_log import QueryLogger
from core.backends import build_rag_backend
from core.config import (
    BACKEND_NATIVE,
    DEFAULT_TOP_K,
    EMBEDDING_MODEL,
    OLLAMA_MODEL,
    SUPPORTED_BACKENDS,
    SearchFilters,
    resolve_retrieval_settings,
)
from core.pipeline import doc_to_source
from core.retrieval_service import search_once, search_with_fallback
from eval.golden import load_test_cases, score_case
from memory.store import ReadingMemory

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEFAULT_BACKEND = os.getenv("RAG_BACKEND", BACKEND_NATIVE)
SKIP_INIT = os.getenv("RAG_SKIP_INIT") == "1"
WEB_INDEX = Path(__file__).resolve().parent / "static" / "index.html"
ROOT_DIR = Path(__file__).resolve().parent.parent
GOLDEN_CASES_PATH = Path(os.getenv("GOLDEN_CASES_PATH", ROOT_DIR / "eval" / "test_cases.json"))
GOLDEN_REPORT_PATH = Path(os.getenv("GOLDEN_REPORT_PATH", ROOT_DIR / "golden_eval_report.json"))
GOLDEN_COMPARE_PATH = Path(
    os.getenv("GOLDEN_COMPARE_PATH", ROOT_DIR / "golden_compare_report.json")
)
MAX_TOP_K = 50

# 入口驗證：空白問題、不合理的 top_k 直接回 422，不送進 retriever / LLM。
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
TopK = Annotated[int, Field(ge=1, le=MAX_TOP_K)]


class AskRequest(BaseModel):
    question: Question
    top_k: TopK = DEFAULT_TOP_K
    temperature: float = 0.7
    backend: str = DEFAULT_BACKEND
    chapter: str | None = None
    heading: str | None = None
    book_title: str | None = None
    retrieval_mode: str | None = None
    use_rerank: bool | None = None
    retrieval_strategy: str | None = None
    use_memory: bool = True
    book_id: str | None = None
    save_note: bool = False
    note_take: str | None = None


class NoteCreateRequest(BaseModel):
    book_id: str
    my_take: str
    book_title: str = ""
    chapter: str = ""
    heading: str = ""
    quote: str = ""
    tags: str = ""
    chunk_id: int | None = None


class NoteResponse(BaseModel):
    id: int
    book_id: str
    book_title: str
    chapter: str
    heading: str
    quote: str
    my_take: str
    tags: str
    chunk_id: int | None = None
    created_at: str
    updated_at: str


class ProfileRequest(BaseModel):
    profile_text: str


class ProfileResponse(BaseModel):
    profile_text: str
    notes_count: int


class SearchRequest(BaseModel):
    question: Question
    top_k: TopK = DEFAULT_TOP_K
    backend: str = DEFAULT_BACKEND
    chapter: str | None = None
    heading: str | None = None
    book_title: str | None = None
    book_id: str | None = None
    retrieval_mode: str | None = None
    use_rerank: bool | None = None
    retrieval_strategy: str | None = None


class Source(BaseModel):
    title: str
    chapter: str
    heading: str
    page: int
    score: float
    text_preview: str
    chunk_id: int | None = None
    retrieval_score: float | None = None
    score_source: str | None = None


class SearchResponse(BaseModel):
    question: str
    sources: list[Source]
    time_elapsed: float
    backend: str
    filters: dict[str, str | None] | None = None
    retrieval_mode: str
    use_rerank: bool
    retrieval_strategy: str
    stage_timings: dict[str, float]


class AskResponse(BaseModel):
    question: str
    answer: str
    sources: list[Source]
    time_elapsed: float
    llm_time: float
    backend: str
    memory_notes_used: list[NoteResponse] = []
    stage_timings: dict[str, float]
    token_usage: dict[str, int | float | None] = {}


class HealthResponse(BaseModel):
    status: str
    ollama_available: bool
    qdrant_available: bool
    postgres_available: bool
    message: str
    default_backend: str


SearchResponse.model_rebuild()
AskResponse.model_rebuild()


def init_backends() -> dict[str, object]:
    initialized: dict[str, object] = {}
    for name in SUPPORTED_BACKENDS:
        try:
            initialized[name] = build_rag_backend(name)
        except Exception as exc:
            logger.warning("⚠️  Backend '%s' 未載入: %s", name, exc)
    return initialized


app = FastAPI(
    title="Book Spirit API",
    description="本地 RAG 書籍知識助手（native / LangChain / LangGraph）",
    version="1.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

query_logger = QueryLogger()
reading_memory = ReadingMemory()

if SKIP_INIT:
    backends: dict[str, object] = {}
    logger.info("RAG_SKIP_INIT=1，跳過模型載入（測試模式）")
else:
    logger.info("啟動 Book Spirit API...")
    try:
        backends = init_backends()
        logger.info("✅ 已載入 backends: %s", ", ".join(backends.keys()))
    except Exception as exc:
        logger.error("❌ RAG 初始化失敗: %s", exc)
        backends = {}


def get_backend(name: str):
    if name not in SUPPORTED_BACKENDS:
        raise HTTPException(status_code=400, detail=f"不支援的 backend: {name}")
    if name not in backends:
        raise HTTPException(status_code=500, detail=f"Backend 未初始化: {name}")
    return backends[name]


def filters_from_request(request: SearchRequest | AskRequest) -> SearchFilters | None:
    book_id = getattr(request, "book_id", None)
    if book_id == "all":
        book_id = None
    filters = SearchFilters(
        chapter=request.chapter,
        heading=request.heading,
        book_title=request.book_title,
        book_id=book_id,
    )
    return None if filters.is_empty() else filters


def filters_to_dict(filters: SearchFilters | None) -> dict[str, str | None] | None:
    if filters is None:
        return None
    return {
        "chapter": filters.chapter,
        "heading": filters.heading,
        "book_title": filters.book_title,
        "book_id": filters.book_id,
    }


def emit_request_log(
    *,
    endpoint: str,
    backend: str,
    question: str,
    top_k: int,
    stage_timings: dict[str, float],
    filters: dict[str, str | None] | None,
    retrieval_mode: str,
    use_rerank: bool,
    sources_count: int,
    low_confidence: bool = False,
    refused: bool = False,
    token_usage: dict[str, int | float | None] | None = None,
) -> None:
    logger.info(
        json.dumps(
            {
                "event": "rag_request",
                "endpoint": endpoint,
                "backend": backend,
                "question": question,
                "top_k": top_k,
                "filters": filters,
                "retrieval_mode": retrieval_mode,
                "use_rerank": use_rerank,
                "sources_count": sources_count,
                "low_confidence": low_confidence,
                "refused": refused,
                "stage_timings": stage_timings,
                "token_usage": token_usage,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def emit_error_log(
    *,
    endpoint: str,
    backend: str | None,
    question: str | None,
    detail: str,
    status_code: int,
    stage: str,
) -> None:
    logger.error(
        json.dumps(
            {
                "event": "rag_error",
                "endpoint": endpoint,
                "backend": backend,
                "question": question,
                "detail": detail,
                "status_code": status_code,
                "stage": stage,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def resolve_retrieval_from_request(
    request: SearchRequest | AskRequest,
) -> tuple[str, bool, str]:
    try:
        return resolve_retrieval_settings(
            retrieval_strategy=request.retrieval_strategy,
            retrieval_mode=request.retrieval_mode,
            use_rerank=request.use_rerank,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def call_retrieve(
    backend,
    question: str,
    top_k: int,
    filters: SearchFilters | None,
    retrieval_mode: str,
    use_rerank: bool,
    *,
    book_id: str | None = None,
):
    scope = book_id
    if filters and filters.book_id:
        scope = filters.book_id
    try:
        result = search_with_fallback(
            backend,
            question,
            top_k=top_k,
            filters=filters,
            mode=retrieval_mode,
            use_rerank=use_rerank,
            scope_book_id=scope,
        )
    except TypeError as exc:
        raise HTTPException(status_code=500, detail="Backend 不支援 retrieve") from exc
    return result.documents


def call_ask(
    backend,
    question: str,
    top_k: int,
    temperature: float,
    filters: SearchFilters | None,
    retrieval_mode: str,
    use_rerank: bool,
    *,
    use_memory: bool = True,
    book_id: str | None = None,
):
    if hasattr(backend, "ask"):
        return backend.ask(
            question,
            top_k=top_k,
            temperature=temperature,
            filters=filters,
            mode=retrieval_mode,
            use_rerank=use_rerank,
            use_memory=use_memory,
            book_id=book_id,
        )
    raise HTTPException(status_code=500, detail="Backend 不支援 ask")


def note_to_response(data: dict) -> NoteResponse:
    return NoteResponse(**data)


def check_ollama(backend) -> bool:
    return backend.check_ollama_health()


def extract_result_ids(sources: list[dict]) -> list:
    ids = []
    for source in sources:
        if source.get("chunk_id") is not None:
            ids.append(source["chunk_id"])
        elif "point_id" in source:
            ids.append(source["point_id"])
    return ids


def sources_to_models(sources: list[dict]) -> list[Source]:
    return [
        Source(
            title=s["title"],
            chapter=s["chapter"],
            heading=s["heading"],
            page=s["page"],
            score=s["score"],
            text_preview=s["text_preview"],
            chunk_id=s.get("chunk_id"),
            retrieval_score=s.get("retrieval_score"),
            score_source=s.get("score_source"),
        )
        for s in sources
    ]


def log_query_async(
    endpoint: str,
    question: str,
    backend: str,
    top_k: int,
    result_ids: list,
    latency_ms: float,
    retrieval_mode: str,
    use_rerank: bool,
    filters: dict[str, str | None] | None,
    stage_timings: dict[str, float] | None,
    token_usage: dict[str, int | float | None] | None = None,
):
    query_logger.log_query(
        endpoint=endpoint,
        question=question,
        backend=backend,
        top_k=top_k,
        result_ids=result_ids,
        latency_ms=latency_ms,
        retrieval_mode=retrieval_mode,
        use_rerank=use_rerank,
        filters=filters,
        stage_timings=stage_timings,
        token_usage=token_usage,
    )


@app.get("/", tags=["基本"])
async def root():
    return {
        "name": "Book Spirit API",
        "version": "1.2.0",
        "docs": "/docs",
        "demo": "/demo",
        "endpoints": {
            "health": "/health",
            "search": "/search",
            "ask": "/ask",
        },
        "backends": list(backends.keys()),
        "default_backend": DEFAULT_BACKEND,
    }


@app.get("/demo", include_in_schema=False)
async def demo():
    """Thin browser UI over the same /search and /ask APIs used by clients."""
    return FileResponse(WEB_INDEX)


@app.get("/health", tags=["基本"])
async def health() -> HealthResponse:
    if not backends:
        postgres_ok = query_logger.check_health() if query_logger.enabled else False
        return HealthResponse(
            status="error",
            ollama_available=False,
            qdrant_available=False,
            postgres_available=postgres_ok,
            message="RAG 系統初始化失敗",
            default_backend=DEFAULT_BACKEND,
        )

    probe = get_backend(DEFAULT_BACKEND)
    ollama_ok = check_ollama(probe)
    qdrant_ok = True
    postgres_ok = query_logger.check_health() if query_logger.enabled else False

    checks = [ollama_ok, qdrant_ok]
    if query_logger.enabled:
        checks.append(postgres_ok)

    status = "ok" if all(checks) else "degraded"
    message_parts = []
    if not ollama_ok:
        message_parts.append("Ollama 未運行")
    if not qdrant_ok:
        message_parts.append("Qdrant 不可用")
    if query_logger.enabled and not postgres_ok:
        message_parts.append("Postgres 不可用")
    message = ", ".join(message_parts) if message_parts else "所有服務正常"

    return HealthResponse(
        status=status,
        ollama_available=ollama_ok,
        qdrant_available=qdrant_ok,
        postgres_available=postgres_ok,
        message=message,
        default_backend=DEFAULT_BACKEND,
    )


@app.post("/search", response_model=SearchResponse, tags=["核心"])
async def search(request: SearchRequest, background_tasks: BackgroundTasks):
    backend = get_backend(request.backend)
    filters = filters_from_request(request)
    retrieval_mode, use_rerank, retrieval_strategy = resolve_retrieval_from_request(request)
    start = time.time()

    try:
        retrieve_start = time.time()
        docs = call_retrieve(
            backend,
            request.question,
            request.top_k,
            filters,
            retrieval_mode,
            use_rerank,
            book_id=request.book_id,
        )
        retrieve_elapsed = time.time() - retrieve_start
        sources = [doc_to_source(doc) for doc in docs]
        elapsed = time.time() - start
        result_ids = extract_result_ids(sources)
        stage_timings = {
            "retrieve_seconds": retrieve_elapsed,
            "total_seconds": elapsed,
        }

        background_tasks.add_task(
            log_query_async,
            "search",
            request.question,
            request.backend,
            request.top_k,
            result_ids,
            elapsed * 1000,
            retrieval_mode,
            use_rerank,
            filters_to_dict(filters),
            stage_timings,
            None,
        )
        emit_request_log(
            endpoint="search",
            backend=request.backend,
            question=request.question,
            top_k=request.top_k,
            stage_timings=stage_timings,
            filters=filters_to_dict(filters),
            retrieval_mode=retrieval_mode,
            use_rerank=use_rerank,
            sources_count=len(sources),
            token_usage=None,
        )

        return SearchResponse(
            question=request.question,
            sources=sources_to_models(sources),
            time_elapsed=elapsed,
            backend=request.backend,
            filters=filters_to_dict(filters),
            retrieval_mode=retrieval_mode,
            use_rerank=use_rerank,
            retrieval_strategy=retrieval_strategy,
            stage_timings=stage_timings,
        )
    except HTTPException:
        raise
    except Exception as exc:
        emit_error_log(
            endpoint="search",
            backend=request.backend,
            question=request.question,
            detail=str(exc),
            status_code=500,
            stage="retrieve",
        )
        raise HTTPException(status_code=500, detail=f"搜尋失敗: {exc}") from exc


class GoldenScoreRequest(BaseModel):
    case_id: str
    top_k: TopK = 3  # 跟 scripts/eval.py --golden 預設一致
    backend: str = DEFAULT_BACKEND
    retrieval_mode: str | None = None
    use_rerank: bool | None = None
    retrieval_strategy: str | None = None
    use_fallback: bool = True


def _golden_cases(split: str) -> list[dict]:
    try:
        return load_test_cases(GOLDEN_CASES_PATH, split=split)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"報告不是合法 JSON: {path.name}") from exc


@app.get("/golden/cases", tags=["金標"])
async def golden_cases(split: str = "dev"):
    """列出金標題（不含答案片段）。預設只給 dev；heldout 留給最後驗收，不要拿來調參。"""
    if split not in ("dev", "heldout", "all"):
        raise HTTPException(status_code=400, detail="split 只能是 dev / heldout / all")
    return [
        {
            "id": case.get("id"),
            "category": case.get("category"),
            "split": case.get("split") or "dev",
            "question": case.get("question"),
            "book_id": case.get("book_id"),
            "expect_refusal": bool(case.get("expect_refusal")),
            "group_count": len([g for g in case.get("must_contain_groups") or [] if g]),
            "quadrant": case.get("quadrant"),
        }
        for case in _golden_cases(split)
    ]


@app.post("/golden/score", tags=["金標"])
async def golden_score(request: GoldenScoreRequest):
    """對一題金標跑檢索，用 eval/golden.py 的 score_case 評分（跟 CLI 同一套規則）。"""
    case = next((c for c in _golden_cases("all") if c.get("id") == request.case_id), None)
    if case is None:
        raise HTTPException(status_code=404, detail=f"找不到金標題: {request.case_id}")
    backend = get_backend(request.backend)
    retrieval_mode, use_rerank, retrieval_strategy = resolve_retrieval_from_request(request)
    book_id = case.get("book_id")
    filters = SearchFilters(book_id=book_id) if book_id else None
    start = time.time()
    try:
        if request.use_fallback:
            docs = call_retrieve(
                backend,
                case["question"],
                request.top_k,
                filters,
                retrieval_mode,
                use_rerank,
                book_id=book_id,
            )
        else:
            docs = search_once(
                backend,
                case["question"],
                top_k=request.top_k,
                filters=filters,
                mode=retrieval_mode,
                use_rerank=use_rerank,
                scope_book_id=book_id,
            )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"搜尋失敗: {exc}") from exc
    scored = score_case(case, docs, top_k=request.top_k)
    sources = [doc_to_source(doc) for doc in docs]
    return {
        "case": {
            "id": case.get("id"),
            "category": case.get("category"),
            "split": case.get("split") or "dev",
            "question": case.get("question"),
            "book_id": book_id,
        },
        "result": {
            key: scored[key]
            for key in (
                "pass",
                "hit_at_k",
                "group_hits",
                "group_recall",
                "full_support",
                "precision_at_k",
                "mrr",
                "expect_refusal",
                "refusal_correct",
                "chapter_ok",
            )
        },
        "matched_ranks": [row["rank"] for row in scored["per_rank"] if row["matched"]],
        "sources": [source.model_dump() for source in sources_to_models(sources)],
        "retrieval_strategy": retrieval_strategy,
        "top_k": request.top_k,
        "use_fallback": request.use_fallback,
        "time_elapsed": time.time() - start,
    }


@app.get("/golden/report", tags=["金標"])
async def golden_report():
    """讀 scripts/eval.py --golden / --compare 寫出的 JSON 報告（在有索引的機器上產生）。"""
    report = _read_json(GOLDEN_REPORT_PATH)
    compare = _read_json(GOLDEN_COMPARE_PATH)
    if report is None and compare is None:
        raise HTTPException(
            status_code=404,
            detail="還沒有報告。請先執行：uv run python scripts/eval.py --golden",
        )
    return {
        "summary": (report or {}).get("summary"),
        "config": (report or {}).get("config"),
        "compare": compare,
    }


@app.post("/ask", response_model=AskResponse, tags=["核心"])
async def ask(request: AskRequest, background_tasks: BackgroundTasks):
    backend = get_backend(request.backend)
    filters = filters_from_request(request)
    retrieval_mode, use_rerank, retrieval_strategy = resolve_retrieval_from_request(request)
    if not check_ollama(backend):
        emit_error_log(
            endpoint="ask",
            backend=request.backend,
            question=request.question,
            detail="Ollama 未運行。請執行：ollama serve",
            status_code=503,
            stage="llm_healthcheck",
        )
        raise HTTPException(
            status_code=503,
            detail="Ollama 未運行。請執行：ollama serve",
        )

    try:
        result = call_ask(
            backend,
            request.question,
            request.top_k,
            request.temperature,
            filters,
            retrieval_mode,
            use_rerank,
            use_memory=request.use_memory,
            book_id=request.book_id,
        )
        result_ids = extract_result_ids(result["sources"])

        background_tasks.add_task(
            log_query_async,
            "ask",
            request.question,
            result.get("backend", request.backend),
            request.top_k,
            result_ids,
            result["time_elapsed"] * 1000,
            retrieval_mode,
            use_rerank,
            filters_to_dict(filters),
            result.get("stage_timings", {}),
            result.get("token_usage", {}),
        )

        memory_used = [note_to_response(n) for n in result.get("memory_notes_used", [])]
        emit_request_log(
            endpoint="ask",
            backend=result.get("backend", request.backend),
            question=request.question,
            top_k=request.top_k,
            stage_timings=result.get("stage_timings", {}),
            filters=filters_to_dict(filters),
            retrieval_mode=retrieval_mode,
            use_rerank=use_rerank,
            sources_count=len(result.get("sources", [])),
            low_confidence=bool((result.get("retrieval_debug") or {}).get("low_confidence")),
            refused=str(result.get("answer", "")).startswith("❌"),
            token_usage=result.get("token_usage", {}),
        )

        if (
            request.save_note
            and result.get("answer")
            and not str(result["answer"]).startswith("❌")
        ):
            bid = request.book_id or "default"
            src = result["sources"][0] if result.get("sources") else {}
            reading_memory.add_note(
                book_id=bid,
                my_take=(request.note_take or result["answer"]).strip(),
                book_title=src.get("title") or "",
                chapter=src.get("chapter") or "",
                heading=src.get("heading") or "",
                quote=(src.get("text_preview") or "").strip(),
                chunk_id=src.get("chunk_id"),
            )

        return AskResponse(
            question=result["question"],
            answer=result["answer"],
            sources=sources_to_models(result["sources"]),
            memory_notes_used=memory_used,
            time_elapsed=result["time_elapsed"],
            llm_time=result["llm_time"],
            backend=result.get("backend", request.backend),
            stage_timings=result.get("stage_timings", {}),
            token_usage=result.get("token_usage", {}),
        )
    except Exception as exc:
        emit_error_log(
            endpoint="ask",
            backend=request.backend,
            question=request.question,
            detail=str(exc),
            status_code=500,
            stage="ask",
        )
        raise HTTPException(status_code=500, detail=f"處理失敗: {exc}") from exc


@app.post("/notes", response_model=NoteResponse, tags=["讀書記憶"])
async def create_note(request: NoteCreateRequest):
    try:
        note = reading_memory.add_note(
            book_id=request.book_id,
            my_take=request.my_take,
            book_title=request.book_title,
            chapter=request.chapter,
            heading=request.heading,
            quote=request.quote,
            tags=request.tags,
            chunk_id=request.chunk_id,
        )
        return note_to_response(note.to_dict())
    except Exception as exc:
        logger.error("新增筆記失敗: %s", exc)
        raise HTTPException(status_code=500, detail=f"新增筆記失敗: {exc}") from exc


@app.get("/notes", response_model=list[NoteResponse], tags=["讀書記憶"])
async def list_notes(
    book_id: str | None = None,
    q: str | None = None,
    limit: int = 50,
):
    try:
        if q:
            notes = reading_memory.search_relevant(q, book_id=book_id, limit=limit)
        else:
            notes = reading_memory.list_notes(book_id=book_id, limit=limit)
        return [note_to_response(n.to_dict()) for n in notes]
    except Exception as exc:
        logger.error("列出筆記失敗: %s", exc)
        raise HTTPException(status_code=500, detail=f"列出筆記失敗: {exc}") from exc


@app.get("/profile", response_model=ProfileResponse, tags=["讀書記憶"])
async def get_profile():
    return ProfileResponse(
        profile_text=reading_memory.get_profile(),
        notes_count=reading_memory.count_notes(),
    )


@app.put("/profile", response_model=ProfileResponse, tags=["讀書記憶"])
async def update_profile(request: ProfileRequest):
    reading_memory.set_profile(request.profile_text)
    return ProfileResponse(
        profile_text=reading_memory.get_profile(),
        notes_count=reading_memory.count_notes(),
    )


@app.get("/info", tags=["基本"])
async def info():
    if not backends:
        return {"status": "error"}

    return {
        "system": "Book Spirit RAG",
        "version": "1.2.0",
        "embedding_model": EMBEDDING_MODEL,
        "llm_model": OLLAMA_MODEL,
        "collection": "books",
        "backends": list(backends.keys()),
        "default_backend": DEFAULT_BACKEND,
        "query_log_enabled": query_logger.enabled,
        "features": [
            "向量搜尋 /search",
            "Metadata filter（chapter / heading / book_title）",
            "Hybrid BM25 + vector（retrieval_strategy=hybrid）",
            "Cross-encoder rerank（retrieval_strategy=hybrid_rerank）",
            "RAG 問答 /ask",
            "LangChain retriever",
            "LangGraph workflow",
            "Postgres query log",
            "SQLite 讀書筆記 /notes、/profile",
            "來源引用",
        ],
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
