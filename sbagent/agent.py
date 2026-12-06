"""The agent loop. The model replies with one JSON action per turn."""
from __future__ import annotations
import json
import re
import time

SYSTEM = """You are a browser agent working inside a sandbox. Do the user's task using the browser.
Reply with ONE JSON object per turn and nothing else:
{"action": "goto", "url": "..."}
{"action": "read"}
{"action": "click", "selector": "..."}
{"action": "type", "selector": "...", "text": "..."}
{"action": "screenshot"}
{"action": "done", "answer": "final answer for the user"}
Never enter payment details or passwords. If a task needs them, finish with done and say so."""

BLOCKED = re.compile(r"(card[-_ ]?number|cvv|cvc|password)", re.I)


def parse_action(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON action in model reply")
    act = json.loads(m.group(0))
    if "action" not in act:
        raise ValueError("missing 'action'")
    return act


class Agent:
    def __init__(self, llm, browser, max_steps: int = 20, shots_dir: str = "runs"):
        self.llm, self.browser, self.max_steps, self.shots_dir = llm, browser, max_steps, shots_dir
        self.trace: list[dict] = []  # run record: every step, replayable

    def _do(self, act: dict) -> str:
        a = act["action"]
        if a == "goto":
            return self.browser.goto(act["url"])
        if a == "read":
            return self.browser.read()
        if a == "click":
            return self.browser.click(act["selector"])
        if a == "type":
            if BLOCKED.search(act["selector"]):
                return "refused: sensitive field"
            return self.browser.type(act["selector"], act["text"])
        if a == "screenshot":
            import os
            os.makedirs(self.shots_dir, exist_ok=True)
            return self.browser.screenshot(f"{self.shots_dir}/step{len(self.trace)}.png")
        raise ValueError(f"unknown action {a}")

    def run(self, task: str) -> str:
        msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
        for step in range(self.max_steps):
            reply = self.llm.complete(msgs)
            try:
                act = parse_action(reply)
                if act["action"] == "done":
                    self.trace.append({"step": step, "action": act, "t": time.time()})
                    return act.get("answer", "")
                result = self._do(act)
            except Exception as e:  # feed errors back so the model can recover
                act, result = {"action": "error"}, f"error: {e}"
            self.trace.append({"step": step, "action": act, "result": result[:500], "t": time.time()})
            msgs.append({"role": "assistant", "content": reply})
            msgs.append({"role": "user", "content": f"result: {result}"})
        return "stopped: step limit reached"
