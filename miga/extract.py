"""Bytes to clean text. Runs in worker processes, because it parses content nobody has vetted."""
import io
import json
import re
import warnings
from collections import Counter
from urllib.parse import parse_qsl, urljoin, urlsplit

warnings.filterwarnings("ignore", message="SOCKS support in urllib3")       # trafilatura can download pages too; here it never does
import trafilatura
from lxml import etree, html

from . import declared, doubt, forum, lighter, papers        # noqa: F401
from .doubt import DECLARED, FRAMED, MENUS
from .process import give_back

MAX_TEXT = 500_000
MAX_PDF_PAGES = 200

# With this much code and hardly any text, the content was meant to arrive later.
APP_CODE = 20_000       # characters of inline scripts
APP_FILES = 5           # script files
LITTLE = 1500           # characters: with more text than this, an image or a PDF is not what the page is about
PICTURE = "The content of this page seems to be an image, which is not read here: what comes first is only its title and its description."
VISIBLE = 600           # characters of the whole page, menus included; twice that if it asks for JavaScript. No ordinary page with so much code had so few
ASKS = re.compile(r"java ?script", re.I)
SHELL = "Little text arrived, from a page with much code: its content may be missing, because it may need JavaScript, which is not run here."
PREVIEW = "The site only shows part of this page without an account or a subscription."

# Tables that lay out or navigate instead of holding data.
LAYOUT_TABLE = re.compile(r"navbox|sidebar|metadata|mbox|presentation", re.I)

# Text a visitor does not see is the usual place to plant instructions for an agent.
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|(?<![-\w])opacity\s*:\s*0(\.0+)?\s*(;|!|$)|"
                          r"font-size\s*:\s*0(\.0+)?(px|r?em|%|pt)?\s*(;|!|$)|(left|top|text-indent)\s*:\s*-\d{4,}", re.I)
NOT_TEXT = ("script", "style", "noscript")
MOSTLY_HIDDEN = 0.2     # above this share, it is a page that JavaScript reveals, not a trick
INVISIBLE = re.compile("[\U000e0000-\U000e007f\u202a-\u202e\u2066-\u2069]")     # Unicode tags and direction overrides

# Trafilatura bets on one element being the article. When it is the wrong one, the rest of the page was lost without a word.
AROUND = ("nav", "footer", "header", "aside", "form")
APART = re.compile(r"(^|[\s_-])(comments?|disqus|respond|replies|related|recommend\w*|sidebar|side-?bar|menu|nav\w*|breadcrumbs?|footer|cookies?|consent|modal|popup|"
                   r"newsletter|share|social|promo|banner|ads?|upsell|you-may-like)([\s_-]|$)", re.I)
LONG = 100              # characters of a paragraph that is part of what the page has to say
CUT = 0.4               # with less than this share of those paragraphs, it was the wrong element
SHORT = 3000
THIN = 0.3              # with less than this share of all the text, the page has few paragraphs: a list, a shop
SOME = 400              # characters outside menus with which the main element of a page has content, even if they are only names

# Trafilatura puts a backslash before whatever Markdown could misread, except in code and formulas. To an agent, which reads the text
# as it comes, that turns my_table into another name.
VERBATIM = re.compile(r"(```.*?```|`(?<!\\`)[^`\n]+`|\$\$[^$]+\$\$|\$(?=[^\s$])[^$\n]*?(?<=[^\s\\])\$(?![\w({]))", re.S)
ESCAPE = re.compile(r"\\(?<!\\\\)([][_*<~`])")
REFERENCE_MARK = re.compile(r"<sup>(?:<sup>)*(\[[^][\n]{1,12}\])</sup>(?:</sup>)*")
EDIT_LINK = re.compile(r"(?m)^(#+ .+\n+)\\\[.{1,60}\\\]$\n*")        # what a wiki puts under each heading


def extract(body, content_type, url, cut=False):
    """{title, text, type, truncated, doubt}. `cut`: this is only the beginning of the document. Raises ValueError when there is no text
    to extract, or it is not the page's."""
    try:
        return _extract(body, content_type, url, cut)
    finally:
        give_back()     # 64 MB per process instead of 113 after 40 pages


