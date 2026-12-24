"""The messages of a forum thread. Trafilatura looks for one article, so in a thread it often keeps the first message and drops the replies.

Forums number their messages (post-123, answer-45...), which is enough to find them. They are only looked for in pages that show signs of being
a forum: elsewhere those same names are comments under an article, and adding them would bury it.
"""
import copy
import re

import trafilatura
from lxml import html

ADDRESS = re.compile(r"""//(www\.)?(forums?|community|communities|boards?|bbs|discuss(ions?)?|talk|answers|ask)\.
    |/(forums?|threads?|topics?|questions?|discussions?|boards?|t)([/?]|$)|(show|view)(topic|thread)|[/?&](thread|topic)[-=]""", re.I | re.X)
# Looked for in lower case and one by one, so that each starts with fixed letters: 10 times faster than ignoring the case. All the sites
# made with Wix have "ipsapp" in the middle of another word.
SOFTWARE = [re.compile(w, re.X) for w in (rb"discussionforumposting", rb"qapage", rb"ipsapp(?<=[^a-z]ipsapp)", rb"id=.(phpbb|xf|vbulletin|punbb|mybb)\b",
            rb"""<meta[^>]{1,200}generator[^>]{1,200}
            (phpbb|vbulletin|xenforo|discourse|invision|mybb|smf|simple\ machines|nodebb|flarum|vanilla|woltlab|punbb|fluxbb)""")]

BLOCKS = ("div", "article", "li", "tr", "table", "section", "td", "dl", "tbody")
NUMBERED = re.compile(r"""(js-|el|find)?((p|post|pid|discussion|msg|message|comment|answer|reply|tree|edit)([-_]?(body|content|message))?)?[-_]?\d+
    |question""", re.I | re.X)
NAMED = re.compile(r"""(^|\s)(\w+[-_]{1,2})?(post|comment|reply|answer|message)
    ([-_]{1,2}(item|container|wrapper|body|row|list-item|box|block))?(\s|$)""", re.I | re.X)

# Inside a message: what was written, who wrote it, and what surrounds it.
WRITTEN = re.compile(r"""\b(bbwrapper|post_?-?body|post_message\w*|post-?_?(content|text|message)\w*|message-?(body|content|text)\w*|cooked|s-prose
    |js-post-body|comment-?_?(body|content|text|copy)|commtext|md|entry-content|content|text|articlebody)\b""", re.I | re.X)
AUTHOR = re.compile(r"\b(user-?_?name|author|poster|creator|nick(name)?|hnuser|user-details|name)\b", re.I)
AROUND = re.compile(r"""signature|avatar|profile|user-?_?(info|cell|details|card|title|stats|extras)|postbit|reaction|toolbar|button|controls?\b
    |share|likes?\b|actions?\b|menu|attribution|breadcrumb|pagination|vote""", re.I | re.X)


def is_forum(url, body):
    if ADDRESS.search(url or ""):
        return True
    body = body.lower()
    return any(w.search(body) for w in SOFTWARE)


def add_messages(text, tree, url):
    """The thread's messages, each with its author, after whatever `text` has that is not in them. `text` itself if there are none."""
    found = _outermost(tree, "id", NUMBERED.fullmatch)
    if len(found) < 2:
        found = _outermost(tree, "class", NAMED.search)
    if len(found) < 2:
        return text
    messages = trafilatura.extract(_only(found), url=url, output_format="markdown", include_tables=True, include_comments=True, favor_recall=True) or ""
    # Whatever is only in `text` stays, except short lines from around a message: "7 people liked this".
    there, around = _letters(messages), _letters("".join(e.text_content() for e in found))
    rest = [line for line in text.splitlines() if len(line.split()) > 3 and _letters(line) not in there
            and (len(line.split()) > 8 or _letters(line) not in around)]
    return "\n\n".join([*rest, messages]) if messages else text


def _outermost(tree, attribute, matches):
    found = [e for e in tree.xpath(f"//body//*[@{attribute}]") if e.tag in BLOCKS and matches(e.get(attribute)) and _words(e) > 2]
    inside = set(found)
    return [e for e in found if not any(a in inside for a in e.iterancestors())]


def _only(found):
    """A page with nothing but these messages, without the names that would make trafilatura skip them."""
    article = html.Element("article")
    for e in found:
        if name := _author(e):
            p = html.Element("p")
            p.append(html.Element("strong"))
            p[0].text = name
            article.append(p)
        for part in _written(e):
            part = copy.deepcopy(part)
            part.tail = None
            for x in list(part.iterdescendants()):
                if isinstance(x, html.HtmlElement) and x.getparent() is not None and (
                        x.tag in ("script", "style", "button", "form", "nav", "svg", "noscript") or AROUND.search(_names(x))):
                    x.drop_tree()
            for x in part.iter():
                if isinstance(x, html.HtmlElement):
                    for a in ("class", "id", "itemprop", "role", "data-testid"):
                        x.attrib.pop(a, None)
            if part.tag in BLOCKS:
                part.tag = "div"
            article.append(part)
    page = html.fromstring("<html><body></body></html>")
    page.body.append(article)
    return page


def _written(e):
    """The parts of a message its author wrote; all of it if they cannot be told apart."""
    parts = [x for x in e.iterdescendants("div", "td", "section", "article", "blockquote", "span") if WRITTEN.search(_names(x)) and not AROUND.search(_names(x))]
    inside = set(parts)
    parts = [x for x in parts if not any(a in inside for a in x.iterancestors())]
    return parts if sum(map(_words, parts)) >= 0.3 * _words(e) else [e]


def _author(e):
    names = (" ".join(x.text_content().split()) for x in e.iterdescendants() if isinstance(x, html.HtmlElement) and AUTHOR.search(_names(x)))
    return e.get("data-author") or next((n for n in names if 1 < len(n) <= 40), "")


def _names(e):
    return f"{e.get('class')} {e.get('id')} {e.get('itemprop')}"


def _words(e):
    return sum(len(t.split()) for t in e.xpath(".//text()[not(parent::script or parent::style or parent::noscript)]"))


def _letters(s):
    return re.sub(r"\W+", "", s.lower())
