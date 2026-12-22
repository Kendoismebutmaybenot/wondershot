"""Draws the PC Settings row's icon (an original drawing of a desktop PC: a monitor, a tower and a keyboard) and one for each
of PC Settings' categories (Display, Graphics, Performance, Audio, Controls, System, Cheats, Character customisation, Profile, in the order of
gpu/vk/pc_settings_layout.h), all in the style of the Options list's own icons (one flat shape, its details cut out), and
writes them as gpu/vk/pc_settings_icon.h: 80x80 coverage bytes, which the renderer gives the rows' icon pictures in place of
the game's (host/wonder_pc_menu.c, hos_pcm_icon_slot). The game tints them as its own icons.

    python -I scripts/pc_settings_icon.py [--png out.png]      (needs Pillow)
"""
import argparse
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZE = 80


class Canvas:
    """A drawing in units of an 80-unit picture, drawn 8 times larger then made smaller (smooth edges). S, CX, CY: the
    drawing is scaled by S around (CX, CY) and centred, so it is as large as the game's own icons (about 60 units wide in
    their 80) and sits where they do"""
    K = 8

    def __init__(self, S=1.0, CX=40, CY=40):
        self.S, self.CX, self.CY = S, CX, CY
        self.m = Image.new("L", (SIZE * self.K, SIZE * self.K), 0)
        self.d = ImageDraw.Draw(self.m)

    def p(self, x, y):
        return ((SIZE / 2 + (x - self.CX) * self.S) * self.K, (SIZE / 2 + (y - self.CY) * self.S) * self.K)

    def r(self, x0, y0, x1, y1, rad, fill=255):
        self.d.rounded_rectangle([*self.p(x0, y0), *self.p(x1, y1)], radius=rad * self.S * self.K, fill=fill)

    def poly(self, pts, fill=255):
        self.d.polygon([self.p(x, y) for x, y in pts], fill=fill)

    def disc(self, x, y, rad, fill=255):
        self.d.ellipse([*self.p(x - rad, y - rad), *self.p(x + rad, y + rad)], fill=fill)

    def ring(self, x, y, rad, width, fill=255):
        self.disc(x, y, rad, fill)
        self.disc(x, y, rad - width, 255 - fill)

    def line(self, pts, width, fill=255):
        self.d.line([self.p(x, y) for x, y in pts], fill=fill, width=max(1, round(width * self.S * self.K)), joint="curve")
        for x, y in (pts[0], pts[-1]):
            self.disc(x, y, width / 2, fill)

    def arc(self, x, y, rad, start, end, width, fill=255):
        b = [*self.p(x - rad, y - rad), *self.p(x + rad, y + rad)]
        self.d.arc(b, start, end, fill=fill, width=max(1, round(width * self.S * self.K)))

    def done(self):
        return self.m.resize((SIZE, SIZE), Image.LANCZOS)


def draw():
    # The drawing below spans 74 x 64 units around (38, 38), made 0.8 as large
    c = Canvas(0.8, 38, 38)
    # tower case (right), its details cut out: drive bays, power button, vents
    c.r(51, 6, 75, 68, 5)
    c.r(55, 12, 71, 16, 1.5, 0)
    c.r(55, 19, 71, 23, 1.5, 0)
    c.disc(63, 32, 3.2, 0)
    for y in (46, 51, 56, 61):
        c.r(56, y, 70, y + 2.2, 1, 0)
    # monitor (left), the screen cut out with two shine bars left solid
    c.r(3, 12, 48, 46, 6)
    c.r(9, 18, 42, 40, 2.5, 0)
    c.poly([(30, 21), (37, 21), (28, 37), (21, 37)])
    c.poly([(39, 21), (41.5, 21), (32.5, 37), (30, 37)])
    c.poly([(21, 45), (30, 45), (32, 52), (19, 52)])
    c.r(13, 51, 38, 56, 2.5)
    # keyboard in front, its keys cut out
    c.r(1, 59, 47, 70, 3.5)
    for x in range(5, 44, 6):
        c.r(x, 62, x + 4, 64.6, 0.8, 0)
    c.r(12, 66, 36, 68, 0.8, 0)
    return c.done()


# The categories' icons: each about 60 units across in the 80-unit picture, centred, one flat shape, details cut out

def icon_display():
    """a wide monitor on its stand, the screen cut out with a shine bar"""
    c = Canvas()
    c.r(8, 14, 72, 54, 6)
    c.r(14, 20, 66, 48, 2.5, 0)
    c.poly([(42, 23), (50, 23), (38, 45), (30, 45)])
    c.poly([(34, 53), (46, 53), (49, 62), (31, 62)])
    c.r(22, 61, 58, 67, 3)
    return c.done()


def icon_graphics():
    """a landscape picture: a frame, mountains and a sun"""
    c = Canvas()
    c.r(9, 14, 71, 66, 6)
    c.r(15, 20, 65, 60, 2.5, 0)
    c.disc(52, 31, 5.5)
    c.poly([(15, 60), (33, 34), (45, 50), (51, 43), (65, 60)])
    return c.done()


def icon_performance():
    """a speedometer: a dial, its marks cut out, the needle pointing high"""
    c = Canvas()
    c.disc(40, 44, 30)
    c.disc(40, 44, 24, 0)
    c.d.rectangle([*c.p(4, 56), *c.p(76, 80)], fill=0)
    c.r(10, 52, 70, 57, 2.5)   # (the dial's base)
    import math
    for a in (200, 240, 270, 300, 340):
        r0, r1 = 17.5, 22
        t = math.radians(a)
        c.line([(40 + r0 * math.cos(t), 44 + r0 * math.sin(t)), (40 + r1 * math.cos(t), 44 + r1 * math.sin(t))], 3)
    t = math.radians(315)
    c.line([(40, 44), (40 + 18 * math.cos(t), 44 + 18 * math.sin(t))], 4.5)
    c.disc(40, 44, 5.5)
    return c.done()


