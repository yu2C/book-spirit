from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

RUNNING = "執行中"
IDLE = "等待問題"


class BookSpiritPage:
    """/demo 頁的 Page Object：locator 只在這裡出現，測試只講「做什麼、看到什麼」。"""

    QUESTION = (By.CSS_SELECTOR, "[data-testid='question-input']")
    MODE = (By.CSS_SELECTOR, "[data-testid='mode-select']")
    STRATEGY = (By.CSS_SELECTOR, "[data-testid='strategy-select']")
    TOP_K = (By.CSS_SELECTOR, "[data-testid='top-k-select']")
    SUBMIT = (By.CSS_SELECTOR, "[data-testid='submit-button']")
    STATUS = (By.CSS_SELECTOR, "[data-testid='status']")
    ANSWER = (By.CSS_SELECTOR, "[data-testid='answer']")
    SOURCES = (By.CSS_SELECTOR, "[data-testid='sources']")
    SOURCE_CARDS = (By.CSS_SELECTOR, "[data-testid='source-card']")
    GOLDEN_SELECT = (By.CSS_SELECTOR, "[data-testid='golden-select']")
    VERDICT = (By.CSS_SELECTOR, "[data-testid='golden-verdict']")
    REPORT_META = (By.CSS_SELECTOR, "[data-testid='golden-report-meta']")
    REPORT_ROWS = (By.CSS_SELECTOR, "[data-testid='golden-report-table'] tbody tr")

    def __init__(self, driver, base_url: str, timeout: float = 8):
        self.driver = driver
        self.base_url = base_url.rstrip("/")
        self.wait = WebDriverWait(driver, timeout)

    def open(self):
        self.driver.get(f"{self.base_url}/demo")
        self.wait.until(EC.title_contains("Book Spirit"))
        self.wait.until(EC.visibility_of_element_located(self.QUESTION))
        return self

    # --- actions -------------------------------------------------------
    def fill(self, question: str, mode: str = "search", strategy: str = "vector"):
        question_input = self.driver.find_element(*self.QUESTION)
        question_input.clear()
        question_input.send_keys(question)
        Select(self.driver.find_element(*self.MODE)).select_by_value(mode)
        Select(self.driver.find_element(*self.STRATEGY)).select_by_value(strategy)
        return self

    def click_submit(self):
        """只按按鈕、不等結果；測「執行中」狀態時用。"""
        self.driver.find_element(*self.SUBMIT).click()
        return self

    def submit(self):
        """按下送出並等到請求結束（成功或失敗都算結束）。"""
        self.click_submit()
        self.wait_until_done()
        return self

    def search(self, question: str, strategy: str = "vector"):
        return self.fill(question, "search", strategy).submit()

    def ask(self, question: str, strategy: str = "vector"):
        return self.fill(question, "ask", strategy).submit()

    def score_golden(self, case_id: str):
        # 選單選項是頁面載入後 fetch 回來才加上的，要先等到選項出現
        self.wait.until(
            lambda d: d.find_elements(
                By.CSS_SELECTOR, f"[data-testid='golden-select'] option[value='{case_id}']"
            )
        )
        Select(self.driver.find_element(*self.GOLDEN_SELECT)).select_by_value(case_id)
        return self.submit()

    def verdict_text(self) -> str:
        return self.driver.find_element(*self.VERDICT).text

    def matched_flags(self) -> list[bool]:
        return [
            el.get_attribute("data-matched") == "true"
            for el in self.driver.find_elements(*self.SOURCE_CARDS)
        ]

    def report_meta_text(self) -> str:
        self.wait.until(lambda d: d.find_element(*self.REPORT_META).text != "讀取中…")
        return self.driver.find_element(*self.REPORT_META).text

    def report_rows(self) -> list[str]:
        return [row.text for row in self.driver.find_elements(*self.REPORT_ROWS)]

    def force_resubmit(self):
        """不經過按鈕直接送出表單；用來確認前端自己擋得住重複送出。"""
        self.driver.execute_script("document.querySelector('#rag-form').requestSubmit()")
        return self

    def force_top_k(self, value: str):
        """模擬被竄改的 client：塞一個 UI 原本不提供的 top_k 選項。"""
        self.driver.execute_script(
            "const s = arguments[0]; const o = new Option(arguments[1], arguments[1]);"
            "s.add(o); s.value = arguments[1];",
            self.driver.find_element(*self.TOP_K),
            value,
        )
        return self

    # --- waits ---------------------------------------------------------
    def wait_until_done(self):
        self.wait.until(lambda d: d.find_element(*self.STATUS).text not in (RUNNING, IDLE, ""))
        return self

    def wait_until_running(self):
        self.wait.until(lambda d: d.find_element(*self.STATUS).text == RUNNING)
        return self

    # --- queries -------------------------------------------------------
    def status_text(self) -> str:
        return self.driver.find_element(*self.STATUS).text

    def is_error(self) -> bool:
        return "error" in self.driver.find_element(*self.STATUS).get_attribute("class").split()

    def submit_enabled(self) -> bool:
        return self.driver.find_element(*self.SUBMIT).is_enabled()

    def answer_text(self) -> str:
        return self.driver.find_element(*self.ANSWER).text

    def sources_text(self) -> str:
        return self.driver.find_element(*self.SOURCES).text

    def source_texts(self) -> list[str]:
        return [element.text for element in self.driver.find_elements(*self.SOURCE_CARDS)]

    def count_in_sources(self, css: str) -> int:
        return len(self.driver.find_element(*self.SOURCES).find_elements(By.CSS_SELECTOR, css))
