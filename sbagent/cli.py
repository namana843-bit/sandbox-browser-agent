import argparse
import json
import sys

from .agent import Agent
from .browser import PlaywrightBrowser
from .llm import OpenAICompatLLM


def main(argv=None):
    p = argparse.ArgumentParser(prog="sbagent", description="Browser agent that runs inside a sandbox")
    p.add_argument("task")
    p.add_argument("--max-steps", type=int, default=20)
    p.add_argument("--trace", default="runs/trace.json")
    a = p.parse_args(argv)
    browser = PlaywrightBrowser()
    try:
        agent = Agent(OpenAICompatLLM(), browser, max_steps=a.max_steps)
        answer = agent.run(a.task)
    finally:
        browser.close()
    import os
    os.makedirs(os.path.dirname(a.trace) or ".", exist_ok=True)
    json.dump(agent.trace, open(a.trace, "w"), indent=2)
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
