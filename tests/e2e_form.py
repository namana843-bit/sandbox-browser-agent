"""End-to-end proof: the real agent loop drives a real Chromium through a public
practice form and submits it. Uses a scripted action list, so no model key is needed.

Usage inside the container: python -m tests.e2e_form
"""
import json

from sbagent.agent import Agent
from sbagent.browser import PlaywrightBrowser
from sbagent.scripted import from_file


def main():
    browser = PlaywrightBrowser()
    try:
        agent = Agent(from_file("scripts/form.json"), browser, max_steps=15, shots_dir="runs/e2e-form")
        answer = agent.run("Fill the practice form and submit it")
        body = " ".join(browser.page.inner_text("body").split())
        print("ANSWER:", answer)
        print("TITLE:", browser.page.title())
        print("URL:", browser.page.url)
        print("BODY:", body[:300])
        print(browser.screenshot("runs/e2e-form/confirmation.png"))
        print("STEPS:", len(agent.trace))
        print("VERIFICATION:", json.dumps(agent.verification))
        ok = bool((agent.verification or {}).get("verified"))
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
