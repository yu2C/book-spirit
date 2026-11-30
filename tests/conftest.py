import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _mock_heavy_deps():
    for name in ("sentence_transformers", "qdrant_client", "torch"):
        if name not in sys.modules:
            sys.modules[name] = MagicMock()


@pytest.fixture(scope="session")
def chunk_module():
    from ingest import chunker

    return chunker


@pytest.fixture(scope="session")
def rag_module():
    _mock_heavy_deps()
    from core import pipeline

    return pipeline


@pytest.fixture(scope="session")
def app_module():
    os.environ["RAG_SKIP_INIT"] = "1"
    _mock_heavy_deps()
    import api.app as app

    return app


@pytest.fixture
def client(app_module):
    """FastAPI TestClient，backend 換成 MagicMock（不需要 Qdrant / Ollama）。"""
    from fastapi.testclient import TestClient

    mock_backend = MagicMock()
    mock_backend.check_ollama_health.return_value = True
    mock_backend.retrieve.return_value = [
        {
            "text": "專長無法被教授。",
            "score": 0.85,
            "chapter": "第一部分",
            "heading": "專長",
            "page": 1,
            "book_title": "納瓦爾寶典",
            "chunk_id": 12,
        }
    ]
    mock_backend.ask.return_value = {
        "question": "什麼是專長？",
        "answer": "專長是無法被教授但可以被學習的技能。",
        "sources": [
            {
                "title": "納瓦爾寶典",
                "chapter": "第一部分",
                "heading": "專長",
                "page": 1,
                "score": 0.85,
                "text_preview": "專長無法被教授。",
                "chunk_id": 12,
            }
        ],
        "time_elapsed": 0.5,
        "llm_time": 0.3,
        "backend": "native",
        "token_usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
        "stage_timings": {
            "retrieve_seconds": 0.1,
            "prompt_build_seconds": 0.1,
            "llm_seconds": 0.3,
            "total_seconds": 0.5,
        },
    }

    app_module.backends = {"native": mock_backend, "langgraph": mock_backend}
    app_module.query_logger.enabled = False
    return TestClient(app_module.app)
