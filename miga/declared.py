"""What a page declares about itself, for when its text does not arrive. A page drawn by JavaScript comes empty, but often with the description that
is shown wherever somebody links to it, and sometimes with its text for search engines (JSON-LD).

Visitors do not see any of it, and many sites say the same in all their pages. So it is only used when there is nothing else, always with a warning,
and if the page shows that it knows which page it is and does not speak of the site."""
import json
import re
from urllib.parse import unquote, urlsplit

from lxml import html

from . import doubt

CAVEAT = ("The text of this page did not arrive, probably because it needs JavaScript, which is not run here. "
          "This is only what the page declares about itself in its code: a description, or a part of it.")
SHORT = 80              # characters; less than this says too little
THE_SITE = re.compile(r"WebSite|WebPage|Organization|Corporation|Business|List|ImageObject|Action", re.I)      # what JSON-LD describes besides the page


def text(tree, url):
    """What the page says that it contains, or None when it says nothing or it could be any page of the site."""
    meta = {}
    for m in tree.xpath("//meta[@content]"):
        if content := m.get("content").strip():
            meta.setdefault((m.get("property") or m.get("name") or "").lower(), content)
    things = list(_things(tree))
    written = max((t for x in things for k in ("articleBody", "text", "description") if isinstance(t := x.get(k), str)), key=len, default="")
    described = max((meta.get(k, "") for k in ("og:description", "twitter:description", "description")), key=len)
    found = _whole(described, tree)
    about_a_thing = meta.get("og:type", "website").lower() != "website"
    if len(written) > len(found):
        found, about_a_thing = _plain(written), True
    host = urlsplit(url).hostname or ""
    brand = next((part for part in reversed(host.split(".")[:-1]) if len(part) > 3), host)
    names = {brand, meta.get("og:site_name", brand).lower()}
    title = _words(meta.get("og:title", "") + " " + (tree.findtext(".//title") or "")) - _words(" ".join([host, *names]))
    addresses = [meta.get("og:url", ""), *tree.xpath("//link[@rel='canonical']/@href"), *(str(x.get("url") or x.get("@id")) for x in things)]
    knows = any(_same(a, url) for a in addresses)
    if len(found) < SHORT or not (knows and about_a_thing or title and (knows or _named(title, url))):
        return None
    if doubt.not_the_page("", found) or not about_a_thing and any(re.search(rf"\b{re.escape(n)}\b", found, re.I) for n in names):
        return None
    return found


def _things(tree):
    """What the page describes in JSON-LD, except the site itself and what comes inside other things, such as comments or related products."""
    found = []
    for s in tree.xpath("//script[@type='application/ld+json']"):
        try:
            found.append(json.loads(s.text or "", strict=False))
        except (ValueError, RecursionError):
            pass
    for x in found:         # it grows meanwhile
        if isinstance(x, list):
            found += x
        elif isinstance(x, dict):
            found += [x.get("@graph"), x.get("mainEntity")]
            if not THE_SITE.search(str(x.get("@type"))):
                yield x


def _whole(described, tree):
    """A description that ends in "..." was cut to fit. The data of the page often has it whole: a string that starts the same way."""
    start = " ".join(described.rstrip(" .…").split())
    piece = max(re.findall(r"[\w ,.;:()-]+", start, re.A), key=len, default="").strip()        # with nothing that JSON may write in another way
    if not described.endswith(("...", "…")) or len(piece) < 20:
        return described
    for s in tree.iter("script"):
        code, at = s.text or "", -1
        while (at := code.find(piece, at + 1)) >= 0:
            opens = at
            while (opens := code.rfind('"', 0, opens)) > 0 and code[opens - 1] == "\\":
                pass
            try:
                whole = json.JSONDecoder(strict=False).raw_decode(code, max(opens, 0))[0]
            except ValueError:
                continue
            if isinstance(whole, str) and " ".join(whole.split()).startswith(start) and len(whole) > len(described):
                return whole.strip()
    return described


def _plain(text):
    if "<" in text:
        text = "\n".join(t for x in html.fromstring(f"<div>{text}</div>").itertext() if (t := " ".join(x.split())))
    return text.strip()


def _words(text):
    return set(re.findall(r"[^\W_]{3,}", unquote(text).lower()))


def _named(title, url):
    """Whether the title has words of the address: half of those of its last part, or two of any."""
    parts = [_words(p) for p in urlsplit(url).path.split("/") if p]
    return bool(parts) and bool(parts[-1] and len(parts[-1] & title) >= len(parts[-1]) / 2 or len(set().union(*parts) & title) >= 2)


def _same(declared, url):
    """Whether the address that the page gives as its own is this one, which may have something more behind the "?"."""
    pieces = lambda *parts: set(re.findall(r"\w+", unquote(" ".join(parts)).lower()))       # noqa: E731
    try:
        d, u = urlsplit(declared), urlsplit(url)
    except ValueError:
        return False
    return bool(u.path.strip("/")) and pieces(u.path) <= pieces(d.path, d.query) <= pieces(u.path, u.query)
