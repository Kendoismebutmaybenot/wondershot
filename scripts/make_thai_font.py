"""Makes the menus' Thai letters (third_party/fonts/thai) from Mitr (SIL Open Font License 1.1). For developers: the two files it
writes are in the repository, and no build runs this.

    python -I scripts/make_thai_font.py <Mitr-Medium.ttf> <Mitr-SemiBold.ttf> <out folder>      (needs fontTools and uharfbuzz)

A Thai vowel or tone mark sits over or under its consonant, and where depends on what else is there: a tone mark goes up over an
upper vowel, both go left of a tall consonant's stem, a consonant's tail makes room for a lower vowel. A text engine reads
that from the font (GSUB and GPOS). The menus' (Dear ImGui) and the game's own do not, so each place is made a glyph of its own
here, on the private codes Thai fonts have long used for it (U+F700 on), and gpu/vk/thai_shape.h picks them. The places are
HarfBuzz's for the font, the median over the consonants. Only the Thai letters are kept; the font has a name of its own, as a
changed font should.
"""
import io
from pathlib import Path
import statistics
import sys

PLAIN = "กขคงจดตทนบพมยรลวสหอ"   # (consonants with nothing in the way of a mark)
TALL = "ปฝฟ"
TAILED = "ฎฏ"
UPPER = {0xE31: 0xF710, 0xE34: 0xF701, 0xE35: 0xF702, 0xE36: 0xF703, 0xE37: 0xF704, 0xE47: 0xF712, 0xE4D: 0xF711}
TONES = range(0xE48, 0xE4D)
BELOW = (0xE38, 0xE39, 0xE3A)
# a consonant that changes its shape for a mark: (the text it does in, its code)
CHANGED = ((0xE10, 0xE38, 0xF700), (0xE0D, 0xE38, 0xF70F), (0xE2C, 0xE48, 0xF71B), (0xE0E, 0xE38, 0xF71C), (0xE0F, 0xE38, 0xF71D))
NAMES = ("Wondershot Thai", "Wondershot Thai Bold")
HEIGHT = (780, -220)   # (ImGui sizes a font by this: the letters beside the menu's Latin ones)


def build(path, name):
    from fontTools import subset
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    import uharfbuzz as hb

    font = TTFont(path, recalcTimestamp=False)
    shaper = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
    glyf, hmtx, glyphs = font["glyf"], font["hmtx"], font.getGlyphSet()
    order = list(font.getGlyphOrder())
    codes = {c: g for c, g in font.getBestCmap().items() if 0xE00 <= c < 0xE60 or c == 0x20}

    def shape(text):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(shaper, buf)
        return [(shaper.glyph_to_string(i.codepoint), p.x_offset, p.y_offset) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]

    def place(code, texts, at):
        """code: the glyph the at-th of each text's shape is, where most of them put it"""
        seen = [shape(t)[at] for t in texts]
        glyph = statistics.mode(g for g, _, _ in seen)
        x, y = (round(statistics.median(s[k] for s in seen if s[0] == glyph)) for k in (1, 2))
        new = "thai%04X" % code
        pen = TTGlyphPen(None)
        glyphs[glyph].draw(TransformPen(pen, (1, 0, 0, 1, x, y)))
        order.append(new)
        glyf[new] = pen.glyph()
        glyf[new].recalcBounds(glyf)
        hmtx[new] = (0, getattr(glyf[new], "xMin", 0))
        codes[code] = new

    for code, tall in UPPER.items():
        place(code, [c + chr(code) for c in PLAIN], 1)
        place(tall, [c + chr(code) for c in TALL], 1)
    for i, tone in enumerate(TONES):
        place(tone, [c + "ิ" + chr(tone) for c in PLAIN], 2)
        place(0xF713 + i, [c + "ิ" + chr(tone) for c in TALL], 2)
        place(0xF70A + i, [c + chr(tone) for c in PLAIN], 1)
        place(0xF705 + i, [c + chr(tone) for c in TALL], 1)
    for i, code in enumerate(BELOW):
        place(code, [c + chr(code) for c in PLAIN], 1)
        place(0xF718 + i, [c + chr(code) for c in TAILED], 1)
    for base, mark, code in CHANGED:
        glyph = shape(chr(base) + chr(mark))[0][0]
        assert glyph != codes[base], hex(base)
        codes[code] = glyph
    pen = TTGlyphPen(None)
    order.append("zerospace")   # (U+200B: where a Thai line may break; drawn as nothing)
    glyf["zerospace"], hmtx["zerospace"], codes[0x200B] = pen.glyph(), (0, 0), "zerospace"

    font.setGlyphOrder(order)
    glyf.glyphOrder = order
    font["maxp"].numGlyphs = len(order)
    for table in font["cmap"].tables:
        if table.isUnicode():
            table.cmap = dict(codes)
    font["post"].formatType, font["post"].extraNames, font["post"].mapping = 2.0, [], {}
    for tag in ("DSIG", "hdmx", "LTSH", "VDMX"):
        if tag in font:
            del font[tag]
    raw = io.BytesIO()
    font.save(raw)

    small = TTFont(io.BytesIO(raw.getvalue()), recalcTimestamp=False)
    opts = subset.Options()
    opts.hinting = False
    opts.layout_features = []
    opts.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]
    opts.drop_tables += ["GSUB", "GPOS", "GDEF", "kern", "STAT", "meta"]
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=sorted(codes))
    sub.subset(small)
    small["hhea"].ascent, small["hhea"].descent, small["hhea"].lineGap = *HEIGHT, 0
    small["OS/2"].sTypoAscender, small["OS/2"].sTypoDescender, small["OS/2"].sTypoLineGap = *HEIGHT, 0
    for record in small["name"].names:
        new = {1: name, 2: "Regular", 3: name, 4: name, 6: name.replace(" ", "")}.get(record.nameID)
        if new:
            record.string = new.encode(record.getEncoding())
    out = io.BytesIO()
    small.save(out)
    return out.getvalue()


def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    for path, name in zip(argv[1:3], NAMES):
        out = Path(argv[3]) / (name.replace(" ", "") + ".ttf")
        out.write_bytes(build(path, name))
        print(out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
