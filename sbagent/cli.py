import argparse
import json
import os
import sys

from .agent import Agent
from .browser import PlaywrightBrowser
from .llm import OpenAICompatLLM
from .scripted import from_file as scripted_from_file
from .secrets import SecretStore


def main(argv=None):
    p = argparse.ArgumentParser(prog="sbagent", description="Browser agent that runs inside a sandbox")
    p.add_argument("task")
    p.add_argument("--max-steps", type=int, default=20)
    p.add_argument("--trace", default="runs/trace.json")
    p.add_argument("--script", help="replay this action list instead of calling a model")
    p.add_argument("--no-vision", action="store_true", help="do not send screenshots to the model")
    a = p.parse_args(argv)

    llm = scripted_from_file(a.script) if a.script else OpenAICompatLLM()
    browser = PlaywrightBrowser()
    agent = None
    answer = ""
    try:
        agent = Agent(llm, browser, max_steps=a.max_steps, secrets=SecretStore(), vision=not a.no_vision)
        answer = agent.run(a.task)
    finally:
        browser.close()
    os.makedirs(os.path.dirname(a.trace) or ".", exist_ok=True)
    with open(a.trace, "w") as f:
        json.dump({"answer": answer,
                   "verification": agent.verification if agent else None,
                   "trace": agent.trace if agent else []}, f, indent=2)
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
