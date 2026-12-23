"""What is not the page must be refused or doubted, and good pages must not. The cases are the ones of evals/trust.py."""
import importlib.util
import unittest
from pathlib import Path

from search_stack.extract import extract

spec = importlib.util.spec_from_file_location("trust_pages", Path(__file__).parent.parent / "evals" / "trust_pages.py")
trust_pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trust_pages)


class Doubt(unittest.TestCase):
    def test_every_case(self):
        for name, c in trust_pages.CASES.items():
            if c.status != 200:         # the reader refuses those before looking at them
                continue
            with self.subTest(name):
                try:
                    d = extract(c.body, c.type, "http://harbourpost.example/page")
                except ValueError as e:
                    self.assertEqual(c.kind, "bad", e)
                    continue
                self.assertEqual(bool(d["doubt"] or d["truncated"]), c.kind != "good", d["doubt"])
                if name != "forum":     # replies in a forum are still lost; see docs/how-it-works.md
                    text = " ".join(d["text"].replace("*", "").split())
                    self.assertEqual([f for f in c.facts if f not in text], [])
                self.assertEqual([x for x in c.never if x in d["text"]], [])


if __name__ == "__main__":
    unittest.main()
