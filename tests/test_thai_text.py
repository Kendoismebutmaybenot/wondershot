"""Thai in the menus. Neither the menus' text drawer nor the game's button icon font shapes text, so gpu/vk/thai_shape.h puts each
vowel and tone mark on the glyph of its place and our own font (third_party/fonts/thai) has those glyphs: every letter and mark
the translations use is there, a mark is never parted from its letter, and a line breaks between words. Compiles the header.
No game.

Run with: python -I tests/test_thai_text.py
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "nx2")]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import menu_i18n  # noqa: E402
import wonder_prompt_font  # noqa: E402
from srccut import block  # noqa: E402
from test_menu_i18n_fonts import Font, unescape  # noqa: E402

FONTS = ROOT / "third_party" / "fonts" / "thai"
BREAK = "\u200b"
PROGRAM = r"""
#include <cstdio>
#include <iostream>
#include <string>
#include "thai_shape.h"
using namespace mkwvk;
// what, then the text (a newline as \n), a line each; the answers the same way
int main() {
    std::string what, text;
    while (std::getline(std::cin, what) && std::getline(std::cin, text)) {
        std::string in, out;
        for (size_t i = 0; i < text.size(); i++)
            if (text[i] == '\\' && text[i + 1] == 'n') in += '\n', i++;
            else in += text[i];
        if (what == "shape") out = thai::shape(in);
        else if (what == "again") out = thai::shape(thai::shape(in));
        else if (what == "own") out = thai::for_game(in, true);
        else if (what == "icons") out = thai::for_game(in, false);
        else if (what == "lines") out = thai::lines(in, 42);
        else if (what == "letters")
            for (size_t at = 0; at < in.size();) {
                const size_t to = thai::letter_end(in, at);
                out += in.substr(at, to - at) + "|", at = to;
            }
        for (char c : out)
            if (c == '\n') std::cout << "\\n";
            else std::cout << c;
        std::cout << "\n";
    }
}
"""


def marks(code):
    return (code == 0xE31 or 0xE34 <= code <= 0xE3A or 0xE47 <= code <= 0xE4D or 0xF701 <= code <= 0xF70E or 0xF710 <= code <= 0xF71A)


def compiler():
    return os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++")


class ThaiText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tables, langs, _ = menu_i18n.catalog()
        table = next(t for code, _, t in langs if code == "th")
        cls.texts = {unescape(k): unescape(v) for k, v in tables[table]}
        cls.fonts = {f.name: Font(f) for f in sorted(FONTS.glob("*.ttf"))}
        if not compiler():
            raise unittest.SkipTest("no C++ compiler (set CXX)")
        cls.tmp = tempfile.TemporaryDirectory(prefix="thai-text-")
        cls.exe = Path(cls.tmp.name) / ("thai.exe" if os.name == "nt" else "thai")
        source = Path(cls.tmp.name) / "thai.cpp"
        source.write_text(PROGRAM, encoding="utf-8")
        subprocess.run([compiler(), "-std=c++20", "-Wall", "-Wextra", "-Werror", *(["-static"] if os.name == "nt" else []),
                        "-I", str(ROOT / "gpu" / "vk"), str(source), "-o", str(cls.exe)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def ask(self, what, texts):
        texts = list(texts)
        said = "".join("%s\n%s\n" % (what, t.replace("\n", "\\n")) for t in texts)
        out = subprocess.run([str(self.exe)], input=said.encode("utf-8"), capture_output=True, check=True).stdout.decode("utf-8")
        lines = [line.replace("\\n", "\n") for line in out.replace("\r", "").split("\n")[:-1]]
        self.assertEqual(len(lines), len(texts))
        return lines

    def test_marks_go_to_their_places(self):
        for text, codes in (
                ("กา", "0E01 0E32"), ("กิ", "0E01 0E34"), ("กู", "0E01 0E39"),
                ("ก่", "0E01 F70A"),           # (a tone mark straight over its letter: the low one)
                ("กี่", "0E01 0E35 0E48"),       # (over an upper vowel: the high one)
                ("กู้", "0E01 0E39 F70B"),       # (a lower vowel does not lift it)
                ("ปี", "0E1B F702"), ("ปี่", "0E1B F702 F713"), ("ป่", "0E1B F705"), ("ฟ้า", "0E1F F706 0E32"),   # (left of a tall stem)
                ("ปั้", "0E1B F710 F714"),
                ("น้ำ", "0E19 0E4D 0E49 0E32"), ("ทำ", "0E17 0E4D 0E32"),   # (sara am: its ring goes under the tone mark)
                ("ญู", "F70F 0E39"), ("ฐุ", "F700 0E38"), ("ญา", "0E0D 0E32"),   # (a tail makes room for a lower vowel)
                ("ฎุ", "F71C F718"), ("ฏู", "F71D F719"),
                ("Aก1", "0041 0E01 0031"), ("PC Settings", "0050 0043 0020 0053 0065 0074 0074 0069 006E 0067 0073")):
            with self.subTest(text=text):
                self.assertEqual(" ".join("%04X" % ord(c) for c in self.ask("shape", [text])[0]), codes)

    def test_two_native_texts_at_once(self):
        """The Quit Game question and its warning are put together by one snprintf: the second text must not write over the first"""
        menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
        cuts = [block(menu, m) for m in ("std::string pcs_native(", "const char* pcs_native_text(", "const char* pcs_native_help(")]
        program = """#include <cstring>
