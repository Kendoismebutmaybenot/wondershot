"""Reading the game's save (host/wonder_achievement_save.c): synthetic game_data.sav files in Python check each achievement
rule, thresholds, missing fields and header orders; random truncation and byte flipping under ASan/UBSan when available.
No real save or game data is in this repository.

    python -I -B tests/test_wonder_achievement_save.py [--cc clang]
"""
import os
import random
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import wonder_title_button  # noqa: E402

mm3 = wonder_title_button.mm3
RUN_ALL_ARGS = ["--cc", "{cc}"]

# Stored hashes (the field's hash in the save header; see host/wonder_achievement_save.c). Names that are known as
# murmur3 strings are checked in test_hashes_equal_murmur3_of_known_names.
WORLD_NAMES = {1: "W_Savanna", 2: "W_Naka", 3: "W_Yama", 4: "W_Wa", 5: "W_Sabaku", 6: "W_Kin", 7: "W_Nettai",
               8: "W_Castle", 9: "W_Himitu"}
H_SEEDS = {1: 0xa6140d7c, 2: 0x46721422, 3: 0x4cbd45f6, 4: 0xce0879ed, 5: 0x008c08fe, 6: 0x95a3ed25,
           7: 0x2542d582, 8: 0x122217a2, 9: 0x9878250f}
H_WONDER = {1: 0x6f9dfc59, 2: 0xb161b8ab, 3: 0xcdd48384, 4: 0x5aaa3cf1, 5: 0xd9031404, 6: 0x9afd6f27,
            7: 0xe0ce1f69, 8: 0x92d1845a, 9: 0x8ba1cb58}
H_COINS = {1: 0xa4dbcac9, 2: 0x4ebb08c0, 3: 0x0e079bd1, 4: 0x76c6ed9e, 5: 0x6daa7028, 6: 0x2c5ab3e2,
           7: 0x7278166a, 8: 0x9f6b1bcb, 9: 0x1f2d0da0}
H_POLE = {1: 0x6303c6d1, 2: 0xe1f4956f, 3: 0x1acdef12, 4: 0x572a8a58, 5: 0xb7de5a55, 6: 0x7a283b2d,
          7: 0xe2193823, 8: 0xab53a72b, 9: 0x776ba6e8}
H_CLEAR = {1: 0x0235d948, 2: 0x03722209, 3: 0x6486ee21, 4: 0xb0c3ae80, 5: 0xef8f7386, 6: 0xaeb9e677,
           7: 0x44bda143, 8: 0xdbc2c66f, 9: 0xe4897294}
H_MOTHER = {1: 0x55815859, 3: 0x49abba86, 4: 0xb550d8d6, 5: 0x1dcf7f6e, 6: 0x0d5a3e00, 7: 0xd4660d2b}
H_MEDAL = 0xe237fbc6      # IsGetMedal[6]
H_BELL = 0x37340dee       # 37340dee[6]
H_LASTBOSS = 0x5d3ec9b4   # IsAlreadyLastBossCleared
H_RINRIN = 0x2a86b455     # PartyWorldDemoInfo.IsDoneRinrinFlowerGetDemo[8]
H_FIRSTBOSS = 0x3638ffbc  # PartyWorldDemoInfo.IsDefeatedFirstBoss
H_DECO = 0xd7429d94       # PartyRewardFlowerData.IsGetDecoFlower[30]
H_MARCH = 0x45511c39      # PartyRewardFlowerData.IsGetMarchingFlower[20]
H_BRIGADE = 0xc4fd896b    # 42fe1958.IsClear[85]
H_STANDEES = 0xdcf45353   # 27abe011.GetCount[156]
H_BADGE_A = 0x105df820    # 43ce533e.a065f308[100]
H_BADGE_B = 0xe48a1168    # 43ce533e.390c435c[100]

WORLD_FIELDS = {
    "seeds": (H_SEEDS, False),
    "wonder": (H_WONDER, False),
    "coins": (H_COINS, False),
    "pole": (H_POLE, True),
    "clear": (H_CLEAR, False),
}

# BadgeInfoParam -> BadgeId enum position (BadgeId00 = 0): the 42 IsEnableEquip && !IsAtt ids (25 ordinary + 17 union),
# and the 17 union (IsPartyReward) ids. The 3 attraction-only ids (17, 45, 56) are not in the 42.
MEDAL_BADGES = sorted([35, 34, 29, 0, 39, 42, 8, 53, 14, 9, 46, 28, 49, 47, 32, 40, 55, 54, 58, 57, 21, 19, 4,
                       38, 33, 26, 30, 24, 11, 13, 16, 1, 2, 31, 3, 5, 6, 7, 10, 12, 18, 20])
UNION_BADGES = sorted([1, 2, 3, 5, 6, 7, 10, 11, 12, 13, 16, 18, 20, 24, 26, 30, 31])
ATTRACTION_BADGES = [17, 45, 56]

SECRET_COURSES = [(1, 3), (1, 5), (1, 11), (3, 31), (3, 10), (4, 4), (5, 3), (6, 7), (7, 1), (7, 4)]
EXPERT_COURSES = [(1, 22), (3, 35), (5, 30), (7, 45), (7, 44), (7, 43)]


class Arr:
    def __init__(self, values, bits=False):
        self.values = list(values)
        self.bits = bits


def load_achievements():
    """(id, event, category, target) for each ACH line of host/wonder_achievement_list.h."""
    text = (ROOT / "host" / "wonder_achievement_list.h").read_text(encoding="utf-8")
    out = []
    pat = re.compile(r'^ACH\(\s*(\d+)\s*,\s*"([^"]+)"\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*,\s*([A-Z_]+)\s*,'
                     r'.*?,\s*(\d+)\s*,\s*"[^"]*"\)\s*$')
    for line in text.splitlines():
        if line.startswith("ACH("):
            m = pat.match(line)
            if not m:
                raise AssertionError("cannot parse achievement line: " + line)
            out.append((int(m.group(1)), m.group(2), m.group(3), int(m.group(4))))
    return out


