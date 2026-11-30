"""FastAPI smoke tests with mocked backends."""

import json


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert "postgres_available" in data
    assert data["ollama_available"] is True


def test_demo_page(client):
    response = client.get("/demo")

    assert response.status_code == 200
    assert "Book Spirit - Evidence-first RAG" in response.text
    assert 'data-testid="question-input"' in response.text


def test_request_defaults_use_native_backend(app_module):
    assert app_module.SearchRequest(question="test").backend == "native"
    assert app_module.AskRequest(question="test").backend == "native"


def test_search_response_shape(client, app_module, monkeypatch):
    log_lines = []
    monkeypatch.setattr(app_module.logger, "info", lambda message: log_lines.append(message))
    response = client.post(
        "/search",
        json={"question": "什麼是專長？", "backend": "native", "top_k": 1},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["backend"] == "native"
    assert len(data["sources"]) == 1
    assert data["sources"][0]["chunk_id"] == 12
    assert data["filters"] is None
    assert data["retrieval_mode"] == "hybrid"
    assert data["use_rerank"] is True
    assert data["retrieval_strategy"] == "hybrid_rerank"
    assert set(data["stage_timings"]) == {"retrieve_seconds", "total_seconds"}
    assert data["stage_timings"]["total_seconds"] >= data["stage_timings"]["retrieve_seconds"]
    payload = json.loads(log_lines[-1])
    assert payload["event"] == "rag_request"
    assert payload["endpoint"] == "search"
    assert payload["sources_count"] == 1


def test_search_hybrid_rerank_strategy(client, app_module):
    app_module.backends["native"].retrieve.reset_mock()
    response = client.post(
        "/search",
        json={
            "question": "什麼是專長？",
            "backend": "native",
            "retrieval_strategy": "hybrid_rerank",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["retrieval_strategy"] == "hybrid_rerank"
    assert data["retrieval_mode"] == "hybrid"
    assert data["use_rerank"] is True
    _, kwargs = app_module.backends["native"].retrieve.call_args
    assert kwargs["mode"] == "hybrid"
    assert kwargs["use_rerank"] is True


def test_search_passes_metadata_filters(client, app_module):
    app_module.backends["native"].retrieve.reset_mock()
    response = client.post(
        "/search",
        json={
            "question": "什麼是專長？",
            "backend": "native",
            "chapter": "第一部分",
            "heading": "專長",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["filters"] == {
        "chapter": "第一部分",
        "heading": "專長",
        "book_title": None,
        "book_id": None,
    }
    _, kwargs = app_module.backends["native"].retrieve.call_args
    assert kwargs["filters"].chapter == "第一部分"
    assert kwargs["filters"].heading == "專長"


def test_ask_response_shape(client, app_module, monkeypatch):
    log_lines = []
    monkeypatch.setattr(app_module.logger, "info", lambda message: log_lines.append(message))
    response = client.post(
        "/ask",
        json={"question": "什麼是專長？", "backend": "native"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["answer"]
    assert data["llm_time"] >= 0
    assert set(data["stage_timings"]) == {
        "retrieve_seconds",
        "prompt_build_seconds",
        "llm_seconds",
        "total_seconds",
    }
    assert data["stage_timings"]["llm_seconds"] == data["llm_time"]
    payload = json.loads(log_lines[-1])
    assert payload["event"] == "rag_request"
    assert payload["endpoint"] == "ask"
    assert payload["refused"] is False
    assert payload["stage_timings"]["llm_seconds"] == data["llm_time"]
    assert payload["token_usage"]["total_tokens"] == 160
    assert data["token_usage"]["total_tokens"] == 160
