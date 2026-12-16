#!/usr/bin/env python3
"""Draw docs/architecture.svg.

The diagram is code so that a change to the system and a change to its picture
can be reviewed in the same pull request. Solid boxes run today on simulated
input. Dashed boxes are designed and not yet built. Keep that distinction true.

    python tools/build_architecture.py
"""

import os
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1240, 760
INK, SOFT = "#13231f", "#4b5c57"
FONT = "'Atkinson Hyperlegible', system-ui, -apple-system, 'Segoe UI', sans-serif"
out = []


def text(x, y, s, size=13, weight=400, fill=INK, anchor="start"):
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
               f'fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>')


def zone(x, y, w, h, title, fill):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}"/>')
    text(x + 20, y + 30, title, 16, 700)


def box(x, y, w, h, title, lines=(), built=True):
    dash = "" if built else ' stroke-dasharray="6 5"'
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#fff" '
               f'stroke="{INK}" stroke-width="1.6"{dash}/>')
    text(x + 14, y + 25, title, 14.5, 700)
    for i, line in enumerate(lines):
        text(x + 14, y + 45 + i * 18, line, 13, fill=SOFT)


def arrow(points, colour=INK):
    pts = " ".join(f"{a},{b}" for a, b in points)
    marker = {"#1f6fb5": "aw", "#b5472b": "al"}.get(colour, "ai")
    out.append(f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="2" '
               f'stroke-linejoin="round" marker-end="url(#{marker})"/>')


WATER, ALERT = "#1f6fb5", "#b5472b"

zone(20, 20, 810, 410, "At the pond, with no network needed", "#dcebe4")
zone(860, 20, 360, 410, "With the farmer", "#fae3d8")
zone(20, 510, 600, 190, "Project server", "#ecece6")
zone(650, 510, 570, 190, "Veterinary laboratory", "#dfeaf5")

# Pond
box(40, 70, 160, 76, "Hydrophone", ["one minute of sound,", "four times a day"], built=False)
box(250, 70, 160, 76, "Sound features", ["nine numbers a", "person can check"])
box(460, 70, 160, 76, "Compare", ["with this pond, at", "this time of day"])
box(40, 210, 160, 76, "Memory card", ["raw sound stays", "here by default"], built=False)
box(460, 210, 160, 76, "Pond baseline", ["median of its own", "recent normal"])
box(40, 330, 160, 76, "Water probes", ["oxygen, pH, ammonia,", "temperature"], built=False)
box(250, 330, 160, 76, "Water check", ["can the water explain", "a quiet pond?"])

box(680, 70, 130, 336, "Decision")
for i, (a, b, c) in enumerate([
    ("Bad water", "aerate now", WATER),
    ("No reading", "test water first", SOFT),
    ("Unexplained", "go and look", "#b8601b"),
    ("Lasting days", "take samples", ALERT),
]):
    text(694, 132 + i * 68, a, 13, 700, c)
    text(694, 151 + i * 68, b, 13, fill=SOFT)

arrow([(200, 108), (246, 108)])
arrow([(410, 108), (456, 108)])
arrow([(620, 108), (676, 108)])
arrow([(120, 146), (120, 206)])
arrow([(540, 210), (540, 150)])
arrow([(680, 248), (624, 248)])
text(650, 240, "if normal", 12, fill=SOFT, anchor="middle")
arrow([(200, 368), (246, 368)], WATER)
arrow([(410, 368), (676, 368)], WATER)
text(543, 360, "always read first", 13, 700, WATER, "middle")

# Farmer
box(880, 70, 320, 112, "Any phone, by SMS",
    ["English, Nigerian Pidgin or Yoruba, over 2G.", "Each message says what to do, what not to",
     "do yet, and asks one question back."], built=False)
box(880, 330, 320, 76, "The farmer acts", ["aerates, inspects, or sends samples,", "and holds antibiotics until there is a result"], built=False)
arrow([(810, 108), (876, 108)], ALERT)
text(843, 99, "alert", 13, 700, ALERT, "middle")
arrow([(980, 182), (980, 326)])
text(992, 258, "what to do in the next hour", 13, fill=SOFT)

# Server
box(40, 560, 280, 94, "Season record", ["features, water, alerts and replies", "never raw sound"])
box(360, 560, 240, 94, "Dashboard", ["what each pond is doing,", "and exactly what was sent"])
arrow([(320, 607), (356, 607)])
arrow([(745, 406), (745, 452), (180, 452), (180, 556)])
text(420, 445, "features and alerts", 13, fill=SOFT, anchor="middle")
arrow([(880, 160), (845, 160), (845, 486), (270, 486), (270, 556)], ALERT)
text(532, 479, "farmer's reply, 1 or 2, kept as a label", 13, 700, ALERT, "middle")

# Lab
box(670, 560, 320, 94, "Targeted qPCR", ["Is a known pathogen present, and how much?", "Panel still to be fixed from local cases"], built=False)
box(1020, 560, 180, 94, "Nanopore", ["monthly, whether or", "not there is an alert"], built=False)
arrow([(905, 406), (905, 556)])
text(915, 480, "samples", 13, fill=SOFT)
arrow([(980, 560), (980, 410)])
text(990, 480, "answer within 72 hours (target)", 13, fill=SOFT)
arrow([(1110, 654), (1110, 680), (110, 680), (110, 658)])
text(640, 674, "ground truth that scores every alert", 13, fill=SOFT, anchor="middle")

# Key
out.append(f'<line x1="24" y1="732" x2="64" y2="732" stroke="{INK}" stroke-width="2"/>')
text(74, 737, "Solid outline: software that runs today, on simulated input", 13.5)
out.append(f'<line x1="470" y1="732" x2="510" y2="732" stroke="{INK}" stroke-width="2" stroke-dasharray="6 5"/>')
text(520, 737, "Dashed outline: designed, not yet built or connected", 13.5)

markers = "".join(
    f'<marker id="{i}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" '
    f'orient="auto"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
    for i, c in (("ai", INK), ("aw", WATER), ("al", ALERT)))
label = ("PondSentinel architecture: sound and water are read at the pond, water is checked first, "
         "the farmer gets an SMS and replies, and a laboratory confirms the cause.")
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
       f'aria-label="{label}" font-family="{escape(FONT)}"><title>PondSentinel architecture</title>'
       f'<defs>{markers}</defs><rect width="{W}" height="{H}" fill="#fff"/>\n' + "\n".join(out) + "\n</svg>\n")

path = os.path.join(ROOT, "docs", "architecture.svg")
with open(path, "w", encoding="utf-8") as f:
    f.write(svg)
print(f"wrote {path}")
