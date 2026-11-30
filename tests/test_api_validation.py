"""API 邊界測試：不合法的輸入要在入口被擋下（422），不能流到 retriever / LLM。

這些情境是網站送 fetch 前也會檢查的，但 API 不能只靠前端把關：
curl、Swagger、其他 client 都會直接打進來。
"""

import pytest


@pytest.mark.parametrize("endpoint", ["/search", "/ask"])
@pytest.mark.parametrize("question", ["", "   ", "\n\t"])
def test_blank_question_is_rejected(client, app_module, endpoint, question):
    app_module.backends["native"].retrieve.reset_mock()
    app_module.backends["native"].ask.reset_mock()

    response = client.post(endpoint, json={"question": question, "backend": "native"})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "question"
    app_module.backends["native"].retrieve.assert_not_called()
    app_module.backends["native"].ask.assert_not_called()


@pytest.mark.parametrize("endpoint", ["/search", "/ask"])
@pytest.mark.parametrize("top_k", [0, -1, 51])
def test_top_k_out_of_range_is_rejected(client, endpoint, top_k):
    response = client.post(
        endpoint, json={"question": "什麼是專長？", "backend": "native", "top_k": top_k}
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "top_k"


@pytest.mark.parametrize("top_k", [1, 50])
def test_top_k_boundaries_are_accepted(client, top_k):
    response = client.post(
        "/search", json={"question": "什麼是專長？", "backend": "native", "top_k": top_k}
    )

    assert response.status_code == 200


def test_question_is_stripped_before_retrieval(client, app_module):
    app_module.backends["native"].retrieve.reset_mock()

    response = client.post("/search", json={"question": "  什麼是專長？\n", "backend": "native"})

    assert response.status_code == 200
    assert response.json()["question"] == "什麼是專長？"
    args, kwargs = app_module.backends["native"].retrieve.call_args
    assert "什麼是專長？" in [*args, *kwargs.values()]


def test_unknown_backend_returns_400(client):
    response = client.post("/search", json={"question": "什麼是專長？", "backend": "nope"})

    assert response.status_code == 400
    assert "nope" in response.json()["detail"]


def test_retriever_crash_returns_500_with_detail(client, app_module):
    app_module.backends["native"].retrieve.side_effect = RuntimeError("qdrant down")
    try:
        response = client.post("/search", json={"question": "什麼是專長？", "backend": "native"})
    finally:
        app_module.backends["native"].retrieve.side_effect = None

    assert response.status_code == 500
    assert "qdrant down" in response.json()["detail"]


def test_ask_returns_503_when_ollama_is_down(client, app_module):
    app_module.backends["native"].check_ollama_health.return_value = False
    app_module.backends["native"].ask.reset_mock()
    try:
        response = client.post("/ask", json={"question": "什麼是專長？", "backend": "native"})
    finally:
        app_module.backends["native"].check_ollama_health.return_value = True

    assert response.status_code == 503
    assert "ollama serve" in response.json()["detail"]
    app_module.backends["native"].ask.assert_not_called()
