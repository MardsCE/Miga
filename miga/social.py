"""Reddit and X, read through the pages each site publishes for embedding its posts elsewhere: no account, no key, no login to get around.

Reddit closed its public RSS feeds in November 2026 and its normal pages turn programs away. Its embed pages bring one post, one comment,
or the front page of a community; the comments of a thread are not there, and the reader is told so. But Reddit's robots.txt excludes programs
from those pages too, so it is switched off: see `Reader.page`. X is experimental: the text of one post.
"""
import json
import re
import unicodedata
from datetime import UTC, datetime
from typing import NamedTuple
from urllib.parse import quote, unquote, urlsplit

ID = r"[A-Za-z0-9]{1,12}"
COMMUNITY = re.compile(r"/r/([\w-]{2,32})(?:/(?:hot|new|top|best|rising))?/?")
THREAD = re.compile(rf"/(r|u|user)/([\w-]{{2,32}})/comments/({ID})(?:/(?:comment|[^/]*)(?:/({ID}))?)?/?")
STATUS = re.compile(r"/(?:i/(?:web/)?|(\w{1,20})/)status(?:es)?/(\d{1,20})(?:/.*)?")
FIND = "To find posts, search the web with the words you need plus site:"
EXCERPT = 600           # characters of each post in a community's page


class Source(NamedTuple):
    name: str
    pace: float             # seconds between requests


class Route(NamedTuple):
    source: Source
    address: str            # what is downloaded
    url: str                # the same post for a person, always written the same way


REDDIT, X = Source("Reddit", 60), Source("X", 3)
REDDIT_HOST = "embed.reddit.com"        # the only one ever asked
REDDIT_HOSTS = re.compile(r"(^|\.)(reddit\.com|redd\.it|redditmedia\.com|redditstatic\.com)\.?$", re.I)


def is_reddit(host):
    return bool(REDDIT_HOSTS.search(unicodedata.normalize("NFKC", unquote(host or ""))))


def route(url):
    """Where to read this address if it belongs to one of these sites; None for any other. ValueError if it cannot be read there."""
    u = urlsplit(url)
    host = re.sub(r"^(www|old|new|np|sh|amp|embed|m|mobile)\.", "", u.hostname or "")
    if host == "reddit.com":
        if m := COMMUNITY.fullmatch(u.path):
            path = f"/r/{m[1]}/"
        elif m := THREAD.fullmatch(u.path):
            path = f"/{'r' if m[1] == 'r' else 'user'}/{m[2]}/comments/{m[3]}/" + (f"comment/{m[4]}/" if m[4] else "")
        else:
            raise ValueError("without an account, Reddit only shows single posts, single comments and the front page of a community. "
                             f"{FIND}reddit.com")
        return Route(REDDIT, f"https://{REDDIT_HOST}{path}", "https://www.reddit.com" + path)
    if host == "redd.it" and u.path.strip("/"):
        raise ValueError("short Reddit links do not say which community they belong to; use the full address, reddit.com/r/.../comments/...")
    if host in ("x.com", "twitter.com"):
        if not (m := STATUS.fullmatch(u.path)):
            raise ValueError(f"without an account, X only shows single posts. {FIND}x.com")
        post = f"https://x.com/{m[1] or 'i'}/status/{m[2]}"
        return Route(X, "https://publish.x.com/oembed?omit_script=1&dnt=1&url=" + quote(post, safe=""), post)
    return None


def parse(name, body):
    """{title, text, type, truncated, doubt} from the embed page. Runs in a worker process. ValueError if there is no post in it."""
    from lxml import etree      # here and below, not at the top: the server also uses this module, and does without the parser
    try:
        title, text, doubt = {"Reddit": _reddit, "X": _x}[name](body)
    except (etree.LxmlError, KeyError, IndexError, TypeError):
        raise ValueError(f"{name} answered with something other than a post; it may have changed its embed pages") from None
    return {"title": title, "text": text, "type": "html", "truncated": False, "doubt": doubt}


