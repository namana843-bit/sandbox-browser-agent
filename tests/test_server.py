"""The service module must at least import and build its pages: a syntax error there
takes the whole service down and the agent tests would not notice."""
import unittest

from sbagent import server


class T(unittest.TestCase):
    def test_imports_and_pages_render(self):
        home = server._home().decode()
        self.assertIn("sandbox browser agent", home)
        self.assertIn("textarea", home)

    def test_unknown_run_page_is_none(self):
        self.assertIsNone(server._run_page("does-not-exist"))
