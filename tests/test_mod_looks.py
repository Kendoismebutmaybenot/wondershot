"""A mod put into the folder by hand: does it only change how the game looks? host/mod_looks.h (the game's answer) against
nx2/mod_convert.py's looks_only (the Builder's).

All files here are made up, no game data. Compiles the header alone and asks both about:
- models with other textures, materials, shapes and switched parts (looks), with another, moved or added bone, another
  movement, length or name of an animation (not), and one the game does not have (not);
- the same model laid out in another order in the file (looks), and records that point at each other;
- textures, layouts, effects and archives of them, the game's own files again in any folder, and files elsewhere;
- damaged files, cut short or with changed bytes: never a read outside the file (where the compiler has a sanitizer).

    python -I -B tests/test_mod_looks.py [--cc gcc] [--game <install folder> [--part 1/4]]

--game: also every model (or every fourth) of an own install against itself, changed copies of it and the next model.
"""
import argparse
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

RUN_ALL_ARGS = ["--cc", "{cc}"]
RUN_ALL_MODULES = ["zstandard"]

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import mod_convert  # noqa: E402
import mod_formats as formats  # noqa: E402

MAIN = r"""
#include "mod_looks.h"
#include <stdio.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
static uint8_t *take(uint32_t n) {   /* (exactly its size: a read past the end is one past the allocation) */
    uint8_t *b = (uint8_t *)malloc(n ? n : 1);
    if (!b || fread(b, 1, n, stdin) != n) exit(3);
    return b;
}
int main(void) {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    uint32_t n[3];
    while (fread(n, 4, 3, stdin) == 3) {   /* {the name's bytes with its 0, the mod's file, the game's or ~0 for none} */
        char *key = (char *)take(n[0]);
        uint8_t *mod = take(n[1]), *own = n[2] == ~0u ? NULL : take(n[2]);
        putchar('0' + mod_looks(key, mod, n[1], own, own ? n[2] : 0));
        free(key), free(mod), free(own);
    }
    return 0;
}
"""


def bfres(bones=(("root", "", 0.0), ("hand", "root", 1.0)), walk=b"walk", names=("Walk",), frames=20, shape=b"shape", swap=False,
          loop=True, shown=b"on"):
    """A model file with what the rules look at: models, bones, animations and the table of its pointers"""
    d, pointers, texts = bytearray(0x100), [], {}

    def pointer(at, to):
        struct.pack_into("<Q", d, at, to)
        if to:
            pointers.append(at)

    def add(data):
        while len(d) % 8:
            d.append(0)
        d.extend(data)
        return len(d) - len(data)

    def text(s):
        if s not in texts:
            texts[s] = add(struct.pack("<H", len(s)) + s.encode() + b"\0")
        return texts[s]

    def dictionary(items):
        at = add(struct.pack("<II", 0, len(items)) + bytes(0x18 + 16 * len(items)))
        for i, n in enumerate(items):
            pointer(at + 0x20 + 16 * i, text(n))
        return at

    d[:16] = b"FRES    \2\3\x0a\0\xff\xfe\0\0"

    def models():
        at, skeleton = add(b"FMDL" + bytes(0x74)), add(b"FSKL" + bytes(0x44))
        first = add(bytes(0x58 * len(bones)))
        for i, (name, parent, x) in enumerate(bones):
            pointer(first + 0x58 * i, text(name))
            struct.pack_into("<h", d, first + 0x58 * i + 0x22, next((k for k, b in enumerate(bones) if b[0] == parent), -1))
            struct.pack_into("<10f", d, first + 0x58 * i + 0x30, 1, 1, 1, 0, 0, 0, 1, x, 0, 0)
        pointer(at + 0x18, skeleton), pointer(at + 0x20, add(shape)), pointer(skeleton + 0x10, first)
        struct.pack_into("<H", d, skeleton + 0x38, len(bones))
        pointer(0x28, at), pointer(0x30, dictionary(["Body"]))

    def animations():
        at = add((b"FSKA" + bytes(0x4C)) * len(names))
        for i, _ in enumerate(names):
            curve, back = add(walk + bytes(-len(walk) % 8) + bytes(8)), add(b"track" + bytes(11))
            pointer(at + 0x50 * i + 0x20, curve), pointer(at + 0x50 * i + 0x28, back)
            pointer(curve + len(walk) + -len(walk) % 8, back)
            if loop:
                pointer(back + 8, curve)
        pointer(0x58, at), pointer(0x60, dictionary(names))

    for step in (animations, models) if swap else (models, animations):
        step()
    for table, kind, size, count in ((0x68, b"FMAA", 0x70, 0x58), (0x78, b"FBVS", 0x60, 0x50)):
        at = add(kind + bytes(size - 4))
        struct.pack_into("<I", d, at + count, frames)
        d[at + 0x10:at + 0x10 + len(shown)] = shown
        pointer(table, at), pointer(table + 8, dictionary(["Idle"]))
    add(b"")
    end = len(d)
    struct.pack_into("<I", d, 0x18, end)
    return bytes(d) + b"_RLT" + struct.pack("<III", end, 1, 0) + struct.pack("<QIIII", 0, 0, end, 0, len(pointers)) + \
        b"".join(struct.pack("<IHBB", p, 1, 1, 0) for p in pointers)