def make_save(fields, order="forward"):
    """A synthetic game_data.sav. fields maps stored hash -> int scalar or Arr (packed bits or 32-bit words)."""
    items = list(fields.items())
    if order == "forward":
        pairs = [(0, 0)] + items
    elif order == "reverse":
        pairs = list(reversed(items)) + [(0, 9)]
    elif order == "mixed":
        mid = len(items) // 2
        pairs = items[:mid] + [(0, 42)] + items[mid:] + [(0, 7)]
    else:
        raise ValueError(order)
    hdr = 0x20 + 8 * len(pairs)
    buf = bytearray(hdr)
    struct.pack_into("<III", buf, 0, 0x01020304, 1, hdr)
    for k, (h, spec) in enumerate(pairs):
        pos = 0x20 + 8 * k
        if h == 0:
            struct.pack_into("<II", buf, pos, 0, spec)
        elif isinstance(spec, Arr):
            off = len(buf)
            struct.pack_into("<II", buf, pos, h, off)
            buf += struct.pack("<I", len(spec.values))
            if spec.bits:
                data = bytearray((len(spec.values) + 7) // 8)
                for i, v in enumerate(spec.values):
                    if v:
                        data[i >> 3] |= 1 << (i & 7)
                buf += data
            else:
                buf += b"".join(struct.pack("<I", int(v) & 0xffffffff) for v in spec.values)
            while len(buf) % 4:
                buf.append(0)
        else:
            struct.pack_into("<II", buf, pos, h, int(spec) & 0xffffffff)
    return bytes(buf)


def world_save(data, extra=None):
    """world_save({"seeds": {1: [...]}, ...}, {hash: scalar/Arr}) -> fields for make_save."""
    fields = {}
    for name, (hmap, bits) in WORLD_FIELDS.items():
        for w, vals in data.get(name, {}).items():
            fields[hmap[w]] = Arr(vals, bits=bits)
    if extra:
        fields.update(extra)
    return fields


def distribute_seeds(total):
    seeds = {w: [0] * 81 for w in range(1, 10)}
    wonder = {w: [0] * 81 for w in range(1, 10)}
    left = total
    for w in range(1, 10):
        for i in range(81):
            if w == 9 and i == 10:
                continue
            if left <= 0:
                break
            n = min(32, left)
            seeds[w][i] = (1 << n) - 1
            left -= n
            if left > 0:
                wonder[w][i] = 1
                left -= 1
        if left <= 0:
            break
    assert left == 0, "seed total too large for the synthetic arrays"
    return {"seeds": seeds, "wonder": wonder}


def distribute_coins(total):
    coins = {w: [0] * 81 for w in range(1, 10)}
    left = total
    for w in range(1, 10):
        for i in range(81):
            if w == 9 and i == 10:
                continue
            if left <= 0:
                break
            n = min(3, left)
            coins[w][i] = (1 << n) - 1
            left -= n
        if left <= 0:
            break
    assert left == 0, "coin total too large for the synthetic arrays"
    return {"coins": coins}


def distribute_poles(total):
    pole = {w: [0] * 81 for w in range(1, 10)}
    left = total
    for w in range(1, 10):
        for i in range(81):
            if w == 9 and i == 10:
                continue
            if left <= 0:
                break
            pole[w][i] = 1
            left -= 1
        if left <= 0:
            break
    assert left == 0, "pole total too large for the synthetic arrays"
    return {"pole": pole}


def clear_for(courses, positions):
    """clear arrays (word UIntArray) with one course per position set to the given bcd070ea value."""
    arrays = {}
    for (w, i), value in zip(positions, courses):
        if w not in arrays:
            arrays[w] = [0] * 81
        arrays[w][i] = value
    return arrays


DRIVER = r"""
#include "wonder_achievement_save.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

static const uint32_t TARGET[HOS_ACH_COUNT] = {
#define ACH_CAT(id, title, icon)
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon) target,
#include "wonder_achievement_list.h"
};

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--batch") == 0) {
#ifdef _WIN32
        _setmode(_fileno(stdin), _O_BINARY);
#endif
        unsigned char h[4];
        unsigned long long cases = 0, ok_count = 0, fail_count = 0;
        while (fread(h, 1, 4, stdin) == 4) {
            uint32_t n = (uint32_t)h[0] | ((uint32_t)h[1] << 8) | ((uint32_t)h[2] << 16) | ((uint32_t)h[3] << 24);
            if (n > (1u << 28)) return 4;
            uint8_t *b = malloc(n ? n : 1);
            if (!b) return 4;
            if (n && fread(b, 1, n, stdin) != n) { free(b); return 5; }
            uint32_t have[HOS_ACH_COUNT];
            int ok = hos_ach_save_read(b, n, have);
            if (ok != 0 && ok != 1) return 6;
            if (ok) {
                ok_count++;
                for (int i = 0; i < HOS_ACH_COUNT; i++)
                    if (have[i] != 0xffffffffu && have[i] > TARGET[i]) return 7;
            } else {
                fail_count++;
            }
            cases++;
            free(b);
        }
        if (!feof(stdin)) return 8;
        printf("%llu %llu %llu\n", cases, ok_count, fail_count);
        return 0;
    }
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 3;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return 3; }
    long len = ftell(f);
    if (len < 0) { fclose(f); return 3; }
    if (fseek(f, 0, SEEK_SET) != 0) { fclose(f); return 3; }
    uint8_t *b = malloc((size_t)len ? (size_t)len : 1);
    if (!b) { fclose(f); return 3; }
    if (len > 0 && fread(b, 1, (size_t)len, f) != (size_t)len) { free(b); fclose(f); return 3; }
    fclose(f);
    uint32_t have[HOS_ACH_COUNT];
    int ok = hos_ach_save_read(b, (size_t)len, have);
    printf("%d", ok);
    if (ok) for (int i = 0; i < HOS_ACH_COUNT; i++) printf(" %u", have[i]);
    printf("\n");
    free(b);
    return 0;
}
"""


def find_cc():
    raw = os.environ.get("CC")
    if raw:
        if os.path.isfile(raw) or shutil.which(raw):
            cmd = [raw]
        else:
            cmd = shlex.split(raw, posix=(os.name != "nt"))
        if cmd and (os.path.isfile(cmd[0]) or shutil.which(cmd[0])):
            return cmd
        return []
    for name in ("cc", "gcc", "clang"):
        path = shutil.which(name)
        if path:
            return [path]
    return []


class AchievementSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cc = find_cc()
        if not cls.cc:
            raise unittest.SkipTest("needs a C compiler (set CC or pass --cc)")
        cls.ach = load_achievements()
        if [a[0] for a in cls.ach] != list(range(1, 49)):
            raise AssertionError("unexpected achievement ids: %r" % ([a[0] for a in cls.ach],))
        cls.id_event = {a[0]: a[1] for a in cls.ach}
        cls.sentinels = {a[1] for a in cls.ach
                         if (a[2] == "CHALLENGE" and a[1] != "final_final") or a[2] in ("COINS", "TOGETHER")}
        assert len(cls.sentinels) == 14
        cls.tmp_obj = tempfile.TemporaryDirectory(prefix="wonder-ach-save-")
        cls.addClassCleanup(cls.tmp_obj.cleanup)
        cls.tmp = Path(cls.tmp_obj.name)
        cls.driver = cls.tmp / "driver.c"
        cls.driver.write_text(DRIVER, encoding="utf-8")
        cls.env = dict(os.environ)
        cc0 = Path(cls.cc[0])
        if cc0.parent:
            cls.env["PATH"] = str(cc0.parent) + os.pathsep + cls.env.get("PATH", "")
        exe_suffix = ".exe" if os.name == "nt" else ""
        cls.exe = cls.tmp / ("ach_save" + exe_suffix)
        cls._build(cls.exe, [])
        # ASan/UBSan when the compiler and runtime support them. On Windows clang keeps the ASan DLL in its resource
        # directory; put that on PATH for the sanitized executable.
        cls.san_env = dict(cls.env)
        try:
            rr = subprocess.run(cls.cc + ["--print-resource-dir"], env=cls.env, capture_output=True, text=True,
                                timeout=20)
            if rr.returncode == 0 and rr.stdout.strip():
                res = Path(rr.stdout.strip())
                for sub in ("lib/windows", "lib/linux", "lib/x86_64-unknown-linux-gnu", "lib64", "lib"):
                    if (res / sub).is_dir():
                        cls.san_env["PATH"] = str(res / sub) + os.pathsep + cls.san_env.get("PATH", "")
        except (OSError, subprocess.SubprocessError):
            pass
        cls.san_exe = None
        if os.environ.get("ACH_SAVE_NO_SANITIZER") != "1":
            probe_exe = cls.tmp / ("ach_save_san" + exe_suffix)
            flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
            try:
                cls._build(probe_exe, flags, check=False)
            except AssertionError:
                pass
            else:
                probe = cls.tmp / "probe.bin"
                probe.write_bytes(make_save({H_LASTBOSS: 1}))
                try:
                    r = subprocess.run([str(probe_exe), str(probe)], env=cls.san_env, capture_output=True, text=True,
                                       timeout=20)
                    parts = r.stdout.split()
                    if r.returncode == 0 and len(parts) == 49 and parts[0] == "1":
                        cls.san_exe = probe_exe
                except (OSError, subprocess.SubprocessError):
                    pass
        cls.case_no = 0

    @classmethod
    def _build(cls, exe, extra, check=True):
        cmd = cls.cc + ["-std=c99", "-Wall", "-Wextra", "-Werror", "-D_CRT_SECURE_NO_WARNINGS",
                        "-I" + str(ROOT / "host")] + extra
        cmd += [str(cls.driver), str(ROOT / "host" / "wonder_achievement_save.c"), "-o", str(exe)]
        r = subprocess.run(cmd, env=cls.env, capture_output=True, text=True)
        if check:
            assert r.returncode == 0, "compile failed:\n%s%s" % (r.stdout, r.stderr)
        else:
            assert r.returncode == 0, r.stderr
        return exe

    def run_raw(self, data, exe=None):
        p = self.tmp / ("case_%d.bin" % self.case_no)
        self.case_no += 1
        p.write_bytes(data)
        r = subprocess.run([str(exe or self.exe), str(p)], env=self.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        parts = r.stdout.split()
        rc = int(parts[0])
        vals = [int(x) for x in parts[1:]]
        if rc:
            self.assertEqual(len(vals), len(self.ach))
            self.check_counts(vals)
        else:
            self.assertEqual(vals, [])
        return rc, vals

    def check_counts(self, vals):
        for aid, event, category, target in self.ach:
            v = vals[aid - 1]
            if event in self.sentinels:
                self.assertEqual(v, 0xffffffff, event)
            else:
                self.assertNotEqual(v, 0xffffffff, event)
                self.assertLessEqual(v, target, event)

    def read_fields(self, fields, order="forward"):
        return self.run_raw(make_save(fields, order))

    def named(self, vals):
        return {self.id_event[aid]: vals[aid - 1] for aid in range(1, 49)}

    def read_named(self, fields, order="forward"):
        rc, vals = self.read_fields(fields, order)
        self.assertEqual(rc, 1)
        return self.named(vals)

    def world(self, data, extra=None, order="forward"):
        return self.read_named(world_save(data, extra), order)

    # ---- hashes and file shape ------------------------------------------------------------------------------------

    def test_hashes_equal_murmur3_of_known_names(self):
        self.assertEqual(mm3(b"IsGetMedal"), H_MEDAL)
        self.assertEqual(mm3(b"IsAlreadyLastBossCleared"), H_LASTBOSS)
        self.assertEqual(mm3(b"PartyWorldDemoInfo.IsDoneRinrinFlowerGetDemo"), H_RINRIN)
        self.assertEqual(mm3(b"PartyWorldDemoInfo.IsDefeatedFirstBoss"), H_FIRSTBOSS)
        self.assertEqual(mm3(b"PartyRewardFlowerData.IsGetDecoFlower"), H_DECO)
        self.assertEqual(mm3(b"PartyRewardFlowerData.IsGetMarchingFlower"), H_MARCH)
        for w, h in H_MOTHER.items():
            self.assertEqual(mm3((WORLD_NAMES[w] + ".IsGetMotherSeed").encode()), h, w)

    def test_empty_valid_save_is_all_zero_and_sentinels(self):
        rc, vals = self.run_raw(make_save({}))
        self.assertEqual(rc, 1)
        named = self.named(vals)
        for event in self.sentinels:
            self.assertEqual(named[event], 0xffffffff, event)
        for event in self.id_event.values():
            if event not in self.sentinels:
                self.assertEqual(named[event], 0, event)

    def test_header_orders_give_the_same_counts(self):
        seeds = {w: [0] * 81 for w in range(1, 10)}
        wonder = {w: [0] * 81 for w in range(1, 10)}
        seeds[1][2] = 0b111
        wonder[1][2] = 1
        seeds[3][31] = 0b11
        wonder[9][1] = 1
        coins = {1: [0] * 81}
        coins[1][2] = 7
        pole = {1: [0] * 81}
        pole[1][2] = 1
        clear = {1: [0] * 81, 9: [0] * 81}
        clear[1][2] = 3
        clear[9][1] = 1
        clear[9][10] = 1
        fields = world_save({"seeds": seeds, "wonder": wonder, "coins": coins, "pole": pole, "clear": clear}, {
            H_MEDAL: Arr([0, 1, 0, 1, 0, 0], bits=True),
            H_BELL: Arr([0, 0, 1, 0, 0, 0], bits=True),
            H_MOTHER[1]: 1,
            H_MOTHER[7]: 1,
            H_LASTBOSS: 1,
            H_RINRIN: Arr([0, 1, 0, 0, 0, 0, 0, 0], bits=True),
            H_FIRSTBOSS: 0,
            H_DECO: Arr([1] * 5, bits=True),
            H_MARCH: Arr([1] * 3, bits=True),
            H_BRIGADE: Arr([0, 1, 1, 1], bits=True),
            H_STANDEES: Arr([1] * 20, bits=False),
            H_BADGE_A: Arr([1] * 10, bits=True),
            H_BADGE_B: Arr([0] * 10, bits=True),
        })
        base = self.read_named(fields, "forward")
        for order in ("reverse", "mixed"):
            self.assertEqual(self.read_named(fields, order), base, order)
        self.assertEqual(base["story_first_course"], 1)
        self.assertEqual(base["special_first"], 1)
        self.assertEqual(base["final_final"], 1)
        self.assertEqual(base["story_world_1"], 1)
        self.assertEqual(base["story_world_6"], 1)

    def test_rejects_bad_headers_and_offsets(self):
        good = make_save({H_LASTBOSS: 1, H_STANDEES: Arr([1, 0, 1], bits=False)})
        self.assertEqual(self.run_raw(good)[0], 1)
        self.assertEqual(self.run_raw(b"")[0], 0)
        self.assertEqual(self.run_raw(b"\x04\x03\x02\x01")[0], 0)
        # magic
        bad = bytearray(good)
        bad[0] ^= 1
        self.assertEqual(self.run_raw(bytes(bad))[0], 0)
        # version
        bad = bytearray(good)
        struct.pack_into("<I", bad, 4, 2)
        self.assertEqual(self.run_raw(bytes(bad))[0], 0)
        # header length below 0x20, unaligned, past the file, absurd
        for hdr in (0, 0x1f, 0x21, 0x24, len(good) + 8, 0x200000):
            bad = bytearray(good)
            struct.pack_into("<I", bad, 8, hdr)
            self.assertEqual(self.run_raw(bytes(bad))[0], 0, hdr)
        # an array field's offset past the end, and count reading past the end
        self.assertEqual(self.run_raw(make_save({H_STANDEES: Arr([1], bits=False)})[:0x20 + 16])[0], 0)
        base = bytearray(make_save({H_STANDEES: Arr([1, 2, 3], bits=False)}))
        pair_at = 0x20 + 8  # marker first, then the field
        struct.pack_into("<I", base, pair_at + 4, len(base) + 100)
        self.assertEqual(self.run_raw(bytes(base))[0], 0)
        base = bytearray(make_save({H_STANDEES: Arr([1, 2, 3], bits=False)}))
        struct.pack_into("<I", base, pair_at + 4, len(base) - 2)  # count itself does not fit
        self.assertEqual(self.run_raw(bytes(base))[0], 0)
        base = bytearray(make_save({H_STANDEES: Arr([1, 2, 3], bits=False)}))
        off = struct.unpack_from("<I", base, pair_at + 4)[0]
        struct.pack_into("<I", base, off, 0xffffffff)  # count claims 4 billion entries
        self.assertEqual(self.run_raw(bytes(base))[0], 0)
        struct.pack_into("<I", base, off, 4)  # count 4 but only 3 words follow
        self.assertEqual(self.run_raw(bytes(base))[0], 0)
        # BoolArray count too large for the bytes left
        base = bytearray(make_save({H_POLE[1]: Arr([1] * 81, bits=True)}))
        off = struct.unpack_from("<I", base, 0x28 + 4)[0]
        struct.pack_into("<I", base, off, 0xffffffff)
        self.assertEqual(self.run_raw(bytes(base))[0], 0)

    def test_short_arrays_read_only_their_count(self):
        clear = {1: [1, 1]}  # courses 0 and 1 only
        coins = {1: [1, 1]}
        got = self.world({"clear": clear, "coins": coins})
        self.assertEqual(got["story_first_course"], 1)
        got = self.world({"clear": {1: [1]}, "coins": {1: []}})
        self.assertEqual(got["story_first_course"], 0)
        got = self.world({"pole": {1: [1, 1]}})
        self.assertEqual(got["poles_20"], 2)
        got = self.world({"seeds": {1: [1, 1]}, "wonder": {1: [1, 1]}})
        self.assertEqual(got["seeds_30"], 4)

    # ---- story ---------------------------------------------------------------------------------------------------

    def test_story_first_course_only_a_real_course(self):
        for w, i in ((1, 1), (1, 60), (1, 79)):
            clear = {w: [0] * 81}
            clear[w][i] = 1
            coins = {w: [0] * 81}
            self.assertEqual(self.world({"clear": clear, "coins": coins})["story_first_course"], 0)
        # the first course (W1 no. 2) keeps no coins when it is cleared without a 10-flower coin: its clear is enough
        self.assertEqual(self.world({"clear": {1: [0, 0, 1] + [0] * 78}, "coins": {1: [0] * 81}})["story_first_course"], 1)
        for w, i in ((1, 2), (2, 40), (9, 10)):
            clear = {w: [0] * 81}
            clear[w][i] = 1
            coins = {w: [0] * 81}
            coins[w][i] = 1
            self.assertEqual(self.world({"clear": clear, "coins": coins})["story_first_course"], 1)
        # bit 1 only (secret exit) is not a clear; bit 0 with no coin field is not a goal-pole course
        clear = {1: [0] * 81}
        clear[1][2] = 2
        self.assertEqual(self.world({"clear": clear, "coins": {1: [7] * 81}})["story_first_course"], 0)
        clear[1][2] = 0
        clear[1][3] = 1
        self.assertEqual(self.world({"clear": clear})["story_first_course"], 0)

    def test_story_worlds_and_bowser(self):
        for event, w in (("story_world_1", 1), ("story_world_2", 3), ("story_world_3", 4),
                         ("story_world_4", 5), ("story_world_5", 6), ("story_world_6", 7)):
            got = self.read_named({H_MOTHER[w]: 1})
            self.assertEqual(got[event], 1, event)
            for other in ("story_world_1", "story_world_2", "story_world_3", "story_world_4",
                          "story_world_5", "story_world_6"):
                if other != event:
                    self.assertEqual(got[other], 0, (event, other))
        got = self.read_named({H_LASTBOSS: 1})
        self.assertEqual(got["story_bowser"], 1)
        self.assertEqual(self.read_named({H_LASTBOSS: 0})["story_bowser"], 0)

    # ---- seeds, coins, poles -------------------------------------------------------------------------------------

    def test_seeds_thresholds_and_clamping(self):
        for total in (0, 1, 29, 30, 31, 119, 120, 121, 223, 224, 225, 500):
            got = self.world(distribute_seeds(total))
            self.assertEqual(got["seeds_30"], min(total, 30), total)
            self.assertEqual(got["seeds_120"], min(total, 120), total)
            self.assertEqual(got["seeds_all"], min(total, 224), total)

    def test_seeds_points_and_w9_c10(self):
        seeds = {w: [0] * 81 for w in range(1, 10)}
        wonder = {w: [0] * 81 for w in range(1, 10)}
        seeds[1][2] = 0b101        # 2
        wonder[1][2] = 7           # 1, not 3
        seeds[9][10] = 0xffffffff  # excluded
        wonder[9][10] = 1          # excluded
        got = self.world({"seeds": seeds, "wonder": wonder})
        self.assertEqual(got["seeds_30"], 3)
        seeds[9][9] = 0xffffffff   # 32 (W9 course 9 counts)
        got = self.world({"seeds": seeds, "wonder": wonder})
        self.assertEqual(got["seeds_30"], 30)
        self.assertEqual(got["seeds_120"], 35)
        self.assertEqual(got["seeds_all"], 35)

    def test_seeds_medal_fallback(self):
        medal = [0, 1, 0, 0, 0, 0]
        got = self.world({"seeds": {1: [0] * 81}}, {H_MEDAL: Arr(medal, bits=True)})
        self.assertEqual(got["seeds_30"], 30)
        self.assertEqual(got["seeds_120"], 120)
        self.assertEqual(got["seeds_all"], 224)
        self.assertEqual(got["flower_coins_50"], 0)
        self.assertEqual(got["poles_20"], 0)
        got = self.world({}, {H_MEDAL: Arr([1, 0, 1, 0, 0, 0], bits=True)})
        self.assertEqual(got["seeds_all"], 0)
        self.assertEqual(got["flower_coins_all"], 303)

    def test_flower_coins_thresholds_and_three_bits(self):
        for total in (0, 1, 49, 50, 51, 301, 302, 303, 304, 1000):
            got = self.world(distribute_coins(total))
            self.assertEqual(got["flower_coins_50"], min(total, 50), total)
            self.assertEqual(got["flower_coins_all"], min(total, 303), total)
        coins = {1: [0] * 81}
        coins[1][2] = 0xf8  # above the 3 bits: counts 0
        coins[1][3] = 0xffffffff  # the 3 bits set: counts 3
        coins[9] = [0] * 81
        coins[9][10] = 7  # excluded
        got = self.world({"coins": coins})
        self.assertEqual(got["flower_coins_50"], 3)
        self.assertEqual(got["flower_coins_all"], 3)

    def test_flower_coins_medal_fallback(self):
        got = self.world({}, {H_MEDAL: Arr([0, 0, 1, 0, 0, 0], bits=True)})
        self.assertEqual(got["flower_coins_50"], 50)
        self.assertEqual(got["flower_coins_all"], 303)
        self.assertEqual(got["seeds_30"], 0)
        self.assertEqual(got["poles_all"], 0)

    def test_poles_thresholds_packing_and_exclusion(self):
        for total in (0, 1, 19, 20, 21, 87, 88, 89, 300):
            got = self.world(distribute_poles(total))
            self.assertEqual(got["poles_20"], min(total, 20), total)
            self.assertEqual(got["poles_all"], min(total, 88), total)
        pole = {1: [0] * 81, 9: [0] * 81}
        pole[1][70] = 1   # packed byte 8 bit 6
        pole[1][80] = 1   # packed byte 10 bit 0
        pole[9][10] = 1   # excluded
        got = self.world({"pole": pole})
        self.assertEqual(got["poles_20"], 2)
        self.assertEqual(got["poles_all"], 2)

    def test_poles_medal_fallback(self):
        got = self.world({}, {H_MEDAL: Arr([0, 0, 0, 1, 0, 0], bits=True)})
        self.assertEqual(got["poles_20"], 20)
        self.assertEqual(got["poles_all"], 88)
        self.assertEqual(got["seeds_all"], 0)
        self.assertEqual(got["flower_coins_all"], 0)

    # ---- secret exits, special, final-final, expert -----------------------------------------------------------------

    def test_secret_exits_exact_positions(self):
        for k in range(11):
            arrays = clear_for([2] * k, SECRET_COURSES[:k])
            got = self.world({"clear": arrays})
            self.assertEqual(got["secret_exit"], min(k, 1), k)
            self.assertEqual(got["secret_exits_all"], min(k, 10), k)
        # other places with bit 1 do not count
        others = [(1, 2), (1, 60), (4, 60), (4, 61), (6, 11), (9, 10)]
        got = self.world({"clear": clear_for([2] * len(others), others)})
        self.assertEqual(got["secret_exit"], 0)
        self.assertEqual(got["secret_exits_all"], 0)
        # bit 0 only at the ten positions does not count; extra bits with bit 1 count once
        got = self.world({"clear": clear_for([1] * 10, SECRET_COURSES)})
        self.assertEqual(got["secret_exits_all"], 0)
        got = self.world({"clear": clear_for([0xfe] * 10, SECRET_COURSES)})
        self.assertEqual(got["secret_exits_all"], 10)

    def test_special_world_and_final_final(self):
        clear = {9: [0] * 81}
        clear[9][10] = 1
        got = self.world({"clear": clear})
        self.assertEqual(got["special_first"], 0)
        self.assertEqual(got["special_all"], 0)
        self.assertEqual(got["final_final"], 1)
        for k in range(10):
            clear = {9: [0] * 81}
            for i in range(1, k + 1):
                clear[9][i] = 1
            got = self.world({"clear": clear})
            self.assertEqual(got["special_first"], min(k, 1), k)
            self.assertEqual(got["special_all"], k, k)
            self.assertEqual(got["final_final"], 0)
        clear = {9: [0] * 81}
        for i in list(range(1, 10)) + [10, 20]:
            clear[9][i] = 1
        got = self.world({"clear": clear})
        self.assertEqual(got["special_all"], 9)
        self.assertEqual(got["final_final"], 1)
        clear = {9: [0] * 81}
        for i in range(1, 11):
            clear[9][i] = 2  # bit 1 only
        got = self.world({"clear": clear})
        self.assertEqual(got["special_first"], 0)
        self.assertEqual(got["special_all"], 0)
        self.assertEqual(got["final_final"], 0)

    def test_expert_badges_exact_positions(self):
        for k in range(7):
            got = self.world({"clear": clear_for([1] * k, EXPERT_COURSES[:k])})
            self.assertEqual(got["expert_badges"], k, k)
        others = [(1, 21), (3, 34), (5, 31), (7, 42), (9, 10)]
        got = self.world({"clear": clear_for([1] * len(others), others)})
        self.assertEqual(got["expert_badges"], 0)
        got = self.world({"clear": clear_for([2] * 6, EXPERT_COURSES)})
        self.assertEqual(got["expert_badges"], 0)
        got = self.world({"clear": clear_for([3] * 6, EXPERT_COURSES)})
        self.assertEqual(got["expert_badges"], 6)

    # ---- badges and dual badges -----------------------------------------------------------------------------------

    def badge_fields(self, owned_a=(), owned_b=(), bell=None):
        a = [0] * 100
        b = [0] * 100
        for i in owned_a:
            a[i] = 1
        for i in owned_b:
            b[i] = 1
        fields = {H_BADGE_A: Arr(a, bits=True), H_BADGE_B: Arr(b, bits=True)}
        if bell is not None:
            fields[H_BELL] = Arr(bell, bits=True)
        return fields

    def test_badges_42_mask_and_both_arrays(self):
        got = self.read_named(self.badge_fields())
        self.assertEqual(got["badges_8"], 0)
        self.assertEqual(got["badges_all"], 0)
        got = self.read_named(self.badge_fields(MEDAL_BADGES[:7]))
        self.assertEqual(got["badges_8"], 7)
        self.assertEqual(got["badges_all"], 7)
        got = self.read_named(self.badge_fields(MEDAL_BADGES[:8]))
        self.assertEqual(got["badges_8"], 8)
        self.assertEqual(got["badges_all"], 8)
        # split across the two owned arrays, with one id in both: still counted once
        got = self.read_named(self.badge_fields(MEDAL_BADGES[:21], MEDAL_BADGES[20:]))
        self.assertEqual(got["badges_all"], 42)
        self.assertEqual(got["badges_8"], 8)
        # attraction-only ids never count, other ids never count
        got = self.read_named(self.badge_fields(ATTRACTION_BADGES + [15, 59, 60, 63, 99]))
        self.assertEqual(got["badges_all"], 0)
        # all 100 bits of both arrays set still clamps to the 42 that count
        got = self.read_named(self.badge_fields(list(range(100)), list(range(100))))
        self.assertEqual(got["badges_all"], 42)
        self.assertEqual(got["badges_8"], 8)
        self.assertEqual(got["dual_all"], 17)

    def test_badges_medal_fallback_and_dual_17(self):
        # 37340dee[0] gives the full badges achievements, [1] and [2] do not
        got = self.read_named(self.badge_fields(bell=[1, 0, 0, 0, 0, 0]))
        self.assertEqual(got["badges_8"], 8)
        self.assertEqual(got["badges_all"], 42)
        self.assertEqual(got["dual_all"], 0)
        got = self.read_named(self.badge_fields(MEDAL_BADGES[:2], bell=[0, 1, 1, 0, 0, 0]))
        self.assertEqual(got["badges_all"], 2)
        # dual: only the 17 union ids, in either array; ordinary badges do not count
        ordinary = [i for i in MEDAL_BADGES if i not in UNION_BADGES]
        self.assertEqual(len(ordinary), 25)
        got = self.read_named(self.badge_fields(ordinary))
        self.assertEqual(got["dual_first"], 0)
        self.assertEqual(got["dual_all"], 0)
        for k in range(18):
            got = self.read_named(self.badge_fields(UNION_BADGES[:k]))
            self.assertEqual(got["dual_first"], min(k, 1), k)
            self.assertEqual(got["dual_all"], min(k, 17), k)
        got = self.read_named(self.badge_fields([], UNION_BADGES))
        self.assertEqual(got["dual_all"], 17)
        got = self.read_named(self.badge_fields(UNION_BADGES, UNION_BADGES))
        self.assertEqual(got["dual_all"], 17)

    # ---- standees, Bellabel Park, collections ---------------------------------------------------------------------

    def test_standees_thresholds_nonzero_and_fallback(self):
        for k in (0, 1, 11, 12, 13, 155, 156):
            counts = [0] * 156
            for i in range(k):
                counts[i] = 1 if i % 2 == 0 else -5
            got = self.read_named({H_STANDEES: Arr(counts, bits=False)})
            self.assertEqual(got["standees_12"], min(k - (k + 11) // 12, 12), k)
            self.assertEqual(got["standees_all"], min(k, 156), k)
        # a new game holds every character's first one: none of them collected
        got = self.read_named({H_STANDEES: Arr([int(i % 12 == 0) for i in range(156)], bits=False)})
        self.assertEqual((got["standees_12"], got["standees_all"]), (0, 13))
        got = self.read_named({H_STANDEES: Arr([int(i % 12 < 2) for i in range(156)], bits=False)})
        self.assertEqual((got["standees_12"], got["standees_all"]), (12, 26))
        counts = [0] * 156 + [7, 7, 7]
        got = self.read_named({H_STANDEES: Arr(counts, bits=False)})
        self.assertEqual(got["standees_all"], 0)
        got = self.read_named({H_STANDEES: Arr([1] * 156 + [7, 7], bits=False)})
        self.assertEqual(got["standees_all"], 156)
        got = self.read_named({H_BELL: Arr([0, 0, 1, 0, 0, 0], bits=True)})
        self.assertEqual(got["standees_12"], 12)
        self.assertEqual(got["standees_all"], 156)
        got = self.read_named({H_BELL: Arr([1, 1, 0, 1, 1, 1], bits=True)})
        self.assertEqual(got["standees_all"], 0)
        # a shorter array has only its own entries
        got = self.read_named({H_STANDEES: Arr([1] * 5, bits=False)})
        self.assertEqual(got["standees_all"], 5)

    def test_bellabel_koopalings_and_arrive(self):
        got = self.read_named({H_RINRIN: Arr([1, 0, 0, 0, 0, 0, 0, 0], bits=True)})
        self.assertEqual(got["bellabel_koopalings"], 0)
        self.assertEqual(got["bellabel_arrive"], 0)
        got = self.read_named({H_FIRSTBOSS: 1})
        self.assertEqual(got["bellabel_koopalings"], 0)
        self.assertEqual(got["bellabel_arrive"], 1)
        for k in range(8):
            arr = [0] * 8
            for i in range(1, k + 1):
                arr[i] = 1
            got = self.read_named({H_RINRIN: Arr(arr, bits=True)})
            self.assertEqual(got["bellabel_koopalings"], min(k, 7), k)
            self.assertEqual(got["bellabel_arrive"], min(k, 1), k)
        got = self.read_named({H_RINRIN: Arr([1] * 8, bits=True)})
        self.assertEqual(got["bellabel_koopalings"], 7)
        self.assertEqual(got["bellabel_arrive"], 1)

    def test_brigade_decor_band_ranges(self):
        for k in (0, 1, 9, 10, 11, 83, 84):
            arr = [0] * 90
            for i in range(1, k + 1):
                arr[i] = 1
            got = self.read_named({H_BRIGADE: Arr(arr, bits=True)})
            self.assertEqual(got["brigade_10"], min(k, 10), k)
            self.assertEqual(got["brigade_all"], min(k, 84), k)
        # index 0 and indices past 84 are ignored; all bits set clamps at 84
        got = self.read_named({H_BRIGADE: Arr([1] + [0] * 84 + [1] * 5, bits=True)})
        self.assertEqual(got["brigade_all"], 0)
        got = self.read_named({H_BRIGADE: Arr([1] * 90, bits=True)})
        self.assertEqual(got["brigade_all"], 84)
        self.assertEqual(got["brigade_10"], 10)

        for k in (0, 1, 25, 26):
            arr = [0] * 30
            for i in range(k):
                arr[i] = 1
            got = self.read_named({H_DECO: Arr(arr, bits=True)})
            self.assertEqual(got["decor_all"], min(k, 26), k)
        got = self.read_named({H_DECO: Arr([1] * 30, bits=True)})
        self.assertEqual(got["decor_all"], 26)
        got = self.read_named({H_DECO: Arr([0] * 26 + [1] * 4, bits=True)})
        self.assertEqual(got["decor_all"], 0)

        for k in (0, 1, 11, 12):
            arr = [0] * 20
            for i in range(k):
                arr[i] = 1
            got = self.read_named({H_MARCH: Arr(arr, bits=True)})
            self.assertEqual(got["band_all"], min(k, 12), k)
        got = self.read_named({H_MARCH: Arr([1] * 20, bits=True)})
        self.assertEqual(got["band_all"], 12)
        got = self.read_named({H_MARCH: Arr([0] * 12 + [1] * 8, bits=True)})
        self.assertEqual(got["band_all"], 0)

    def test_all_medals(self):
        cases = [
            ([0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0], 0),
            ([1, 0, 0, 0, 1, 1], [0, 0, 0, 1, 1, 1], 1),
            ([1, 1, 0, 1, 1, 1], [1, 0, 1, 1, 1, 1], 5),
            ([0, 0, 0, 0, 1, 1], [1, 0, 0, 0, 0, 0], 1),
            ([1, 1, 1, 1, 0, 0], [1, 1, 1, 0, 0, 0], 7),
            ([1, 1, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1], 7),
        ]
        for medal, bell, want in cases:
            got = self.read_named({H_MEDAL: Arr(medal, bits=True), H_BELL: Arr(bell, bits=True)})
            self.assertEqual(got["all_medals"], want, (medal, bell))

    # ---- random damage under sanitizers ---------------------------------------------------------------------------

    def fuzz_base(self):
        rng = random.Random(0x51A7)
        fields = {}
        for w in range(1, 10):
            n = rng.choice([0, 5, 12, 81])
            fields[H_SEEDS[w]] = Arr([rng.getrandbits(8) for _ in range(n)], bits=False)
            fields[H_WONDER[w]] = Arr([rng.getrandbits(8) for _ in range(n)], bits=False)
            fields[H_COINS[w]] = Arr([rng.getrandbits(8) for _ in range(n)], bits=False)
            fields[H_CLEAR[w]] = Arr([rng.getrandbits(8) for _ in range(n)], bits=False)
            fields[H_POLE[w]] = Arr([rng.getrandbits(1) for _ in range(n)], bits=True)
        for w in H_MOTHER:
            fields[H_MOTHER[w]] = rng.getrandbits(1)
        fields[H_LASTBOSS] = rng.getrandbits(1)
        fields[H_FIRSTBOSS] = rng.getrandbits(1)
        for h, n, bits in ((H_MEDAL, 6, True), (H_BELL, 6, True), (H_RINRIN, 8, True), (H_DECO, 30, True),
                           (H_MARCH, 20, True), (H_BRIGADE, 85, True), (H_STANDEES, 156, False),
                           (H_BADGE_A, 100, True), (H_BADGE_B, 100, True)):
            fields[h] = Arr([rng.getrandbits(1) for _ in range(n)], bits=bits)
        return make_save(fields, "forward")

    def test_random_truncation_and_byte_flips_under_sanitizers(self):
        base = self.fuzz_base()
        rc, _ = self.run_raw(base)
        self.assertEqual(rc, 1)
        rng = random.Random(0xBAD5EED)
        cases = [base]
        # every truncation of the base save
        for n in range(len(base)):
            cases.append(base[:n])
        # single and multi-byte damage anywhere
        for _ in range(3000):
            b = bytearray(base)
            for __ in range(rng.choice([1, 1, 1, 2, 3, 8])):
                i = rng.randrange(len(b))
                kind = rng.randrange(4)
                if kind == 0:
                    b[i] ^= 1 << rng.randrange(8)
                elif kind == 1:
                    b[i] = rng.randrange(256)
                elif kind == 2:
                    b[i] = rng.choice([0, 1, 2, 0x7f, 0x80, 0xff])
                else:
                    b[i] = 0
            cases.append(bytes(b))
        # random junk, half of it with a plausible header
        for _ in range(400):
            n = rng.randrange(0, 300)
            b = bytearray(rng.getrandbits(8) for _ in range(n))
            if len(b) >= 12 and rng.random() < 0.5:
                hdr = rng.choice([0x20, 0x28, len(b), rng.randrange(0, len(b) + 20)])
                struct.pack_into("<III", b, 0, 0x01020304, 1, hdr)
            cases.append(bytes(b))
        payload = b"".join(struct.pack("<I", len(c)) + c for c in cases)
        exe = self.san_exe or self.exe
        env = dict(self.san_env if self.san_exe else self.env)
        env.setdefault("ASAN_OPTIONS", "detect_leaks=0")
        env.setdefault("UBSAN_OPTIONS", "halt_on_error=1")
        r = subprocess.run([str(exe), "--batch"], input=payload, env=env, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-4000:])
        out = r.stdout.decode("ascii").split()
        self.assertEqual(len(out), 3, r.stdout)
        got_cases, oks, fails = map(int, out)
        self.assertEqual(got_cases, len(cases))
        self.assertGreater(oks, 0)
        self.assertGreater(fails, 0)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        if at + 1 < len(sys.argv):
            os.environ["CC"] = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
