"""Changing one key of somebody else's JSON: everything else stays, letter by letter, or nothing is changed."""
import unittest

from miga.jsonc import drop, loads, put

PATH, ENTRY = ("mcpServers", "miga"), {"url": "http://127.0.0.1:8890/mcp"}
# As people have them: from other programs, by hand, with comments, on Windows, in one line...
FILES = {
    "empty object": "{}",
    "other things": '{\n  "theme": "dark",\n  "list": [1, 2]\n}\n',
    "empty section": '{\n  "mcpServers": {}\n}\n',
    "other servers": '{\n    "mcpServers": {\n        "x": {\n            "command": "npx"\n        }\n    },\n    "z": 1\n}',
    "tabs, comments and trailing commas": '// mine\n{\n\t/* servers, } */\n\t"mcpServers": {\n\t\t"x": {"url": "http://a//b"}, // why, {\n\t},\n\t"z": 1, // last\n}\n',
    "a comment after the last one": '{\n  "a": 1, // one\n  "b": 2 // two\n}\n',
    "windows": '\ufeff{\r\n  "mcpServers": {\r\n    "x": {}\r\n  }\r\n}\r\n',
    "one line": '{"mcpServers": {"x": {"url": "y"}}, "z": "ñ"}',
    "one line, no spaces": '{"a":{"b":[1,{"c":null}]}}',
    "strings that look like something else": '{\n  "a": "// no, }",\n  "b": "\\"/* no */",\n  "miga": 3\n}\n',
}


class Jsonc(unittest.TestCase):
    def test_what_comes_out_when_ours_goes_in_and_out(self):
        for name, text in FILES.items():
            with self.subTest(name):
                new = put(text, PATH, ENTRY)
                self.assertEqual(loads(new), {**loads(text), "mcpServers": {**loads(text).get("mcpServers", {}), "miga": ENTRY}})
                keep = [PATH[:1]] if "mcpServers" in loads(text) else []
                self.assertEqual(drop(new, PATH, keep), text)
                self.assertEqual(put(new, PATH, ENTRY), new)
                self.assertEqual(loads(put(new, PATH, {"url": "other"}))["mcpServers"]["miga"], {"url": "other"})

    def test_it_looks_like_the_rest_of_the_file(self):
        self.assertEqual(put('{\n\t"mcpServers": {\n\t\t"x": {}, // why\n\t},\n}\n', PATH, ENTRY),
                         '{\n\t"mcpServers": {\n\t\t"x": {}, // why\n\t\t"miga": {\n\t\t\t"url": "http://127.0.0.1:8890/mcp"\n\t\t},\n\t},\n}\n')
        self.assertEqual(put('{"mcpServers": {"x": 1}}', PATH, ENTRY), '{"mcpServers": {"x": 1, "miga": {"url": "http://127.0.0.1:8890/mcp"}}}')
        self.assertEqual(put("", ("a",), 1), '{\n  "a": 1\n}')
        self.assertNotIn("\n", put(FILES["windows"], PATH, ENTRY).replace("\r\n", ""))

    def test_ours_in_the_middle(self):
        for text, left in (('{\n  "miga": 1,\n  // of x\n  "x": 2\n}', '{\n  // of x\n  "x": 2\n}'),
                           ('{ // first\n  "miga": 1, "x": 2\n}', '{ // first\n   "x": 2\n}'),
                           ('{"x": 1, "miga": 2, "y": 3}', '{"x": 1,  "y": 3}'),
                           ('{\n  "x": 1\n  , "miga": 2 // ours\n}', '{\n  "x": 1\n  // ours\n}')):
            self.assertEqual(loads(drop(text, ("miga",))), loads(left))
            self.assertEqual(drop(text, ("miga",)).split(), left.split())

    def test_sections_left_empty(self):
        text = '{\n  "mcp": {\n    "servers": {\n      "miga": {}\n    }\n  }\n}\n'
        path = ("mcp", "servers", "miga")
        self.assertEqual(drop(text, path), "{}\n")
        self.assertEqual(drop(text, path, [("mcp",)]), '{\n  "mcp": {}\n}\n')
        for text in ("", "{}", '{"mcp": {}}', '{"mcp": {"miga": 1}}'):
            self.assertEqual(drop(text, path), text)

    def test_what_is_not_clear_is_not_touched(self):
        for text in ("{", '{"a": 1} x', "{'a': 1}", "{a: 1}", '{"a": 1 "b": 2}', "[]", '"x"', '{"mcpServers": []}', '{"mcpServers": null}', '{"a": 1} /* open',
                     '{"mcpServers": {"miga": 1}, "mcpServers": 2}'):
            with self.subTest(text), self.assertRaises(ValueError):
                put(text, PATH, ENTRY)
        with self.assertRaises(ValueError):         # said twice: without the last one, the first would count again
            drop('{"miga": 1, "miga": 2}', ("miga",))
