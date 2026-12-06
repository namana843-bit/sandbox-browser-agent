import unittest
from sbagent.agent import Agent, parse_action
from sbagent.browser import FakeBrowser


class ScriptedLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    def complete(self, messages):
        return self.replies.pop(0)


class T(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_action('sure: {"action":"read"}')["action"], "read")
        with self.assertRaises(ValueError):
            parse_action("no json")

    def test_full_run(self):
        b = FakeBrowser({"https://x.test": "Hello page"})
        llm = ScriptedLLM(['{"action":"goto","url":"https://x.test"}', '{"action":"read"}',
                           '{"action":"done","answer":"Hello page"}'])
        ag = Agent(llm, b)
        self.assertEqual(ag.run("read x"), "Hello page")
        self.assertEqual(len(ag.trace), 3)
        self.assertEqual(b.log[0], ("goto", "https://x.test"))

    def test_bad_reply_recovers(self):
        llm = ScriptedLLM(["oops", '{"action":"done","answer":"ok"}'])
        ag = Agent(llm, FakeBrowser())
        self.assertEqual(ag.run("t"), "ok")
        self.assertEqual(ag.trace[0]["action"]["action"], "error")

    def test_step_limit(self):
        llm = ScriptedLLM(['{"action":"read"}'] * 3)
        self.assertIn("step limit", Agent(llm, FakeBrowser(), max_steps=3).run("t"))

    def test_password_field_refused(self):
        b = FakeBrowser()
        llm = ScriptedLLM(['{"action":"type","selector":"#password","text":"x"}', '{"action":"done","answer":"d"}'])
        Agent(llm, b).run("t")
        self.assertFalse(any(e[0] == "type" for e in b.log))


if __name__ == "__main__":
    unittest.main()
