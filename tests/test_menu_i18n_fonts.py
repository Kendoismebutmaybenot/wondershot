"""The overlay's fonts have every letter its translations and language names use, and its labels and explanations fit their
places. Reads the font files gpu/vk/vk_imgui.cpp merges (kScriptFonts): Windows' own, or Linux's Noto CJK and DejaVu. Thai's is ours, in every language's fonts (tests/test_thai_text.py).
The game's menu font is in the player's files and is not read here, so widths carry a margin. No game, no compiler.

Run with: python -I tests/test_menu_i18n_fonts.py        (MENU_FONTS_REQUIRED=1: a font not found fails, as in CI)
"""
from pathlib import Path
import os
import re
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import menu_i18n  # noqa: E402

ROOT = menu_i18n.ROOT


class Font:
    """cmap, hmtx and hhea of a TrueType or OpenType file (a collection's first face, as ImGui reads it)"""

    def __init__(self, path):
        d = Path(path).read_bytes()
        at = struct.unpack_from(">I", d, 12)[0] if d[:4] == b"ttcf" else 0
        tables = {}
        for i in range(struct.unpack_from(">H", d, at + 4)[0]):
            tag, _, off, length = struct.unpack_from(">4sIII", d, at + 12 + 16 * i)
            tables[tag] = off
        ascent, descent = struct.unpack_from(">hh", d, tables[b"hhea"] + 4)
        self.height = ascent - descent   # (what ImGui scales a font's size by)
        count = struct.unpack_from(">H", d, tables[b"hhea"] + 34)[0]
        self.advances = [struct.unpack_from(">H", d, tables[b"hmtx"] + 4 * i)[0] for i in range(count)]
        self.glyphs = {}
        cmap = tables[b"cmap"]
        subtables = []
        for i in range(struct.unpack_from(">H", d, cmap + 2)[0]):
            platform, encoding, off = struct.unpack_from(">HHI", d, cmap + 4 + 8 * i)
            if (platform, encoding) in ((3, 10), (3, 1), (0, 3), (0, 4)):
                subtables.append((struct.unpack_from(">H", d, cmap + off)[0], cmap + off))
        for fmt, off in sorted(subtables, reverse=True)[:1] if subtables else []:
            if fmt == 12:
                for i in range(struct.unpack_from(">I", d, off + 12)[0]):
                    first, last, glyph = struct.unpack_from(">III", d, off + 16 + 12 * i)
                    for c in range(first, last + 1):
                        self.glyphs[c] = glyph + c - first
            elif fmt == 4:
                n = struct.unpack_from(">H", d, off + 6)[0] // 2
                for i in range(n):
                    last = struct.unpack_from(">H", d, off + 14 + 2 * i)[0]
                    first = struct.unpack_from(">H", d, off + 16 + 2 * n + 2 * i)[0]
                    delta = struct.unpack_from(">h", d, off + 16 + 4 * n + 2 * i)[0]
                    ro_at = off + 16 + 6 * n + 2 * i
                    ro = struct.unpack_from(">H", d, ro_at)[0]
                    for c in range(first, min(last, 0xFFFE) + 1):
                        g = (c + delta) & 0xFFFF
                        if ro:
                            g = struct.unpack_from(">H", d, ro_at + ro + 2 * (c - first))[0]
                            g = (g + delta) & 0xFFFF if g else 0
                        if g:
                            self.glyphs[c] = g

    def advance(self, c):
        g = self.glyphs[c]
        return self.advances[min(g, len(self.advances) - 1)] / self.height


def script_fonts():
    """{language or "*": [paths]} as vk_imgui.cpp's kScriptFonts lists the system's"""
    src = (ROOT / "gpu" / "vk" / "vk_imgui.cpp").read_text(encoding="utf-8")
    linux = re.search(r"#define CJK_LINUX (.*?)\nconstexpr", src, re.S).group(1)
    body = re.search(r"kScriptFonts\[\] = \{(.*?)\n\};", src, re.S).group(1).replace("CJK_LINUX", linux)
    body = re.sub(r"//[^\n]*", "", body)
    out = {}
    for code, system in re.findall(r'\{"([\w*-]+)",\s*\{[^}]*\},\s*\{([^}]*)\}\}', body):
        windir = os.environ.get("WINDIR", "")
        paths = [p.replace("\\\\", "\\").replace("%WINDIR%", windir) for p in re.findall(r'"([^"]*)"', system)]
        out[code] = [p.replace("\\", os.sep) for p in paths]
    return out