def sarc(files):
    names = b"".join(n.encode() + bytes(4 - len(n) % 4) for n in files)
    at, data, nodes = 0, b"", b""
    for n, body in files.items():
        nodes += struct.pack("<4I", 0, 0x01000000 | at // 4, len(data), len(data) + len(body))
        at, data = at + len(n) + 4 - len(n) % 4, data + body + bytes(-len(body) % 8)
    head = b"SFAT" + struct.pack("<HHI", 12, len(files), 0x65) + nodes + b"SFNT" + struct.pack("<HH", 8, 0) + names
    start = 20 + len(head) + (-(20 + len(head)) % 8)
    return b"SARC" + struct.pack("<HHIII", 20, 0xFEFF, start + len(data), start, 0x100) + head + bytes(start - 20 - len(head)) + data


def builder(key, mod, own):
    """mod_convert.looks_only without an install"""
    c = mod_convert.Converter(SimpleNamespace(lower={key: key} if own is not None else {}, read=lambda name: {key: own}[name], sizes=None), None)
    return mod_convert.looks_only(c, SimpleNamespace(read_bytes=lambda: mod), key)


def ask(exe, cases):
    data = b"".join(struct.pack("<III", len(k) + 1, len(m), 0xFFFFFFFF if o is None else len(o)) + k.encode() + b"\0" + m + (o or b"")
                    for k, m, o in cases)
    r = subprocess.run([str(exe)], input=data, capture_output=True)
    if r.returncode or len(r.stdout) != len(cases):
        sys.exit("test_mod_looks: the program ended with %d after %d of %d\n%s" % (r.returncode, len(r.stdout), len(cases), r.stderr.decode()[-3000:]))
    return [c == 0x31 for c in r.stdout]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    p.add_argument("--game", type=Path)
    p.add_argument("--part", default="1/1")
    a = p.parse_args()
    game, model = bfres(), "model/a.bfres.zs"
    if b"_RLT" not in game:
        sys.exit("test_mod_looks: no model")
    bones = (("root", "", 0.0), ("hand", "root", 1.0))
    texture, layout, other = b"BNTX" + bytes(60), b"FLYT" + bytes(60), b"YB\7\0" + bytes(60)
    pack = {"a.bflyt": layout, "b.bntx": texture, "c.byml": other}
    lost = bytearray(game)
    struct.pack_into("<Q", lost, struct.unpack_from("<Q", game, 0x28)[0] + 0x20, 1 << 40)   # (the shapes': no rule follows it)
    lost = bytes(lost)
    cases = [   # (what, name, the mod's file, the game's, only looks)
        ("another shape", model, bfres(shape=b"a longer shape"), game, True),
        ("other parts shown", model, bfres(shown=b"off"), game, True),
        ("another order in the file", model, bfres(swap=True), game, True),
        ("a bone a hair away", model, bfres(bones=(bones[0], ("hand", "root", 1.001))), game, True),
        ("a bone less", model, bfres(bones=bones[:1]), game, True),
        ("a bone moved", model, bfres(bones=(bones[0], ("hand", "root", 1.5))), game, False),
        ("a bone that is no number", model, bfres(bones=(bones[0], ("hand", "root", float("inf")))), game, False),
        ("a bone more", model, bfres(bones=(*bones, ("hat", "hand", 1.0))), game, False),
        ("a bone on another", model, bfres(bones=(bones[0], ("hand", "", 1.0))), game, False),
        ("another movement", model, bfres(walk=b"jump"), game, False),
        ("a movement more", model, bfres(names=("Walk", "Run")), game, False),
        ("a movement less", model, bfres(names=()), game, False),
        ("another name", model, bfres(names=("Run",)), game, False),
        ("a longer animation", model, bfres(frames=21), game, False),
        ("no way back between two records", model, bfres(loop=False), game, False),
        ("a model the game has not", model, bfres(), None, False),
        ("a model elsewhere", "pack/a.bfres.zs", bfres(shape=b"new"), game, False),
        ("textures", "model/a.bntx.zs", texture, None, True),
        ("textures elsewhere", "stage/a.bntx", texture, other, False),
        ("a layout", "layout/a.blarc.zs", sarc({**pack, "a.bflyt": layout + b"new", "d.bflan": b"FLAN" + bytes(9)}), sarc(pack), True),
        ("a layout's archive in another order", "layout/a.blarc.zs", sarc(dict(reversed(pack.items()))), sarc(pack), True),
        ("other data in a layout", "layout/a.blarc.zs", sarc({**pack, "c.byml": other + b"new"}), sarc(pack), False),
        ("a model in an archive", "model/a.pack.zs", sarc({"m": bfres(shape=b"new")}), sarc({"m": game}), True),
        ("a moved one in an archive", "model/a.pack.zs", sarc({"m": bfres(walk=b"jump")}), sarc({"m": game}), False),
        ("an effect", "effect/a.esetb.byml.zs", b"anything at all", b"else", True),
        ("a tiny effect", "env/a.bin", b"on", b"off", True),
        ("the game's own file", "stage/a.byml.zs", other, other, True),
        ("a changed course", "stage/a.byml.zs", other + b"new", other, False),
        ("a new course", "stage/a.byml.zs", other, None, False),
        ("a pointer out of the file", model, lost, game, False),
        ("an empty file", model, b"", game, False),
    ]
    with tempfile.TemporaryDirectory(prefix="mod-looks-") as tmp:
        src, exe = Path(tmp) / "main.c", Path(tmp) / ("looks.exe" if os.name == "nt" else "looks")
        src.write_text(MAIN, encoding="utf-8")
        build = [a.cc, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "host"), str(src), "-o", str(exe)]
        safe = subprocess.run([*build, "-fsanitize=address,undefined", "-fno-sanitize-recover=all"], capture_output=True).returncode == 0
        if not safe:
            subprocess.run(build, check=True)
        found = ask(exe, [c[1:4] for c in cases])
        bad = ["%s: the game says %s" % (c[0], f) for c, f in zip(cases, found, strict=True) if f != c[4]]
        bad += ["%s: the Builder says %s" % (c[0], not c[4]) for c in cases if builder(*c[1:4]) != c[4]]
        if bad:
            sys.exit("test_mod_looks: " + "; ".join(bad))

        rng, damaged = random.Random(1), []
        for what in (game, sarc(pack), sarc({"m": game})):
            for _ in range(700):
                body = bytearray(what[:rng.randrange(len(what))] if rng.random() < 0.3 else what)
                for _ in range(rng.randrange(1, 4) if body else 0):
                    body[rng.randrange(len(body))] = rng.choice((0, 1, 0x7F, 0x80, 0xFF, rng.randrange(256)))
                pair = (bytes(body), what) if rng.random() < 0.7 else (what, bytes(body))
                damaged.append((model, *pair))
        ask(exe, damaged)
        print("PASS: %d files judged alike by the game and the Builder; %d damaged ones read safely%s" % (
            len(cases), len(damaged), "" if safe else " (no sanitizer here)"))
        if a.game:
            real(exe, a.game, *map(int, a.part.split("/")))


def real(exe, install, part, parts):
    with mod_convert.Game(install) as game:
        names = sorted(n for n in game.lower.values() if n.startswith("Model/") and ".bfres" in n)[part - 1::parts]
        rng, before, count, looks, differ = random.Random(2), None, 0, 0, []
        for name in names:
            own = formats.unpack(game.read(name))
            changed = bytearray(own)
            for _ in range(3):
                changed[rng.randrange(0x100, len(own))] ^= 1
            cases = [(name.lower(), bytes(changed), own)] + ([(name.lower(), before, own)] if before else []) + [(name.lower(), own + b"\0", own)]
            for case, said in zip(cases, ask(exe, cases), strict=True):
                count, looks = count + 1, looks + said
                if builder(*case) != said:
                    differ.append("%s (%d: the game says %s)" % (name, cases.index(case), said))
            before = own
    print("%d models, %d asked, %d only looks, %d answered differently" % (len(names), count, looks, len(differ)), *differ[:20], sep="\n")


if __name__ == "__main__":
    main()