def _extract(body, content_type, url, cut):
    unsure = None
    if "pdf" in content_type or body[:5] == b"%PDF-":
        title, text, long = _pdf(body)
        kind, cut = "pdf", cut or long
    elif "html" in content_type or "xml" in content_type or (not content_type and b"<html" in body[:2000].lower()):
        title, text, unsure = _html(body, url)
        kind, cut = "html", cut and not _ended(body)
    else:
        title, text, kind = "", body.decode("utf-8", "replace"), "text"
        if "json" in content_type:
            kind = "json"
            try:
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
            except ValueError:
                pass
    text = INVISIBLE.sub("", text)
    return {"title": title, "text": text[:MAX_TEXT], "type": kind, "truncated": cut or len(text) > MAX_TEXT, "doubt": unsure}


def _texts(e):
    """The pieces of text inside an element, in order and without code. With thousands of them, XPath took 20 times longer."""
    for event, x in etree.iterwalk(e, events=("start", "end", "comment", "pi")):
        if event == "start":
            if x.text and x.tag not in NOT_TEXT:
                yield x.text
        elif x.tail and x is not e and x.getparent().tag not in NOT_TEXT:
            yield x.tail


def _size(e):
    return sum(len(t.strip()) for t in _texts(e))


def _load(body):
    tree = trafilatura.load_html(body)
    if tree is None:
        return None
    hidden = {}
    for e in tree.xpath("//*[@hidden or @style]"):
        if e.tag not in ("html", "body", "script", "style") and (
                e.get("hidden") is not None or HIDDEN_STYLE.search(e.get("style") or "")) and e.find(".//math") is None:
            if not any(a in hidden for a in e.iterancestors()):
                hidden[e] = True
    if hidden and sum(map(_size, hidden)) <= MOSTLY_HIDDEN * _size(tree):
        for e in hidden:
            e.drop_tree()
    return tree


def _html(body, url):
    tree = _load(body)
    if tree is None:
        raise ValueError("page is not readable HTML")
    if doubt.WALL.search(body):
        raise ValueError("the site answered with a bot check instead of the page")
    if paper := papers.from_latexml(tree, url):
        return paper
    paper = papers.tags(tree)
    # Only the title is used. An extensive search for the date took a sixth of the time, and 40 MB per process to know the months in every language.
    try:
        meta = trafilatura.extract_metadata(tree, default_url=url, extensive=False)
    except Exception:       # it stops at some dates, which are of no use here
        meta = None
    title = (meta and meta.title) or " ".join((tree.findtext(".//title") or "").split())
    scripts = tree.xpath("//script")
    app = sum(len(s.text or "") for s in scripts) > APP_CODE or sum(s.get("src") is not None for s in scripts) >= APP_FILES
    visible = " ".join(" ".join(t for b in tree.xpath("//body") for t in _texts(b)).split())
    paragraphs = [t for _, t in _paragraphs(tree)]
    _keep_data_tables(tree)
    _without_declared(tree)
    # extract, not bare_extraction: the latter returns empty text when asked for Markdown.
    text = trafilatura.extract(tree, url=url, output_format="markdown", include_tables=True, include_comments=False) or ""
    if forum.is_forum(url, body):
        text = forum.add_messages(text, _load(body), url)
    text = _as_written(text)
    if len(text) < 2 * CUT * len(visible):
        text = _recover(text, paragraphs, body, url, forum.is_forum(url, body))
    instead = doubt.not_the_page(title, text) if len(text) >= 80 else doubt.NEEDS_JS
    labels = app and doubt.only_menus(text) and len(_raw(body)[0]) < SOME
    if (labels or instead == doubt.NEEDS_JS) and (said := declared.text(_load(body), url)):
        return title, said, DECLARED
    pdf = _framed_pdf(tree, url)
    if len(text) < 80 and not pdf:
        raise ValueError("page has no readable text without running JavaScript")
    if pdf and (len(text) <= LITTLE or _file(url).endswith(".pdf")):
        return title, text or f"[PDF: {pdf}]", FRAMED + pdf
    if instead:
        raise ValueError(f"the site answered with {instead} instead of the page")
    if labels:
        return title, text, MENUS
    if paper and (warning := papers.only_abstract(text, url, paper.get("citation_pdf_url"))):
        return title, text, warning
    if len(text) <= LITTLE and (says := _picture(tree, title)):
        return title, f"[Image: {says}]\n\n{text}", PICTURE
    if doubt.preview(text, visible):
        return title, text, PREVIEW
    if app and len(visible) < VISIBLE * (1 + any(ASKS.search(e.text_content()) for e in tree.iter("noscript"))):
        return title, text, SHELL
    return title, text, None


