import json
import unittest

from sbagent.agent import Agent, parse_action
from sbagent.browser import FakeBrowser
from sbagent.secrets import SecretStore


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

    def test_new_actions_reach_the_browser(self):
        b = FakeBrowser({"https://x.test": "page"})
        llm = ScriptedLLM([
            '{"action":"goto","url":"https://x.test"}',
            '{"action":"select","selector":"#s","value":"2"}',
            '{"action":"press","selector":"#s","key":"Enter"}',
            '{"action":"scroll","to":"bottom"}',
            '{"action":"tab","op":"new","url":"https://y.test"}',
            '{"action":"done","answer":"ok"}',
        ])
        Agent(llm, b).run("t")
        kinds = [e[0] for e in b.log]
        self.assertIn("select", kinds)
        self.assertIn("press", kinds)
        self.assertIn("scroll", kinds)
        self.assertIn("tab", kinds)

    def test_login_uses_secret_and_never_records_it(self):
        b = FakeBrowser()
        secrets = SecretStore(inline={"practice": {"username": "student", "password": "s3cret-value"}})
        llm = ScriptedLLM([
            '{"action":"login","secret":"practice","user_selector":"#u","pass_selector":"#p","submit_selector":"#go"}',
            '{"action":"done","answer":"logged in"}',
        ])
        ag = Agent(llm, b, secrets=secrets)
        ag.run("log in")
        self.assertIn(("login", "#u", "#p", "#go"), b.log)
        dumped = json.dumps(ag.trace)
        self.assertNotIn("s3cret-value", dumped)
        self.assertNotIn("student", dumped)

    def test_unknown_secret_is_an_error_not_a_crash(self):
        b = FakeBrowser()
        llm = ScriptedLLM(['{"action":"login","secret":"missing","user_selector":"#u","pass_selector":"#p"}',
                           '{"action":"done","answer":"d"}'])
        ag = Agent(llm, b, secrets=SecretStore())
        ag.run("t")
        self.assertIn("error", json.dumps(ag.trace).lower())

    def test_verification_reads_the_page(self):
        b = FakeBrowser({"https://x.test": "Thank you, your order is confirmed"})
        llm = ScriptedLLM(['{"action":"goto","url":"https://x.test"}', '{"action":"done","answer":"submitted"}'])
        ag = Agent(llm, b)
        ag.run("submit the form")
        self.assertTrue(ag.verification["verified"])
        self.assertIn("confirmed", ag.verification["evidence"])

    def test_progress_summary_is_carried_in_context(self):
        seen = []

        class Cap(ScriptedLLM):
            def complete(self, messages):
                seen.extend(messages)
                return super().complete(messages)

        b = FakeBrowser({"https://x.test": "page text"})
        llm = Cap(['{"action":"goto","url":"https://x.test"}', '{"action":"read"}',
                   '{"action":"done","answer":"ok"}'])
        Agent(llm, b).run("t")
        joined = json.dumps(seen)
        self.assertIn("Progress so far", joined)
        self.assertIn("1. goto", joined)

    def test_downloads_are_reported(self):
        b = FakeBrowser({"https://x.test": "page"})
        orig_click = b.click

        def click(sel):
            b.downloads.append("/app/downloads/report.pdf")
            return orig_click(sel)

        b.click = click
        llm = ScriptedLLM(['{"action":"goto","url":"https://x.test"}',
                           '{"action":"click","selector":"#dl"}',
                           '{"action":"done","answer":"ok"}'])
        ag = Agent(llm, b)
        ag.run("download it")
        self.assertIn("downloaded: /app/downloads/report.pdf", json.dumps(ag.trace))

    def test_evidence_window_finds_the_relevant_slice(self):
        page = "menu " * 600 + " Born: Alan Mathison Turing, 23 June 1912, Maida Vale, London " + "footer " * 600
        window = Agent._evidence_window(page, "His date of birth is 23 June 1912")
        self.assertIn("23 June 1912", window)

    def test_verification_flags_an_error_page(self):
        b = FakeBrowser({"https://x.test": "Error: invalid password"})
        llm = ScriptedLLM(['{"action":"goto","url":"https://x.test"}', '{"action":"done","answer":"done"}'])
        ag = Agent(llm, b)
        ag.run("log in")
        self.assertFalse(ag.verification["verified"])


if __name__ == "__main__":
    unittest.main()
