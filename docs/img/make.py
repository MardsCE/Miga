#!/usr/bin/env python3
"""Draws the pictures of both READMEs, each for light and dark pages: python3 docs/img/make.py"""
import json
from html import escape
from math import cos, pi, sin
from pathlib import Path
from random import Random

NAME = "Miga"
HERE = Path(__file__).parent
THEMES = {
    "light": dict(ink="#2b1d12", soft="#6a5848", card="#fffdf9", plane="#fbf4e8", line="#e3d4bd", accent="#b5621a", wash="#fbeedb",
                  context="#a08f7a", crumb="#d99a55", crust="#b5621a", bread="#fff3dc", good="#0a9a20", bad="#d2342f", warn="#fbb315"),
    "dark": dict(ink="#f6ecdf", soft="#bba994", card="#231b14", plane="#17120d", line="#4b3c2d", accent="#e59a50", wash="#2d2015",
                 context="#7c6d5e", crumb="#b0713a", crust="#c47a37", bread="#3a2a1c", good="#0a9a20", bad="#dc3c3d", warn="#fbb315"),
}
SANS = "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"
SPANISH = {
    "Web search and page reading for AI agents.": "Busca y lee la web para tus agentes de IA.",
    "On your machine. No API keys. It says so when it fails.": "En tu máquina. Sin claves. Si falla, lo dice.",
    "The page": "La página", "you asked for": "que pediste",
    "“Are you a robot?”": "«¿Eres un robot?»",
    "Only the menus arrived": "Solo llegaron los menús",
    "Your machine": "Tu máquina", "Your agents": "Tus agentes", "your own": "el tuyo",
    "1  Search": "1  Busca", "each engine at its own pace, to avoid blocks;": "cada buscador a su ritmo, para evitar bloqueos;",
    "answers are remembered for 24 hours": "recuerda las respuestas 24 horas",
    "2  Read": "2  Lee", "the first pages and PDFs, as clean text, with": "las primeras páginas y PDF en texto limpio, solo",
    "only the passages that match the question": "con los fragmentos que tocan la pregunta",
    "3  Check": "3  Comprueba", "is this really the page? If not, the agent gets": "¿es de verdad la página? Si no, el agente",
    "the reason instead of a wrong page": "recibe el motivo en vez de otra cosa",
    "Search engines": "Buscadores", "Web pages": "Páginas web", "articles, docs": "artículos, manuales", "forums": "foros", "posts on X": "mensajes de X",
    "Same address, same day: ": "Misma dirección, mismo día: ", "A reader without the check": "Un lector que no comprueba",
    "A link from the page's footer. The agent takes it for the article.": "Un enlace del pie de página. El agente lo toma por el artículo.",
    "The agent knows, and looks for another source.": "El agente lo sabe y busca otra fuente.",
    "100 real pages": "100 páginas reales", "Picked at random, read once by each tool.": "Elegidas al azar, leídas una vez por cada herramienta.",
    "Shorter is better.": "Más corto es mejor.",
    "Handed over something else": "Entregó otra cosa", "as if it were the page, of 100": "como si fuera la página, de 100",
    "Lost a good page": "Perdió una página buena", "pages, of the 72 that could be read": "páginas, de las 72 que se podían leer",
    "Time to read them all": "Tiempo en leerlas todas", "seconds, four at a time": "segundos, de cuatro en cuatro",
    "The same work, with less": "El mismo trabajo, con menos", "12 pages and 4 searches, the same for all.": "12 páginas y 4 búsquedas, las mismas para todos.",
    "Memory while working": "Memoria al trabajar", "MB, at its highest": "MB, en su punto más alto",
    "Memory at rest": "Memoria en reposo", "MB, five minutes later": "MB, cinco minutos después",
    "Processor to read 12 pages": "Procesador para leer 12 páginas", "seconds, all cores together": "segundos, sumando los núcleos",
    "60 questions, 60 crumbs": "60 preguntas, 60 migas", "Answered right": "Contestó bien", "Did not": "No", "The search failed": "La búsqueda falló",
    "Seconds and tokens: median": "Segundos y tokens: mediana",
    "Reading pages": "Leyendo páginas", "Without opening pages": "Sin abrir páginas", "Right answers": "Bien contestadas", "Seconds": "Segundos",
    "Seconds, median": "Segundos, mediana", "Tokens, median": "Tokens, mediana", "of 60": "de 60", "up to 6 pages, its default": "hasta 6 páginas, como viene",
    "at its best: deep, 3 pages": "a fondo y con 3 páginas, lo más que da", "its default": "como viene", "when you ask for it": "cuando se lo pides",
}
# The name in Fredoka (SIL Open Font License, https://github.com/hafontia/Fredoka-One), as outlines: where each letter starts, and its shape. The i has no dot:
# that is the first crumb.
LETTERS = (
    (0, "M117 -8Q78 -8 60 3Q43 15 39 34Q35 54 35 76V607Q35 628 39 646Q43 665 60 677Q78 690 119 690Q148 690 161 686Q175 682 181 677Q188 671 194 663L410 379H400L616 663Q625 673 633 679Q641 684 655 687Q669 690 693 690Q734 690 751 677Q769 665 773 646Q777 627 777 605V74Q777 54 773 34Q769 15 751 3Q734 -8 692 -8Q652 -8 634 4Q617 16 613 36Q609 56 609 76V396L476 211Q472 206 465 197Q457 188 443 181Q430 174 405 174Q381 174 367 181Q353 188 345 197Q338 206 334 212L202 395V74Q202 54 198 34Q194 15 176 3Q159 -8 117 -8Z"),
    (812, "M115 -9Q74 -9 57 3Q39 15 36 34Q33 54 33 74V412Q33 432 36 451Q40 470 58 482Q75 494 116 494Q157 494 174 482Q190 470 194 450Q198 431 198 410V73Q198 52 194 33Q190 14 174 2Q156 -9 115 -9Z"),
    (1043, "M265 -218Q230 -218 195 -208Q159 -199 129 -184Q99 -168 81 -150Q63 -132 63 -115Q63 -97 70 -82Q76 -66 90 -52Q105 -36 116 -27Q127 -18 143 -18Q157 -18 168 -25Q179 -32 192 -41Q204 -50 222 -58Q240 -65 268 -65Q286 -65 301 -58Q317 -50 328 -38Q339 -25 345 -7Q352 11 352 32L352 444Q355 472 375 485Q394 497 434 497Q473 497 490 485Q506 473 510 455Q513 436 513 415V26Q513 -32 491 -78Q470 -123 434 -154Q398 -185 354 -201Q310 -218 265 -218ZM244 5Q199 5 159 25Q118 44 87 79Q55 113 37 158Q18 202 18 251Q18 299 37 343Q55 386 87 421Q119 455 160 475Q200 495 244 495Q288 495 318 477Q347 459 365 426Q383 394 391 348Q399 303 399 249Q399 173 385 119Q371 64 337 35Q303 5 244 5ZM265 166Q287 166 306 177Q324 189 335 208Q346 227 346 250Q346 274 335 293Q324 312 305 323Q286 334 263 334Q240 334 222 323Q203 311 192 292Q181 273 181 250Q181 227 192 208Q204 189 223 177Q242 166 265 166Z"),
    (1592, "M442 -7Q401 -7 382 7Q362 21 363 40L375 48Q369 40 354 26Q338 14 312 3Q287 -8 250 -8Q204 -8 162 13Q121 33 89 69Q56 104 38 150Q19 195 19 245Q19 294 38 339Q56 383 89 418Q122 454 163 474Q204 494 250 494Q285 494 310 484Q335 474 350 460Q366 447 373 437L364 444Q363 468 382 482Q402 495 444 495Q484 495 501 483Q518 470 522 451Q526 432 526 411V76Q526 55 522 35Q518 16 501 4Q484 -7 442 -7ZM273 157Q295 157 314 169Q332 181 343 201Q355 220 355 244Q355 268 343 288Q332 307 313 319Q294 330 271 330Q246 330 227 318Q207 306 196 287Q184 267 184 243Q184 219 196 200Q208 181 228 169Q248 157 273 157Z"),
)
# The rest of the letters of Fredoka, for the headings (licence in letters.OFL.txt): how wide each one is, and its shape.
ALPHABET = json.loads((HERE / "letters.json").read_text(encoding="utf-8"))
LANGUAGE = "en"


