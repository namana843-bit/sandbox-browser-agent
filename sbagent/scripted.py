"""Replay a fixed action list instead of calling a model.

Two uses: proving a deployment end to end before an API key exists, and acting as a
deterministic stand-in in tests. A scripted run never calls a model, and its
verification is judged from the page only.
"""
from __future__ import annotations

import json


class ScriptedLLM:
    scripted = True

    def __init__(self, steps):
        self.steps = list(steps)
        self.i = 0

    def complete(self, messages):
        if self.i < len(self.steps):
            act = self.steps[self.i]
            self.i += 1
        else:
            act = {"action": "done", "answer": "script finished"}
        return json.dumps(act)


def from_file(path: str) -> ScriptedLLM:
    with open(path) as f:
        data = json.load(f)
    return ScriptedLLM(data["steps"] if isinstance(data, dict) else data)