def _without_declared(tree):
    """When it finds little text, trafilatura takes the one that the page declares in JSON-LD and does not say so. No visitor sees that text:
    it is up to `declared` to use it, with a warning. All it needs from there is whether the page is a thread."""
    for s in tree.iterfind(".//script[@type='application/ld+json']"):
        s.text = '"@type": "DiscussionForumPosting"' if "DiscussionForumPosting" in (s.text or "") else ""


def _ended(body):
    """Whether the main element of a page had ended before the page was cut: what is missing is then code, comments or a footer. The parser
    closes what the cut left open, so an element that had not ended is the last one of the page, or holds it."""
    tree = trafilatura.load_html(body)
    mains = tree.xpath("//main | //*[@role='main']")[:1] or tree.xpath("//article")
    last = tree
    while len(last) and last not in mains:
        last = last[-1]
    return len(mains) == 1 and last not in mains


def _paragraphs(tree):
    """[(element, text)] of the long paragraphs of a page, except those of its menus and those made of links."""
    found = []
    for p in tree.iter("p"):
        text = " ".join(p.text_content().split())
        if len(text) >= LONG and sum(len(a.text_content()) for a in p.iter("a")) < len(text) / 2 and not any(map(_apart, p.iterancestors())):
            found.append((p, text))
    return found


def _picture(tree, title):
    """What the image that a page is about says, as in a comic: the only one with the name of the page, if it says something else. Shops have
    several, or one that only adds the colour. Only its `alt` and its `title`, which a visitor gets to see: a hidden transcript cannot be told
    apart from hidden orders for an agent."""
    words, said = lambda s: set(re.findall(r"\w+", s.lower())), []       # noqa: E731
    for e in tree.iter("img"):
        texts = dict.fromkeys(t for k in ("alt", "title") if len(t := " ".join((e.get(k) or "").split())) > 3)
        if any(t.lower() in title.lower() or len(title) > 3 and title.lower() in t.lower() for t in texts) and not any(
                a.tag == "a" or _apart(a) for a in e.iterancestors()):
            said.append(" | ".join(texts))
    return said[0][:500] if len(said) == 1 and len(words(said[0]) - words(title)) >= 5 else None


def _file(url):
    return urlsplit(url or "").path.rsplit("/", 1)[-1].lower()


def _framed_pdf(tree, url):
    """The address of the PDF that a page shows inside, or offers to download when the address of the page is the one of a PDF."""
    shown = [(e.get("src") or e.get("data") or "", e.get("type")) for e in tree.iter("iframe", "embed", "object")]
    if _file(url).endswith(".pdf"):
        shown += [(a.get("href"), None) for a in tree.iter("a") if a.get("href") and _file(a.get("href")) == _file(url)]
    for address, kind in shown:
        try:
            inside = [v for _, v in parse_qsl(urlsplit(address).query) if _file(v).endswith(".pdf")]        # of a viewer
            pdf = urljoin(url or "", inside[0] if inside else address).split("#")[0]
            if (inside or kind == "application/pdf" or _file(pdf).endswith(".pdf")) and pdf != url and re.fullmatch(r"https?://[\x21-\x7e]{5,300}", pdf):
                return pdf
        except ValueError:      # not an address
            pass
    return None


def _apart(e):
    """Whether an element holds something else than what the page is about."""
    return e.tag in AROUND or (e.tag not in ("html", "body", "main", "article") and bool(APART.search(f"{e.get('id') or ''} {e.get('class') or ''}")))


def _share(paragraphs, text):
    """How much of these paragraphs is in a text. Compared by a few letters of each, because the text has marks and links in between."""
    letters = lambda s: re.sub(r"\W+", "", s).lower()       # noqa: E731
    text, total = letters(text), sum(map(len, paragraphs))
    return sum(len(p) for p in paragraphs if letters(p[:200])[10:60] in text) / total if total >= 10 * LONG else 1


def _recover(text, paragraphs, body, url, thread):
    """The text of a page when what was extracted is only a small part of it."""
    if (had := _share(paragraphs, text)) < CUT:
        for other in (_around_paragraphs(body, url), _raw(body)[1]):
            if _share(paragraphs, other) >= had + 0.2:
                return other
    if len(text) >= SHORT or thread and len(text) >= 250:
        return text
    main, raw = _raw(body)
    if len(raw) > (max(1500, len(text) / THIN) if len(text) >= 250 else 2 * len(text)):
        return raw
    return _fuller(text, main, raw)


