"""Wondershot's achievement list: scripts/achievements.py, host/wonder_achievement_list.h, assets/achievements/achievements.json
(RecompLauncher's events list format 1), the original icon SVGs and gpu/vk/achievement_icons.h (decodable by C++ with the
header's own decoder), plus the vendored Recomp Achievements SDK's Test Mode accepting the list. No game or launcher is needed.

    python -I -B tests/test_achievement_list.py
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import achievements  # noqa: E402

JSON_PATH = ROOT / "assets" / "achievements" / "achievements.json"
ICON_DIR = ROOT / "assets" / "achievements" / "icons"
HEADER_PATH = ROOT / "gpu" / "vk" / "achievement_icons.h"
SDK = ROOT / "third_party" / "recomp-achievements" / "sdk"

SPEC_CONSOLES = {"n64", "snes", "gb", "gba", "psx", "ps2", "ps3", "dc", "xbox", "x360"}
# (The launcher's own catalogue also has "switch" for Switch events lists, as on its game pages.)
LAUNCHER_CONSOLES = SPEC_CONSOLES | {"switch", "wii", "wiiu", "ds", "3ds", "gc", "genesis", "ps1", "ps4", "pc", "other"}
TOP_FIELDS = {"format", "game", "source", "console", "copies", "versions", "voids", "achievements", "leaderboards",
              "rich_presence"}
ACH_FIELDS = {"id", "title", "description", "points", "type", "trigger", "event", "native", "bonus", "icon"}
POINTS = {5, 10, 25, 50}
TYPES = {"progression", "win", "missable"}
FORBIDDEN_SVG_TAGS = {"text", "tspan", "textpath", "trea", "script", "foreignobject", "image", "feimage", "iframe",
                      "audio", "video", "font", "font-face", "glyph", "missing-glyph", "mpath"}
DRAWING_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
VERSION_RE = re.compile(r"^(?:>=|<=|>|<)?\d+\.\d+(?:\.\d+|\.x)?(?:[\s,]+(?:>=|<=|>|<)?\d+\.\d+(?:\.\d+|\.x)?)*$")


def tool_command(var, names):
    raw = os.environ.get(var)
    if raw:
        if os.path.isfile(raw) or shutil.which(raw):
            return [raw]
        return shlex.split(raw, posix=(os.name != "nt"))
    for name in names:
        path = shutil.which(name)
        if path:
            return [path]
    return []


def find_cxx():
    return tool_command("CXX", ("clang++", "g++", "c++"))


def find_cc():
    return tool_command("CC", ("gcc", "clang", "cc"))


def load_header():
    return achievements.load_list()


class AchievementListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.categories, cls.header_achievements = load_header()
        cls.slots, cls.unique = achievements.icon_names(cls.categories, cls.header_achievements)
        with open(JSON_PATH, encoding="utf-8") as f:
            cls.json_text = f.read()
        cls.data = json.loads(cls.json_text)
        cls.list = cls.data["achievements"]

    def test_json_is_a_spec_events_list(self):
        data = self.data
        self.assertIsInstance(data, dict)
        self.assertLessEqual(set(data), TOP_FIELDS)
        self.assertIn("format", data)
        self.assertIs(type(data["format"]), int)
        self.assertEqual(data["format"], 1)
        self.assertIsInstance(data["game"], str)
        self.assertEqual(data["game"], achievements.GAME)
        self.assertEqual(data["source"], "events")
        self.assertIsInstance(data["console"], str)
        self.assertIn(data["console"], LAUNCHER_CONSOLES)
        if "versions" in data:
            self.assertIsInstance(data["versions"], str)
            self.assertRegex(data["versions"], VERSION_RE)
        if "voids" in data:
            self.assertIsInstance(data["voids"], list)
            self.assertTrue(all(isinstance(v, str) for v in data["voids"]))
        if "copies" in data:
            self.assertIsInstance(data["copies"], list)
        self.assertIsInstance(self.list, list)
        self.assertTrue(self.list)
        self.assertIsInstance(data.get("leaderboards", []), list)

    def test_achievements_match_the_header(self):
        self.assertEqual(len(self.list), len(self.header_achievements))
        self.assertEqual([a["id"] for a in self.list], [a["id"] for a in self.header_achievements])
        self.assertEqual([a["event"] for a in self.list], [a["event"] for a in self.header_achievements])
        self.assertEqual(len({a["id"] for a in self.list}), len(self.list))
        self.assertEqual(len({a["event"] for a in self.list}), len(self.list))
        wins = [a for a in self.list if a.get("type") == "win"]
        self.assertEqual(len(wins), 1, "there must be exactly one win achievement")
        self.assertEqual(sum(1 for a in self.header_achievements if a["type"] == "WIN"), 1)
        for got, want in zip(self.list, self.header_achievements):
            with self.subTest(event=want["event"]):
                self.assertLessEqual(set(got), ACH_FIELDS)
                for key in ("id", "title", "description", "points", "event"):
                    self.assertIn(key, got)
                self.assertNotIn("trigger", got)
                self.assertNotIn("native", got)
                self.assertIs(type(got["id"]), int)
                self.assertEqual(got["id"], want["id"])
                self.assertIsInstance(got["title"], str)
                self.assertEqual(got["title"], want["title"])
                self.assertTrue(got["title"])
                self.assertIsInstance(got["description"], str)
                self.assertEqual(got["description"], want["description"])
                self.assertTrue(got["description"])
                self.assertIsInstance(got["event"], str)
                self.assertEqual(got["event"], want["event"])
                self.assertIs(type(got["points"]), int)
                self.assertIn(got["points"], POINTS)
                self.assertEqual(got["points"], want["points"])
                want_type = {"PROGRESSION": "progression", "WIN": "win", "NONE": None}[want["type"]]
                if want_type is None:
                    self.assertNotIn("type", got)
                else:
                    self.assertEqual(got.get("type"), want_type)
                if "type" in got:
                    self.assertIn(got["type"], TYPES)
                if want["bonus"]:
                    self.assertIs(got.get("bonus"), True)
                else:
                    self.assertNotIn("bonus", got)
                expected_icon = "/media/ach/%s/%s.svg" % (achievements.GAME, want["icon"])
                self.assertEqual(got.get("icon"), expected_icon)
                self.assertRegex(got["icon"], r"^/media/ach/wondershot/[a-z0-9_]+\.svg$")

    def test_parser_handles_commas_quotes_and_comments(self):
        text = r'''
/* ACH(99, "in a comment", "x", "y", CAT, 5, NONE, 0, 0, 1, "z") */
// ACH(98, "line comment", "x", "y", CAT, 5, NONE, 0, 0, 1, "z")
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon)
#ifndef ACH_CAT
#define ACH_CAT(id, title, icon)
#endif
ACH_CAT(CAT, "Cats, \"quoted\" and \\ squashed", "cat_icon")
ACH(1, "event_one", "Title, with a comma", "Say \"hi\", then \\ go.", CAT, 10, PROGRESSION, 0, 1, 3, "icon_a")
'''
        cats, achs = achievements.parse_list(text)
        self.assertEqual(cats, [{"id": "CAT", "title": 'Cats, "quoted" and \\ squashed', "icon": "cat_icon"}])
        self.assertEqual(len(achs), 1)
        self.assertEqual(achs[0]["title"], "Title, with a comma")
        self.assertEqual(achs[0]["description"], 'Say "hi", then \\ go.')
        self.assertEqual(achs[0]["category"], "CAT")
        self.assertEqual(achs[0]["icon"], "icon_a")
        self.assertEqual(achs[0]["type"], "PROGRESSION")

    def test_every_icon_is_a_plain_svg(self):
        expected = {name + ".svg" for name in self.unique}
        actual = {p.name for p in ICON_DIR.glob("*.svg")}
        self.assertEqual(actual, expected)
        hashes = set()
        for name in self.unique:
            path = ICON_DIR / (name + ".svg")
            raw = path.read_bytes()
            self.assertLess(len(raw), 40 * 1024, "%s is too large" % path.name)
            hashes.add(raw)
            root = ET.fromstring(raw)
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg", path.name)
            box = "0 0 64 64" if name == "button" else "0 0 256 256"
            self.assertEqual(root.attrib.get("viewBox"), box, path.name)
            self.assertEqual("".join(root.itertext()).strip(), "", "%s has text" % path.name)
            ids = {el.attrib["id"] for el in root.iter() if "id" in el.attrib}
            drawing = 0
            for el in root.iter():
                local = el.tag.split("}")[-1]
                lname = local.lower()
                self.assertNotIn(lname, FORBIDDEN_SVG_TAGS, "%s: forbidden <%s>" % (path.name, local))
                self.assertNotIn("font", lname, "%s: font element <%s>" % (path.name, local))
                if lname in DRAWING_TAGS:
                    drawing += 1
                for key, value in el.attrib.items():
                    k = key.split("}")[-1]
                    kl = k.lower()
                    vl = value.lower()
                    self.assertFalse(kl.startswith("on"), "%s: event attribute %s" % (path.name, k))
                    self.assertNotIn("font", kl, "%s: font attribute %s" % (path.name, k))
                    if kl == "href":
                        self.assertTrue(value.startswith("#") and value[1:] in ids,
                                        "%s: external or broken href %r" % (path.name, value))
                    for bad in ("http://", "https://", "file:", "data:"):
                        self.assertNotIn(bad, vl, "%s: external reference in %s" % (path.name, k))
                    for ref in re.findall(r"url\(\s*['\"]?([^'\")]+)", value):
                        ref = ref.strip()
                        self.assertTrue(ref.startswith("#") and ref[1:] in ids,
                                        "%s: external or broken url(%s)" % (path.name, ref))
            self.assertGreater(drawing, 0, "%s has no shapes" % path.name)
        self.assertEqual(len(hashes), len(self.unique), "two icons have the same SVG content")

    def test_header_matches_svgs_and_list(self):
        self.assertTrue(HEADER_PATH.is_file(), "gpu/vk/achievement_icons.h is missing")
        header = HEADER_PATH.read_text(encoding="utf-8")
        svgs = {}
        for name in self.unique:
            with open(ICON_DIR / (name + ".svg"), "rb") as f:
                svgs[name] = achievements.normalise_svg(f.read())
        svg_hash, slot_hash = achievements.parse_header_hashes(header)
        self.assertEqual(svg_hash, achievements.svg_sha256(svgs, self.unique))
        self.assertEqual(slot_hash, achievements.slots_sha256(self.slots, self.unique))
        self.assertRegex(header, r"constexpr\s+uint32_t\s+kSize\s*=\s*192\s*;")
        category_start = len(self.header_achievements)
        locked_start = category_start + len(self.categories)
        secret_start = locked_start + len(achievements.POINTS)
        expected_count = secret_start + len(achievements.POINTS) + len(achievements.SCREEN)
        self.assertEqual(len(self.slots), expected_count)
        self.assertRegex(header, r"constexpr\s+int\s+kCount\s*=\s*%d\s*;" % expected_count)
        self.assertRegex(header, r"constexpr\s+int\s+kUnique\s*=\s*%d\s*;" % len(self.unique))
        self.assertRegex(header, r"constexpr\s+int\s+kCategory\s*=\s*%d\s*;" % category_start)
        self.assertRegex(header, r"constexpr\s+int\s+kLocked\s*=\s*%d\s*;" % locked_start)
        self.assertRegex(header, r"constexpr\s+int\s+kSecret\s*=\s*%d\s*;" % secret_start)
        self.assertIn("inline int tier_index(int points)", header)
        self.assertIn("inline void decode(int which, uint8_t* rgba)", header)
        index_match = re.search(r"constexpr\s+uint8_t\s+kIndex\[kCount\]\s*=\s*\{(.*?)\};", header, re.S)
        self.assertIsNotNone(index_match)
        got_index = [int(v) for v in re.findall(r"\d+", index_match.group(1))]
        uid = {name: i for i, name in enumerate(self.unique)}
        self.assertEqual(got_index, [uid[name] for name in self.slots])
        self.assertLess(len(header.encode("utf-8")), 2_500_000, "the header is larger than intended")

    def test_check_passes(self):
        done = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "achievements.py"), "--check"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("up to date", done.stdout)

    def test_check_detects_a_changed_or_missing_svg(self):
        script = str(ROOT / "scripts" / "achievements.py")
        with tempfile.TemporaryDirectory(prefix="ach-icons-") as tmp:
            tmp = Path(tmp)
            for path in ICON_DIR.glob("*.svg"):
                shutil.copyfile(path, tmp / path.name)
            first = sorted(tmp.glob("*.svg"))[0]
            original = first.read_bytes()
            first.write_bytes(original + b"\n")
            done = subprocess.run([sys.executable, "-I", script, "--check", "--icons", str(tmp)],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("out of date", done.stderr)
            first.unlink()
            done = subprocess.run([sys.executable, "-I", script, "--check", "--icons", str(tmp)],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("missing icon SVG", done.stderr)
            first.write_bytes(original)
            (tmp / "stray.svg").write_bytes(original)
            done = subprocess.run([sys.executable, "-I", script, "--check", "--icons", str(tmp)],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("unused SVG", done.stderr)
            self.assertIn("stray.svg", done.stderr)

    def test_generator_rejects_unused_or_missing_svgs(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><rect x="32" y="32" width="192" height="192"/></svg>'
        with tempfile.TemporaryDirectory(prefix="ach-icons-") as tmp:
            tmp = Path(tmp)
            for name in self.unique:
                (tmp / (name + ".svg")).write_bytes(svg)
            self.assertEqual(achievements.scan_icon_folder(str(tmp), self.unique), ([], []))
            (tmp / "stray_icon.svg").write_bytes(svg)
            self.assertEqual(achievements.scan_icon_folder(str(tmp), self.unique), ([], ["stray_icon.svg"]))
            with self.assertRaises(achievements.IconError) as caught:
                achievements.read_svgs(str(tmp), self.unique)
            self.assertIn("unused", str(caught.exception))
            self.assertIn("stray_icon.svg", str(caught.exception))
            (tmp / "stray_icon.svg").unlink()
            gone = self.unique[0]
            (tmp / (gone + ".svg")).unlink()
            with self.assertRaises(achievements.IconError) as caught:
                achievements.read_svgs(str(tmp), self.unique)
            self.assertIn("missing", str(caught.exception))
            self.assertIn(gone + ".svg", str(caught.exception))

    def test_c_decode_of_every_icon(self):
        cxx = find_cxx()
        if not cxx:
            self.skipTest("needs a C++ compiler (set CXX or put clang++/g++ on PATH)")
        groups = {}
        for index, name in enumerate(self.slots):
            groups.setdefault(name, []).append(index)
        pairs = [members[:2] for members in groups.values() if len(members) > 1]
        pair_fn = ""
        if pairs:
            pair_fn = r'''static int decode_compare(int x, int y) {
    ach_icon::decode(x, a);
    ach_icon::decode(y, b);
    if (std::memcmp(a, b, sizeof a) != 0) {
        std::printf("shared icons %d and %d differ\n", x, y);
        return 1;
    }
    return 0;
}
'''
        pair_code = "\n".join("  if (decode_compare(%d, %d)) return 1;" % (a, b) for a, b in pairs)
        category_start = len(self.header_achievements)
        locked_start = category_start + len(self.categories)
        secret_start = locked_start + len(achievements.POINTS)
        source = r'''#include <cstdint>
#include <cstdio>
#include <cstring>
#include "achievement_icons.h"

static uint8_t a[ach_icon::kSize * ach_icon::kSize * 4];
static uint8_t b[ach_icon::kSize * ach_icon::kSize * 4];
__PAIR_FN__
int main() {
    (void)b;
    if (static_cast<int>(ach_icon::kSize) != 192) {
        std::printf("bad kSize %u\n", static_cast<unsigned>(ach_icon::kSize));
        return 1;
    }
    if (ach_icon::kCount != __COUNT__ || ach_icon::kUnique != __UNIQUE__) {
        std::printf("bad counts %d %d\n", ach_icon::kCount, ach_icon::kUnique);
        return 1;
    }
    if (ach_icon::kCategory != __CATEGORY__ || ach_icon::kLocked != __LOCKED__ ||
        ach_icon::kSecret != __SECRET__) {
        std::printf("bad group starts %d %d %d\n", ach_icon::kCategory, ach_icon::kLocked, ach_icon::kSecret);
        return 1;
    }
    if (ach_icon::tier_index(5) != 0 || ach_icon::tier_index(10) != 1 ||
        ach_icon::tier_index(25) != 2 || ach_icon::tier_index(50) != 3) {
        std::printf("bad tier index\n");
        return 1;
    }
    for (int w = 0; w < ach_icon::kCount; ++w) {
        std::memset(a, 0xA5, sizeof a);
        ach_icon::decode(w, a);
        int opaque = 0, clear = 0, partial = 0;
        for (int i = 0; i < 192 * 192; ++i) {
            const int alpha = a[i * 4 + 3];
            if (alpha == 255) ++opaque;
            else if (alpha == 0) ++clear;
            else ++partial;
        }
        if (opaque < 200 || clear < 200 || partial < 10) {
            std::printf("icon %d looks empty: opaque=%d clear=%d partial=%d\n", w, opaque, clear, partial);
            return 1;
        }
    }
__PAIRS__
    std::printf("ok %d slots, %d unique\n", ach_icon::kCount, ach_icon::kUnique);
    return 0;
}
'''
        source = (source.replace("__COUNT__", str(len(self.slots))).replace("__UNIQUE__", str(len(self.unique)))
                  .replace("__CATEGORY__", str(category_start)).replace("__LOCKED__", str(locked_start))
                  .replace("__SECRET__", str(secret_start)).replace("__PAIR_FN__", pair_fn)
                  .replace("__PAIRS__", pair_code))
        with tempfile.TemporaryDirectory(prefix="ach-decode-") as tmp:
            tmp = Path(tmp)
            src = tmp / "decode.cpp"
            exe = tmp / ("decode.exe" if os.name == "nt" else "decode")
            src.write_text(source, encoding="utf-8")
            cmd = [*cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                   "-I" + str(ROOT / "gpu" / "vk"), str(src), "-o", str(exe)]
            built = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            done = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("ok %d slots, %d unique" % (len(self.slots), len(self.unique)), done.stdout)

    def test_sdk_test_mode_accepts_the_list(self):
        cc = find_cc()
        if not cc:
            self.skipTest("needs a C compiler (set CC or put gcc/clang on PATH)")
        sdk_src = SDK / "src" / "rl_achievements.c"
        if not sdk_src.is_file():
            self.skipTest("vendored Recomp Achievements SDK is missing")
        rcheevos = sorted((SDK / "third_party" / "rcheevos" / "src").rglob("*.c"))
        self.assertTrue(rcheevos)
        harness = r'''#include "rl_achievements.h"
#include "rl_internal.h"
#include <stddef.h>

void rl__ra_frame(void) {}
void rl__ra_shutdown(void) {}

int main(int argc, char **argv) {
    int i;
    rl_ach_set_info("wondershot", "test");
    rl_ach_init("", NULL, NULL);
    for (i = 1; i < argc; ++i) rl_ach_event(argv[i]);
    rl_ach_shutdown();
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="ach-sdk-") as tmp:
            tmp = Path(tmp)
            main_c = tmp / "main.c"
            exe = tmp / ("test_mode.exe" if os.name == "nt" else "test_mode")
            log_path = tmp / "test_mode.log"
            main_c.write_text(harness, encoding="utf-8")
            includes = [SDK / "include", SDK / "src", SDK / "third_party" / "cjson",
                        SDK / "third_party" / "rcheevos" / "include", SDK / "third_party" / "rcheevos" / "src",
                        SDK / "third_party" / "rcheevos" / "src" / "runtime",
                        SDK / "third_party" / "rcheevos" / "src" / "util"]
            unix = [] if os.name == "nt" else ["-pthread"]
            cmd = [*cc, "-std=c99", "-O0", "-w", "-DRC_DISABLE_LUA", *unix,
                   *["-I" + str(p) for p in includes], str(main_c), str(sdk_src),
                   str(SDK / "third_party" / "cjson" / "cJSON.c"), *map(str, rcheevos), "-lm", "-o", str(exe)]
            built = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            env = dict(os.environ)
            env.pop("RL_SESSION", None)
            env["RL_ACH_TEST"] = str(JSON_PATH)
            env["RL_ACH_TEST_LOG"] = str(log_path)
            events = [a["event"] for a in self.list]
            done = subprocess.run([str(exe), *events], cwd=tmp, env=env, capture_output=True, text=True,
                                  timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertTrue(log_path.is_file())
            log = log_path.read_text(encoding="utf-8")
            self.assertIn("Test Mode: no launcher", log)
            self.assertIn("List: %d achievements, memory rules running: 0, leaderboards: 0" % len(self.list), log)
            self.assertNotIn("PROBLEM", log)
            for a in self.list:
                self.assertIn('Unlocked #%d "%s" from event "%s"' % (a["id"], a["title"], a["event"]), log)
            self.assertIn("Test Mode: game closed", log)

    def test_rendering_keeps_premultiplied_edges_and_gradients(self):
        pil = achievements.load_pil()
        if pil is None:
            self.skipTest("needs Pillow")
        try:
            browser = achievements.find_browser()
        except achievements.BrowserError as exc:
            self.skipTest(str(exc))
        svgs = {
            "white": b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
                     b'<circle cx="128" cy="128" r="96" fill="#ffffff"/></svg>',
            "grad": b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
                    b'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="0">'
                    b'<stop offset="0" stop-color="#ffd044"/><stop offset="1" stop-color="#3f8fe0"/>'
                    b'</linearGradient></defs><rect x="32" y="32" width="192" height="192" rx="40" fill="url(#g)"/>'
                    b'</svg>',
        }
        renders = achievements._render_page(svgs, ["white", "grad"], browser=browser)
        for name in svgs:
            self.assertEqual(len(renders[name]), 192 * 192 * 4, name)
        white = renders["white"]
        self.assertEqual(tuple(white[0:4]), (0, 0, 0, 0))
        center = (96 * 192 + 96) * 4
        self.assertEqual(tuple(white[center:center + 4]), (255, 255, 255, 255))
        edge = [(white[i], white[i + 1], white[i + 2], white[i + 3]) for i in range(0, len(white), 4)
                if 32 <= white[i + 3] <= 220]
        self.assertTrue(edge)
        self.assertGreaterEqual(min(min(p[0], p[1], p[2]) for p in edge), 240,
                                "white icon edges are darkened (premultiplied alpha?)")
        grad = renders["grad"]
        colors = {grad[i:i + 4] for i in range(0, len(grad), 4) if grad[i + 3]}
        self.assertGreater(len(colors), 50, "the gradient was flattened")
        data = achievements.encode_icon(grad)
        decoded = achievements.decode_icon(data)
        self.assertGreater(data[0] + 1, 16)
        err = total = 0
        for i in range(0, len(grad), 4):
            if grad[i + 3]:
                for ch in range(4):
                    err += abs(grad[i + ch] - decoded[i + ch])
                    total += 1
        self.assertLess(err / total, 4.0, "quantising hurt the gradient")

    def test_sheet_is_written(self):
        pil = achievements.load_pil()
        if pil is None:
            self.skipTest("needs Pillow")
        try:
            browser = achievements.find_browser()
        except achievements.BrowserError as exc:
            self.skipTest(str(exc))
        Image = pil[0]
        with tempfile.TemporaryDirectory(prefix="ach-sheet-") as tmp:
            out = Path(tmp) / "sheet.png"
            achievements.make_sheet(str(out), browser=browser)
            self.assertTrue(out.is_file())
            with Image.open(out) as img:
                self.assertGreater(img.width, 500)
                self.assertGreater(img.height, 500)
                rgb = img.convert("RGB")
                colors = rgb.getcolors(maxcolors=img.width * img.height)
                palette = {c for _, c in colors}
                self.assertIn((255, 243, 176), palette)
                self.assertIn((37, 34, 46), palette)


if __name__ == "__main__":
    for flag, variable in (("--cc", "CC"), ("--cxx", "CXX")):
        if flag in sys.argv:
            at = sys.argv.index(flag)
            if at + 1 < len(sys.argv):
                os.environ[variable] = sys.argv[at + 1]
            del sys.argv[at:at + 2]
    unittest.main()