def chain(code, fonts, cache={}):
    """The fonts a menu in this language has: the bundled one, then the first of the language's found"""
    bundled = [ROOT / "third_party" / "fonts" / "libertinus" / "LibertinusSans-Regular.ttf",
               ROOT / "third_party" / "fonts" / "thai" / "WondershotThai.ttf"]
    if code == "th":   # (needs none of the system's)
        for p in bundled:
            cache.setdefault(str(p), Font(p))
        return [cache[str(p)] for p in bundled], True
    system = [p for p in fonts.get(code, fonts["*"]) if Path(p).is_file()][:1]
    for p in bundled + system:
        cache.setdefault(str(p), Font(p))
    return [cache[str(p)] for p in bundled + system], bool(system)


def unescape(s):
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def width(text, fonts, px):
    total = 0.0
    for c in map(ord, text.replace("\u200b", "")):   # (a marked place for a line to break: drawn as nothing)
        f = next((f for f in fonts if c in f.glyphs), None)
        total += f.advance(c) if f else 1.0
    return total * px


def wrapped_lines(text, fonts, px, room):
    lines = 0
    for paragraph in text.split("\n"):
        line = ""
        lines += 1
        # (words for scripts with spaces; Han and kana wrap at any letter, Thai at the breaks its table marks: vk_ui.h line_cut)
        for word in re.findall(r"[぀-ヿ㐀-鿿＀-￯　-〿]|[^ \u200b぀-ヿ㐀-鿿＀-￯　-〿]+[ \u200b]?| ", paragraph):
            if line and width((line + word).rstrip(), fonts, px) > room:
                lines, line = lines + 1, ""
            line += word
    return lines


class FontsAndLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tables, langs, _ = menu_i18n.catalog()
        cls.fonts = script_fonts()
        cls.langs = [(code, unescape(name), {unescape(k): unescape(v) for k, v in tables[t]}) for code, name, t in langs
                     if t != "nullptr"]
        src = (ROOT / "host" / "game_language.h").read_text(encoding="utf-8")
        block = re.search(r"hos_game_langs\[\] = \{(.*?)\n\};", src, re.S).group(1)
        games = re.findall(r'\{"([\w-]+)", "[\w-]+", "[^"]*", "([^"]*)", (?:0|"\w+"), (?:0|"\w+"), (?:0|"\w+")\}', block)
        assert len(games) == 18, games
        cls.names = games + [(code, name) for code, name, _ in cls.langs]

    def fonts_of(self, code):
        found, system = chain(code, self.fonts)
        if not system:
            if os.environ.get("MENU_FONTS_REQUIRED") == "1":
                self.fail("%s: none of its fonts is installed: %s" % (code, self.fonts.get(code, self.fonts["*"])))
            self.skipTest("%s: its system font is not installed here" % code)
        return found

    def test_letters(self):
        for code, _, table in self.langs:
            with self.subTest(language=code):
                fonts = self.fonts_of(code)
                used = {c for v in table.values() for c in v if c >= " " and c != "\u200b"}
                missing = sorted(c for c in used if not any(ord(c) in f.glyphs for f in fonts))
                self.assertEqual(missing, [], "%s: no glyph for %s" % (code, " ".join("U+%04X %s" % (ord(c), c) for c in missing)))

    def test_language_names(self):
        # (the Language rows show every name before any switch: vk_imgui.cpp name_fonts merges that language's font)
        for code, name in self.names:
            with self.subTest(name=name):
                fonts = self.fonts_of(code)
                self.assertEqual([c for c in name if not any(ord(c) in f.glyphs for f in fonts)], [], name)

    def labels(self):
        """The row labels of the pages (.label = "..."), the tabs' and the Online rows' """
        out = set()
        for path in menu_i18n.overlay_files():
            text = path.read_text(encoding="utf-8")
            out |= set(re.findall(r'\blabel = "((?:[^"\\]|\\.)*)"', text))
        return {unescape(s) for s in out}

    def test_labels_fit(self):
        # (1280x720, menu size Medium: a name cell has about 314 px; drawn at 18.5 px, smaller down to 0.7 of that, then cut)
        labels = self.labels()
        self.assertGreater(len(labels), 50)
        for code, _, table in self.langs:
            with self.subTest(language=code):
                fonts = self.fonts_of(code)
                long = [table[k] for k in sorted(labels) if k in table and width(table[k], fonts, 18.5 * 0.7) * 1.15 > 314]
                self.assertEqual(long, [], "%s: labels the menu would cut" % code)

    def test_explanations_fit(self):
        # (help box: about 437 px wide and 360 px of text, drawn smaller down to 14 px; a line is the size and a quarter)
        for code, _, table in self.langs:
            with self.subTest(language=code):
                fonts = self.fonts_of(code)
                tall = [k[:60] for k, v in table.items()
                        if len(k) > 90 and wrapped_lines(v, fonts, 14 * 1.15, 437) * 14 * 1.25 > 360]
                self.assertEqual(tall, [], "%s: explanations past the help box" % code)


if __name__ == "__main__":
    unittest.main()