#include <cstdio>
#include "thai_shape.h"
using namespace mkwvk;
struct Host { int (*native_thai)(void); } own{[] { return 2; }}, *host = &own;
%s
int main() {
    const char* a = pcs_native_text("\u0e01\u200b\u0e02"); const char* b = pcs_native_help("\u0e03\u200b\u0e04"); const char* c = pcs_native_text("\u0e05");
    return strcmp(a, "\u0e01\u0e02") || strcmp(b, "\u0e03\u0e04") || strcmp(c, "\u0e05");
}
""" % "\n".join(cuts)
        source, exe = Path(self.tmp.name) / "two.cpp", Path(self.tmp.name) / "two.exe"
        source.write_text(program, encoding="utf-8")
        subprocess.run([compiler(), "-std=c++20", *(["-static"] if os.name == "nt" else []), "-I", str(ROOT / "gpu/vk"), str(source), "-o", str(exe)], check=True)
        self.assertEqual(subprocess.run([str(exe)]).returncode, 0)

    def test_shaping_again_changes_nothing(self):
        texts = list(self.texts.values())
        self.assertEqual(self.ask("again", texts), self.ask("shape", texts))

    def test_every_text_has_its_glyphs(self):
        self.assertEqual(sorted(self.fonts), ["WondershotThai.ttf", "WondershotThaiBold.ttf"])
        used = {ord(c) for t in self.ask("shape", self.texts.values()) for c in t}
        thai = {c for c in used if 0xE00 <= c < 0xE80 or 0xF700 <= c < 0xF720}
        self.assertGreater(len(thai), 60)
        for name, font in self.fonts.items():
            self.assertEqual(["U+%04X" % c for c in sorted(thai) if c not in font.glyphs], [], name)
            for c in font.glyphs:
                if marks(c):
                    self.assertEqual(font.advance(c), 0, "%s: the mark U+%04X moves the next letter" % (name, c))

    def test_letters_keep_their_marks(self):
        self.assertEqual(self.ask("letters", ["ที่นี่ปุ่ม A"])[0], "ที่|นี่|ปุ่|ม| |A|")
        for whole, cut in zip(self.texts.values(), self.ask("letters", self.texts.values())):
            pieces = cut.split("|")
            if "|" in whole:
                continue
            self.assertEqual("".join(pieces), whole)
            self.assertFalse([p for p in pieces if p and marks(ord(p[0]))], whole)

    def test_lines_break_between_words(self):
        self.assertEqual(self.ask("lines", ["Hello " * 20])[0], "Hello " * 20)   # (no Thai: the caller's own way)
        for whole, broken in zip(self.texts.values(), self.ask("lines", self.texts.values())):
            words = re.split(r"[ \n%s]+" % BREAK, whole)
            self.assertEqual([w for w in words if w], [w for w in re.split(r"[ \n%s]+" % BREAK, broken) if w], "a word was cut")
            if re.search("[ก-ฮ]", whole) and max(len([c for c in w if not marks(ord(c))]) for w in words) <= 42:
                for line in broken.split("\n"):
                    self.assertLessEqual(len([c for c in line.rstrip(" " + BREAK) if c != BREAK and not marks(ord(c))]), 42, line)

    def test_breaks_are_marked(self):
        """Thai has no spaces between words: a long explanation without marked breaks would be cut inside a word"""
        for english, text in self.texts.items():
            for piece in re.split(r"[ \n%s]" % BREAK, text):
                self.assertLessEqual(len(re.findall("[ก-ฮ]", piece)), 24, "%s: %s" % (english[:60], piece))

    def test_the_games_own_boxes(self):
        texts = list(self.texts.values())
        # (its own Thai font shapes the text itself: only the marked breaks go)
        self.assertEqual(self.ask("own", texts), [t.replace(BREAK, "") for t in texts])
        # (else the button icons' font: the codes nx2/wonder_prompt_font.py puts our letters at, and no icon's)
        runs = wonder_prompt_font.THAI
        there = {c: to + c - first for first, last, to in runs for c in range(first, last + 1)}
        self.assertEqual(len(set(there.values())), len(there), "two letters on one code")
        self.assertTrue(all(0xE0C3 <= c <= 0xE15F for c in there.values()), "outside the button icons' range")
        icons = {*wonder_prompt_font.WONDER, *wonder_prompt_font.STATIC, 0xE0AA, 0xE0EA}
        self.assertEqual(sorted(icons & set(there.values())), [])
        shaped = self.ask("shape", texts)
        self.assertEqual(self.ask("icons", texts),
                         ["".join(chr(there.get(ord(c), ord(c))) for c in t if c != BREAK) for t in shaped])
        self.assertEqual([t for t in self.ask("icons", texts) if re.search("[\u0e00-\u0e7f\uf700-\uf71f]", t)], [])


if __name__ == "__main__":
    unittest.main()
