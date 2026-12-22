"""The Wonder transformations' colours that are no texture (host/wonder_palette.c, wonder_material_colours.h): the table's shape,
which of a character's colours a value is, and the rewrite of a made-up file. No game data."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import wonder_material_colours as M  # noqa: E402

MAIN = r'''
#include "wonder_palette.c"
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static int pick[WONDER_LOOKS];
int rx_option(int id, int otherwise) {
    const int who = id - HOS_OPT_WONDER_LOOK_COLOUR;
    return who >= 0 && who < WONDER_LOOKS ? pick[who] : otherwise;
}
static float top(const float v[3]) { return fmaxf(v[0], fmaxf(v[1], v[2])); }
int main(void) {
    const int files = sizeof wonder_material_files / sizeof *wonder_material_files, colours = sizeof wonder_material_colours / sizeof *wonder_material_colours;
    int next = 0, seen[WONDER_LOOKS] = {0}, effects = 0;
    for (int f = 0; f < files; f++) {
        CHECK(wonder_material_files[f].first == next && wonder_material_files[f].count);
        effects += !strncmp(wonder_material_files[f].name, "Effect/", 7);
        next += wonder_material_files[f].count;
        for (int i = wonder_material_files[f].first; i < next; i++) {
            const WonderMaterialColour *m = &wonder_material_colours[i];
            CHECK(m->who < WONDER_LOOKS);
            seen[m->who]++;
            for (int k = 0; k < 3; k++) CHECK(m->at[k] % 4 == 0 && m->at[k] + 4 <= wonder_material_files[f].size);
        }
    }
    CHECK(next == colours && effects == 30);   /* (six transformations, five files each) */
    for (int who = 0; who < 11; who++) CHECK(seen[who] >= 60);

    CHECK(hos_wonder_material_file("content:/Model/PlayerSlimeBody.bfres.zs") && hos_wonder_material_file("content:/Model/PlayerBlockSinkAnm.bfres.zs"));
    CHECK(hos_wonder_material_file("content:/Effect/WonderTransformHoppinYoshi.Nin_Ounce_NVN2.esetb.byml.zs"));
    CHECK(!hos_wonder_material_file("content:/Model/PlayerMario.bfres.zs") && !hos_wonder_material_file("content:/Effect/PlayerSlimeBody.bfres.zs"));
    CHECK(!hos_wonder_material_file(NULL) && !hos_wonder_material_file("PlayerSlimeBody.bfres.zs"));

    /* the character's own colour stays as it is; another one is as bright, within what a white may be */
    float v[3], own[3] = {0, 0, 0};
    for (int k = 0; k < 3; k++) own[k] = wonder_linear(wonder_look_own[0] >> (16 - 8 * k) & 255u);
    wonder_material_tint(own, wonder_look_own[0], wonder_look_own[0], v);
    for (int k = 0; k < 3; k++) CHECK(fabsf(v[k] - own[k]) < 1e-5f);
    wonder_material_tint(own, wonder_look_own[0], 0xffffff, v);
    CHECK(v[0] <= 1 && v[0] == v[1] && v[1] == v[2]);
    const float spark[3] = {10, .08f, .08f}, block[3] = {2, .22f, .22f};
    wonder_material_tint(spark, wonder_look_own[0], 0xffffff, v);
    CHECK(top(v) > 4 && v[0] + v[1] + v[2] < 15.3f);
    wonder_material_tint(block, wonder_look_own[0], 0xf2c800, v);
    CHECK(top(v) <= 2.0001f && v[0] > v[1] && v[1] > v[2] && top(v) > 1);
    wonder_material_tint(block, wonder_look_own[0], 0, v);
    CHECK(top(v) == 0);

    /* a file that is not the game's is never changed, nor one nobody chose a colour for */
    WonderMaterialFile file = wonder_material_files[1];
    unsigned char *data = calloc(1, file.size), *was = malloc(file.size);
    for (unsigned i = 0; i < file.size; i++) data[i] = (unsigned char)(i * 7);
    const float dark[3] = {.1f, 0, 0}, bright[3] = {.5f, 0, 0};
    for (int k = 0; k < 3; k++) {
        memcpy(data + wonder_material_colours[file.first].at[k], &dark[k], 4);
        memcpy(data + wonder_material_colours[file.first + 1].at[k], &bright[k], 4);
    }
    memcpy(was, data, file.size);
    for (int i = 0; i < WONDER_LOOKS; i++) pick[i] = 0xf2f2f2;
    CHECK(!wonder_material_apply(&file, data, file.size, pick) && !memcmp(data, was, file.size));
    uint64_t h = UINT64_C(14695981039346656037), word;
    for (size_t i = 0; i + 8 <= file.size; i += 8) memcpy(&word, data + i, 8), h = (h ^ word) * UINT64_C(1099511628211);
    file.hash = h;
    pick[0] = -1;
    CHECK(!wonder_material_apply(&file, data, file.size, pick) && !memcmp(data, was, file.size));
    pick[0] = 0x2a48c8;   /* blue: brightest in blue, the dark value darker than the bright one, nothing else touched */
    CHECK(wonder_material_apply(&file, data, file.size, pick) == file.count);
    float set[2][3];
    for (int i = 0; i < 2; i++)
        for (int k = 0; k < 3; k++) {
            const uint32_t at = wonder_material_colours[file.first + i].at[k];
            memcpy(&set[i][k], data + at, 4), memcpy(data + at, was + at, 4);
        }
    CHECK(set[0][2] > set[0][0] && set[1][2] > set[1][0] && set[1][2] > set[0][2] && set[1][2] <= 1);
    CHECK(!memcmp(data, was, file.size));
    puts("ok");
    return 0;
}
'''
ZSTD = '''#pragma once
#include <stddef.h>
static size_t ZSTD_getFrameContentSize(const void *a, size_t n) { (void)a; return n; }
static size_t ZSTD_decompress(void *a, size_t n, const void *b, size_t m) { (void)a, (void)b, (void)m; return n; }
static size_t ZSTD_compress(void *a, size_t n, const void *b, size_t m, int l) { (void)a, (void)n, (void)b, (void)l; return m; }
static size_t ZSTD_compressBound(size_t n) { return n; }
static int ZSTD_isError(size_t n) { (void)n; return 0; }
'''


class TransformationColours(unittest.TestCase):
    def test_table_and_rewrite(self):
        cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
        self.assertIsNotNone(cc, "a C compiler is required (CC)")
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            (top / "host").mkdir()
            (top / "gpu" / "vk").mkdir(parents=True)
            for name in ("wonder_palette.c", "wonder_palette.h", "wonder_material_colours.h"):
                shutil.copy(ROOT / "host" / name, top / "host" / name)
            (top / "gpu" / "vk" / "vk_api.h").write_text(
                "enum { HOS_OPT_WONDER_LOOK_COLOUR = 909, HOS_OPT_WONDER_LOOK_COLOUR_END = 925 };\n", encoding="utf-8")
            (top / "host" / "zstd.h").write_text(ZSTD, encoding="utf-8")
            (top / "host" / "main.c").write_text(MAIN, encoding="utf-8")
            exe = top / ("t.exe" if os.name == "nt" else "t")
            subprocess.run([cc, "-std=gnu11", "-O1", "-Wall", "-Wno-unused-function", "-I" + str(top / "host"), str(top / "host" / "main.c"), "-lm", "-o", str(exe)], check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout.strip()), (0, "ok"))

    def test_the_colours_measured_against_are_the_looks(self):
        c = (ROOT / "host" / "wonder_palette.c").read_text(encoding="utf-8")
        own = [int(v, 16) for v in re.findall("0x[0-9a-f]{6}", c[c.index("wonder_look_own[WONDER_LOOKS] = {"):].split("}", 1)[0])]
        yoshi = (ROOT / "gpu" / "vk" / "yoshi_colour.h").read_text(encoding="utf-8")
        outfit = (ROOT / "gpu" / "vk" / "outfit_colour.h").read_text(encoding="utf-8")

        def listed(text, name):
            return [int(v, 16) for v in re.findall("0x[0-9a-f]{6}", re.search(name + r"\[\w+\] = \{([^}]*)\}", text)[1])]
        self.assertEqual(len(own), 16)
        self.assertEqual(own[:2] + own[5:7] + own[7:11] + own[11:13],
                         listed(outfit, "kCloth") + listed(outfit, "kSpots") + listed(yoshi, "kDefault") + listed(outfit, "kOveralls"))
        self.assertEqual(tuple(own[:15]), M.OWN)

    def test_which_colour(self):
        self.assertEqual(M.role(0, (1, 0.02, 0.02)), 0)                    # (Mario's red, his overalls' blue, a yellow)
        self.assertEqual(M.role(0, (0.005, 0.04, 0.33)), M.SECOND)
        self.assertIsNone(M.role(0, (0.65, 0.36, 0.05)))
        self.assertIsNone(M.role(5, (0.72, 0.73, 0.8)))                    # (a Toad's white)
        self.assertEqual(M.role(8, (1, 0.05, 0.02)), 8)
        self.assertEqual(M.role(2, (1, 0.24, 0.46)), 2)


if __name__ == "__main__":
    unittest.main()
