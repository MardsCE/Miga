"""Changes one key of a JSON file that belongs to another program, and nothing else in it: comments, trailing commas and indentation stay.

The file is not written again from its data. Only the piece that changes is, and the result is read back before anyone gets it.
"""
import json
import re

_OUTSIDE = re.compile(r'"(?:[^"\\\n]|\\.)*"|//[^\n]*|/\*.*?\*/|\ufeff', re.S)
_COMMA = re.compile(r'"(?:[^"\\\n]|\\.)*"|,(?=\s*[}\]])', re.S)
_SPACE = re.compile(r"\s*")
_scan = json.JSONDecoder().raw_decode


def _blank(m):
    return m[0] if m[0][0] == '"' else re.sub(r"\S", " ", m[0])


def _bare(text):
    """The same text with spaces instead of its comments, so that every position stays the same."""
    return _OUTSIDE.sub(_blank, text)


def _plain(text):
    """The same, and without trailing commas: strict JSON."""
    return _COMMA.sub(_blank, _bare(text))


def loads(text):
    plain = _plain(text)
    return json.loads(plain) if plain.strip() else {}


def _skip(text, i):
    return _SPACE.match(text, i).end()


def _members(plain, i):
    """The object that opens at i: [(key, where it starts, where its value starts, where it ends)], and where the object closes."""
    found, i = [], _skip(plain, i + 1)
    while plain[i] != "}":
        key, colon = _scan(plain, i)
        value = _skip(plain, _skip(plain, colon) + 1)
        end = _scan(plain, value)[1]
        found.append((key, i, value, end))
        i = _skip(plain, end)
        if plain[i] == ",":
            i = _skip(plain, i + 1)
    return found, i


def _descend(plain, path):
    """Follows `path` while it exists. The last object on the way: where it opens, its members and where it closes. And how many keys were there."""
    i = _skip(plain, 0)
    for depth, key in enumerate(path):
        if plain[i] != "{":
            raise ValueError(f"{'.'.join(path[:depth]) or 'the file'} is not an object")
        members, close = _members(plain, i)
        same = [m for m in members if m[0] == key]
        if not same or depth == len(path) - 1:
            return i, members, close, depth + bool(same)
        i = same[-1][2]


def _checked(text, data):
    if loads(text) != data:
        raise ValueError("it is written in a way that cannot be changed safely")
    return text


def put(text, path, value):
    """`text` with `value` at `path`."""
    node = data = loads(text)
    if not _plain(text).strip():
        text += "{}"
    opens, members, close, found = _descend(_plain(text), path)
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value

    newline = "\r\n" if "\r\n" in text else "\n"
    unit = m[1] if (m := re.search(r'\n([ \t]+)"', _plain(text))) else "  "
    margin = re.match(r"[ \t]*", text[text.rfind("\n", 0, opens) + 1:])[0]
    inner = margin + unit
    if members:
        before = text[text.rfind("\n", 0, members[-1][1]) + 1:members[-1][1]]
        inner = inner if before.strip() else before
    in_one_line = members and "\n" not in text[opens:close]      # and so it stays

    def show(v):
        return json.dumps(v, indent=None if in_one_line else unit, ensure_ascii=False).replace("\n", newline + inner)

    if found == len(path):
        _, _, start, end = [m for m in members if m[0] == path[-1]][-1]
        return _checked(text[:start] + show(value) + text[end:], data)
    key = json.dumps(path[found])
    for k in reversed(path[found + 1:]):
        value = {k: value}
    end = members[-1][3] if members else opens + 1
    if in_one_line:
        return _checked(f"{text[:end]}, {key}: {show(value)}{text[end:]}", data)
    last = len(text[:close].rstrip())                   # after the comments that follow the last member
    trailing = "," in _bare(text)[end:close]            # this file ends its lists with a comma: so does the new one
    needed = "," if members and not trailing else ""
    new = f"{newline}{inner}{key}: {show(value)}{',' if trailing else ''}"
    rest = text[last:] if "\n" in text[last:close] else newline + margin + text[close:]
    return _checked(text[:end] + needed + text[end:last] + new + rest, data)


def drop(text, path, keep=()):
    """`text` without what is at `path`, nor the objects that this leaves empty, except those in `keep`."""
    data = loads(text)
    if not data:
        return text
    while path and path not in keep:
        bare = _bare(text)
        opens, members, close, found = _descend(_plain(text), path)
        if found < len(path):
            return text
        node = data
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]
        at = max(i for i, m in enumerate(members) if m[0] == path[-1])
        _, start, _, end = members[at]
        comma = _skip(bare, end)
        if bare[comma] == ",":
            end = comma + 1
        line = text.rfind("\n", 0, start)
        if not text[line + 1:start].strip() and re.match(r"[ \t]*\r?\n", text[end:]):
            start = line - (text[line - 1] == "\r")     # it had a line of its own
        head = text[:start]
        if at and at == len(members) - 1 and bare[comma] != ",":        # it was the last one: the one before loses its comma
            comma = bare.index(",", members[at - 1][3])
            head = text[:comma] + text[comma + 1:start].rstrip(" \t")
        text = _checked(head + text[end:], data)
        if node:
            break
        inside = _skip(text, opens + 1)
        if text[inside] == "}":
            text = text[:opens + 1] + text[inside:]
        path = path[:-1]
    return text
