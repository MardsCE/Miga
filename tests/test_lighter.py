"""Trafilatura finds the same with and without what miga/lighter.py does to it."""
import importlib.util
import json
import random
import re
import subprocess
import sys
import unittest
from unittest import mock

import trafilatura
from lxml import html

from miga import lighter

SENTENCES = [f"The ferry number {i} crosses the strait in winter, when the ice closes the north channel, with {i * 7} people on board." for i in range(40)]
TITLED = f"<html><head><title>Ferries</title></head><body><article><h1>Ferries</h1>{''.join(f'<p>{s}</p>' for s in SENTENCES[:12])}%s</article>%s</body></html>"
OPTIONS = {"output_format": "markdown", "include_tables": True, "include_comments": False}
LISTS = ("OVERALL_DISCARD_XPATH", "REMOVE_COMMENTS_AND_LISTS_XPATH", "RAW_TREE_PRUNE_XPATH", "DISCARD_IMAGE_ELEMENTS", "TEASER_DISCARD_XPATH", "BODY_XPATH")
ATTRIBUTES = ("id", "class", "role", "style", "itemprop", "data-component", "data-lp-replacement-content", "aria-hidden")


def _originals():
    """The expressions as trafilatura has them, read again from its file."""
    spec = importlib.util.spec_from_file_location("original_xpaths", lighter.xpaths.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _words(expressions):
    """All that the expressions look for, whole and in pieces, and some that they do not."""
    texts = [text for e in expressions for text in re.findall(r"'([^']*)'", e.path)]
    pieces = {p for t in texts for p in re.split(r"[|()?:^!]|\[-_\]", t)}
    return sorted({w for w in (*texts, *pieces, *(t[:-4] for t in texts), "comment-1", "infinitescroll", "Teaser", "Main-Content", "Page-Content", "Navigation", "FullText") if len(w) < 40}
                  | {"plain", "column", "w3", " ", ""})


def _page(rng, words):
    """Elements of every kind, some inside others, whose attributes come in any order and say one, two or three of those words."""
    page = html.fromstring("<html><body></body></html>")
    places = [page.body]
    for _ in range(400):
        e = html.Element(rng.choice(("article", "aside", "details", "div", "div", "div", "item", "list", "main", "ol", "p", "section", "span", "ul", "h1", "h2", "em")))
        for name in rng.sample(ATTRIBUTES, rng.choice((0, 1, 1, 2, 3))):
            e.set(name, rng.choice(("", " ", "-", "a")).join(rng.choices(words, k=rng.choice((1, 1, 2, 3)))))
        rng.choice(places[-30:]).append(e)
        places.append(e)
    return page


class SameElements(unittest.TestCase):
    def test_as_with_xpath(self):
        rng, original, found = random.Random(7), _originals(), {}
        words = _words([e for name in LISTS for e in getattr(original, name)])
        for _ in range(100):
            page = _page(rng, words)
            for name in LISTS:
                for i, (before, now) in enumerate(zip(getattr(original, name), getattr(lighter.xpaths, name), strict=True)):
                    first = 1 if name == "BODY_XPATH" else None         # it only uses the first one
                    expected = before(page)[:first]
                    self.assertEqual(expected, list(now(page))[:first], f"{name} {i}: {before.path}")
                    found[name, i] = found.get((name, i), 0) + len(expected)
        self.assertGreater(min(found.values()), 5, found)


def _told(rng, page):
    """The same page, with something to say."""
    for e in page.body.iter("p", "div", "span", "item", "h1", "h2", "section", "article", "main", "aside"):
        if rng.random() < 0.6:
            e.text = " ".join(rng.choices(SENTENCES, k=rng.choice((1, 1, 2, 5)))) if e.tag == "p" or rng.random() < 0.3 else "A label"
        if rng.random() < 0.1:
            e.tail = rng.choice(SENTENCES)
    return html.tostring(page, encoding="unicode")


def told_pages():
    rng = random.Random(11)
    words = _words([e for name in LISTS for e in getattr(_originals(), name)])
    return [_told(rng, _page(rng, words + ["plain"] * 400)) for _ in range(60)]


class SameText(unittest.TestCase):
    CODE = ("import json, sys, trafilatura; {}\n"
            "for page in json.load(sys.stdin):\n"
            "    tree = trafilatura.load_html(page); title = trafilatura.extract_metadata(tree, default_url='https://x.test/a', extensive=False).title\n"
            "    print(json.dumps([title, trafilatura.extract(tree, url='https://x.test/a', output_format='markdown', include_comments=False)]))")

    def test_as_without_it(self):
        pages = json.dumps([TITLED % ("", ""), *told_pages()]).encode()
        before, now = (subprocess.run([sys.executable, "-W", "ignore", "-c", self.CODE.format(extra)], input=pages, capture_output=True, check=True)
                       .stdout.splitlines() for extra in ("", "import miga.lighter"))
        self.assertEqual(before, now)
        self.assertGreater(len(set(now)), 30)


class Less(unittest.TestCase):
    def test_only_the_title_is_looked_for(self):
        page = TITLED % ('<p class=author>By Ann Vossberg</p><a rel="tag license" href=/by/4.0/>CC</a>', "")
        d = trafilatura.extract_metadata(trafilatura.load_html(page))
        self.assertEqual((d.title, d.author, d.tags, d.categories, d.license), ("Ferries", None, [], [], None))

    def test_the_second_opinion_is_only_asked_for_when_it_can_change_something(self):
        for page, needed in ((TITLED % ("", ""), False), (TITLED % ("", "<script>var words = 'none of this is text';</script>" * 200), False),
                             (TITLED % ("", f"<div>{' '.join(SENTENCES[12:20])}</div>"), False),
                             (TITLED % ("", f"<div>{' '.join(SENTENCES[12:30])}</div>"), True), (TITLED % ("<table><tr><td>1</table>" * 14, ""), True),
                             (TITLED % ("", f"<xmp>{'<td>1</td>' * 20}</xmp>"), True)):       # what looks like tags in there is text
            with mock.patch.object(lighter.external, "try_readability", wraps=lighter.external.try_readability) as second:
                self.assertIn("The ferry number 3 ", trafilatura.extract(trafilatura.load_html(page), **OPTIONS))
            self.assertEqual(second.called, needed, page[-60:])


if __name__ == "__main__":
    unittest.main()
