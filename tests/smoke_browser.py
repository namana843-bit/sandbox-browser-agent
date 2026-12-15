"""Smoke test: prove the sandboxed Chromium really loads a page (no LLM needed).

Usage inside the container: python -m tests.smoke_browser [url]
"""
import sys

from sbagent.browser import PlaywrightBrowser

url = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
b = PlaywrightBrowser()
try:
    print(b.goto(url))
    print("TITLE:", b.page.title())
    print("URL:", b.page.url)
    print("TEXT:", " ".join(b.read(300).split())[:300])
    print(b.screenshot("runs/smoke.png"))
finally:
    b.close()