def icon_audio():
    """a speaker with two sound waves"""
    c = Canvas()
    c.r(9, 30, 25, 50, 3)
    c.poly([(21, 31), (40, 16), (40, 64), (21, 49)])
    c.arc(40, 40, 13, -50, 50, 5.5)
    c.arc(40, 40, 24, -55, 55, 5.5)
    return c.done()


def icon_controls():
    """a game pad: a rounded body with grips, a cross pad and two buttons cut out"""
    c = Canvas()
    c.r(8, 24, 72, 52, 14)
    c.disc(20, 50, 12)
    c.disc(60, 50, 12)
    c.r(17, 33, 21, 47, 1, 0)
    c.r(12, 38, 26, 42, 1, 0)
    c.disc(55, 35, 3.6, 0)
    c.disc(63, 43, 3.6, 0)
    c.r(35, 34, 45, 37.5, 1.75, 0)
    return c.done()


def icon_system():
    """a gear: eight teeth around a ring, its middle cut out"""
    import math
    c = Canvas()
    for k in range(8):
        a = math.radians(k * 45)
        ca, sa = math.cos(a), math.sin(a)
        pts = []
        for (u, v) in ((-5.5, 18), (5.5, 18), (4.5, 30), (-4.5, 30)):
            pts.append((40 + v * ca - u * sa, 40 + v * sa + u * ca))
        c.poly(pts)
    c.disc(40, 40, 22)
    c.disc(40, 40, 9, 0)
    return c.done()


def icon_cheats():
    """a magic wand with sparkles"""
    c = Canvas()
    c.line([(14, 68), (46, 36)], 10)
    c.line([(40, 42), (45, 37)], 4, 0)   # (the wand's tip set off)

    def sparkle(x, y, r, w):
        c.poly([(x, y - r), (x + w, y - w), (x + r, y), (x + w, y + w), (x, y + r), (x - w, y + w), (x - r, y), (x - w, y - w)])

    sparkle(56, 25, 15, 3.6)
    sparkle(29, 22, 7.5, 2)
    sparkle(64, 52, 7.5, 2)
    return c.done()


def icon_character():
    """a T-shirt with a star"""
    c = Canvas()
    c.poly([(27, 12), (53, 12), (72, 24), (64, 40), (55, 35), (55, 70), (25, 70), (25, 35), (16, 40), (8, 24)])
    c.disc(40, 11, 8, 0)
    star = [(40 + r * dx, 46 + r * dy) for r, dx, dy in (
        (12, 0, -1), (5, .588, -.809), (12, .951, -.309), (5, .951, .309), (12, .588, .809),
        (5, 0, 1), (12, -.588, .809), (5, -.951, .309), (12, -.951, -.309), (5, -.588, -.809))]
    c.poly(star, 0)
    return c.done()


def icon_profile():
    """A head and shoulders silhouette, readable at the smallest menu scale."""
    c = Canvas()
    c.disc(40, 25, 13)
    c.r(13, 43, 67, 74, 17)
    c.r(9, 65, 71, 79, 0, 0)
    return c.done()


CATEGORY_ICONS = (icon_display, icon_graphics, icon_performance, icon_audio, icon_controls, icon_system, icon_cheats, icon_character, icon_profile)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--png", help="also the icon as a PNG (white, its coverage as alpha)")
    a = ap.parse_args()
    m = draw()
    data = m.tobytes()
    lines = ["// (generated by scripts/pc_settings_icon.py: original drawings, the PC Settings row's icon and its categories') %dx%d coverage" % (SIZE, SIZE),
             "#pragma once", "#include <cstdint>", "namespace pcs_icon {",
             "constexpr uint32_t kSize = %d;" % SIZE, "constexpr uint8_t kCoverage[%d] = {" % len(data)]
    for i in range(0, len(data), SIZE):
        lines.append("    " + ",".join(str(b) for b in data[i:i + SIZE]) + ",")
    lines += ["};", "// (the categories', in the order of pc_settings_layout.h's kCategories)",
              "constexpr int kCategoryCount = %d;" % len(CATEGORY_ICONS),
              "constexpr uint8_t kCategoryCoverage[%d][%d] = {" % (len(CATEGORY_ICONS), len(data))]
    cats = [f().tobytes() for f in CATEGORY_ICONS]
    for cd in cats:
        lines.append("  {")
        for i in range(0, len(cd), SIZE):
            lines.append("    " + ",".join(str(b) for b in cd[i:i + SIZE]) + ",")
        lines.append("  },")
    lines += ["};", "}  // namespace pcs_icon", ""]
    with open(os.path.join(ROOT, "gpu", "vk", "pc_settings_icon.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))
    if a.png:   # (the row's icon, then the categories' beside it)
        sheet = Image.new("RGBA", (SIZE * (1 + len(cats)), SIZE), (255, 255, 255, 0))
        for i, cov in enumerate([data] + cats):
            icon = Image.new("RGBA", (SIZE, SIZE), (255, 255, 255, 0))
            icon.putalpha(Image.frombytes("L", (SIZE, SIZE), cov))
            sheet.paste(icon, (SIZE * i, 0))
        sheet.save(a.png)


if __name__ == "__main__":
    main()
