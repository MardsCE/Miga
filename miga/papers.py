"""Papers. arXiv is read from its web version, and a page that only carries the abstract is told apart from the paper itself.

A PDF keeps where the ink goes, not what it means: in its text, 10²⁰ reads 1020 and the numbers of a table lose their columns. arXiv's web
versions are made from the source of the paper by LaTeXML, whose markup is always the same, so it is turned into Markdown here piece by piece.
A general extractor takes the authors, the captions and many of the equations for decoration."""
import html
import re
from urllib.parse import unquote, urljoin, urlsplit

NUMBER = r"(?P<number>([a-z-]+(\.[A-Z]{2})?/\d{7}|\d{4}\.\d{4,5})(v\d+)?)"
PDF = re.compile(rf"https?://(www\.|export\.)?arxiv\.org/pdf/{NUMBER}(\.pdf)?/?")
WEB = re.compile(rf"https?://([\w-]+\.)*arxiv\.org/html/{NUMBER}/?")
DOI = re.compile(r"https?://(dx\.)?doi\.org/(10\.\d{4,9}/[^?#]+)", re.I)


def web_version(url):
    """The address of the web version of this PDF of arXiv, or None."""
    m = PDF.fullmatch(url)
    return m and f"https://arxiv.org/html/{m['number']}"


# ── LaTeXML to Markdown ───────────────────────────────────────────────────────

BLOCK, LINE = "\x00", "\x01"        # breaks, until the spaces of the source are cleaned up
BLOCKS = {"p", "div", "section", "article", "figure", "figcaption", "table", "blockquote", "dt", "dd", "ul", "ol", "dl", "pre"}
SKIPPED = {"script", "style", "nav", "button", "img", "object"}
SPACES = f" \n\t{BLOCK}{LINE}"
NOTE_MARKS = {"ltx_note_mark", "ltx_tag_note", "ltx_note_type"}
BULLETS = {"", "•", "–", "-", "*", "∗", "◦", "⋅", "·", "‣", "▪"}


def from_latexml(tree, url):
    """(title, text, warning) or None if this page is not made by LaTeXML."""
    article = next(iter(tree.xpath("//article[contains(concat(' ', @class, ' '), ' ltx_document ')]")), None)
    if article is None:
        return None
    text = _clean(_markdown(article))
    title = next((_flat(_inside(e)) for e in article.iter("h1") if "ltx_title_document" in _names(e)),
                 _flat(tree.findtext(".//title") or "").removeprefix("Untitled Document"))
    version = _flat(" ".join(tree.xpath("//*[@id='watermark-tr']//text()")))       # "arXiv:1706.03762v7 [cs.CL] 02 Aug 2023"
    heading = f"# {title}" if title and f"# {title}\n" in text else ""
    if version:
        text = text.replace(heading, f"{heading}\n\n{version}", 1) if heading else f"{version}\n\n{text}"
    m = WEB.fullmatch(url or "")
    if m and not any("ltx_bibliography" in _names(e) for e in article.iter("section", "div")):
        return title, text, f"This web version of the paper seems incomplete: it has no references. Its PDF is at https://arxiv.org/pdf/{m['number']}"
    return title, text, None


def _names(e):
    return (e.get("class") or "").split()


def _inside(e):
    return (e.text or "") + "".join(_markdown(c) + (c.tail or "") for c in e)


def _flat(text):
    return " ".join(re.sub(f"[{BLOCK}{LINE}]", " ", text).split())


def _clean(text):
    blocks = (b.strip(f" {LINE}") for b in re.sub(r"\s+", " ", text).split(BLOCK))
    text = re.sub(f" ?{LINE} ?", "\n", "\n\n".join(filter(None, blocks)))
    return re.sub(r" ([.,;:])(?=\s)", r"\1", text)


def _latex(e):
    source = e.get("alttext") or e.text_content()
    return " ".join(re.sub(r"\\displaystyle(?![a-z])|(?<!\\)%\s*\n", "", source).split())


def _markdown(e):
    if not isinstance(e.tag, str) or e.tag in SKIPPED:
        return ""
    names = _names(e)
    if e.tag == "math":
        return f"{BLOCK}$${_latex(e)}$${BLOCK}" if e.get("display") == "block" else f"${_latex(e)}$"
    if e.tag == "svg":          # a drawing; its words are HTML inside it
        return "".join(BLOCK + _inside(f) for f in e.xpath(".//foreignobject[not(ancestor::foreignobject)]")) + BLOCK
    if e.tag == "br":
        return LINE
    if "ltx_tabular" in names:
        return _table(e)
    if e.tag == "table":
        return "".join(map(_equation, e.iter("tr"))) + BLOCK
    if "ltx_authors" in names:
        return BLOCK + ", ".join(filter(None, (_flat(_inside(c)) for c in e if "ltx_creator" in _names(c)))) + BLOCK
    if "ltx_author_notes" in names:
        return f" ({_flat(_inside(e))})"
    if "ltx_note" in names:
        note = _flat("".join(_inside(c) for c in e.iter("span") if "ltx_note_content" in _names(c)))
        return f" (note: {note})" if note else ""
    if NOTE_MARKS.intersection(names):
        return ""
    if e.tag == "li":
        label = next((c for c in e if "ltx_tag" in _names(c)), None)
        mark = "" if label is None else _flat(_inside(label))
        if label is not None:
            label.drop_tree()
        return f"{BLOCK}- {'' if mark in BULLETS else mark + ' '}{_inside(e).lstrip(SPACES)}{BLOCK}"
    text = _inside(e)
    if e.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        level = 2 if "ltx_title_abstract" in names else int(e.tag[1])
        return f"{BLOCK}{'#' * level} {_flat(text)}{BLOCK}" if text.strip() else ""
    if e.tag in ("sup", "sub"):
        return f"<{e.tag}>{text.strip()}</{e.tag}>" if text.strip() else ""
    if "ltx_listingline" in names:
        return LINE + text
    if "ltx_bibblock" in names:
        return f"{text} "
    return f"{BLOCK}{text}{BLOCK}" if e.tag in BLOCKS or "ltx_p" in names else text


