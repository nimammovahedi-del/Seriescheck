"""Draw Seriescheck's isometric line illustrations as SVG files in site/img/.

Run: python3 tools/illustrations.py

Style: square-cornered isometric objects, 1.3px black outlines, fills in
white, electric blue, light gray and black. Each scene is built from boxes,
sheets and discs so the set looks like one family.
"""
from __future__ import annotations

import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "img"
C30, S30 = math.cos(math.pi / 6), math.sin(math.pi / 6)
BLUE, WHITE, BLACK, GRAY, LIGHT, PAPER = "#1e6ef3", "#ffffff", "#000000", "#6a7681", "#d9d9d4", "#efefeb"
STROKE = 'stroke="#000" stroke-width="1.3" stroke-linejoin="round"'


class Scene:
    def __init__(self, scale=22, cx=300, cy=170, w=600, h=480):
        self.s, self.cx, self.cy, self.w, self.h = scale, cx, cy, w, h
        self.items: list[tuple[float, str]] = []

    def p(self, x, y, z=0.0):
        return (self.cx + (x - y) * C30 * self.s, self.cy + (x + y) * S30 * self.s - z * self.s)

    def poly(self, pts, fill, extra=""):
        d = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        return f'<polygon points="{d}" fill="{fill}" {STROKE} {extra}/>'

    def add(self, depth, svg):
        self.items.append((depth, svg))

    def box(self, x, y, z, w, d, h, top=WHITE, left=LIGHT, right=GRAY, depth=None, extra=""):
        P = self.p
        parts = [
            self.poly([P(x, y + d, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x, y + d, z + h)], left),
            self.poly([P(x + w, y, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x + w, y, z + h)], right),
            self.poly([P(x, y, z + h), P(x + w, y, z + h), P(x + w, y + d, z + h), P(x, y + d, z + h)], top),
            extra,
        ]
        self.add(depth if depth is not None else x + y + z * 0.01, "".join(parts))

    def sheet(self, x, y, z, w=6, d=8, top=WHITE, edge=LIGHT, lines=5, line_color="#9aa3ab", depth=None, accent=None):
        P = self.p
        t = 0.18
        extra = []
        for i in range(lines):
            yy = y + 1.4 + i * (d - 2.4) / max(lines - 1, 1)
            x2 = x + w - 1 - (1.6 if i % 3 == 2 else 0)
            a, b = P(x + 1, yy, z + t), P(x2, yy, z + t)
            extra.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="{line_color}" stroke-width="1.4"/>')
        if accent:
            a, b = P(x + 1, y + 0.6, z + t), P(x + 3.2, y + 0.6, z + t)
            extra.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="{accent}" stroke-width="4"/>')
        self.box(x, y, z, w, d, t, top=top, left=edge, right=edge, depth=depth, extra="".join(extra))

    def disc(self, x, y, z, r, h, top=BLUE, side=BLACK, depth=None, mark=None):
        cx, cy = self.p(x, y, z + h)
        bx, by = self.p(x, y, z)
        rx, ry = r * self.s * 1.2247, r * self.s * 0.7071
        body = (f'<path d="M{bx - rx:.1f},{by:.1f} A{rx:.1f},{ry:.1f} 0 0 0 {bx + rx:.1f},{by:.1f} '
                f'L{cx + rx:.1f},{cy:.1f} L{cx - rx:.1f},{cy:.1f} Z" fill="{side}" {STROKE}/>')
        cap = f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{top}" {STROKE}/>'
        m = ""
        if mark == "check":
            m = (f'<path d="M{cx - rx * .35:.1f},{cy:.1f} l{rx * .22:.1f},{ry * .35:.1f} l{rx * .45:.1f},{-ry * .6:.1f}" '
                 f'fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="square"/>')
        elif mark == "dot":
            m = f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx * .3:.1f}" ry="{ry * .3:.1f}" fill="#fff" {STROKE}/>'
        self.add(depth if depth is not None else x + y + z * 0.01, body + cap + m)

    def line(self, a, b, color=BLACK, width=1.3, dash="", depth=-100):
        (x1, y1), (x2, y2) = self.p(*a), self.p(*b)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(depth, f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" stroke-width="{width}"{da}/>')

    def path(self, pts3, color=BLUE, width=2, dash="", depth=100):
        pts = [self.p(*q) for q in pts3]
        d = "M" + " L".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(depth, f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{da}/>')

    def svg(self, title):
        body = "".join(s for _, s in sorted(self.items, key=lambda t: t[0]))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{title}">'
                f'<title>{title}</title>{body}</svg>')


def gather():
    s = Scene(cx=300, cy=120)
    s.box(-1, -1, -1.2, 10, 12, 1.2, top=BLUE, left=BLUE, right="#174fae", depth=-50)
    for i in range(7):
        acc = BLUE if i == 6 else None
        s.sheet(1 + (i % 2) * 0.3, 1 - (i % 3) * 0.25, i * 0.55, top=WHITE if i < 6 else WHITE, accent=acc, depth=i)
    return s.svg("A stack of Form D filings")


def group():
    s = Scene(cx=300, cy=150, scale=19)
    s.box(-2, -2, -1, 18, 18, 1, top=WHITE, left=LIGHT, right=GRAY, depth=-50)
    spots = [(0, 0), (9, 0), (0, 9), (9, 9)]
    for i, (x, y) in enumerate(spots):
        s.sheet(x, y, 0, w=5, d=5.5, lines=3, depth=x + y, accent=BLUE if i == 3 else None)
        s.path([(x + 2.5, y + 2.7, 0.3), (x + 2.5, y + 2.7, 5.4), (7.5, 7.5, 5.4)], color=BLUE, width=1.6, dash="4 4", depth=200 + i)
    s.disc(7.5, 7.5, 5.4, 1.5, 1.2, top=BLUE, side=BLACK, depth=300, mark="dot")
    return s.svg("Filings that name the same person, grouped together")


def match():
    s = Scene(cx=235, cy=170, scale=21)
    for i in range(4):
        s.sheet(0, 4, i * 0.55, w=5, d=6.5, lines=4, depth=i, accent=BLUE if i == 3 else None)
    s.box(9, -3, 0, 5, 5, 3.2, top=BLACK, left=BLACK, right="#1b1d1f", depth=20)
    s.disc(11.5, -0.5, 3.2, 1.3, 0.35, top=WHITE, side=BLACK, depth=21)
    arc = [(2.5, 7, 2.4)] + [(2.5 + t * 9, 7 - t * 7.5, 2.4 + 5 * math.sin(math.pi * t)) for t in [i / 12 for i in range(1, 12)]] + [(11.5, -0.5, 3.6)]
    s.path(arc, color=BLUE, width=2.2, dash="6 5", depth=400)
    s.disc(7, 3.2, 6.2, 0.9, 0.5, top=BLUE, side=BLACK, depth=401, mark="check")
    return s.svg("A filing linked to an SEC record")


def review():
    s = Scene(cx=290, cy=120, scale=21)
    s.sheet(0, 0, 0, w=10, d=12, lines=8, depth=0)
    s.box(2, 3, 0.2, 4, 2.6, 0.12, top=BLUE, left=BLUE, right=BLUE, depth=1)
    s.disc(12.5, 1, 0, 1.6, 0.6, top=BLUE, side=BLACK, depth=10, mark="check")
    s.disc(12.5, 6, 0, 1.6, 0.6, top=WHITE, side=BLACK, depth=11, mark=None)
    cx, cy = s.p(12.5, 6, 0.6)
    s.add(12, f'<path d="M{cx - 9:.1f},{cy:.1f} l6,5 l12,-9" fill="none" stroke="{BLUE}" stroke-width="2.6"/>')
    # magnifier ring floating over the sheet
    mx, my = s.p(5, 6, 4.5)
    s.add(500, f'<ellipse cx="{mx:.1f}" cy="{my:.1f}" rx="58" ry="34" fill="rgba(30,110,243,.08)" stroke="#000" stroke-width="5"/>'
               f'<ellipse cx="{mx:.1f}" cy="{my:.1f}" rx="58" ry="34" fill="none" stroke="{BLUE}" stroke-width="2"/>'
               f'<line x1="{mx + 50:.1f}" y1="{my + 18:.1f}" x2="{mx + 92:.1f}" y2="{my + 42:.1f}" stroke="#000" stroke-width="7" stroke-linecap="square"/>')
    return s.svg("Two separate checks of each match")


def publish():
    s = Scene(cx=290, cy=245, scale=19)
    s.box(-1, -1, -0.8, 16, 14, 0.8, top=PAPER, left=LIGHT, right=GRAY, depth=-50)
    # a standing page: thin box rising in z
    s.box(2, 4, 0, 10, 0.3, 11, top=WHITE, left=WHITE, right=LIGHT, depth=5)
    P = s.p
    a, b, c, d = P(2.3, 4.3, 10), P(11.7, 4.3, 10), P(11.7, 4.3, 8.8), P(2.3, 4.3, 8.8)
    s.add(6, f'<polygon points="{a[0]:.1f},{a[1]:.1f} {b[0]:.1f},{b[1]:.1f} {c[0]:.1f},{c[1]:.1f} {d[0]:.1f},{d[1]:.1f}" fill="{BLUE}"/>')
    for k, zz in enumerate([7.4, 6.4, 5.4, 4.4]):
        e, f = P(2.8, 4.3, zz), P(11.2 - (k % 2) * 3, 4.3, zz)
        s.add(7, f'<line x1="{e[0]:.1f}" y1="{e[1]:.1f}" x2="{f[0]:.1f}" y2="{f[1]:.1f}" stroke="#9aa3ab" stroke-width="2"/>')
    for k, hh in enumerate([1.2, 2.2, 1.6, 2.8, 2]):
        x0 = 3 + k * 1.6
        q = [P(x0, 4.3, 1), P(x0 + 1, 4.3, 1), P(x0 + 1, 4.3, 1 + hh), P(x0, 4.3, 1 + hh)]
        s.add(8, f'<polygon points="{" ".join(f"{u:.1f},{v:.1f}" for u, v in q)}" fill="{BLUE if k == 3 else BLACK}"/>')
    s.disc(13, 9, 0, 1.2, 1.6, top=BLUE, side=BLACK, depth=30, mark="check")
    return s.svg("A public page for each person")


def person_card():
    s = Scene(cx=150, cy=80, scale=12, w=300, h=230)
    s.box(0, 0, -0.6, 12, 12, 0.6, top=PAPER, left=LIGHT, right=GRAY, depth=-10)
    s.disc(6, 6, 0, 2.2, 1.2, top=BLUE, side=BLACK, depth=10, mark="dot")
    for i, (x, y) in enumerate([(1.5, 1.5), (10.5, 1.5), (1.5, 10.5), (10.5, 10.5)]):
        s.box(x - 1, y - 1, 0, 2, 2, 1.4, top=WHITE if i else BLUE, left=LIGHT, right=GRAY, depth=x + y)
        s.path([(x, y, 0.2), (6, 6, 0.2)], color=BLACK, width=1, depth=-5)
    return s.svg("A person and the companies they raised for")


def record_card():
    s = Scene(cx=150, cy=70, scale=12, w=300, h=230)
    for i in range(5):
        s.sheet(2 + i * 0.25, 2 - i * 0.2, i * 0.5, w=7, d=9, lines=4, depth=i, accent=BLUE if i == 4 else None)
    s.disc(11, 9, 0, 1.6, 2.4, top=WHITE, side=BLACK, depth=20)
    s.disc(11, 9, 2.4, 1.6, 0.6, top=BLUE, side=BLACK, depth=21, mark="check")
    return s.svg("Public records with sources")


def mark():
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 26 20" aria-hidden="true">'
            '<rect x="0" y="0" width="18" height="5" fill="#1e6ef3"/>'
            '<rect x="4" y="7.5" width="18" height="5" fill="#1e6ef3"/>'
            '<rect x="8" y="15" width="18" height="5" fill="#fff"/></svg>')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in [("gather", gather), ("group", group), ("match", match), ("review", review),
                     ("publish", publish), ("person", person_card), ("record", record_card), ("mark", mark)]:
        (OUT / f"{name}.svg").write_text(fn())
    print("wrote", sorted(p.name for p in OUT.glob("*.svg")))


if __name__ == "__main__":
    main()