def _fuller(text, main, raw):
    """What the main element says, or the whole page if there is little, when most of it was dropped and it has what was extracted."""
    letters = lambda s: re.sub(r"\W+", "", s).lower()       # noqa: E731

    def share(lines, text):
        lines, text = [letters(x) for x in lines.splitlines()], letters(text)
        return sum(len(x) for x in lines if x in text) / max(1, sum(map(len, lines)))
    for other, times in ((main, 1.5), (raw if len(text) < 1000 else "", 2)):
        if len(other) >= max(SOME, times * len(text)) and share(other, text) < 0.5 <= share(text, other):
            return other
    return text


def _drop(tree, tags):
    for e in [e for e in tree.iter(etree.Element) if e is not tree and (e.tag in tags or _apart(e))]:
        if isinstance(e, html.HtmlElement) and e.getparent() is not None:
            e.drop_tree()


def _around_paragraphs(body, url):
    """What trafilatura extracts from the smallest element with nearly all the long paragraphs, when told that it is the article."""
    tree = _load(body)
    inside, total = Counter(), 0
    for p, text in _paragraphs(tree):
        total += len(text)
        inside.update({a: len(text) for a in p.iterancestors()})
    box = min((e for e, n in inside.items() if n >= 0.9 * total), key=lambda e: sum(1 for _ in e.iter()))
    _drop(box, NOT_TEXT)
    for e in box.iter(etree.Element):
        for name in ("id", "class", "role"):        # what misled it
            e.attrib.pop(name, None)
    page = html.document_fromstring("<html><body><article></article></body></html>")
    box.tag, box.tail = "div", None
    page.find(".//article").append(box)
    _keep_data_tables(page)
    return _as_written(trafilatura.extract(page, url=url, output_format="markdown", include_tables=True, include_comments=False) or "")


def _raw(body):
    """All the text outside menus: that of the main element, and that of the page. Home pages, listings and product sheets are not
    "articles", and this beats nothing."""
    tree = _load(body)
    _drop(tree, (*NOT_TEXT, "svg", "template"))
    mains = tree.xpath("//main | //*[@role='main']")
    return ["\n".join(t for t in (" ".join(x.split()) for x in e.itertext()) if t) if e is not None else "" for e in (mains[0] if mains else None, tree)]


def _as_written(text):
    """Without the escapes, the tags around reference marks and the padding of table cells."""
    if "\n\\[" in text:
        text = EDIT_LINK.sub(r"\1", text)
    parts = VERBATIM.split(text)         # every other one is code or a formula
    parts[::2] = [REFERENCE_MARK.sub(r"\1", ESCAPE.sub(r"\1", p)).replace("|  |", "||").replace("| \n", "|\n") for p in parts[::2]]
    return "".join(parts)


def _keep_data_tables(tree):
    """Trafilatura drops long tables that are mostly links, which describes most "List of ..." tables, and loses the text of
    a table or a list nested in a cell. Unlink the first kind and flatten the others."""
    for t in list(tree.iter("table")):
        if t.getparent() is None or LAYOUT_TABLE.search(f"{t.get('class')} {t.get('role')}"):
            continue
        for x in t.xpath(".//td//*[self::li or self::dt or self::dd] | .//th//li"):
            x.tag, x.tail = "span", "; " + (x.tail or "")
        for x in t.xpath(".//td//*[self::ul or self::ol or self::dl] | .//th//*[self::ul or self::ol]"):
            x.tag, x.text = "span", "; " * (x.getparent().tag == "span") + (x.text or "")
        if any(a.tag == "td" for a in t.iterancestors()):
            for x in t.iter("tr", "td", "th", "tbody", "thead"):
                x.tag, x.tail = "span", (x.tail or "") + " "
            t.tag = "span"
        elif t.find(".//th") is not None:
            etree.strip_tags(t, "a")


def _pdf(body):
    from pypdf import PdfReader         # 16 MB and a tenth of a second, and few pages are PDFs
    r = PdfReader(io.BytesIO(body))
    if r.is_encrypted and not r.decrypt(""):
        raise ValueError("PDF is password-protected")
    parts, total = [], 0
    for i, page in enumerate(r.pages, 1):
        if i > MAX_PDF_PAGES or total > MAX_TEXT:
            break
        if t := (page.extract_text() or "").strip():
            parts.append(f"[page {i}]\n{t}")
            total += len(t)
    if total < 80:
        raise ValueError("PDF has no text layer (probably scanned images)")
    return str((r.metadata or {}).get("/Title") or ""), "\n\n".join(parts), len(r.pages) > MAX_PDF_PAGES
