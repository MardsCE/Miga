"""Trafilatura without the work that is of no use here. The same text comes out, in little more than half the time. So does the title, except in a page with
control characters hidden in it, where looking for the author failed and took the title with it.

It has no options for this, so some of its functions are replaced from outside. Each part of this file stands on its own, and tests/test_lighter.py fails if
a new version of trafilatura no longer has what is replaced, or finds something else than before."""
import functools
import math
import re

from trafilatura import core, external, metadata, xpaths

# ── Only the title ────────────────────────────────────────────────────────────

# Of all that it finds out about a page only the title is used. The author, the tags and the license took a sixth of the time that a page needs. The date is
# still looked for: it takes little, and when it stops at a strange one the title comes from another place.
for unused, nothing in {"extract_author": None, "extract_catstags": [], "extract_license": None}.items():
    setattr(metadata, unused, lambda *_, nothing=nothing, **__: nothing)


# ── A second opinion, only when it can change something ───────────────────────

_compare = core.compare_extraction


def _compare_if_needed(tree, body, text, options):
    """It also extracts each page with readability, to stay with that when it brings more than twice as much text, or when its own has no paragraphs.
    In more than half of the pages all their text put together is not twice as much, and to find it out this way costs a tenth as much."""
    if options.focus == "balanced" and len(text) >= options.min_extracted_size and _all_text(tree) <= 2 * len(text) and (
            any(t for p in body.iter("p") for t in p.itertext()) and len(body.findall(".//table")) <= len(body.findall(".//p"))
            and not body.xpath(external.SANITIZED_XPATH)):      # what makes it try a third way
        return body, text
    return _compare(tree, body, text, options)


def _all_text(tree):
    """No text taken from this page can be longer: what is left after taking out pieces never has more words. Except where HTML is written as it is:
    readability takes its tags for text."""
    if next(tree.iter("xmp", "noembed", "noframes", "plaintext"), None) is not None:
        return math.inf
    size = lambda s: len(" ".join(s.split()))       # noqa: E731
    return size(tree.text_content()) - sum(size(s.text or "") for s in tree.iter("script", "style")) + sum(len(" VIDEO ") for _ in tree.iter("iframe"))


core.compare_extraction = _compare_if_needed


# ── What it looks for by its attributes ───────────────────────────────────────

# A `class` that says "sidebar", an `id` that says "footer". In its XPath expressions, each regular expression calls Python for each element, and that took a
# sixth of the time that a page needs. Going through the elements in Python, as trafilatura itself does to find the author, is five times faster. The long
# lists of words still come from its expressions.
BLOCKS = ("div", "item", "list", "p", "section", "span")
MAINS = ("article", "div", "main", "section")
SHELLS = ("aside", "div", "section")
LISTS = ("ol", "ul")


def _words(expression, attribute):
    """The regular expressions with which an XPath looks at an attribute."""
    return re.findall(rf"\(@{attribute} and re:test\(@{attribute}, '([^']*)'\)\)", expression.path)


def _is(*values):
    return rf"\A(?:{'|'.join(values)})\Z"


def _matcher(alone, first=()):
    """`alone`: {attribute: what to look for in it}. `first`: [(attributes, what to look for in the one written first)], which is all that XPath looks at
    in "@id|@class"."""
    alone = {name: re.compile(words).search for name, words in alone.items()}
    first = [(names, re.compile(words).search) for names, words in first]
    if "class" in alone:        # a page repeats a hundred of them over and over; the huge ones are not worth their memory
        search, known = alone["class"], functools.lru_cache(500)(alone["class"])
        alone["class"] = lambda value: (known if len(value) < 300 else search)(value)

    def matches(attributes):
        for name, value in attributes:
            if name in alone and alone[name](value):
                return True
        for names, search in first:
            for name, value in attributes:
                if name in names:
                    if search(value):
                        return True
                    break
        return False
    return matches


def _all(tags, *patterns):
    """In a list, because each one is then taken out of the tree."""
    matches = _matcher(*patterns)
    return lambda tree: [e for e in tree.iterdescendants(*tags) if (attributes := e.items()) and matches(attributes)]


def _first(tags, *patterns):
    matches = _matcher(*patterns)
    return lambda tree: (e for e in tree.iterdescendants(*tags) if (attributes := e.items()) and matches(attributes))


def _comments(expression):
    (in_block, in_list), (names, _) = _words(expression, "id"), _words(expression, "class")
    block, listed = _matcher({"id": in_block, "class": names}), _matcher({"id": in_list, "class": names})
    return lambda tree: [e for e in tree.iterdescendants("details", "div", "list", "section", *LISTS)
                         if (attributes := e.items()) and (listed if e.tag in LISTS else block)(attributes) and e.find(".//h1") is None]


def _endless(expression):
    """These are so rare that it is enough to know whether there may be one."""
    words = _words(expression, "id")[0]
    some = _first(SHELLS, {"id": words, "class": words})
    return lambda tree: expression(tree) if next(some(tree), None) is not None else []


def install():
    chrome, hidden = xpaths.OVERALL_DISCARD_XPATH
    xpaths.OVERALL_DISCARD_XPATH[:] = (
        _all(BLOCKS, {"id": _words(chrome, "id")[0], "class": _words(chrome, "class")[0], "role": "[nN]av", "data-component": "MostPopularStories",
                      "data-lp-replacement-content": ""}, [(("id", "class"), "cookie")]),
        _all((), {"id": _words(hidden, "id")[0], "class": _words(hidden, "class")[0], "style": "display: ?none", "aria-hidden": _is("true")},
             [(("id", "class"), "^reply-"), (("id", "style"), "hidden")]))
    xpaths.REMOVE_COMMENTS_AND_LISTS_XPATH[0] = _comments(xpaths.REMOVE_COMMENTS_AND_LISTS_XPATH[0])
    xpaths.RAW_TREE_PRUNE_XPATH[:] = _endless(xpaths.RAW_TREE_PRUNE_XPATH[0]), _all(SHELLS, {"class": "elementor-share-buttons"})
    xpaths.DISCARD_IMAGE_ELEMENTS[0] = _all(BLOCKS, {"id": "caption", "class": "caption"})
    xpaths.TEASER_DISCARD_XPATH[0] = _all(BLOCKS, {"id": "[tT]easer", "class": "[tT]easer"})
    article, _, story, content, _ = xpaths.BODY_XPATH
    words = lambda e, name, *more: "|".join((*_words(e, name), *more))       # noqa: E731
    xpaths.BODY_XPATH[0] = _first(MAINS, {"id": words(article, "id", _is("articleContent")), "class": words(article, "class", _is("post", "entry")),
                                          "itemprop": _is("articleBody")})
    xpaths.BODY_XPATH[2] = _first(MAINS, {"id": words(story, "id", _is("article", "story")), "role": _is("article"),
                                          "class": words(story, "class", "(?i:fulltext)", _is("postarea", "art-postcontent", "text", "cell", "story"))})
    xpaths.BODY_XPATH[3] = _first(MAINS, {"id": words(content, "id", _is("content"), "[mM]ain-[cC]ontent"),
                                          "class": words(content, "class", _is("content"), "[mM]ain-[cC]ontent", "[pP]age-[cC]ontent")})


install()