def say(s):
    return SPANISH.get(s, s) if LANGUAGE == "es" else s


class Svg:
    def __init__(self, w, h, theme, title):
        self.w, self.h, self.t, self.theme, self.title, self.out = w, h, THEMES[theme], theme, title, []

    def add(self, s):
        self.out.append(s)

    def rect(self, x, y, w, h, fill="card", stroke="line", r=12, width=1.25, dash=""):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{self.t.get(fill, fill)}" stroke="{self.t.get(stroke, stroke)}" '
                 f'stroke-width="{width if stroke != "none" else 0}"{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>')

    def text(self, x, y, s, size=18, fill="ink", weight=400, anchor="start", mono=False):
        self.add(f'<text x="{x}" y="{y}" font-family="{MONO if mono else SANS}" font-size="{size}" font-weight="{weight}" fill="{self.t.get(fill, fill)}" '
                 f'text-anchor="{anchor}">{escape(say(s))}</text>')

    def arrow(self, x1, y1, x2, y2, both=False):
        c = self.t["soft"]
        self.add(f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{c}" stroke-width="2" fill="none" marker-end="url(#a)"{" marker-start=%surl(#a)%s" % (chr(34), chr(34)) if both else ""}/>')

    def mark(self, x, y, kind, r=11):
        d = {"good": "M-5 0l3.6 3.8 6.6-7.6", "bad": "M-4 -4l8 8m0-8l-8 8", "warn": "M0 -6v7m0 4.6v.1"}[kind]
        self.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{self.t[kind]}"/><path transform="translate({x} {y}) scale({r/11:.3g})" d="{d}" stroke="{"#0b0b0b" if kind == "warn" else "#fff"}" stroke-width="2.4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')

    def word(self, x, y, size):
        """The name, on the baseline y; its capital is 0.69 of the size. Returns where the dot of the i goes."""
        k = size / 1000
        for dx, d in LETTERS:
            self.add(f'<path transform="translate({x + dx * k:.1f} {y}) scale({k:g} {-k:g})" d="{d}" fill="{self.t["ink"]}"/>')
        return x + 927 * k, y - 640 * k

    def heading(self, x, y, s, size, fill="ink"):
        """Text in the letters of the name. Returns where it ends."""
        for c in say(s):
            wide, shape = ALPHABET[c]
            if shape:
                self.add(f'<path transform="translate({x:.1f} {y}) scale({size/1000:g} {-size/1000:g})" d="{shape}" fill="{self.t[fill]}"/>')
            x += wide * size / 1000
        return x

    def crumb(self, x, y, r, seed, fill="accent", hollow=False):
        """A round but uneven shape, always the same for the same seed."""
        dice = Random(seed)
        n, turn = 7, dice.random() * pi
        points = [(x + r * dice.uniform(.78, 1.16) * cos(turn + 2 * pi * i / n), y + r * dice.uniform(.78, 1.16) * sin(turn + 2 * pi * i / n)) for i in range(n)]
        middle = [((a + c) / 2, (b + d) / 2) for (a, b), (c, d) in zip(points, points[1:] + points[:1])]
        self.add(f'<path d="M{middle[-1][0]:.1f} {middle[-1][1]:.1f}' + "".join(f"Q{a:.1f} {b:.1f} {c:.1f} {d:.1f}" for (a, b), (c, d) in zip(points, middle))
                 + (f'z" fill="none" stroke="{self.t[fill]}" stroke-width="1.6"/>' if hollow else f'z" fill="{self.t[fill]}"/>'))

    def slice(self, x, y, w, h, line=10):
        """A slice of bread: a wide rounded top over a slightly narrower body."""
        neck, side, r = h * .36, 15, 16
        self.add(f'<path d="M{x+side} {y+neck:.1f}C{x-14} {y+neck*.8:.1f} {x-10} {y} {x+w*.27:.1f} {y}H{x+w*.73:.1f}C{x+w+10} {y} {x+w+14} {y+neck*.8:.1f} {x+w-side} {y+neck:.1f}'
                 f'V{y+h-r}a{r} {r} 0 0 1 {-r} {r}H{x+side+r}a{r} {r} 0 0 1 {-r} {-r}z" fill="{self.t["bread"]}" stroke="{self.t["crust"]}" stroke-width="{line}" stroke-linejoin="round"/>')

    def loaf(self, x, y, w):
        """The slice of bread, small. The smallest ones mark Miga's row."""
        self.add(f'<g transform="translate({x} {y}) scale({w/226:.4f})">')
        self.slice(0, 0, 226, 230, 10 if w > 40 else 24)
        for i, (a, b, r) in enumerate(((72, 78, 11), (140, 62, 8), (158, 128, 12), (92, 150, 9), (126, 186, 7)) if w > 40 else ()):
            self.crumb(a, b, r, i + 90, "crumb")
        self.add("</g>")

    def wide(self, s, size):
        """About how wide a text is: nothing here can measure the reader's font."""
        return size * sum(.29 if c in "iljtfr.,: " else .58 for c in say(s))

    def save(self, name):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" role="img"><title>{escape(self.title)}</title>'
                f'<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{self.t["soft"]}"/></marker></defs>')
        (HERE / f"{name}-{self.theme}{'.es' if LANGUAGE == 'es' else ''}.svg").write_text(head + "\n".join(self.out) + "</svg>\n")


def curve(points, t):
    """A point of a chain of cubic curves, with t from 0 to 1."""
    n = (len(points) - 1) // 3
    i = min(int(t * n), n - 1)
    u, p = t * n - i, points[i * 3:i * 3 + 4]
    return tuple(sum(k * q[axis] for k, q in zip(((1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3), p)) for axis in (0, 1))


def banner(theme):
    s = Svg(1200, 360, theme, f"{NAME}: web search and page reading for AI agents, on your machine and with no API keys")
    s.rect(1, 1, 1198, 358, "plane", "line", 20)
    x, y = s.word(56, 186, 180)
    s.text(62, 278, "Web search and page reading for AI agents.", 25, "soft")
    s.text(62, 313, "On your machine. No API keys. It says so when it fails.", 25, "soft")
    # The trail starts at the dot of the i and passes between two pages that are not the one.
    s.crumb(x, y, 19, 4)
    trail = ((x, y), (330, 14), (430, 58), (520, 118), (610, 176), (740, 196), (912, 176))
    dice = Random(11)
    for i in range(1, 18):
        a, b = curve(trail, i / 17)
        s.crumb(a, b + dice.uniform(-5, 5), dice.uniform(5.5, 9), i, "accent" if i % 3 else "crumb")
        if i % 2:
            s.crumb(a + dice.uniform(8, 16), b + dice.choice((-1, 1)) * dice.uniform(13, 19), dice.uniform(2, 3.2), i + 50, "crumb")
    for x, y, title, kind in ((592, 60, "“Are you a robot?”", "bad"), (646, 224, "Only the menus arrived", "warn")):
        s.rect(x, y, 252, 50, "card", "line", 12)
        s.mark(x + 27, y + 25, kind)
        s.text(x + 48, y + 31, title, 17, "soft")
    s.slice(924, 48, 226, 262)
    s.text(1037, 118, "The page", 23, weight=700, anchor="middle")
    s.text(1037, 147, "you asked for", 23, weight=700, anchor="middle")
    for i, w in enumerate((152, 138, 152, 92)):
        s.rect(961, 174 + i * 25, w, 9, "crumb", "none", 4.5)
    s.mark(1096, 268, "good", 21)
    s.save("banner")


def crumbs(theme):
    """A thin trail that separates the introduction from the rest."""
    s = Svg(1200, 36, theme, "")
    dice = Random(5)
    for i in range(25):
        s.crumb(360 + i * 20 + dice.uniform(-4, 4), 18 + 5 * sin(i / 2.2) + dice.uniform(-2, 2), dice.uniform(2, 5.5), i + 200, "crumb" if i % 3 else "accent")
    s.save("crumbs")


def flow(theme):
    s = Svg(1200, 500, theme, f"Your agents ask {NAME} over MCP or HTTP; it searches four engines at a careful pace, reads the pages and checks that they are the page")
    s.rect(1, 1, 846, 498, "none", "line", 20, 1.5, "7 6")
    s.text(24, 34, "Your machine", 17, "soft", 600)
    s.rect(24, 56, 238, 416, "card")
    s.text(143, 90, "Your agents", 20, weight=700, anchor="middle")
    for i, a in enumerate(("Claude Code · Desktop", "Codex · OpenCode", "Gemini CLI · Cursor", "VS Code", "Hermes · OpenClaw", "Open WebUI", "LangChain", "your own")):
        s.rect(42, 108 + i * 44, 202, 34, "plane", "none", 8)
        s.text(143, 131 + i * 44, a, 16, anchor="middle")
    for i, p in enumerate(("MCP", "SearXNG", "Firecrawl", "HTTP")):
        y = 150 + i * 72
        s.text(324, y - 11, p, 16, "soft", 600, "middle")
        s.arrow(272, y, 376, y, both=True)
    s.rect(386, 56, 438, 416, "wash", "accent", 16, 2)
    s.text(605, 90, NAME, 22, weight=700, anchor="middle")
    steps = (("1  Search", "each engine at its own pace, to avoid blocks;", "answers are remembered for 24 hours"),
             ("2  Read", "the first pages and PDFs, as clean text, with", "only the passages that match the question"),
             ("3  Check", "is this really the page? If not, the agent gets", "the reason instead of a wrong page"))
    for i, (t, a, b) in enumerate(steps):
        y = 108 + i * 118
        s.rect(406, y, 398, 104, "card")
        s.text(426, y + 34, t, 19, weight=700)
        s.text(426, y + 62, a, 16, "soft")
        s.text(426, y + 84, b, 16, "soft")
    s.rect(936, 56, 240, 196, "card")
    s.text(1056, 90, "Search engines", 20, weight=700, anchor="middle")
    for i, e in enumerate(("Yahoo", "Yandex", "DuckDuckGo", "Brave")):
        s.text(1056, 124 + i * 33, e, 17, "soft", anchor="middle")
    s.rect(936, 276, 240, 196, "card")
    s.text(1056, 310, "Web pages", 20, weight=700, anchor="middle")
    for i, e in enumerate(("articles, docs", "forums", "PDFs", "posts on X")):
        s.text(1056, 344 + i * 33, e, 17, "soft", anchor="middle")
    s.arrow(830, 160, 928, 160, both=True)
    s.arrow(830, 370, 928, 370, both=True)
    s.save("flow")


def check(theme):
    s = Svg(1200, 330, theme, f"The same PubMed article asked to two readers: one hands over a footer link as if it were the article, {NAME} says that the site answered with a bot check")
    s.add(f'<text x="4" y="28" font-family="{SANS}" font-size="18" fill="{s.t["soft"]}">{say("Same address, same day: ")}'
          f'<tspan font-family="{MONO}" font-size="17" fill="{s.t["ink"]}">pubmed.ncbi.nlm.nih.gov/38608930</tspan></text>')
    for x, name, kind, tag, lines, foot in (
            (2, "A reader without the check", "bad", "success", ("HHS Vulnerability Disclosure",), "A link from the page's footer. The agent takes it for the article."),
            (606, NAME, "good", "error", ("Could not read the page: the site", "answered with a bot check instead", "of the page"), "The agent knows, and looks for another source.")):
        s.rect(x, 50, 592, 278, "card", "line", 16)
        s.text(x + 28, 92, name, 21, weight=700)
        s.rect(x + 28, 114, 536, 146, "plane", "none", 10)
        s.text(x + 48, 146, f"status: {tag}", 16, "soft", mono=True)
        for i, l in enumerate(lines):
            s.text(x + 48, 178 + i * 26, l, 18, mono=True)
        s.mark(x + 40, 294, kind)
        s.text(x + 62, 300, foot, 16.5)
    s.save("check")


def sheet(theme, narrow, h, title, heading, notes):
    """The page that a chart is drawn on, with its heading. Narrow is for phones."""
    s = Svg(440 if narrow else 1200, h, theme, title)
    s.rect(1, 1, s.w - 2, h - 2, "plane", "line", 20)
    x = s.heading(20 if narrow else 40, 48 if narrow else 66, heading, 31 if narrow else 40)
    for i, note in enumerate(notes if narrow else (" ".join(map(say, notes)),) if notes else ()):
        s.text(20 if narrow else 40, 76 + i * 22 if narrow else 98, note, 16 if narrow else 17, "soft")
    if not narrow:
        dice, n = Random(7), int((1092 - x - 34) / 21)
        for i in range(n):          # from the heading to the bread
            s.crumb(x + 34 + i * 21 + dice.uniform(-4, 4), 54 + 5 * sin(i / 2.2) + dice.uniform(-2, 2), dice.uniform(2, 5), i + 300, "crumb" if i % 3 else "accent")
        s.loaf(1100, 26, 56)
    return s


def bar(s, x, y, w, ours):
    s.add(f'<path d="M{x} {y}h{w-4:.1f}a4 4 0 0 1 4 4v8a4 4 0 0 1-4 4h-{w-4:.1f}z" fill="{s.t["accent" if ours else "context"]}"/>')


def bars(theme, name, narrow, heading, notes, tools, rows):
    s = sheet(theme, narrow, 936 if narrow else 408, f"{say(heading)}: " + "; ".join(f"{say(t)} ({say(u)}): " + ", ".join(f"{n} {v:,}" for n, v in zip(tools, vs)) for t, u, vs in rows), heading, notes)
    for j, (title, unit, values) in enumerate(rows):
        x0, y0, w0 = (20, 120 + j * 270, 400) if narrow else (40 + j * 380, 122, 360)
        s.rect(x0, y0, w0, 256 if narrow else 262, "card", "line", 16)
        s.text(x0 + 24, y0 + 38, title, 19, weight=700)
        s.text(x0 + 24, y0 + 62, unit, 15, "soft")
        for i, (tool, v) in enumerate(zip(tools, values)):
            x, y, w = x0 + 24, y0 + 84 + i * 56, (w0 - 120) * v / max(values)
            if i == 0:
                s.loaf(x, y + 1, 19)
            s.text(x + (27 if i == 0 else 0), y + 16, tool, 16, "ink" if i == 0 else "soft", 700 if i == 0 else 400)
            bar(s, x, y + 26, w, i == 0)
            s.text(x + w + 9, y + 42 if i == 0 else y + 40, f"{v:,}", 22 if i == 0 else 17, weight=700 if i == 0 else 400)
    s.save(name + ("-narrow" if narrow else ""))


def results(theme, narrow):
    bars(theme, "results", narrow, "100 real pages", ("Picked at random, read once by each tool.", "Shorter is better."), (NAME, "wigolo 0.4.0", "OpenClaw web_fetch"),
         (("Handed over something else", "as if it were the page, of 100", (7, 11, 12)), ("Lost a good page", "pages, of the 72 that could be read", (15, 13, 20)),
          ("Time to read them all", "seconds, four at a time", (20, 120, 50))))


def weight(theme, narrow):
    bars(theme, "weight", narrow, "The same work, with less", ("12 pages and 4 searches, the same for all.", "Shorter is better."), (f"{NAME} 0.5.0", "wigolo 0.4.0", "TinySearch 0.7.6"),
         (("Memory while working", "MB, at its highest", (237, 1702, 1229)), ("Memory at rest", "MB, five minutes later", (104, 782, 896)),
          ("Processor to read 12 pages", "seconds, all cores together", (6, 427, 62))))


def answers(theme, narrow):
    """One crumb for each question."""
    total, across = 60, 20
    groups = (("Reading pages", ((f"{NAME} 0.5.0", "up to 6 pages, its default", 46, 0, 1.6, 1502), ("wigolo 0.4.0", "at its best: deep, 3 pages", 35, 9, 8.5, 4140))),
              ("Without opening pages", ((f"{NAME} 0.5.0", "when you ask for it", 42, 0, .8, 773), ("wigolo 0.4.0", "its default", 37, 10, .9, 1789))))
    slowest, longest = (max(r[k] for _, rows in groups for r in rows) for k in (4, 5))
    title = f"{say('60 questions, 60 crumbs')}. " + ". ".join(f"{say(g)}: " + "; ".join(
        f"{t}, {say('Right answers').lower()} {found}, {say('The search failed').lower()} {failed}, {say('Seconds').lower()} {sec}, tokens {tok:,}" for t, _, found, failed, sec, tok in rows) for g, rows in groups)
    s = sheet(theme, narrow, 1014 if narrow else 570, title, "60 questions, 60 crumbs", ())

    def crumb(x, y, kind, seed, ours, r):
        if kind == "failed":
            s.add(f'<path d="M{x-5:.1f} {y-5}l10 10m0-10l-10 10" stroke="{s.t["bad"]}" stroke-width="2.6" stroke-linecap="round"/>')
        else:
            s.crumb(x, y, r if kind == "found" else r - 1, seed, "accent" if ours else "context", kind != "found")

    x, y = (30, 74) if narrow else (49, 96)
    for i, (kind, what) in enumerate((("found", "Answered right"), ("not", "Did not"), ("failed", "The search failed"))):
        crumb(x, y, kind, 40 + i, True, 7.5)
        s.text(x + 15, y + 5.5, what, 15 if narrow else 17, "soft")
        x += 15 + s.wide(what, 15 if narrow else 17) + (24 if narrow else 32)
    y = 98 if narrow else 122
    for g, (group, rows) in enumerate(groups):
        s.text(20 if narrow else 40, y + 26, group, 18, weight=700)
        if narrow and g == 0:
            s.text(420, y + 26, "Seconds and tokens: median", 14, "soft", anchor="end")
        elif g == 0:
            for x, what in ((688, "Right answers"), (818, "Seconds, median"), (984, "Tokens, median")):
                s.text(x, y + 26, what, 15, "soft", 600)
        y += 42
        for i, (tool, how, found, failed, seconds, tokens) in enumerate(rows):
            ours, h = i == 0, 196 if narrow else 78
            x0, w0 = (20, 400) if narrow else (40, 1120)
            s.rect(x0, y, w0, h, "wash" if ours else "card", "accent" if ours else "line", 14, 1.5 if ours else 1.25)
            tx = x0 + 20
            if ours:
                s.loaf(tx, y + 17, 22)
            s.text(tx + (31 if ours else 0), y + 35, tool, 19, weight=700)
            s.text(tx, y + 60, how, 15, "soft")
            cx, cy, pitch = (x0 + 28, y + 77, 18.2) if narrow else (354, y + 21, 15.8)
            for n in range(total):
                kind = "found" if n < found else "failed" if n >= total - failed else "not"
                crumb(cx + n % across * pitch, cy + n // across * (pitch + 1.5), kind, n + 60, ours, 6.8 if narrow else 6.2)
            strong = 700 if ours else 400
            if narrow:
                s.text(x0 + w0 - 20, y + 36, f"{found} {say('of 60')}", 21, weight=700 if ours else 400, anchor="end")
                for k, (what, value, most, shown) in enumerate((("Seconds", seconds, slowest, f"{seconds}"), ("Tokens", tokens, longest, f"{tokens:,}"))):
                    s.text(tx, y + 145 + k * 28, what, 15, "soft")
                    bar(s, tx + 84, y + 132 + k * 28, 210 * value / most, ours)
                    s.text(tx + 84 + 210 * value / most + 8, y + 145 + k * 28 + .5, shown, 16, weight=strong)
            else:
                s.text(688, y + 49, str(found), 30, weight=strong)
                s.text(728, y + 48, "of 60", 15, "soft")
                bar(s, 818, y + 31, 100 * seconds / slowest, ours)
                s.text(818 + 100 * seconds / slowest + 8, y + 45, f"{seconds}", 17, weight=strong)
                bar(s, 984, y + 31, 100 * tokens / longest, ours)
                s.text(984 + 100 * tokens / longest + 8, y + 45, f"{tokens:,}", 17, weight=strong)
            y += h + 8
        y += 6 if narrow else 4
    s.save("answers" + ("-narrow" if narrow else ""))


for LANGUAGE in ("en", "es"):
    for mode in THEMES:
        for draw in (banner, flow, check) + ((crumbs,) if LANGUAGE == "en" else ()):      # no words in the crumbs
            draw(mode)
        for draw in (results, weight, answers):
            draw(mode, False)
            draw(mode, True)
