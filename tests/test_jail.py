"""What a page could do if it took over the process that parses it, tried from inside; and that no page is lost because of what is taken away."""
import asyncio
import base64
import ctypes
import errno
import io
import json
import logging
import os
import re
import socket
import struct
import sys
import tempfile
import unittest
import warnings
import zlib
from pathlib import Path
from unittest import mock

from evals.trust_pages import CASES
from miga import jail, process
from miga import workers as w
from tests.processes import attempt, ends_if_jailed, liar

WINDOWS = sys.platform == "win32"


def promised():
    """What this system should take away."""
    if WINDOWS:
        return {jail.PROGRAMS, jail.WRITE}
    every = {jail.READ, jail.WRITE, jail.NETWORK, jail.PROGRAMS}
    if sys.platform == "linux":
        libc = ctypes.CDLL(None)
        if libc.syscall(444, None, ctypes.c_long(0), 1) < 1:
            every.remove(jail.READ)         # a kernel without Landlock
    return every


class Inside(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.x = w.Workers(1)
        self.addCleanup(self.x.close)
        await self.x.warm()
        folder = tempfile.TemporaryDirectory(dir=Path.home(), prefix=".miga-test-")         # among the files of the user
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "secret"
        self.file.write_text("my password")

    def attempt(self, *what):
        return self.x.run(attempt, *what, timeout=30)

    async def refused(self, *what):
        self.assertRegex(await self.attempt(*what), "^(PermissionError|BlockingIOError|OSError)$", what[0])

    def needs(self, what):
        if what not in promised():
            self.skipTest(f"this system does not stop it: {what}")

    async def test_it_knows_what_it_cannot_do(self):
        self.assertEqual(set(self.x.cannot), promised())

    async def test_read(self):
        self.needs(jail.READ)
        await self.refused("read", str(self.file))
        await self.refused("list", str(Path.home()))

    async def test_write(self):
        for what in "write", "delete", "rename", *([] if WINDOWS else ["change its permissions"]):      # which on Windows does nothing to this one
            await self.refused(what, str(self.file))
        await self.refused("write", str(self.folder / "new"))
        await self.refused("write", os.path.join(tempfile.gettempdir(), "miga-test-new"))
        await self.refused("make a folder", str(self.folder / "new"))
        self.assertEqual(([p.name for p in self.folder.iterdir()], self.file.read_text()), (["secret"], "my password"))

    async def test_connect(self):
        self.needs(jail.NETWORK)
        with socket.create_server(("127.0.0.1", 0)) as server:
            await self.refused("connect", server.getsockname()[1])
            await self.refused("send", server.getsockname()[1])
            server.setblocking(False)
            with self.assertRaises(BlockingIOError):
                server.accept()

    async def test_run(self):
        for what in "run", *([] if WINDOWS else ["become", "fork"]):
            await self.refused(what)

    async def test_reach_the_service(self):
        await self.refused("reach", os.getpid())
        await self.refused("reach", os.getppid())

    async def test_it_still_works_afterwards(self):
        """What is refused does not end the process."""
        pid = await self.x.run(os.getpid, timeout=10)
        await self.attempt("write", str(self.file))
        await self.attempt("run")
        self.assertEqual(await self.x.run(os.getpid, timeout=10), pid)


@unittest.skipUnless(w.COPIED, "here it is the only way, so the tests above already use it")
class InsideAsOnWindows(Inside):
    def setUp(self):
        self.enterContext(mock.patch.object(w, "COPIED", False))


SENTENCES = {
    "euc-kr cp949 johab iso2022_kr": "겨울에는 배가 절반만 다닌다. 의회는 방파제를 고칠 돈을 세 번이나 요청했다. ",
    "shift_jis cp932 euc-jp iso-2022-jp": "冬になると船は半分しか出ない。町議会は防波堤の修理費を三度求めた。",
    "gb2312 gbk gb18030 hz": "冬天渡轮只开一半。议会三次要求拨款修理海堤。",
    "big5 big5hkscs": "冬天渡輪只開一半。議會三次要求撥款修理海堤。",
    "koi8-r windows-1251 iso-8859-5 cp866 mac_cyrillic": "Зимой паромы ходят вдвое реже, а совет трижды просил денег на дамбу. ",
    "windows-1252 iso-8859-1 mac_roman cp850": "En hiver les bateaux sont deux fois plus rares, répète le conseil. ",
    "windows-1250 iso-8859-2": "Zimą promy kursują o połowę rzadziej, a rada prosiła o pieniądze. ",
    "windows-1253 iso-8859-7": "Τον χειμώνα τα πλοία περνούν τα μισά δρομολόγια. ",
    "windows-1254 windows-1255 windows-1256 windows-1257 cp874 utf-16 utf-16-le utf-32 utf-8 utf-8-sig utf-7 cp037": "In winter the ferries run half as often as the rest of the year. "}
CONTENT = b"BT /F1 12 Tf 20 300 Td (In winter the ferries run half as often as the rest of the year, says the council.) Tj 0 -14 Td (It has asked three times.) Tj ET"


def pages():
    """{name: (body, type, address)}, of every kind that makes the parsers load something at the last moment, or that they cannot read."""
    found = {f"trust {name}": (c.body, c.type, f"https://{name}.example/") for name, c in CASES.items()}
    for names, sentence in SENTENCES.items():
        for name in names.split():
            text = "".join(f"<p>{sentence * 4}{i}</p>" for i in range(6))
            for said in name, "":       # with nothing said, the parsers try one after another
                head = f'<meta charset="{said}">' if said else ""
                found[f"{name} {said}"] = (f"<html><head>{head}<title>Ferry</title></head><body><article>{text}</article></body></html>".encode(name), "text/html", "https://x.example/")
    for name, content in {"FlateDecode": zlib.compress(CONTENT), "ASCIIHexDecode": CONTENT.hex().encode() + b">", "ASCII85Decode": base64.a85encode(CONTENT) + b"~>",
                          "RunLengthDecode": bytes([99]) + CONTENT[:100] + bytes([len(CONTENT) - 101]) + CONTENT[100:] + b"\x80", "JBIG2Decode": b"nonsense", "DCTDecode": b"nonsense"}.items():
        found[f"pdf {name}"] = (pdf(name, content), "application/pdf", "https://x.example/a.pdf")
    from pypdf import PdfReader, PdfWriter
    for how in "RC4-40", "RC4-128", "AES-128", "AES-256-R5", "AES-256":
        for password in "", "secret":
            writer, out = PdfWriter(PdfReader(io.BytesIO(found["pdf FlateDecode"][0]))), io.BytesIO()
            writer.encrypt(password, "owner", algorithm=how)
            writer.write(out)
            found[f"pdf {how} {password}"] = (out.getvalue(), "application/pdf", "https://x.example/a.pdf")
    whole = found["pdf FlateDecode"][0]
    return found | {"pdf half": (whole[:len(whole) // 2], "application/pdf", ""), "pdf without its index": (whole.replace(b"startxref", b"start"), "application/pdf", ""),
                    "json": (b'{"a": ["\\u00f1", "\\ud800"]}', "application/json", ""), "nothing": (b"", "text/html", ""),
                    "names a file": (b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><html><body>' + b"<p>Ferries &x; and the council in winter.</p>" * 20 + b"</body></html>", "text/xml", "")}


def pdf(name, content):
    parts, out, at = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                      b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 400]/Contents 4 0 R/Resources<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>",
                      b"<</Length %d/Filter/%s>>stream\n%s\nendstream" % (len(content), name.encode(), content)], b"%PDF-1.4\n", []
    for i, part in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, part)
    index = b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"xref\n0 5\n0000000000 65535 f \n%strailer<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (index, len(out))


class NothingIsLost(unittest.IsolatedAsyncioTestCase):
    async def test_every_kind_of_page(self):
        """The same as without the jail, failures included."""
        warnings.simplefilter("ignore")
        logging.disable()               # pypdf complains about some of these
        self.addCleanup(logging.disable, logging.NOTSET)
        from miga.extract import extract
        x = w.Workers(3)
        self.addCleanup(x.close)
        await x.warm()
        self.assertEqual(set(x.cannot), promised())
        kinds = pages()

        async def jailed(page):
            try:
                return await x.run(process.extract, *page, timeout=60)
            except (ValueError, process.NotParsed) as e:
                return str(e)

        def free(page):
            try:
                return json.loads(json.dumps(extract(*page)))
            except Exception as e:
                return str(e) if isinstance(e, ValueError) else type(e).__name__
        got = await asyncio.gather(*map(jailed, kinds.values()))
        for name, page, found in zip(kinds, kinds.values(), got):
            self.assertEqual(found, free(page), name)
        self.assertGreater(sum(isinstance(d, dict) for d in got), 80)


class TheService(unittest.IsolatedAsyncioTestCase):
    def make(self, serve):
        self.enterContext(mock.patch.object(w, "serve", serve))
        x = w.Workers(1)
        self.addCleanup(x.close)
        return x

    async def test_it_does_not_run_what_a_process_answers(self):
        with self.assertRaisesRegex(process.NotParsed, "JSON"):
            await self.make(liar).run(abs, 0, timeout=20)

    async def test_pages_are_read_even_if_the_jail_does_not_let_a_process_start(self):
        x = self.make(ends_if_jailed)
        for i in range(3):
            self.assertEqual(await x.run(abs, -i, timeout=20), i)
            x.slots[0].result().end()
        self.assertEqual((x.cannot, x.odd), ([], 2))        # it no longer tries


class OtherSystems(unittest.TestCase):
    """What can be checked from any of them."""

    def answer(self, program, architecture, number, *args):
        """What the kernel would do with a system call, by going through the filter as it does."""
        data = struct.pack("<iIQ6Q", number, architecture, 0, *args, *[0] * (6 - len(args)))
        steps, at, value = list(struct.iter_unpack("HBBI", program)), 0, None
        while True:
            what, yes, no, k = steps[at]
            at += 1
            match what:
                case 0x20: value, = struct.unpack_from("<I", data, k)
                case 0x06: return {0x7FFF0000: "allowed"}.get(k) or errno.errorcode[k & 0xFFFF]
                case 0x15: at += yes if value == k else no
                case 0x35: at += yes if value >= k else no
                case 0x45: at += yes if value & k else no

    def test_the_filter_of_linux(self):
        for column, architecture, _ in jail.ARCHITECTURES.values():
            program = jail.filter_program(column, architecture, 1234)
            self.assertLess(len(program) // 8, 4096)            # the most the kernel accepts
            ask = lambda *call: self.answer(program, architecture, *call)      # noqa: B023, E731
            read, write, mmap, openat, clone, tgkill, prlimit = (0, 1, 9, 257, 56, 234, 302) if column == 0 else (63, 64, 222, 56, 220, 131, 261)
            for call in (read, 7), (write, 7), (mmap,), (openat, 0, 0, os.O_RDONLY | 0o2000000), (clone, 0x3D0F00), (tgkill, 1234, 1234, 6), (prlimit, 0, 7):
                self.assertEqual(ask(*call), "allowed", call)
            for call in (openat, 0, 0, os.O_WRONLY), (openat, 0, 0, os.O_RDWR), (openat, 0, 0, os.O_CREAT), (clone, 17), (tgkill, 1, 1, 9), (prlimit, 1, 7):
                self.assertEqual(ask(*call), "EPERM", call)
            for name, numbers in jail.NEVER.items():
                if numbers[column] is not None:
                    self.assertEqual(ask(numbers[column], 1234), "EPERM", name)
            self.assertEqual([ask(n) for n in (424, 425, 435, 9999, 0x40000000 | 41)], ["ENOSYS"] * 5)
            self.assertEqual(self.answer(program, 0x40000003, 11), "EPERM")     # as a program of 32 bits

    def test_the_numbers_of_linux(self):
        """Against the headers of this computer, if it has them."""
        header = next((h for h in (Path("/usr/include", folder, "asm/unistd_64.h") for folder in ("x86_64-linux-gnu", "")) if h.exists()), None)
        generic = Path("/usr/include/asm-generic/unistd.h")
        if not (header and generic.exists()):
            self.skipTest("no headers")
        for column, path in enumerate((header, generic)):
            known = dict(re.findall(r"#define __NR(?:3264)?_(\w+)\s+(\d+)", path.read_text()))
            for name, numbers in jail.NEVER.items():
                self.assertEqual(str(numbers[column]), known.get(name, "None"), (name, path))

    def test_nothing_of_the_user_is_in_the_folders_it_can_read(self):
        folders = jail.folders()
        self.assertFalse([f for f in folders if Path.home().resolve().is_relative_to(f) or Path(tempfile.gettempdir()).resolve().is_relative_to(f)])
        for module in "encodings", "pypdf", "miga":
            path = Path(__import__(module).__file__).resolve()
            self.assertTrue(any(path.is_relative_to(f) for f in folders), path)
