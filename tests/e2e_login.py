"""End-to-end proof of the credential path: log in to a public practice site using a
secret supplied for this run only. The password comes from SBAGENT_SECRET_CMD (or the
inline secret store the service passes), never from this repo or its config.

Usage inside the container:
  SBAGENT_SECRET_CMD="python -m tests.fake_vault" python -m tests.e2e_login
"""
import json
import os

from sbagent.agent import Agent
from sbagent.browser import PlaywrightBrowser
from sbagent.scripted import from_file
from sbagent.secrets import SecretStore


def main():
    secrets = SecretStore()
    browser = PlaywrightBrowser()
    try:
        agent = Agent(from_file("scripts/login.json"), browser, max_steps=12,
                      shots_dir="runs/e2e-login", secrets=secrets)
        answer = agent.run("Log in to the practice site with the saved test credentials")
        body = " ".join(browser.page.inner_text("body").split())
        print("ANSWER:", answer)
        print("URL:", browser.page.url)
        print("BODY:", body[:300])
        print(browser.screenshot("runs/e2e-login/confirmation.png"))
        print("VERIFICATION:", json.dumps(agent.verification))
        trace = json.dumps(agent.trace)
        leaked = any(v and len(v) > 3 and v in trace for v in secrets._seen)
        print("SECRET_IN_TRACE:", leaked)
        ok = bool((agent.verification or {}).get("verified")) and not leaked
        print("RESULT:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
