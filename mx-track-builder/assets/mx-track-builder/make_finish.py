"""Draws the finish arch for supercross tracks without their stadium: finish.jm and finish.png beside this file.

Two towers 40 ft apart and a beam 25 ft up. Like the stadium's hanging sign, its middle is 33 ft to the side of where it
is placed: the game tips a prop with the ground under that spot, so the spot has to be on flat floor beside the jump."""
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
W, H, MID, REACH = 2048, 1024, -33.0, 20.0
BLACK, GREY, WHITE, ORANGE, LAMP = (20, 20, 24), (58, 58, 64), (236, 236, 232), (240, 112, 24), (255, 244, 214)
BEAM, TOWER = (0, 0, 2048, 372), (0, 392, 1664, 600)             # where each picture is on the sheet, px
SWATCH = {c: (64 + 128 * k, 700) for k, c in enumerate((BLACK, GREY, WHITE, ORANGE, LAMP))}


def checks(d, box, size, edge):
    """A chequered corner that thins out along a slanted edge; `edge` says how far it runs on each row."""
    x0, y0, x1, y1 = box
    for r, y in enumerate(range(y0, y1, size)):
        for c, x in enumerate(range(x0, x1, size)):
            if (r + c) % 2 == 0 and edge(x + size / 2, y + size / 2):
                d.rectangle((x, y, min(x + size, x1) - 1, min(y + size, y1) - 1), fill=WHITE)


def sheet():
    im = Image.new("RGB", (W, H), BLACK)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = BEAM
    checks(d, (0, 0, 520, y1), 62, lambda x, y: x < 440 - y * .55)
    checks(d, (W - 520 + 24, 0, W, y1), 62, lambda x, y: W - x < 235 + y * .55)
    word = Image.new("L", (1500, 420), 0)
    font = ImageFont.truetype("ariblk.ttf", 268)
    ImageDraw.Draw(word).text((750, 200), "FINISH", 255, font=font, anchor="mm")
    word = word.transform(word.size, Image.AFFINE, (1, .22, -46, 0, 1, 0), Image.BICUBIC)
    im.paste(WHITE, (W // 2 - 750, y1 // 2 - 212), word)
    d.rectangle((0, y1 - 22, W, y1 - 1), fill=ORANGE)
    d.rectangle((0, 0, W, 9), fill=ORANGE)
    x0, y0, x1, y1 = TOWER                                         # lies on its side: its foot is on the left
    checks(d, (x0, y0, x0 + 560, y1), 52, lambda x, y: True)
    checks(d, (x1 - 208, y0, x1, y1), 52, lambda x, y: True)
    d.rectangle((x0 + 560, y0, x0 + 575, y1), fill=ORANGE)
    d.rectangle((x1 - 224, y0, x1 - 209, y1), fill=ORANGE)
    for c, (x, y) in SWATCH.items():
        d.rectangle((x - 64, y - 64, x + 63, y + 63), fill=c)
    return im


class Model:
    def __init__(self):
        self.v, self.f = [], []

    def face(self, pts, uv, up=False):
        """A flat face, corners counter-clockwise from outside. `up` lights it as level ground, the same from any side."""
        p = np.array(pts, float)
        n = np.array((0, 1.0, 0)) if up else np.cross(p[1] - p[0], p[2] - p[0])
        n, i = n / np.linalg.norm(n), len(self.v)
        self.v += [(*a, *n, b[0] / W, 1 - b[1] / H) for a, b in zip(p, uv)]
        self.f += [(i, i + 1, i + 2), (i, i + 2, i + 3)]

    def box(self, lo, hi, sides=None, colour=BLACK, up=False):
        """`sides`: the part of the sheet its four sides carry, with its top edge along the box's top."""
        c = lambda i, j, k: ((lo[0], hi[0])[i], (lo[1], hi[1])[j], (lo[2], hi[2])[k])
        plain = [SWATCH[colour]] * 4
        for n, q in enumerate(((c(0, 0, 1), c(1, 0, 1), c(1, 1, 1), c(0, 1, 1)), (c(1, 0, 0), c(0, 0, 0), c(0, 1, 0), c(1, 1, 0)),
                               (c(1, 0, 1), c(1, 0, 0), c(1, 1, 0), c(1, 1, 1)), (c(0, 0, 0), c(0, 0, 1), c(0, 1, 1), c(0, 1, 0)))):
            self.face(q, sides(n) if sides and sides(n) else plain, up)
        self.face((c(0, 1, 1), c(1, 1, 1), c(1, 1, 0), c(0, 1, 0)), plain)
        self.face((c(0, 0, 0), c(1, 0, 0), c(1, 0, 1), c(0, 0, 1)), plain)

    def save(self, path):
        with open(path, "w", newline="\n") as h:
            h.write(f"JM1\n0.000000 0.000000 0.000000 0.000000 0.000000\n{len(self.v)} {len(self.f)}\n")
            h.writelines(" ".join(f"{q:.6f}" for q in r) + "\n" for r in self.v)
            h.writelines(f"{k}\n" for t in self.f for k in t)


def arch():
    m = Model()
    x0, y0, x1, y1 = TOWER
    wrap = lambda n: [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
    for s in (-1, 1):
        x = MID + s * REACH
        m.box((x - 2.6, -2.5, -2.6), (x + 2.6, .9, 2.6), colour=GREY)                     # the block it is bolted to
        m.box((x - 1.6, .9, -1.6), (x + 1.6, 26, 1.6), wrap)
        for z in (-1.0, 1.0):
            m.box((x - .45, 33.6, z - .35), (x + .45, 34.3, z + .35), colour=LAMP, up=True)
    x0, y0, x1, y1 = BEAM
    long = [(x0, y1), (x1, y1), (x1, y0), (x0, y0)]
    a, b = MID - REACH - 2, MID + REACH + 2
    m.box((a, 25.6, -1.9), (b, 33.6, 1.9), lambda n: long if n < 2 else None, up=True)
    for k in np.linspace(a + 5.5, b - 5.5, 7):                                            # lamps along the top
        m.box((k - .45, 33.6, -.35), (k + .45, 34.2, .35), colour=LAMP, up=True)
    return m


if __name__ == "__main__":
    sheet().save(os.path.join(HERE, "finish.png"), optimize=True)
    arch().save(os.path.join(HERE, "finish.jm"))
