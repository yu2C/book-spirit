/*
 * Book Spirit — GitHub Pages 展示版的「假後端」。
 *
 * GitHub Pages 只能放靜態檔，跑不了 FastAPI / Qdrant / Ollama。
 * 這支檔案在頁面主程式之前載入，把 window.fetch 換掉：打到 /search、/ask、/golden/* 的請求
 * 不會出網，而是依照畫面上選的「情境」回傳假資料。頁面主程式完全沒改，所以這也是
 * 測試裡 MagicMock backend 的瀏覽器版本：同一個 UI，換掉後端，就能重現各種狀況。
 */
(function () {
  const realFetch = window.fetch.bind(window);
  const params = new URLSearchParams(location.search);
  const SCENARIOS = {
    normal: "正常",
    empty: "找不到證據",
    crash: "後端錯誤（500）",
    ollama: "Ollama 沒開（503，只影響問答）",
    validation: "驗證錯誤（422）",
    proxy502: "反向代理 502（HTML）",
    offline: "網路斷線",
    slow: "慢速（2 秒）",
  };
  let scenario = SCENARIOS[params.get("scenario")] ? params.get("scenario") : "normal";

  const SOURCES = [
    {
      title: "納瓦爾寶典",
      chapter: "第一章　積累財富",
      heading: "累積專長",
      page: 13,
      score: 0.91,
      text_preview: "（mock）專長無法被教授，但能透過實作與師徒傳承學習。",
      chunk_id: 37,
    },
    {
      title: "納瓦爾寶典",
      chapter: "第一章　積累財富",
      heading: "槓桿",
      page: 41,
      score: 0.74,
      text_preview: "（mock）槓桿是判斷力的倍增器。",
      chunk_id: 102,
    },
    {
      title: "納瓦爾寶典",
      chapter: "第二章　判斷力",
      heading: "判斷力",
      page: 88,
      score: 0.52,
      text_preview: "（mock）這是一段與問題無關的示範片段。",
      chunk_id: 215,
    },
  ];

  let goldenCasesPromise = null;
  function goldenCases() {
    goldenCasesPromise ??= realFetch("golden-cases.json").then((r) => r.json());
    return goldenCasesPromise;
  }

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const json = (status, body) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  const timings = (extra = {}) => ({ retrieve_seconds: 0.12, total_seconds: 0.15, ...extra });

  function failureFor(route) {
    if (scenario === "crash") return json(500, { detail: "搜尋失敗: qdrant down（mock）" });
    if (scenario === "validation") {
      return json(422, {
        detail: [{ loc: ["body", "top_k"], msg: "Input should be greater than or equal to 1", type: "greater_than_equal" }],
      });
    }
    if (scenario === "proxy502") {
      return new Response("<html><h1>502 Bad Gateway</h1></html>", {
        status: 502,
        headers: { "Content-Type": "text/html" },
      });
    }
    if (scenario === "ollama" && route === "ask") {
      return json(503, { detail: "Ollama 未運行。請執行：ollama serve" });
    }
    return null;
  }

  async function handle(route, payload) {
    if (route === "golden/cases") return json(200, await goldenCases());
    if (route === "golden/report") {
      return json(200, {
        summary: {
          total: 4,
          passed: 3,
          pass_rate: 0.75,
          avg_group_recall: 0.5,
          by_category: {
            "單點事實（mock）": { total: 2, passed: 2, pass_rate: 1 },
            "跨章節（mock）": { total: 2, passed: 1, pass_rate: 0.5 },
          },
        },
        config: { split: "dev", mode: "mock", top_k: 3 },
        compare: null,
      });
    }
    if (route === "health") return json(200, { status: "mock", ollama_available: scenario !== "ollama" });

    if (scenario === "offline") throw new TypeError("Failed to fetch（mock 斷線）");
    if (scenario === "slow") await sleep(2000);
    const failure = failureFor(route);
    if (failure) return failure;

    const sources = scenario === "empty" ? [] : SOURCES.slice(0, payload.top_k || 3);
    if (route === "search") {
      return json(200, { question: payload.question, sources, time_elapsed: 0.15, backend: "mock", stage_timings: timings() });
    }
    if (route === "ask") {
      const answer = sources.length
        ? "（mock 回答）專長是無法被教授、但可以透過實作學到的能力。[1]"
        : "❌ 書中找不到相關段落，無法回答。（mock）";
      return json(200, {
        question: payload.question,
        answer,
        sources,
        time_elapsed: 0.4,
        llm_time: 0.25,
        backend: "mock",
        stage_timings: timings({ prompt_build_seconds: 0.03, llm_seconds: 0.25, total_seconds: 0.4 }),
      });
    }
    if (route === "golden/score") {
      const item = (await goldenCases()).find((c) => c.id === payload.case_id);
      if (!item) return json(404, { detail: `找不到金標題: ${payload.case_id}` });
      const groups = item.group_count || 0;
      // mock 評分規則：正常情境 → 第 1 名命中、多段題只命中一組；找不到證據 → 全部沒命中
      const hit = sources.length > 0 && !item.expect_refusal;
      const groupHits = groups ? Array.from({ length: groups }, (_, i) => hit && i === 0) : [];
      const pass = item.expect_refusal ? true : hit && (groups ? groupHits.every(Boolean) : true);
      return json(200, {
        case: { id: item.id, category: item.category, split: item.split, question: item.question, book_id: item.book_id },
        result: {
          pass,
          hit_at_k: hit,
          group_hits: groupHits,
          group_recall: groups ? groupHits.filter(Boolean).length / groups : null,
          full_support: groups ? groupHits.every(Boolean) : null,
          expect_refusal: item.expect_refusal,
          refusal_correct: item.expect_refusal,
        },
        matched_ranks: hit ? [1] : [],
        sources: item.expect_refusal ? sources.slice(2) : sources,
        top_k: payload.top_k || 3,
        time_elapsed: 0.15,
      });
    }
    return json(404, { detail: "mock 沒有這個端點" });
  }

  const ROUTE = /\/(search|ask|health|golden\/cases|golden\/score|golden\/report)$/;
  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const match = url.pathname.match(ROUTE);
    if (!match) return realFetch(input, init);
    await sleep(150); // 讓「執行中」狀態看得到
    let payload = {};
    try {
      payload = init.body ? JSON.parse(init.body) : {};
    } catch {
      payload = {};
    }
    return handle(match[1], payload);
  };

  // 情境切換列
  document.addEventListener("DOMContentLoaded", () => {
    const bar = document.querySelector("[data-testid='mock-banner']");
    const select = bar && bar.querySelector("select");
    if (!select) return;
    for (const [value, label] of Object.entries(SCENARIOS)) select.append(new Option(label, value));
    select.value = scenario;
    select.addEventListener("change", () => {
      scenario = select.value;
      const next = new URL(location.href);
      next.searchParams.set("scenario", scenario);
      history.replaceState(null, "", next);
    });
  });
})();
