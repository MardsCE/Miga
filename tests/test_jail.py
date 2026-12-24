"""What a page could do if it took over the process that parses it, tried from inside; and that no page is lost because of what is taken away."""
import asyncio
import base64
import contextlib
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
from tests.processes import attempt, ends_if_jailed, installed_somewhere_odd, liar, without_landlock

WINDOWS = sys.platform == "win32"


def promised():
    """What this system should take away."""
    if sys.platform == "linux" and ctypes.CDLL(None).syscall(444, None, ctypes.c_long(0), 1) < 1:
        return jail.PROMISED - {jail.READ}          # a kernel without Landlock
    return jail.PROMISED


class Inside(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.x = w.Workers(1)
        self.addCleanup(self.x.close)
        await self.x.warm()
        home = Path.home() if os.access(Path.home(), os.W_OK) else None         # in the container there is none
        folder = tempfile.TemporaryDirectory(dir=home, prefix=".miga-test-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "secret"
        self.file.write_text("my password")

    def attempt(self, *what):
        return self.x.run(attempt, *what, timeout=30)

    async def refused(self, *what):
        self.assertRegex(await self.attempt(*what), "^(PermissionError|BlockingIOError|OSError): ", f"{what}, with {self.x.protection()}")

    def needs(self, what):
        if what not in promised():
            self.skipTest(f"this system does not stop it: {what}")

    async def test_it_knows_what_it_cannot_do(self):
        self.assertLessEqual(promised(), set(self.x.protection()["cannot"]), self.x.protection())

    async def test_read(self):
        self.needs(jail.READ)
        await self.refused("read", str(self.file))
        await self.refused("list", str(self.folder))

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
        self.assertLessEqual(promised(), set(x.protection()["cannot"]), x.protection())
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
        different = {name: (found, expected) for name, page, found in zip(kinds, kinds.values(), got) if found != (expected := free(page))}
        self.assertFalse(different, f"{len(different)} of {len(kinds)}. Each one, with the jail and without it. {x.protection()}")
        self.assertGreater(sum(isinstance(d, dict) for d in got), 80)


class TheService(unittest.IsolatedAsyncioTestCase):
    def make(self, serve):
        self.enterContext(mock.patch.object(w, "serve", serve))
        x = w.Workers(1)
        self.addCleanup(x.close)
        return x

    async def test_it_does_not_run_what_a_process_answers(self):
        with self.assertRaisesRegex(process.NotParsed, "as it should"):
            await self.make(liar).run(abs, 0, timeout=20)

    async def read(self, x, times=1):
        """Pages, each with a new process. Returns what the service says meanwhile."""
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            for i in range(times):
                d = await x.run(process.extract, f"The ferry number {i} ".encode() * 20, "text/plain", "", timeout=30)
                self.assertIn(f"number {i}", d["text"])
                x.slots[0].result().end()
        return said.getvalue()

    async def test_pages_are_read_even_if_no_process_opens_with_the_jail(self):
        x = self.make(ends_if_jailed)
        said = await self.read(x, 4)
        self.assertEqual(x.odd, 4)              # after the second one, it no longer tries
        self.assertEqual((x.protection()["cannot"], set(x.protection()["could"])), ([], jail.PROMISED))
        self.assertRegex(said, "^Pages are read as always, but what parses them could .*start programs.* here: .*its process ended\n$")       # once

    @unittest.skipUnless(jail.READ in promised(), "here they can read every file, so there is none that they miss")
    async def test_python_is_somewhere_odd(self):
        x = self.make(installed_somewhere_odd)
        said = await self.read(x)
        self.assertRegex(said, "no longer load what it needs")
        self.assertEqual(x.protection()["cannot"], [])

    @unittest.skipUnless(sys.platform == "linux", "Landlock is of Linux")
    async def test_the_system_lacks_one_part(self):
        x = self.make(without_landlock)
        said = await self.read(x, 2)
        self.assertEqual((x.odd, x.protection()["could"]), (0, [jail.READ]))
        self.assertEqual(said, "Pages are read as always, but what parses them could read files here: landlock: OSError(38, 'Function not implemented')\n")

    async def test_the_least_protected_is_the_one_that_counts(self):
        x = w.Workers(2)
        self.addCleanup(x.close)
        self.assertIsNone(x.protection())
        await x.warm()
        self.assertEqual(x.protection()["could"], sorted(jail.PROMISED - promised()))
        x.slots[0].result().cannot = []
        self.assertEqual(x.protection()["could"], sorted(jail.PROMISED))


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
            openat, fcntl, tgkill, prlimit = (257, 72, 234, 302) if column == 0 else (56, 25, 131, 261)
            for name, numbers in jail.ALLOWED.items():
                if numbers[column] is not None:
                    self.assertEqual(ask(numbers[column], 7), "allowed", name)
            for call in (openat, 0, 0, os.O_RDONLY | 0o2000000), (fcntl, 3, 1), (fcntl, 3, 1030), (tgkill, 1234, 1234, 6), (prlimit, 0, 7):
                self.assertEqual(ask(*call), "allowed", call)
            for call in ((openat, 0, 0, os.O_WRONLY), (openat, 0, 0, os.O_RDWR), (openat, 0, 0, os.O_CREAT), (openat, 0, 0, os.O_TRUNC), (tgkill, 1, 1, 9), (prlimit, 1, 7),
                         (fcntl, 3, 8, 1), (fcntl, 3, 10, 9), (fcntl, 3, 15, 1)):       # F_SETOWN, F_SETSIG, F_SETOWN_EX
                self.assertEqual(ask(*call), "EPERM", call)
            others = set(range(jail.FIRST_NEW)) - {numbers[column] for numbers in jail.ALLOWED.values()} - {openat, fcntl, tgkill, prlimit} - ({2} if column == 0 else set())
            self.assertEqual({ask(n, 1234) for n in others}, {"EPERM"})
            self.assertEqual([ask(n) for n in (424, 425, 435, 9999, 0x40000000 | 41)], ["ENOSYS"] * 5)      # the last one, as the x32 variant of x86-64
            self.assertEqual(self.answer(program, 0x40000003, 11), "EPERM")     # as a program of 32 bits

    def test_the_numbers_of_linux(self):
        """Against the headers of this computer, if it has them."""
        header = next((h for h in (Path("/usr/include", folder, "asm/unistd_64.h") for folder in ("x86_64-linux-gnu", "")) if h.exists()), None)
        generic = Path("/usr/include/asm-generic/unistd.h")
        if not (header and generic.exists()):
            self.skipTest("no headers")
        special = {"open": (2, None), "openat": (257, 56), "fcntl": (72, 25), "tgkill": (234, 131), "prlimit64": (302, 261), "seccomp": (317, 277)}
        for column, path in enumerate((header, generic)):
            known = {"newfstatat" if name == "fstatat" else name: number for name, number in re.findall(r"#define __NR(?:3264)?_(\w+)\s+(\d+)", path.read_text())}
            for name, numbers in (jail.ALLOWED | special).items():
                self.assertEqual(str(numbers[column]), known.get(name, "None"), (name, path))

    def test_the_level_of_a_windows_process(self):
        class Label(ctypes.Structure):          # TOKEN_MANDATORY_LABEL in winnt.h: a SID_AND_ATTRIBUTES
            _fields_ = [("sid", ctypes.c_void_p), ("attributes", ctypes.c_uint32)]
        label = jail.mandatory_label(0x7FF012345678)
        size = ctypes.sizeof(Label)
        self.assertEqual(label[:size], bytes(Label(0x7FF012345678 + size, 0x20)))
        self.assertEqual(label[size:], bytes([1, 1, 0, 0, 0, 0, 0, 16, 0, 0, 0, 0]))        # S-1-16-0

    @unittest.skipIf(WINDOWS, "there, it can read every file")
    def test_nothing_of_the_user_is_in_the_folders_it_can_read(self):
        folders = jail.folders()
        self.assertFalse([f for f in folders if Path(__file__).resolve().is_relative_to(f)])        # what is next to Miga is not Miga: it may be a home folder
        self.assertFalse([f for f in folders if Path.home().resolve().is_relative_to(f) or Path(tempfile.gettempdir()).resolve().is_relative_to(f)])
        for module in "encodings", "pypdf", "miga":
            path = Path(__import__(module).__file__).resolve()
            self.assertTrue(any(path.is_relative_to(f) for f in folders), path)
