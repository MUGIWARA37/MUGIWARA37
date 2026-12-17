#!/usr/bin/env python3
"""Draw the profile README images into assets/.

Every image is a self-contained SVG: no scripts, no web fonts, nothing loaded
at view time. GitHub serves repository files with `default-src 'none'`, which
blocks fonts embedded in an SVG, so all text is converted to outlines with
fontTools; each glyph is stored once in <defs> and placed with <use>.

    python3 generator/build.py              # live data from GitHub
    python3 generator/build.py --offline    # reuse generator/.cache/

With GITHUB_TOKEN set (the Action does this) the API rate limit is higher and
the contribution calendar comes from GraphQL instead of the public HTML page.
What the images say lives in content.py; this file is layout and drawing.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import math
import os
import random
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import content as cfg  # noqa: E402

ROOT = HERE.parent
ASSETS = ROOT / "assets"
CACHE = HERE / ".cache"

# ── palette ─────────────────────────────────────────────────────────────────
BG = "#0b0f14"       # window body
PANEL = "#0e141b"    # inset panels
BAR = "#121922"      # title bars
EDGE = "#232d39"     # borders
GRID = "#18212b"     # faint structure
FG = "#e6edf3"
FG2 = "#b3bfcb"
DIM = "#7b8794"
FAINT = "#46525f"
INK = {
    "green": "#3dfc8e", "cyan": "#4fd6ff", "blue": "#6aa5ff", "purple": "#b18cff",
    "pink": "#ff7ac6", "red": "#ff5e70", "amber": "#ffc24d", "dim": "#8b97a5",
}
GREEN = INK["green"]
DOTS = ("#ff5f57", "#febc2e", "#28c840")
LEVELS = ("#131b24", "#0e4a2b", "#14864a", "#22c25f", "#3dfc8e")

# GitHub linguist colours, lifted where the original is too dark on black.
LANG_COLORS = {
    "Python": "#4b8fd6", "C": "#9aa4b0", "C++": "#f34b7d", "Java": "#d08a2e",
    "PHP": "#8a97dc", "Vue": "#41b883", "JavaScript": "#f1e05a", "TypeScript": "#3b8ee0",
    "HTML": "#e8603c", "CSS": "#a27be0", "Shell": "#89e051", "Makefile": "#76b041",
    "Dockerfile": "#6f9aa8", "HCL": "#a57ad6", "Jinja": "#d0564d", "Rust": "#dea584",
    "Jupyter Notebook": "#e8783a", "Assembly": "#b8913f", "Go": "#00add8",
}

# ── fonts → outlines ────────────────────────────────────────────────────────
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


class Font:
    """A monospace TTF whose glyphs are emitted as reusable SVG paths."""

    def __init__(self, key: str, filename: str):
        self.key = key
        tt = TTFont(HERE / "fonts" / filename)
        self.cmap = tt.getBestCmap()
        self.glyphset = tt.getGlyphSet()
        self.hmtx = tt["hmtx"]
        self.upm = tt["head"].unitsPerEm
        self._cache: dict[int, tuple[str, str, int]] = {}

    def glyph(self, ch: str) -> tuple[str, str, int]:
        """(id, path data, advance) for ch; characters the font lacks become '?'."""
        cp = ord(ch) if ord(ch) in self.cmap else ord("?")
        if cp not in self._cache:
            name = self.cmap[cp]
            pen = SVGPathPen(self.glyphset)
            self.glyphset[name].draw(pen)
            d = _NUM.sub(lambda m: str(round(float(m.group()))), pen.getCommands())
            self._cache[cp] = (f"{self.key}{cp:x}", d, self.hmtx[name][0])
        return self._cache[cp]

    def width(self, s: str, size: float, track: float = 0.0) -> float:
        adv = sum(self.glyph(c)[2] for c in s) * size / self.upm
        return adv + track * max(len(s) - 1, 0)


MONO = Font("r", "JetBrainsMono-Regular.ttf")
BOLD = Font("b", "JetBrainsMono-Bold.ttf")
HEAVY = Font("x", "JetBrainsMono-ExtraBold.ttf")
PIXEL = Font("v", "VT323-Regular.ttf")


# ── svg document ────────────────────────────────────────────────────────────
def num(v: float, nd: int = 2) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def delay(t: float) -> str:
    return f' style="animation-delay:{num(t)}s"'


BASE_CSS = (
    ".t{animation:t .01s linear both}"
    "@keyframes t{from{opacity:0}to{opacity:1}}"
    ".fade{animation:fade .6s ease-out both}"
    "@keyframes fade{from{opacity:0}to{opacity:1}}"
    ".blink{animation:blink 1.1s step-end infinite}"
    "@keyframes blink{50%{opacity:0}}"
    "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
)


class SVG:
    """Collects body, defs, CSS and the glyphs that the text uses."""

    def __init__(self, w: int, h: int, label: str):
        self.w, self.h, self.label = w, h, label
        self.glyphs: dict[str, str] = {}
        self.defs: list[str] = []
        self.css: list[str] = [BASE_CSS]
        self.body: list[str] = []
        self._ids = 0

    def uid(self, prefix: str) -> str:
        self._ids += 1
        return f"{prefix}{self._ids}"

    def add(self, *parts: str) -> None:
        self.body.extend(parts)

    def define(self, *parts: str) -> None:
        self.defs.extend(parts)

    def style(self, css: str) -> None:
        self.css.append(css)

    def text(self, x, y, s, font=MONO, size=14.0, fill=None, anchor="start",
             track=0.0, attrs="", each=None) -> str:
        """Markup for s with its baseline at (x, y).

        each(i, ch) may return extra attributes for glyph i (used for typing)."""
        k = size / font.upm
        if anchor != "start":
            x -= font.width(s, size, track) / (2 if anchor == "middle" else 1)
        uses, cx = [], 0.0
        for i, ch in enumerate(s):
            gid, d, adv = font.glyph(ch)
            if d:
                self.glyphs[gid] = d
                extra = each(i, ch) if each else ""
                xs = f' x="{num(cx, 1)}"' if cx else ""
                uses.append(f'<use href="#{gid}"{xs}{extra}/>')
            cx += adv + track / k
        if not uses:
            return ""
        paint = f' fill="{fill}"' if fill else ""
        return (f'<g transform="translate({num(x)} {num(y)}) scale({num(k, 5)} {num(-k, 5)})"'
                f'{paint}{attrs}>{"".join(uses)}</g>')

    def spans(self, x, y, parts, font=MONO, size=14.0, track=0.0, attrs="", each=None):
        """Lay out [(text, fill), ...] left to right. Returns (markup, end x)."""
        out, n = [], 0
        for s, fill in parts:
            cb = (lambda i, ch, n=n: each(n + i, ch)) if each else None
            out.append(self.text(x, y, s, font, size, fill, track=track, attrs=attrs, each=cb))
            x += font.width(s, size, track) + (track if s else 0)
            n += len(s)
        return "".join(out), x

    def column(self, x, y, s, font=MONO, size=14.0, lh=16.0) -> str:
        """Glyphs stacked downward from baseline y; earlier ones fade like a rain trail."""
        k = size / font.upm
        uses = []
        for j, ch in enumerate(s):
            gid, d, adv = font.glyph(ch)
            if d:
                self.glyphs[gid] = d
                head = j == len(s) - 1  # the falling tip is drawn bright, the trail fades
                op = f' fill="{FG}"' if head else f' opacity="{num(0.2 + 0.8 * j / len(s))}"'
                uses.append(f'<use href="#{gid}" y="{num(-j * lh / k, 1)}"{op}/>')
        return (f'<g transform="translate({num(x)} {num(y)}) scale({num(k, 5)} {num(-k, 5)})">'
                f'{"".join(uses)}</g>')

    def render(self) -> str:
        glyphs = "".join(f'<path id="{i}" d="{d}"/>' for i, d in sorted(self.glyphs.items()))
        label = esc(self.label)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{label}">'
            f"<title>{label}</title><style>{''.join(self.css)}</style>"
            f"<defs>{glyphs}{''.join(self.defs)}</defs>{''.join(self.body)}</svg>\n"
        )


def rect(x, y, w, h, fill="none", rx=0, stroke=None, sw=1, attrs="") -> str:
    r = f' rx="{num(rx)}"' if rx else ""
    s = f' stroke="{stroke}" stroke-width="{num(sw)}"' if stroke else ""
    return (f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}"{r} '
            f'fill="{fill}"{s}{attrs}/>')


def line(x1, y1, x2, y2, stroke, sw=1, attrs="") -> str:
    return (f'<line x1="{num(x1)}" y1="{num(y1)}" x2="{num(x2)}" y2="{num(y2)}" '
            f'stroke="{stroke}" stroke-width="{num(sw)}"{attrs}/>')


def circle(cx, cy, r, fill, attrs="") -> str:
    return f'<circle cx="{num(cx)}" cy="{num(cy)}" r="{num(r)}" fill="{fill}"{attrs}/>'


class Window:
    """A terminal window: rounded frame, title bar, traffic lights.

    Draw the content after creating it, then call close() to put the border on top."""

    def __init__(self, svg: SVG, x, y, w, h, title, bar=36, r=12):
        self.svg, self.x, self.y, self.w, self.h, self.r = svg, x, y, w, h, r
        self.top = y + bar
        self.clip = svg.uid("body")
        svg.define(
            f'<clipPath id="{self.clip}"><path d="M{x} {y + bar}H{x + w}V{y + h - r}'
            f'a{r} {r} 0 0 1 {-r} {r}H{x + r}a{r} {r} 0 0 1 {-r} {-r}Z"/></clipPath>')
        svg.add(rect(x, y, w, h, BG, rx=r),
                f'<path d="M{x} {y + bar}V{y + r}a{r} {r} 0 0 1 {r} {-r}H{x + w - r}'
                f'a{r} {r} 0 0 1 {r} {r}V{y + bar}Z" fill="{BAR}"/>',
                line(x, y + bar, x + w, y + bar, EDGE))
        for i, c in enumerate(DOTS):
            svg.add(circle(x + 22 + i * 20, y + bar / 2, 6, c))
        svg.add(svg.text(x + w / 2, y + bar / 2 + 4.5, title, MONO, 13, DIM, anchor="middle"))

    def crt(self):
        """Scanlines, vignette and a slow refresh band over the window body (once per image)."""
        x, y, w, h = self.x, self.top, self.w, self.y + self.h - self.top
        self.svg.define(
            '<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse">'
            '<rect width="4" height="1" fill="#000" fill-opacity=".28"/></pattern>',
            '<radialGradient id="vig" cx="50%" cy="45%" r="75%">'
            '<stop offset=".55" stop-color="#000" stop-opacity="0"/>'
            '<stop offset="1" stop-color="#000" stop-opacity=".55"/></radialGradient>',
            '<linearGradient id="sweep" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{GREEN}" stop-opacity="0"/>'
            f'<stop offset=".5" stop-color="{GREEN}" stop-opacity=".045"/>'
            f'<stop offset="1" stop-color="{GREEN}" stop-opacity="0"/></linearGradient>')
        self.svg.style(".sweep{animation:sweep 7s linear infinite}"
                       f"@keyframes sweep{{to{{transform:translateY({num(h + 90)}px)}}}}")
        band = rect(x, y - 90, w, 90, "url(#sweep)", attrs=' class="sweep"')
        self.svg.add(f'<g clip-path="url(#{self.clip})">{rect(x, y, w, h, "url(#scan)")}'
                     f'{rect(x, y, w, h, "url(#vig)")}{band}</g>')

    def close(self):
        self.svg.add(rect(self.x + .5, self.y + .5, self.w - 1, self.h - 1, rx=self.r - .5, stroke=EDGE))


# ── hero ────────────────────────────────────────────────────────────────────
# 5×7 dot-matrix letters for the title.
PIXEL_FONT = {
    "A": ".###.|#...#|#...#|#####|#...#|#...#|#...#", "B": "####.|#...#|#...#|####.|#...#|#...#|####.",
    "C": ".###.|#...#|#....|#....|#....|#...#|.###.", "D": "####.|#...#|#...#|#...#|#...#|#...#|####.",
    "E": "#####|#....|#....|####.|#....|#....|#####", "F": "#####|#....|#....|####.|#....|#....|#....",
    "G": ".###.|#...#|#....|#.###|#...#|#...#|.###.", "H": "#...#|#...#|#...#|#####|#...#|#...#|#...#",
    "I": "#####|..#..|..#..|..#..|..#..|..#..|#####", "J": "..###|...#.|...#.|...#.|...#.|#..#.|.##..",
    "K": "#...#|#..#.|#.#..|##...|#.#..|#..#.|#...#", "L": "#....|#....|#....|#....|#....|#....|#####",
    "M": "#...#|##.##|#.#.#|#.#.#|#...#|#...#|#...#", "N": "#...#|##..#|#.#.#|#..##|#...#|#...#|#...#",
    "O": ".###.|#...#|#...#|#...#|#...#|#...#|.###.", "P": "####.|#...#|#...#|####.|#....|#....|#....",
    "Q": ".###.|#...#|#...#|#...#|#.#.#|#..#.|.##.#", "R": "####.|#...#|#...#|####.|#.#..|#..#.|#...#",
    "S": ".####|#....|#....|.###.|....#|....#|####.", "T": "#####|..#..|..#..|..#..|..#..|..#..|..#..",
    "U": "#...#|#...#|#...#|#...#|#...#|#...#|.###.", "V": "#...#|#...#|#...#|#...#|#...#|.#.#.|..#..",
    "W": "#...#|#...#|#...#|#.#.#|#.#.#|##.##|#...#", "X": "#...#|#...#|.#.#.|..#..|.#.#.|#...#|#...#",
    "Y": "#...#|#...#|.#.#.|..#..|..#..|..#..|..#..", "Z": "#####|....#|...#.|..#..|.#...|#....|#####",
    "0": ".###.|#...#|#..##|#.#.#|##..#|#...#|.###.", "1": "..#..|.##..|..#..|..#..|..#..|..#..|.###.",
    "2": ".###.|#...#|....#|...#.|..#..|.#...|#####", "3": "####.|....#|....#|.###.|....#|....#|####.",
    "4": "...#.|..##.|.#.#.|#..#.|#####|...#.|...#.", "5": "#####|#....|####.|....#|....#|#...#|.###.",
    "6": ".###.|#....|#....|####.|#...#|#...#|.###.", "7": "#####|....#|...#.|..#..|.#...|.#...|.#...",
    "8": ".###.|#...#|#...#|.###.|#...#|#...#|.###.", "9": ".###.|#...#|#...#|.####|....#|....#|.###.",
    "-": ".....|.....|.....|.###.|.....|.....|.....", "_": ".....|.....|.....|.....|.....|.....|#####",
    " ": ".....|.....|.....|.....|.....|.....|.....",
}

# A ret2win in miniature: main() smashes its stack with gets(), returns into
# win(), and win() runs system("/bin/sh"). Addresses and offsets are consistent.
DISASM = [
    ("401136", "main", "push", "rbp"), ("401137", "main+1", "mov", "rbp, rsp"),
    ("40113a", "main+4", "sub", "rsp, 0x40"), ("40113e", "main+8", "lea", "rax, [rbp-0x40]"),
    ("401142", "main+12", "mov", "rdi, rax"), ("401145", "main+15", "mov", "eax, 0"),
    ("40114a", "main+20", "call", "gets@plt"), ("40114f", "main+25", "mov", "eax, 0"),
    ("401154", "main+30", "leave", ""), ("401155", "main+31", "ret", "<win>"),
    ("401156", "win", "push", "rbp"), ("401157", "win+1", "mov", "rbp, rsp"),
    ("40115a", "win+4", "lea", "rdi, [rip+0xea3]"), ("401161", "win+11", "call", "system@plt"),
    ("401166", "win+16", "nop", ""), ("401167", "win+17", "pop", "rbp"),
    ("401168", "win+18", "ret", ""),
]


def glitch(name: str, d: int) -> str:
    """Keyframes for one colour channel of the title's RGB-split glitch; d mirrors it."""
    return (f"@keyframes {name}{{0%,89%,100%{{opacity:0;transform:none}}"
            f"90%{{opacity:.85;transform:translate({-5 * d}px,0)}}"
            f"92%{{opacity:.85;transform:translate({3 * d}px,{d}px)}}93.5%{{opacity:0}}"
            f"96%{{opacity:.6;transform:translate({-2 * d}px,0)}}97%{{opacity:0}}}}")


