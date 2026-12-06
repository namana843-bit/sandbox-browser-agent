"""Browser tools. PlaywrightBrowser is the real one (runs inside the sandbox).
FakeBrowser is for tests."""
from __future__ import annotations


class PlaywrightBrowser:
    def __init__(self, headless: bool = True):
        from playwright.sync_api import sync_playwright  # imported late: heavy dep
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless, args=["--no-sandbox"])
        self.page = self._browser.new_page(viewport={"width": 1280, "height": 800})

    def goto(self, url: str) -> str:
        self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        return f"opened {self.page.url}"

    def read(self, limit: int = 4000) -> str:
        return self.page.inner_text("body")[:limit]

    def click(self, selector: str) -> str:
        self.page.click(selector, timeout=10000)
        return f"clicked {selector}"

    def type(self, selector: str, text: str) -> str:
        self.page.fill(selector, text, timeout=10000)
        return f"typed into {selector}"

    def screenshot(self, path: str) -> str:
        self.page.screenshot(path=path)
        return f"saved {path}"

    def close(self) -> None:
        self._browser.close()
        self._pw.stop()


class FakeBrowser:
    def __init__(self, pages: dict[str, str] | None = None):
        self.pages = pages or {}
        self.url = ""
        self.log: list[tuple] = []

    def goto(self, url):
        self.url = url
        self.log.append(("goto", url))
        return f"opened {url}"

    def read(self, limit=4000):
        return self.pages.get(self.url, "")[:limit]

    def click(self, selector):
        self.log.append(("click", selector))
        return f"clicked {selector}"

    def type(self, selector, text):
        self.log.append(("type", selector, text))
        return f"typed into {selector}"

    def screenshot(self, path):
        self.log.append(("screenshot", path))
        return f"saved {path}"

    def close(self):
        pass
