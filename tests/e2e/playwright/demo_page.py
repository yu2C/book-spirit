from playwright.sync_api import Locator, Page, expect

RUNNING = "執行中"
IDLE = "等待問題"


class DemoPage:
    """/demo 的 Page Object（Playwright 版）。

    跟 Selenium 版最大的差別：Locator 是「怎麼找」的描述，不是當下抓到的元素。
    每次操作或 expect 都會重新找、並自動等到元素可見 / 可點 / 文字符合，所以不用自己寫 WebDriverWait。
    """

    def __init__(self, page: Page):
        self.page = page
        self.question = page.get_by_test_id("question-input")
        self.mode = page.get_by_test_id("mode-select")
        self.strategy = page.get_by_test_id("strategy-select")
        self.top_k = page.get_by_test_id("top-k-select")
        self.submit_button = page.get_by_test_id("submit-button")
        self.status = page.get_by_test_id("status")
        self.answer = page.get_by_test_id("answer")
        self.sources = page.get_by_test_id("sources")
        self.source_cards: Locator = page.get_by_test_id("source-card")
        self.golden_select = page.get_by_test_id("golden-select")
        self.verdict = page.get_by_test_id("golden-verdict")
        self.report = page.get_by_test_id("golden-report")
        self.report_meta = page.get_by_test_id("golden-report-meta")
        self.report_rows = page.get_by_test_id("golden-report-table").locator("tbody tr")

    def open(self):
        self.page.goto("/demo")
        expect(self.page).to_have_title("Book Spirit - Evidence-first RAG")
        return self

    def fill(self, question: str, mode: str = "search", strategy: str = "vector"):
        self.question.fill(question)
        self.mode.select_option(mode)
        self.strategy.select_option(strategy)
        return self

    def click_submit(self):
        self.submit_button.click()
        return self

    def submit(self):
        self.click_submit()
        self.wait_until_done()
        return self

    def search(self, question: str, strategy: str = "vector"):
        return self.fill(question, "search", strategy).submit()

    def ask(self, question: str, strategy: str = "vector"):
        return self.fill(question, "ask", strategy).submit()

    def score_golden(self, case_id: str):
        """選一題金標（會自動帶入問題並切到評分模式）後送出。"""
        self.golden_select.select_option(case_id)
        expect(self.mode).to_have_value("golden")
        return self.submit()

    def wait_until_done(self):
        expect(self.status).not_to_have_text(RUNNING)
        expect(self.status).not_to_have_text(IDLE)
        return self

    def force_top_k(self, value: str):
        self.top_k.evaluate(
            "(s, v) => { s.add(new Option(v, v)); s.value = v; }",
            value,
        )
        return self

    def force_resubmit(self):
        self.page.evaluate("document.querySelector('#rag-form').requestSubmit()")
        return self