def hero() -> SVG:
    W, H = 1000, 420
    svg = SVG(W, H, f"{cfg.HERO_TITLE}: {cfg.HERO_ROLE}")
    win = Window(svg, 0, 0, W, H, cfg.HERO_HOST)
    rng = random.Random(37)

    svg.define(
        '<pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse">'
        f'<circle cx="1.5" cy="1.5" r="1.1" fill="{GRID}"/></pattern>',
        '<radialGradient id="aura" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" '
        'gradientTransform="translate(330 150) scale(420 210)">'
        f'<stop offset="0" stop-color="{GREEN}" stop-opacity=".10"/>'
        f'<stop offset="1" stop-color="{GREEN}" stop-opacity="0"/></radialGradient>')
    svg.add(f'<g clip-path="url(#{win.clip})">{rect(0, 36, W, H - 36, "url(#grid)")}'
            f'{rect(0, 36, W, H - 36, "url(#aura)")}</g>')

    # dot-matrix title
    p, cell, tx, ty = 10, 8, 48, 68
    cols = 6 * len(cfg.HERO_TITLE) - 1
    svg.define(
        f'<pattern id="led" x="{tx}" y="{ty}" width="{p}" height="{p}" patternUnits="userSpaceOnUse">'
        f'<rect width="{cell}" height="{cell}" rx="1.5" fill="#0f1d17"/></pattern>',
        f'<linearGradient id="ledlit" x1="0" y1="{ty}" x2="0" y2="{ty + 7 * p}" gradientUnits="userSpaceOnUse">'
        '<stop offset="0" stop-color="#d4ffe6"/><stop offset=".45" stop-color="#5dffa5"/>'
        '<stop offset="1" stop-color="#1fcf6c"/></linearGradient>',
        '<filter id="glow" x="-5%" y="-40%" width="110%" height="180%">'
        '<feGaussianBlur stdDeviation="4" result="b"/>'
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>')
    svg.add(rect(tx, ty, cols * p - (p - cell), 7 * p - (p - cell), "url(#led)"))
    lit = []
    for n, ch in enumerate(cfg.HERO_TITLE.upper()):
        rows = PIXEL_FONT.get(ch, PIXEL_FONT["-"]).split("|")
        for r, row in enumerate(rows):
            for c, bit in enumerate(row):
                if bit == "#":
                    col = n * 6 + c
                    d = 0.15 + col * 0.012 + rng.random() * 0.35
                    lit.append(f'<rect x="{tx + col * p}" y="{ty + r * p}" width="{cell}" '
                               f'height="{cell}" rx="1.5" class="px"{delay(d)}/>')
    svg.style(
        ".px{animation:px .5s linear both}"
        "@keyframes px{0%{opacity:0}30%{opacity:1}45%{opacity:.15}60%,100%{opacity:1}}"
        ".gr,.gc{opacity:0;mix-blend-mode:screen;animation:gl 7s 5.5s infinite}"
        ".gc{animation-name:gl2}.ttl{animation:jit 7s 5.5s infinite}"
        + glitch("gl", 1) + glitch("gl2", -1)
        + "@keyframes jit{0%,89%,100%{transform:none}90%{transform:translate(2px,0)}"
          "92%{transform:translate(-1px,0)}93.5%{transform:none}}")
    svg.add('<use href="#lit" fill="#ff2e63" class="gr"/><use href="#lit" fill="#22e5ff" class="gc"/>',
            f'<g class="ttl" fill="url(#ledlit)" filter="url(#glow)"><g id="lit">{"".join(lit)}</g></g>')

    # role line + rule
    y_role = ty + 7 * p + 40
    parts = [(seg, GREEN if seg.strip() == "//" else FG2) for seg in re.split(r"(\s*//\s*)", cfg.HERO_ROLE)]
    role, _ = svg.spans(tx, y_role, parts, BOLD, 14.5, track=3.2)
    svg.add(f'<g class="fade"{delay(0.9)}>{role}</g>',
            line(tx, y_role + 22, tx + 56, y_role + 22, GREEN, 2),
            line(tx + 64, y_role + 22, tx + 590, y_role + 22, EDGE))

    # boot log, typed line by line
    t, y, size = 1.45, y_role + 62, 15.5
    cw = MONO.width("M", size)
    for i, (tag, color, msg) in enumerate(cfg.BOOT_LOG):
        start, per = t, 0.022
        end = start + 0.12 + len(msg) * per
        frame, _ = svg.spans(tx, y, [("[", DIM), (" " * len(tag), None), ("]", DIM)], MONO, size)
        svg.add(f'<g class="t"{delay(start)}>{frame}</g>',
                f'<g class="pop"{delay(end + 0.08)}>'
                f'{svg.text(tx + cw, y, tag, BOLD, size, INK[color])}</g>',
                svg.text(tx + cw * (len(tag) + 3), y, msg, MONO, size, FG2 if i < 3 else FG,
                         each=lambda j, ch, s=start: f' class="t"{delay(s + 0.12 + j * per)}'))
        last_end, last_x, last_y = end, tx + cw * (len(tag) + 3 + len(msg)), y
        t = end + 0.42
        y += 30
    svg.style(".pop{animation:pop .35s ease-out both}"
              "@keyframes pop{0%{opacity:0}35%{opacity:1;filter:brightness(2.2)}100%{opacity:1}}")
    cursor = rect(last_x + cw * 0.6, last_y - 14, cw * 0.95, 18, GREEN, attrs=' class="blink"')
    svg.add(f'<g class="t"{delay(last_end + 0.1)}>{cursor}</g>')

    # right pane: pwndbg stepping through the exploit, one instruction at a time
    px, py, pw, ph, lh, rows, hl = 664, 62, 312, 336, 19, 13, 6
    svg.add(rect(px, py, pw, ph, PANEL, rx=9, stroke=EDGE))
    head = "─" * 9 + "[ DISASM / x86-64 ]" + "─" * 9
    svg.add(svg.text(px + pw / 2, py + 24, head, MONO, 11, FAINT, anchor="middle"))
    code_top = py + 38
    n = len(DISASM)
    out = []
    for i in range(-hl, n + rows - hl):
        addr, sym, op, arg = DISASM[i % n]
        yy = code_top + (hl + i) * lh + 13.5
        arg_color = INK["amber"] if ("@plt" in arg or arg.startswith("<")) else FG2
        cols = [(f"0x{addr} ", DIM), (f"<{sym}>".ljust(10), FAINT), (op.ljust(6), INK["cyan"]), (arg, arg_color)]
        seg, _ = svg.spans(px + 26, yy, cols, MONO, 11.2)
        out.append(seg)
    view = svg.uid("view")
    band = svg.uid("band")
    svg.define(f'<clipPath id="{view}">{rect(px + 1, code_top, pw - 2, rows * lh)}</clipPath>',
               f'<clipPath id="{band}">{rect(px + 1, code_top + hl * lh, pw - 2, lh)}</clipPath>',
               '<filter id="tint" x="0" y="0" width="100%" height="100%">'
               f'<feFlood flood-color="{GREEN}"/><feComposite in2="SourceAlpha" operator="in"/></filter>')
    period = n * 0.85
    svg.style(f".step{{animation:step {num(period)}s steps({n}) infinite}}"
              f"@keyframes step{{to{{transform:translateY(-{n * lh}px)}}}}")
    svg.add(rect(px + 1, code_top + hl * lh, pw - 2, lh, GREEN, attrs=' fill-opacity=".09"'),
            rect(px + 1, code_top + hl * lh, 2, lh, GREEN),
            svg.text(px + 9, code_top + hl * lh + 14, "►", MONO, 12, GREEN),
            f'<g clip-path="url(#{view})"><g id="code" class="step">{"".join(out)}</g></g>',
            f'<g clip-path="url(#{band})"><use href="#code" filter="url(#tint)"/></g>')
    y_prompt = code_top + rows * lh + 28
    svg.add(line(px + 12, y_prompt - 19, px + pw - 12, y_prompt - 19, EDGE))
    prompt, x_end = svg.spans(px + 14, y_prompt, [("pwndbg> ", INK["red"]), ("ni", FG)], MONO, 12)
    svg.add(prompt, rect(x_end + 4, y_prompt - 11, 7, 14, FG2, attrs=' class="blink"'))

    win.crt()
    win.close()
    return svg


# ── section headers ─────────────────────────────────────────────────────────
THEMES = {
    "dark": {"user_bg": GREEN, "user_fg": "#06130c", "cwd_bg": "#1b2430", "cwd_fg": "#c9d1d9",
             "cmd": "#e6edf3", "rule": "#262f3a", "note": "#7d8590", "accent": GREEN},
    "light": {"user_bg": "#1a7f37", "user_fg": "#ffffff", "cwd_bg": "#e7ebf0", "cwd_fg": "#1f2328",
              "cmd": "#1f2328", "rule": "#d8dee4", "note": "#59636e", "accent": "#1a7f37"},
}


def header(n: int, cwd: str, cmd: str, label: str, theme: str) -> SVG:
    """A powerline prompt that opens a section; one file per colour scheme."""
    T = THEMES[theme]
    W, H, y0, h, ch, r, fs = 1000, 60, 15, 30, 11, 6, 13
    svg = SVG(W, H, f"{cwd} $ {cmd}")
    user = cfg.LOGIN.lower()
    x1 = BOLD.width(user, fs) + 26
    x2 = x1 + ch + MONO.width(cwd, fs) + 18
    base, mid = y0 + h / 2 + 4.6, y0 + h / 2
    svg.add(f'<path d="M{num(x1)} {y0}H{num(x2)}l{ch} {num(h / 2)}l{-ch} {num(h / 2)}H{num(x1)}Z" '
            f'fill="{T["cwd_bg"]}"/>',
            f'<path d="M{r} {y0}H{num(x1)}l{ch} {num(h / 2)}l{-ch} {num(h / 2)}H{r}'
            f'a{r} {r} 0 0 1 {-r} {-r}V{y0 + r}a{r} {r} 0 0 1 {r} {-r}Z" fill="{T["user_bg"]}"/>',
            svg.text(13, base, user, BOLD, fs, T["user_fg"]),
            svg.text(x1 + ch + 9, base, cwd, MONO, fs, T["cwd_fg"]))
    xc = x2 + ch + 16
    note = f"{n:02d} · {label}"
    x_note = W - MONO.width(note, 12)
    svg.add(svg.text(xc, base + 0.5, cmd, MONO, 16, T["cmd"]),
            line(xc + MONO.width(cmd, 16) + 22, mid, x_note - 22, mid, T["rule"]),
            circle(x_note - 14, mid, 2.5, T["accent"]),
            svg.text(x_note, base, note, MONO, 12, T["note"]))
    return svg


# ── about: neofetch with a straw-hat logo ───────────────────────────────────
HAT = [
    "..........aaaaaa..........",
    "........aaYYYYYYyy........",
    ".......aYYwYYYwYYYy.......",
    "......aYYYYwYYYwYYYy......",
    "......YYwYYYwYYYwYYy......",
    "......YYYYwYYYwYYYYy......",
    "......RRRRRRRRRRRRRr......",
    "......rrrrrrrrrrrrrr......",
    "..aaaaYYYYYYYYYYYYYYyyyy..",
    ".aYYYwYYYYYwYYYYYwYYYYYYy.",
    "aYYYYYYwYYYYYYwYYYYYYwYYYy",
    ".yyyYYYYYYYYYYYYYYYYYYyyy.",
    "....ssssyyyyyyyyyyssss....",
]
HAT_INK = {"a": "#ffe9a8", "Y": "#f4c653", "w": "#dcaa3c", "y": "#c8952e", "s": "#8f6418",
           "R": "#e23b3f", "r": "#a8272c"}
ANSI = ["#1d252f", "#ff5e70", "#3dfc8e", "#ffc24d", "#6aa5ff", "#ff7ac6", "#4fd6ff", "#c9d1d9"]


def pixel_runs(grid: list[str], x0: float, y0: float, p: float, ink: dict) -> str:
    """Pixel art as one rect per horizontal run of a colour (no seams, fewer nodes)."""
    out = []
    for r, row in enumerate(grid):
        c = 0
        while c < len(row):
            ch, start = row[c], c
            while c < len(row) and row[c] == ch:
                c += 1
            if ch in ink:
                out.append(rect(x0 + start * p, y0 + r * p - 0.25, (c - start) * p, p + 0.5, ink[ch]))
    return "".join(out)


def about(data: Profile) -> SVG:
    latest = data.latest
    kind = next((f["kind"][0] for f in cfg.FEATURED if f["repo"] == latest["name"]),
                (latest.get("language") or "code").lower())
    rows = list(cfg.ABOUT) + [
        ("latest", f"{latest['name']} · {kind}"),
        ("github", f"{plural(len(data.repos), 'repo')} · {plural(data.user['followers'], 'follower')}"),
        ("uptime", f"{data.uptime()} on github"),
    ]
    W, lh, fs = 1000, 26, 14.5
    H = 36 + 64 + len(rows) * lh + 74
    svg = SVG(W, H, "neofetch — " + "; ".join(f"{k}: {v}" for k, v in rows))
    win = Window(svg, 0, 0, W, H, "~ — neofetch")

    # info column first, so the logo can be centred against it
    ix, y = 440, 36 + 48
    head, x_end = svg.spans(ix, y, [(cfg.LOGIN.lower(), GREEN), ("@", DIM), ("github", INK["cyan"])], BOLD, 17)
    svg.add(head, line(ix, y + 13, x_end, y + 13, FAINT, attrs=' stroke-dasharray="4 3"'))
    y += 44
    for key, value in rows:
        svg.add(svg.text(ix, y, key, BOLD, fs, GREEN), svg.text(ix + MONO.width("M" * 9, fs), y, value, MONO, fs, FG2))
        y += lh
    bw = 30
    for i, c in enumerate(ANSI):
        svg.add(rect(ix + i * bw, y - 2, bw, 16, c))

    # straw hat (mugiwara = straw hat), gently swaying, with a glint
    p = 10
    hw, hh = len(HAT[0]) * p, len(HAT) * p
    hx, hy = 112, (36 + H) / 2 - hh / 2 - 10
    clip = svg.uid("hat")
    runs = pixel_runs(HAT, hx, hy, p, HAT_INK)
    svg.define(f'<clipPath id="{clip}">{runs}</clipPath>',
               '<linearGradient id="glint" x1="0" y1="0" x2="1" y2="0">'
               '<stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" '
               'stop-opacity=".55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>',
               '<radialGradient id="shadow"><stop offset="0" stop-color="#000" stop-opacity=".55"/>'
               '<stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>')
    ox, oy = hx + hw / 2, hy + hh
    svg.style(f".sway{{transform-origin:{num(ox)}px {num(oy)}px;animation:sway 6s ease-in-out infinite}}"
              "@keyframes sway{0%,100%{transform:rotate(-2.5deg)}50%{transform:rotate(2.5deg)}}"
              ".glint{animation:glint 6s ease-in-out infinite}"
              f"@keyframes glint{{0%,55%{{transform:translateX(0)}}80%,100%{{transform:translateX({hw + 150}px)}}}}")
    cx, cy = num(ox), num(hy + hh / 2)
    svg.add(f'<ellipse cx="{num(ox)}" cy="{num(oy + 16)}" rx="{num(hw * 0.55)}" ry="9" fill="url(#shadow)"/>',
            f'<g class="sway">{runs}<g clip-path="url(#{clip})">'
            f'<g transform="translate({cx} {cy}) skewX(-20) translate(-{cx} -{cy})">'
            f'<rect x="{num(hx - 90)}" y="{num(hy - 20)}" width="60" height="{hh + 40}" fill="url(#glint)" '
            f'class="glint"/></g></g></g>')
    win.close()
    return svg


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' * (n != 1)}"


# ── skills ──────────────────────────────────────────────────────────────────
def skills() -> SVG:
    W, lh = 1000, 38
    H = 36 + 34 + len(cfg.SKILLS) * lh + 38
    svg = SVG(W, H, "Skills and tools — " + "; ".join(f"{k}: {', '.join(v)}" for k, _, v in cfg.SKILLS))
    win = Window(svg, 0, 0, W, H, "/bin/skills_and_tools — loadout.toml")
    gx = 56
    svg.add(line(gx, 37, gx, H - 1, GRID))
    y = 36 + 36
    svg.add(svg.text(gx - 16, y, "1", MONO, 12, FAINT, anchor="end"),
            svg.text(gx + 20, y, "# loadout: tools, languages, frameworks", MONO, 13.5, DIM))
    for n, (key, color, items) in enumerate(cfg.SKILLS, start=2):
        y += lh
        ink = INK[color]
        svg.add(svg.text(gx - 16, y, str(n), MONO, 12, FAINT, anchor="end"))
        label, _ = svg.spans(gx + 20, y, [("[", DIM), (key, ink), ("]", DIM)], MONO, 14)
        svg.add(label)
        x = 236
        for item in items:
            w = MONO.width(item, 13) + 22
            svg.add(rect(x, y - 17, w, 25, ink, rx=7, stroke=ink,
                         attrs=' fill-opacity=".08" stroke-opacity=".38"'),
                    svg.text(x + 11, y, item, MONO, 13, FG2))
            x += w + 10
    win.close()
    return svg


# ── project cards ───────────────────────────────────────────────────────────
def star(cx, cy, r, fill) -> str:
    pts = []
    for i in range(10):
        a = -1.5708 + i * 0.62832
        rr = r if i % 2 == 0 else r * 0.45
        pts.append(f"{num(cx + rr * math.cos(a))},{num(cy + rr * math.sin(a))}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'


def fork(x, y, color) -> str:
    """Branch glyph: two tips joined into one stem."""
    s = f'stroke="{color}" stroke-width="1.5" fill="none" stroke-linecap="round"'
    return (f'<path d="M{x} {y - 4}v2.5q0 3 4 3t4-3V{y - 4}M{x + 4} {y + 1.5}V{y + 5}" {s}/>'
            f'<circle cx="{x}" cy="{y - 5.5}" r="1.6" {s}/><circle cx="{x + 8}" cy="{y - 5.5}" r="1.6" {s}/>'
            f'<circle cx="{x + 4}" cy="{y + 6.6}" r="1.6" {s}/>')


def folder(x, y, color) -> str:
    return (f'<path d="M{x} {y + 3}a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2V{y + 14}a2 2 0 0 1-2 2H{x + 2}'
            f'a2 2 0 0 1-2-2Z" fill="none" stroke="{color}" stroke-width="1.5" stroke-linejoin="round"/>')


def wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}" if cur else word
    return lines + [cur] if cur else lines


def card(item: dict, repo: dict) -> SVG:
    W, H, pad = 500, 200, 24
    name, (kind, tone) = item["repo"], item["kind"]
    ink = INK[tone]
    lang = repo.get("language") or "—"
    svg = SVG(W, H, f"{name} — {item['text']}")
    wash = svg.uid("wash")
    svg.define(f'<radialGradient id="{wash}" cx="1" cy="0" r="1"><stop offset="0" stop-color="{ink}" '
               f'stop-opacity=".13"/><stop offset=".6" stop-color="{ink}" stop-opacity="0"/></radialGradient>')
    svg.add(rect(0, 0, W, H, BG, rx=12), rect(0, 0, W, H, f"url(#{wash})", rx=12), rect(0, 25, 3, 28, ink))

    badge = item["badge"]
    bw = MONO.width(badge, 12) + 22
    svg.add(rect(W - pad - bw, 26, bw, 26, ink, rx=13, stroke=ink,
                 attrs=' fill-opacity=".12" stroke-opacity=".5"'),
            svg.text(W - pad - bw / 2, 43.5, badge, MONO, 12, ink, anchor="middle"))
    room = W - pad - bw - 16 - 50
    size = min(18.0, 18.0 * room / BOLD.width(name, 18))
    svg.add(folder(pad, 31, DIM), svg.text(50, 46, name, BOLD, size, FG),
            svg.text(pad, 77, f"# {kind}", MONO, 12.5, ink))

    for size in (13.5, 13, 12.5, 12):
        lines = wrap(item["text"], int((W - 2 * pad) // MONO.width("M", size)))
        if len(lines) <= 3:
            break
    for i, text in enumerate(lines[:3]):
        svg.add(svg.text(pad, 106 + i * 21, text, MONO, size, FG2))

    yb = 178
    tags = "  ".join(f"#{t}" for t in item.get("tags", []))
    svg.add(circle(pad + 5, yb - 4.5, 5, LANG_COLORS.get(lang, DIM)),
            svg.text(pad + 17, yb, lang, MONO, 12.5, FG2),
            svg.text(pad + 17 + MONO.width(lang, 12.5) + 16, yb, tags, MONO, 12.5, FAINT))
    x = W - pad
    for count, icon in ((repo.get("forks_count", 0), "fork"), (repo.get("stargazers_count", 0), "star")):
        label = str(count)
        x -= MONO.width(label, 12.5)
        svg.add(svg.text(x, yb, label, MONO, 12.5, DIM))
        x -= 20
        svg.add(fork(x + 2, yb - 4.5, DIM) if icon == "fork" else star(x + 6, yb - 4.5, 6.5, DIM))
        x -= 14
    svg.add(rect(.5, .5, W - 1, H - 1, rx=11.5, stroke=EDGE))
    return svg


# ── journey: git log --graph ────────────────────────────────────────────────
def journey(data: Profile) -> SVG:
    def lane_of(lang):
        for i, (_, _, langs) in enumerate(cfg.LANES):
            if langs is None or lang in langs:
                return i
        return len(cfg.LANES) - 1

    commits, runs = [], {}
    for r in data.repos:
        prefix = next((p for p, _ in cfg.CLUSTERS if r["name"].startswith(p)), None)
        if prefix:
            runs.setdefault(prefix, []).append(r)
            continue
        note = cfg.NOTES.get(r["name"]) or re.sub(r"\s*\b42\b\s*$", "", r.get("description") or "")
        if note.strip() == r["name"]:
            note = ""
        commits.append({"name": r["name"], "date": r["created_at"][:10], "lane": lane_of(r.get("language")),
                        "note": note, "repo": r["name"]})
    for prefix, group in runs.items():
        group.sort(key=lambda r: r["name"])
        first, last = group[0]["name"][len(prefix):], group[-1]["name"][len(prefix):]
        name = f"{prefix}{first}..{last}" if len(group) > 1 else group[0]["name"]
        langs = [r.get("language") for r in group]
        commits.append({"name": name, "date": min(r["created_at"][:10] for r in group),
                        "lane": lane_of(max(set(langs), key=langs.count)),
                        "note": dict(cfg.CLUSTERS)[prefix], "repo": None})
    commits.sort(key=lambda c: (c["date"], c["name"].lower()), reverse=True)

    W, rh, top = 1000, 23, 36 + 34
    H = top + len(commits) * rh + 52
    svg = SVG(W, H, "git log: " + "; ".join(f"{c['date']} {c['name']}" for c in commits))
    win = Window(svg, 0, 0, W, H, "~/github — git log --graph --all --oneline")

    def lane_x(i):
        return 40 + i * 22

    def row_y(i):
        return top + i * rh

    head = data.latest["name"]

    # branch lines, newest row to oldest, then the curve back to the parent branch
    for li, (lname, tone, _) in enumerate(cfg.LANES):
        rows = [i for i, c in enumerate(commits) if c["lane"] == li]
        if not rows:
            continue
        x, ink = lane_x(li), INK[tone]
        svg.add(line(x, row_y(rows[0]), x, row_y(rows[-1]), ink, 2, ' stroke-opacity=".55"'))
        below = rows[-1] + 1
        if li and below < len(commits):
            spans = {pj: [i for i, c in enumerate(commits) if c["lane"] == pj] for pj in range(li)}
            parent = next((pj for pj in range(li - 1, -1, -1)
                           if spans[pj] and spans[pj][0] <= below <= spans[pj][-1]), None)
            if parent is not None:
                x0, y0, y1, px = x, row_y(rows[-1]), row_y(below), lane_x(parent)
                svg.add(f'<path d="M{x0} {y0}C{x0} {num(y0 + rh * .7)} {px} {num(y1 - rh * .7)} {px} {y1}" '
                        f'stroke="{ink}" stroke-width="2" stroke-opacity=".55" fill="none"/>')

    tips = {}
    for i, c in enumerate(commits):
        tips.setdefault(c["lane"], i)
    svg.style(".ring{transform-box:fill-box;transform-origin:center;animation:ring 2.4s ease-out infinite}"
              "@keyframes ring{0%{opacity:.9;transform:scale(1)}100%{opacity:0;transform:scale(2.6)}}")
    fs = 13
    for i, c in enumerate(commits):
        x, y, ink = lane_x(c["lane"]), row_y(i), INK[cfg.LANES[c["lane"]][1]]
        is_head = c["repo"] == head
        if is_head:
            svg.add(circle(x, y, 5, ink, ' class="ring"'), circle(x, y, 5, ink))
        else:
            svg.add(circle(x, y, 4.5, BG, f' stroke="{ink}" stroke-width="2"'))
        sha = hashlib.sha1(c["name"].encode()).hexdigest()[:7]
        parts = [(sha, INK["amber"]), ("  ", None), (c["date"], DIM), ("  ", None)]
        if tips[c["lane"]] == i or is_head:
            parts += [("(", INK["amber"])]
            if is_head:
                parts += [("HEAD -> ", INK["cyan"])]
            parts += [(cfg.LANES[c["lane"]][0], ink), (") ", INK["amber"])]
        text, xe = svg.spans(130, y + 4.5, parts, MONO, fs)
        svg.add(text, svg.text(xe, y + 4.5, c["name"], BOLD, fs, FG))
        if c["note"]:
            xn = xe + BOLD.width(c["name"], fs) + 12
            svg.add(svg.text(xn, y + 4.5, f"— {c['note']}", MONO, fs, FG2 if is_head else DIM))
    ye = row_y(len(commits) - 1) + 34
    svg.add(rect(22, ye - 13, MONO.width("(END)", fs) + 8, 18, FG2), svg.text(26, ye, "(END)", MONO, fs, BG))
    win.close()
    return svg


# ── stats: btop-style overview + languages ──────────────────────────────────
def box(svg: SVG, x, y, w, h, title, ink=GREEN):
    svg.add(rect(x, y, w, h, rx=8, stroke=EDGE),
            rect(x + 14, y - 8, MONO.width(title, 12) + 16, 16, BG),
            svg.text(x + 22, y + 4, title, BOLD, 12, ink))


def stats(data: Profile) -> SVG:
    W, H = 1000, 318
    svg = SVG(W, H, f"GitHub stats: {data.total} contributions in the last year")
    win = Window(svg, 0, 0, W, H, f"/proc/stat — synced {data.now:%Y-%m-%d}")
    longest, current = data.streaks
    best = data.best_day
    months: dict[str, int] = {}
    for d in data.days:
        months[d["date"][:7]] = months.get(d["date"][:7], 0) + d["count"]
    busiest = max(months, key=months.get)
    busiest_name = dt.date.fromisoformat(busiest + "-01").strftime("%B").lower()
    tiles = [
        (str(data.total), "contributions", "last 12 months"),
        (str(data.active_days), "active days", f"busiest: {busiest_name}"),
        (f"{longest}d", "longest streak", f"current: {current}d" if current else "next one loading…"),
        (str(best["count"]), "best day", dt.date.fromisoformat(best["date"]).strftime("%b %d, %Y").lower()),
        (str(len(data.repos)), "repositories", plural(len(data.primary_languages), "main language")),
        (str(data.user["followers"]), "followers", plural(data.stars, "star")),
    ]
    ax, ay, aw, ah = 20, 60, 560, 238
    box(svg, ax, ay, aw, ah, "overview")
    cw, chh = (aw - 20) / 3, ah / 2
    for i, (value, label, sub) in enumerate(tiles):
        x, y = ax + 26 + (i % 3) * cw, ay + 22 + (i // 3) * chh
        svg.add(svg.text(x, y + 44, value, PIXEL, 54, GREEN),
                svg.text(x, y + 68, label, BOLD, 12.5, FG2),
                svg.text(x, y + 86, sub, MONO, 11.5, DIM))
        if i % 3:
            svg.add(line(x - 18, y + 8, x - 18, y + 88, GRID))
    svg.add(line(ax + 16, ay + chh + 6, ax + aw - 16, ay + chh + 6, GRID))

    bx, by, bw, bh = 600, 60, 380, 238
    box(svg, bx, by, bw, bh, "languages", INK["cyan"])
    ranked = data.language_shares()
    top = ranked[:6]
    rest = sum(v for _, v in ranked[6:])
    if rest:
        top.append(("other", rest))
    seg, gap, nseg = 9, 2.6, 15
    for i, (lang, share) in enumerate(top):
        y = by + 32 + i * 26
        ink = LANG_COLORS.get(lang, DIM)
        svg.add(circle(bx + 26, y - 4.5, 4.5, ink), svg.text(bx + 38, y, lang.lower(), MONO, 13, FG2))
        lit = max(1, round(share * nseg))
        for s in range(nseg):
            svg.add(rect(bx + 132 + s * (seg + gap), y - 11, seg, 13, ink if s < lit else GRID, rx=1.5))
        svg.add(svg.text(bx + bw - 20, y, f"{share * 100:.1f}%", MONO, 12.5, DIM, anchor="end"))
    svg.add(svg.text(bx + 22, by + bh - 14, "each repository counts once", MONO, 11, FAINT))
    win.close()
    return svg


# ── activity: weekly trace + contribution calendar ──────────────────────────
def activity(data: Profile) -> SVG:
    days = data.days
    first = dt.date.fromisoformat(days[0]["date"])
    offset = (first.weekday() + 1) % 7  # GitHub weeks start on Sunday
    weeks = (offset + len(days) + 6) // 7
    pitch, cell, W = 16, 12, 1000
    grid_w = weeks * pitch - (pitch - cell)
    gx = round((W - grid_w) / 2 + 12)
    chart_top, chart_h = 96, 52
    grid_top = chart_top + chart_h + 40
    H = grid_top + 7 * pitch + 26
    svg = SVG(W, H, f"{data.total} contributions in the last year, {data.active_days} active days")
    win = Window(svg, 0, 0, W, H, "/var/log/activity.log — last 12 months")
    rng = random.Random(len(days))

    head, _ = svg.spans(gx, 74, [(str(data.total), GREEN), (" contributions in the last year", FG2)], BOLD, 14.5)
    svg.add(head)
    lx = gx + grid_w - 5 * 14 - MONO.width("more", 11) - 6
    svg.add(svg.text(lx - 8, 74, "less", MONO, 11, DIM, anchor="end"))
    for i, c in enumerate(LEVELS):
        svg.add(rect(lx + i * 14, 64, 11, 11, c, rx=2))
    svg.add(svg.text(lx + 5 * 14 + 4, 74, "more", MONO, 11, DIM))

    # weekly totals as a trace that shares the calendar's x axis
    totals = [0] * weeks
    for i, d in enumerate(days):
        totals[(offset + i) // 7] += d["count"]
    peak = max(totals) or 1
    pts = [(gx + w * pitch + cell / 2, chart_top + chart_h - totals[w] / peak * (chart_h - 6)) for w in range(weeks)]
    path = "M" + "L".join(f"{num(x)} {num(y)}" for x, y in pts)
    svg.define('<linearGradient id="area" x1="0" y1="0" x2="0" y2="1">'
               f'<stop offset="0" stop-color="{GREEN}" stop-opacity=".28"/>'
               f'<stop offset="1" stop-color="{GREEN}" stop-opacity="0"/></linearGradient>',
               '<linearGradient id="beam" x1="0" y1="0" x2="1" y2="0">'
               f'<stop offset="0" stop-color="{GREEN}" stop-opacity="0"/><stop offset=".5" stop-color="{GREEN}" '
               f'stop-opacity=".16"/><stop offset="1" stop-color="{GREEN}" stop-opacity="0"/></linearGradient>')
    base_y = chart_top + chart_h
    svg.add(line(gx, base_y, gx + grid_w, base_y, GRID),
            f'<path d="{path}L{num(pts[-1][0])} {base_y}L{num(pts[0][0])} {base_y}Z" fill="url(#area)"/>',
            f'<path id="trace" d="{path}" fill="none" stroke="{GREEN}" stroke-width="1.6" stroke-linejoin="round"/>',
            f'<circle r="3.2" fill="{FG}"><animateMotion dur="9s" repeatCount="indefinite"><mpath href="#trace"/>'
            '</animateMotion></circle>')
    pw = max(range(weeks), key=lambda w: totals[w])
    svg.add(svg.text(pts[pw][0], pts[pw][1] - 8, f"peak {peak}/wk", MONO, 10.5, FG2, anchor="middle"))

    # month labels where a month's first full week starts
    seen = set()
    for w in range(weeks):
        i = max(0, w * 7 - offset)
        if i >= len(days):
            break
        d = dt.date.fromisoformat(days[i]["date"])
        key = (d.year, d.month)
        if key not in seen and d.day <= 7 and w < weeks - 1:
            seen.add(key)
            svg.add(svg.text(gx + w * pitch, grid_top - 10, d.strftime("%b").lower(), MONO, 11, DIM))
    for r, label in ((1, "mon"), (3, "wed"), (5, "fri")):
        svg.add(svg.text(gx - 10, grid_top + r * pitch + 10, label, MONO, 10.5, FAINT, anchor="end"))

    svg.style(".drop{animation:drop .5s ease-in both}"
              "@keyframes drop{0%{opacity:0;transform:translateY(-70px)}20%{opacity:.9}100%{opacity:0;transform:none}}"
              ".today{animation:today 1.6s ease-in-out infinite}@keyframes today{50%{stroke-opacity:.15}}"
              ".beam{animation:beam 8s linear infinite}"
              f"@keyframes beam{{0%{{transform:translateX(0);opacity:0}}4%,40%{{opacity:1}}"
              f"45%,100%{{transform:translateX({grid_w + 160}px);opacity:0}}}}")
    svg.define(f'<linearGradient id="rain" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{GREEN}" '
               f'stop-opacity="0"/><stop offset="1" stop-color="{GREEN}" stop-opacity=".8"/></linearGradient>')
    cells, drops = [], []
    for i, d in enumerate(days):
        w, r = divmod(offset + i, 7)
        x, y = gx + w * pitch, grid_top + r * pitch
        lvl = min(max(d["level"], 1 if d["count"] else 0), 4)
        if d["count"]:
            t = 0.35 + w * 0.03 + rng.random() * 0.25
            cells.append(rect(x, y, cell, cell, LEVELS[lvl], rx=2.5, attrs=f' class="t"{delay(t + .45)}'))
            drops.append(rect(x, y - 30, cell, 40, "url(#rain)", rx=2,
                              attrs=f' class="drop" opacity="0"{delay(t)}'))
        else:
            cells.append(rect(x, y, cell, cell, LEVELS[0], rx=2.5))
    tw, tr = divmod(offset + len(days) - 1, 7)
    svg.add("".join(cells), "".join(drops),
            rect(gx + tw * pitch - 2, grid_top + tr * pitch - 2, cell + 4, cell + 4, rx=4, stroke=GREEN,
                 sw=1.5, attrs=' class="today"'))
    beam = rect(gx - 80, chart_top - 10, 60, grid_top + 7 * pitch - chart_top + 14, "url(#beam)",
                attrs=' class="beam" opacity="0"')
    svg.add(f'<g clip-path="url(#{win.clip})">{beam}</g>')
    win.close()
    return svg


# ── footer ──────────────────────────────────────────────────────────────────
def footer() -> SVG:
    W, H = 1000, 176
    svg = SVG(W, H, f"{cfg.MOTTO} {cfg.SIGNOFF}")
    clip = svg.uid("foot")
    svg.define(f'<clipPath id="{clip}">{rect(0, 0, W, H, rx=12)}</clipPath>',
               '<radialGradient id="hush" cx=".5" cy=".5" r=".5">'
               f'<stop offset=".25" stop-color="{BG}" stop-opacity=".92"/>'
               f'<stop offset="1" stop-color="{BG}" stop-opacity="0"/></radialGradient>',
               '<filter id="fglow" x="-10%" y="-60%" width="120%" height="220%">'
               '<feGaussianBlur stdDeviation="5" result="b"/>'
               '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>')
    svg.style(".rain{animation:fall linear infinite}"
              f"@keyframes fall{{from{{transform:translateY(-150px)}}to{{transform:translateY({H + 20}px)}}}}")
    rng = random.Random(1337)
    rain = []
    for i in range(40):
        glyphs = "".join(rng.choice("0123456789abcdef") for _ in range(8))
        dur = 7 + rng.random() * 7
        col = svg.column(12 + i * 24.6, 0, glyphs, MONO, 12, 16)
        rain.append(f'<g class="rain" fill="{GREEN}" opacity="{num(0.10 + rng.random() * 0.14)}" '
                    f'style="animation-duration:{num(dur)}s;animation-delay:-{num(rng.random() * dur)}s">{col}</g>')
    svg.add(rect(0, 0, W, H, BG, rx=12),
            f'<g clip-path="url(#{clip})">{"".join(rain)}'
            f'<ellipse cx="{W / 2}" cy="{H / 2}" rx="430" ry="70" fill="url(#hush)"/></g>',
            f'<g filter="url(#fglow)">{svg.text(W / 2, 92, cfg.MOTTO, PIXEL, 34, GREEN, anchor="middle")}</g>')
    sw = MONO.width(cfg.SIGNOFF, 12.5)
    svg.add(svg.text(W / 2 - 6, 126, cfg.SIGNOFF, MONO, 12.5, DIM, anchor="middle"),
            rect(W / 2 + sw / 2 + 2, 115, 8, 14, GREEN, attrs=' class="blink"'),
            rect(.5, .5, W - 1, H - 1, rx=11.5, stroke=EDGE))
    return svg


# ── data ────────────────────────────────────────────────────────────────────
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
FRESH = 6 * 3600  # seconds a cached response stays usable without --offline
BUILD_FILES = {"Makefile", "Dockerfile", "CMake", "Batchfile", "Procfile", "Nix"}


class Source:
    """GitHub reads with an on-disk cache, so an interrupted local run can resume."""

    def __init__(self, offline: bool):
        self.offline = offline
        CACHE.mkdir(exist_ok=True)

    def get(self, key: str, fetch):
        path = CACHE / f"{key}.json"
        fresh = path.exists() and (dt.datetime.now().timestamp() - path.stat().st_mtime) < FRESH
        if self.offline or (fresh and not TOKEN):
            if not path.exists():
                raise SystemExit(f"no cached data for {key!r}: run once without --offline")
            return json.loads(path.read_text(encoding="utf-8"))
        try:
            value = fetch()
        except (urllib.error.URLError, RuntimeError) as err:
            if not path.exists():
                raise
            print(f"  ! {key}: {err} — using cached copy", file=sys.stderr)
            return json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(value), encoding="utf-8")
        return value


def http(url: str, body: bytes | None = None, accept="application/vnd.github+json", auth=True) -> bytes:
    headers = {"Accept": accept, "User-Agent": "profile-readme-builder"}
    if TOKEN and auth:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read()


def api(path: str):
    return json.loads(http(API + path))


def calendar_graphql() -> list[dict]:
    query = ("query($login:String!){user(login:$login){contributionsCollection{contributionCalendar"
             "{weeks{contributionDays{date contributionCount contributionLevel}}}}}}")
    body = json.dumps({"query": query, "variables": {"login": cfg.LOGIN}}).encode()
    res = json.loads(http(API + "/graphql", body))
    if res.get("errors"):
        raise RuntimeError(res["errors"][0].get("message", "graphql error"))
    level = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
    weeks = res["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return [{"date": d["date"], "count": d["contributionCount"], "level": level.get(d["contributionLevel"], 0)}
            for w in weeks for d in w["contributionDays"]]


def parse_calendar_html(page: str) -> list[dict]:
    """The public contributions fragment: one <td data-date data-level> per day,
    with the count in a <tool-tip for="cell id">."""
    tips = dict(re.findall(r'<tool-tip\b[^>]*\bfor="([^"]+)"[^>]*>([^<]*)</tool-tip>', page))
    days = []
    for attrs in re.findall(r"<td\b([^>]*\bdata-date=[^>]*)>", page):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        m = re.match(r"\s*(\d[\d,]*) contribution", tips.get(a.get("id", ""), ""))
        days.append({"date": a["data-date"], "count": int(m.group(1).replace(",", "")) if m else 0,
                     "level": int(a.get("data-level", 0))})
    if len(days) < 300:
        raise RuntimeError(f"contribution page format changed ({len(days)} days parsed)")
    return sorted(days, key=lambda d: d["date"])


def calendar_html() -> list[dict]:
    url = f"https://github.com/users/{cfg.LOGIN}/contributions"
    return parse_calendar_html(http(url, accept="text/html", auth=False).decode("utf-8"))


def calendar() -> list[dict]:
    if TOKEN:
        try:
            return calendar_graphql()
        except (urllib.error.URLError, RuntimeError, KeyError, TypeError, ValueError) as err:
            print(f"  ! graphql calendar failed ({err}); reading the public page", file=sys.stderr)
    return calendar_html()


class Profile:
    """Everything the images need, fetched once."""

    def __init__(self, offline: bool):
        src = Source(offline)
        self.now = dt.datetime.now(dt.timezone.utc)
        self.user = src.get("user", lambda: api(f"/users/{cfg.LOGIN}"))

        def all_repos():
            out, page = [], 1
            while True:
                batch = api(f"/users/{cfg.LOGIN}/repos?per_page=100&type=owner&sort=pushed&page={page}")
                out += batch
                if len(batch) < 100:
                    return out
                page += 1

        self.repos = [r for r in src.get("repos", all_repos)
                      if not r["fork"] and r["name"] not in cfg.IGNORE_REPOS]
        self.by_name = {r["name"]: r for r in self.repos}
        for r in self.repos:
            r["languages"] = src.get(f"lang-{r['name']}",
                                     lambda r=r: api(f"/repos/{cfg.LOGIN}/{r['name']}/languages"))
        self.days = src.get("calendar", calendar)

    def language_shares(self) -> list[tuple[str, float]]:
        """Each repository counts once, split by its own language bytes, so a repo that
        vendors a large third-party codebase cannot drown out everything else."""
        shares: dict[str, float] = {}
        for r in self.repos:
            langs = {k: v for k, v in r["languages"].items() if k not in BUILD_FILES}
            size = sum(langs.values())
            for lang, v in langs.items():
                shares[lang] = shares.get(lang, 0) + v / size
        total = sum(shares.values()) or 1
        return sorted(((k, v / total) for k, v in shares.items()), key=lambda kv: -kv[1])

    @property
    def primary_languages(self) -> set[str]:
        return {r["language"] for r in self.repos if r.get("language")}

    # derived numbers ---------------------------------------------------------
    @property
    def total(self) -> int:
        return sum(d["count"] for d in self.days)

    @property
    def active_days(self) -> int:
        return sum(1 for d in self.days if d["count"])

    @property
    def best_day(self) -> dict:
        return max(self.days, key=lambda d: (d["count"], d["date"]))

    @property
    def streaks(self) -> tuple[int, int]:
        """(longest, current). Today may still be empty without breaking a streak."""
        longest = run = 0
        for d in self.days:
            run = run + 1 if d["count"] else 0
            longest = max(longest, run)
        tail = self.days[:-1] if self.days and not self.days[-1]["count"] else self.days
        current = 0
        for d in reversed(tail):
            if not d["count"]:
                break
            current += 1
        return longest, current

    @property
    def stars(self) -> int:
        return sum(r["stargazers_count"] for r in self.repos)

    @property
    def latest(self) -> dict:
        return max(self.repos, key=lambda r: r["pushed_at"])

    def uptime(self) -> str:
        start = dt.datetime.fromisoformat(self.user["created_at"].replace("Z", "+00:00"))
        months = (self.now.year - start.year) * 12 + self.now.month - start.month
        months -= self.now.day < start.day
        y, m = divmod(max(months, 0), 12)
        parts = [f"{y} year{'s' * (y != 1)}"] * bool(y) + [f"{m} month{'s' * (m != 1)}"] * bool(m)
        return ", ".join(parts) or "fresh"


# ── main ────────────────────────────────────────────────────────────────────
def static_assets():
    yield "hero", hero()
    for n, (name, cwd, cmd, label) in enumerate(cfg.SECTIONS, start=1):
        for theme in THEMES:
            yield f"h-{name}-{theme}", header(n, cwd, cmd, label, theme)
    yield "skills", skills()
    yield "footer", footer()


def live_assets(data: Profile):
    yield "about", about(data)
    for item in cfg.FEATURED:
        yield f"card-{slug(item['repo'])}", card(item, data.by_name.get(item["repo"], {}))
    yield "journey", journey(data)
    yield "stats", stats(data)
    yield "activity", activity(data)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="use cached API data only")
    ap.add_argument("--only", help="comma-separated asset names or prefixes (hero, h, card, stats, ...)")
    args = ap.parse_args()
    wanted = set(args.only.split(",")) if args.only else None

    def pick(name):
        return wanted is None or any(name == w or name.startswith(w + "-") for w in wanted)

    ASSETS.mkdir(exist_ok=True)
    written = set()
    for name, svg in static_assets():
        if pick(name):
            written.add(write(name, svg))
    live = {"about", "card", "journey", "stats", "activity"}
    if wanted is None or any(w.split("-")[0] in live for w in wanted):
        data = Profile(args.offline)
        for name, svg in live_assets(data):
            if pick(name):
                written.add(write(name, svg))
    if wanted is None:  # drop cards and headers that content.py no longer lists
        for old in [*ASSETS.glob("card-*.svg"), *ASSETS.glob("h-*.svg")]:
            if old.name not in written:
                old.unlink()
                print(f"  - removed {old.name}")
        sync_readme()
    return 0


def sync_readme() -> None:
    """Rewrite the README blocks between <!-- x:start --> and <!-- x:end --> from content.py."""
    path = ROOT / "README.md"
    text = original = path.read_text(encoding="utf-8")
    alt = "Skills and tools. " + " ".join(f"{k.replace('_', ' ')}: {', '.join(v)}." for k, _, v in cfg.SKILLS)
    cards = "\n".join(
        f'  <a href="https://github.com/{cfg.LOGIN}/{f["repo"]}"><img src="assets/card-{slug(f["repo"])}.svg" '
        f'width="49%" alt="{esc(f["repo"] + ": " + f["text"])}" /></a>' for f in cfg.FEATURED)
    blocks = {
        "skills": f'<img src="assets/skills.svg" width="100%" alt="{esc(alt)}" />',
        "cards": f'<p align="center">\n{cards}\n</p>',
    }
    for key, body in blocks.items():
        text = re.sub(rf"(<!-- {key}:start -->\n).*?(<!-- {key}:end -->)",
                      lambda m: f"{m.group(1)}{body}\n{m.group(2)}", text, flags=re.S)
    if text != original:
        path.write_text(text, encoding="utf-8")
        print("  README.md blocks updated")


def write(name: str, svg: SVG) -> str:
    out = svg.render()
    path = ASSETS / f"{name}.svg"
    if not path.exists() or path.read_text(encoding="utf-8") != out:
        path.write_text(out, encoding="utf-8")
    print(f"  {path.name:<34} {len(out) / 1024:6.1f} KB")
    return path.name


if __name__ == "__main__":
    sys.exit(main())