def _markdown(e):
    """The blocks of a post, which only uses simple tags."""
    for a in e.iter("a"):
        label, href = " ".join(a.text_content().split()), a.get("href") or ""
        if href.startswith("http") and href != label:
            a.tail = f" ({href}){a.tail or ''}"
    for br in e.iter("br"):
        br.tail = "\n" + (br.tail or "")
    out = []
    for b in e.iter("p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "tr"):
        if b.tag == "p" and any(a.tag in ("li", "td", "th") for a in b.iterancestors()) or b.tag == "li" and b.find(".//li") is not None:
            continue
        if b.tag == "pre":
            out.append(f"```\n{b.text_content().strip()}\n```")
            continue
        cells = [" ".join(c.text_content().split()) for c in b.iter("td", "th")] if b.tag == "tr" else None
        t = "| " + " | ".join(cells) + " |" if cells else "\n".join(" ".join(x.split()) for x in b.text_content().strip().split("\n"))
        if not t.strip():
            continue
        quoted = "> " if any(a.tag == "blockquote" for a in b.iterancestors()) else ""
        out.append(quoted + {"li": "- "}.get(b.tag, "#" * int(b.tag[1]) + " " if re.fullmatch(r"h\d", b.tag) else "") + t)
    return "\n\n".join(out)


def _text(e, path):
    return " ".join(e.xpath(f"string({path})").split())


def _facts(e, *more):
    """The line under the title: who, when and how it was received."""
    author, date = _text(e, "(.//a[@data-testid='user-name'] | .//a[contains(@href, 'reddit.com/user/')][normalize-space()])[1]"), \
        _text(e, ".//faceplate-timeago/@ts")[:10]
    votes = _text(e, ".//a[@data-testid='upvote']//faceplate-number/@number")
    votes = f"{int(votes):,} upvotes" if re.fullmatch(r"-?\d+", votes) else ""
    return author, " · ".join(filter(None, [f"u/{author}", date, votes, *more]))


def _content(e):
    """The text of a post, the address it links to, and how many images it has."""
    parts = list(filter(None, map(_markdown, e.xpath(".//*[contains(@id, '-post-rtjson-content')]"))))
    if not parts:
        parts = [f"Link: {h}" for h in dict.fromkeys(e.xpath(".//a/@href")) if re.match(r"https?://(?!([\w-]+\.)*(reddit\.com|redd\.it)/)", h)]
    images = {re.sub(r"\?.*", "", h) for h in e.xpath(".//img/@src") if re.match(r"https?://(preview|i|external-preview)\.redd\.it/", h)}
    return "\n\n".join(parts + ([f"[{len(images)} image{'s' * (len(images) > 1)}, not shown here]"] if images else []))


def _reddit(body):
    from lxml import html
    tree = html.fromstring(body, parser=html.HTMLParser(encoding="utf-8"))
    if posts := tree.xpath("//div[starts-with(@id, 'embed-feed-post-')]"):
        return _community(posts)
    box = tree.xpath("//div[@id='embed-container']")
    if not box:
        said = _text(tree, "//shreddit-app")
        if "Not supported post" in said or "Page not found" in said:
            raise ValueError("Reddit does not show this to visitors: it was deleted, is private or restricted by age, or never existed")
        raise TypeError
    box, about = box[0], {}
    for x in tree.xpath("//shreddit-screenview-data/@data"):
        try:
            about = json.loads(x).get("comment") or about
        except ValueError:
            pass
    comment = bool(about)
    where = m[1] if (m := re.search(r"reddit\.com/(r/[\w-]+)", _text(box, ".//a[contains(@href, 'reddit.com/r/')]/@href"))) else ""
    replies = int(m[1].replace(",", "")) if (m := re.search(r"View ([\d,]+) comments?", _text(box, "."))) else None
    kind = "replies" if comment else "comments"
    date = datetime.fromtimestamp(about["created_timestamp"] / 1000, UTC).strftime("%Y-%m-%d") if about.get("created_timestamp") else ""
    author, facts = _facts(box, date, where, replies is not None and f"{replies:,} {kind}")
    title, text = _text(tree, "//shreddit-embed-title"), _content(box)
    if not author or not (title or text):
        raise TypeError
    title = title or f"Comment by u/{author}"
    missing = f"its {replies:,} {kind} are not included" if replies else f"any {kind} are not included"
    return title, "\n\n".join(filter(None, [f"# {title}", facts, text])), \
        f"Partial: without an account Reddit shows one {'comment' if comment else 'post'} at a time; {missing}." + \
        ("" if comment else " The address of a single comment can be read the same way.")


def _community(posts):
    out = []
    for e in posts:
        if json.loads(e.get("data-postdata") or "{}").get("promoted"):
            continue
        text, address = _content(e), re.sub(r"\?.*", "", _text(e, ".//a[@data-testid='post-title']/@href"))
        cut = text[:EXCERPT].rsplit(" ", 1)[0] + " [...]" if len(text) > EXCERPT else text
        out.append("\n\n".join(filter(None, [f"## {_text(e, './/a[@data-testid=\'post-title\']')}", _facts(e, address)[1], cut])))
    name = m[1] if (m := re.search(r"reddit\.com/(r/[\w-]+)", _text(posts[0], ".//a[@data-testid='post-title']/@href"))) else "Community"
    return f"{name} on Reddit", f"# {name} on Reddit\n\n" + "\n\n".join(out), \
        f"Partial: the {len(out)} posts Reddit shows without an account, in its own order and without comments. " \
        "Long posts are cut at [...]; read their address for the whole text."


def _x(body):
    from lxml import html
    try:
        d = json.loads(body)
    except ValueError:
        raise TypeError from None
    post = html.fromstring(d["html"]).xpath("descendant-or-self::blockquote")[0]
    date = _text(post, "a[last()]")
    author, handle = str(d["author_name"]), str(d["author_url"]).rpartition("/")[2]
    post.tag = "div"
    text = _markdown(post)
    if not text:
        raise ValueError("this X post has no text, only media that its embed does not include")
    title = f"{author} (@{handle}) on X"
    return title, f"# {title}\n\n{date} · {d['url']}\n\n{text}", \
        "Partial and experimental: only the text of this X post. Replies, the rest of the thread, quoted posts and media are not included, " \
        "and long posts may be cut."