def _equation(row):
    number = " ".join(_flat(_inside(t)) for t in row.iter("span") if "ltx_tag" in _names(t))
    outside = "".join(row.xpath(".//text()[not(ancestor::math)][not(ancestor::*[contains(@class, 'ltx_tag')])]"))
    if outside.strip():         # words between equations
        return BLOCK + _inside(row)
    latex = " ".join(_latex(m) for m in row.iter("math") if next(m.iterancestors("math"), None) is None)
    return f"{BLOCK}$${latex}$$ {number}" if latex else ""


def _span(cell, kind):
    """How many columns or rows a cell takes. Tables made of <span> say it in the class."""
    in_class = re.search(rf"ltx_{kind}span_(\d+)", cell.get("class") or "")
    value = cell.get(f"{kind}span") or (in_class and in_class[1]) or "1"
    return min(int(value), 60) if value.isdigit() and value.isascii() else 1


def _table(e):
    """A cell that takes several places is repeated in each: that way every number has its headings in its own row and column."""
    rows, below = [], {}        # below: column -> [rows left, text], for the cells that go on in the next rows
    for tr in e.iter():
        if "ltx_tr" not in _names(tr) or next((a for a in tr.iterancestors() if "ltx_tabular" in _names(a)), None) is not e:
            continue
        row = []

        def continued():
            while (cell := below.get(len(row))) and cell[0]:
                cell[0] -= 1
                row.append(cell[1])
        for td in (c for c in tr if "ltx_td" in _names(c)):
            continued()
            text, deep = _flat(_inside(td)).replace("|", "\\|"), _span(td, "row")
            for _ in range(_span(td, "col")):
                below[len(row)] = [deep - 1, text]
                row.append(text)
        continued()
        if any(row):
            rows.append(row)
    width = max(map(len, rows), default=0)
    if width < 2 or len(rows) < 2:      # it was only there to place things
        return BLOCK + BLOCK.join(" ".join(filter(None, r)) for r in rows) + BLOCK
    lines = ["| " + " | ".join(r + [""] * (width - len(r))) + " |" for r in rows]
    return BLOCK + LINE.join([lines[0], "|" + "---|" * width, *lines[1:]]) + BLOCK


# ── Is this the paper? ────────────────────────────────────────────────────────

WHOLE = 3000        # characters of prose; the shortest whole letter seen had 4,500, and the longest page with just an abstract 2,800
REFERENCES = re.compile(r"""\W*(references?(\ and\ notes|\ cited)?|bibliograph\w*|bibliograf[ií]a|literature(\ cited)?|works\ cited|citations?
    |(referencias|r[ée]f[ée]rences|refer[êe]ncias)(\ bibliogr\w+)?|literatur(verzeichnis)?|список\ литературы|литература|参考文献|引用文献)\W*""", re.I | re.X)
REFERENCE = re.compile(r"""[-*|>]|\W{0,2}\d+\W?[.\])]\W|.*(Google\ Scholar|Crossref)
    |[^\W\d_][\w'’-]{1,30}(\ [^\W\d_][\w'’-]{1,30})?,?\ ([^\W\d_]\.|[A-Z]{1,3}[,.]).{0,300}\b(1[89]|20)\d\d\b""", re.X)


def tags(tree):
    """What the page tells Google Scholar about its paper; empty if it is not the page of one."""
    found = {e.get("name").lower(): e.get("content") for e in tree.xpath("//meta[@name and @content]") if e.get("name").lower().startswith("citation_")}
    return found if "citation_title" in found else {}


def only_abstract(text, url, pdf=None):
    """A warning when the page of a paper has little more than its abstract, or None. `pdf` is where the page says the paper is."""
    prose, skipping = 0, False
    for line in map(str.strip, text.splitlines()):
        if REFERENCES.fullmatch(line[:60]):
            skipping = True
        elif line.startswith("#"):
            skipping = False
        elif not skipping and len(line) >= 150 and not REFERENCE.match(line):
            prose += len(line)
    if prose >= WHOLE:
        return None
    pdf = urljoin(url, pdf.strip()) if pdf else ""
    known = re.fullmatch(r"https?://[\x21-\x7e]{5,300}", pdf) and urlsplit(pdf).hostname == urlsplit(url).hostname
    return "There is little more here than an abstract, so this is probably not the full text." + (f" The page says its PDF is at {pdf}" if known else "")


def after_doi(url, body, text, final):
    """What to know about a page reached through a DOI, or None. Publishers redirect papers they no longer have to a notice, or to a login."""
    if not (m := DOI.fullmatch(url)):
        return None
    doi = unquote(m[2]).strip("/")
    page = unquote(html.unescape(body.decode("utf-8", "replace"))).replace("\\/", "/").lower()
    if doi.lower() not in page:
        return f"This page never mentions the DOI that led to it ({doi[:100]}), so it may not be the paper."
    return only_abstract(text, final)
