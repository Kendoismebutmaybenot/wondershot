#!/usr/bin/env python3
"""Writes host/wonder_material_colours.h: where the Wonder transformations' files hold each character's colours.

Some colours are in no texture. The slime's body, nose and the ring round its eyes, the ghost's glow and the sunk block are
material values (const_color0 and 2 to 7) in the models, or in material animations with a value, or a key, a character. The flash
and the sparks of every transformation are values of the effects' emitters, a set of them a character. The header has each file's
size and hash and each value's place, no game data. Run by a developer when the supported game version changes:

    python scripts/wonder_material_colours.py --game <a built game folder with wondershot_romfs.idx>

Needs the zstandard package.
"""
import argparse
import colorsys
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "nx2")]
from wonder_yoshi_textures import unzstd  # noqa: E402

# (HOS_OPT_WONDER_LOOK_COLOUR's order: outfit_colour::Who, then yoshi_colour's variants)
WHO = {"Mario": 0, "Luigi": 1, "Peach": 2, "Daisy": 3, "Rosetta": 4, "KinopioBlue": 5, "KinopioYellow": 6,
       "YoshiGreen": 7, "YoshiRed": 8, "YoshiYellow": 9, "YoshiBlue": 10}
SECOND = 11   # (+ Mario to Rosalina: overalls or trim)
# (the same colours, as host/wonder_palette.c has them; Rosalina's trim is as good as white)
OWN = (0xcf1414, 0x2c971a, 0xff80b0, 0xffbe2c, 0x6cd6cc, 0x020a96, 0xc4be22, 0x32ad00, 0xd24934, 0xcdba05, 0x3499d0,
       0x1044a2, 0x30365c, 0xda4a7a, 0xf26a30)
# The keys of an animation that has one for every player character
PLAYERS = ("Mario", "Luigi", "Peach", "Daisy", "KinopioYellow", "KinopioBlue", None, None, "YoshiGreen", "YoshiRed", "YoshiYellow", "YoshiBlue")
EFFECT_WHO = {"Mario": "Mario", "Luigi": "Luigi", "Pearch": "Peach", "Daisy": "Daisy", "Rosetta00": "Rosetta", "KinopioB": "KinopioBlue",
              "KinopioY": "KinopioYellow", "YoshiG": "YoshiGreen", "YoshiR": "YoshiRed", "YoshiY": "YoshiYellow", "YoshiB": "YoshiBlue"}


class Bfres:
    def __init__(self, data):
        self.d = data

    def q(self, at):
        return struct.unpack_from("<Q", self.d, at)[0]

    def text(self, at):
        n = struct.unpack_from("<H", self.d, at)[0]
        return self.d[at + 2:at + 2 + n].decode("latin1")

    def material_value(self, material, param):
        """The place of a material's shader parameter (4 floats)"""
        wanted = self.d.index(struct.pack("<H", len(param)) + param.encode() + b"\0")
        for m in re.finditer(b"FMAT", self.d):
            if self.text(self.q(m.start() + 8)) != material:
                continue
            assign, data = self.q(self.q(m.start() + 0x10)), self.q(m.start() + 0x58)
            for field in range(0, 0x80, 8):
                array = self.q(assign + field)
                if not 0 < array < len(self.d) - 0x40:
                    continue
                for i in range(600):
                    entry = array + i * 0x18
                    if entry + 0x18 > len(self.d) or (i > 3 and not 0 < self.q(entry + 8) < len(self.d)):
                        break
                    if self.q(entry + 8) == wanted:
                        return data + struct.unpack_from("<H", self.d, entry + 0x10)[0]
        raise SystemExit("%s of %s was not found" % (param, material))

    def materials(self):
        return [self.text(self.q(m.start() + 8)) for m in re.finditer(b"FMAT", self.d)]

    def animations(self):
        """{name: [(material, {parameter: {byte in it: the places of its keys}})]}. A value without a curve has one place"""
        out = {}
        for m in re.finditer(b"FMAA", self.d):
            first, parts = self.q(m.start() + 0x28), []
            for i in range(struct.unpack_from("<H", self.d, m.start() + 0x62)[0]):
                at = first + 0x40 * i
                infos, curves, constants = self.q(at + 8), self.q(at + 0x18), self.q(at + 0x20)
                found = {}
                for k in range(struct.unpack_from("<H", self.d, at + 0x32)[0]):
                    info = infos + 0x18 * k
                    curve, floats, _, constant, count = struct.unpack_from("<5H", self.d, info + 8)
                    places = found.setdefault(self.text(self.q(info)), {})
                    for c in range(curve, curve + floats):
                        flags, keys, byte = struct.unpack_from("<HHI", self.d, curves + 0x30 * c + 0x10)
                        size = 8 if flags >> 4 & 7 == 0 else 4   # (a value and its slope, or the value)
                        places[byte] = [self.q(curves + 0x30 * c + 8) + size * n for n in range(keys)]
                    for c in range(constant, constant + count):
                        places[struct.unpack_from("<I", self.d, constants + 8 * c)[0]] = [constants + 8 * c + 4]
                parts.append((self.text(self.q(at)), found))
            out[self.text(self.q(m.start() + 8))] = parts
        return out


def emitters(d):
    """[(emitter set, emitter, the place of its values)] of an effect file"""
    def blocks(at):
        while True:
            _, child, after, _, data = struct.unpack_from("<5I", d, at + 4)
            yield d[at:at + 4], at + data, at + child if child != 0xffffffff else 0
            if after == 0xffffffff:
                return
            at += after

    def name(at):
        return d[at + 0x10:at + 0x70].split(b"\0")[0].decode("latin1")

    top = d.index(b"VFXB")
    for kind, _, sets in blocks(top + struct.unpack_from("<H", d, top + 0x16)[0]):
        if kind == b"ESTA":
            for _, at, inside in blocks(sets):
                for _, emitter, _ in blocks(inside):
                    yield name(at), name(emitter), emitter


def hue(rgb):
    top = max(max(rgb), 1e-9)
    h, s, _ = colorsys.rgb_to_hsv(*(max(0, v / top) ** (1 / 2.2) for v in rgb))
    return h * 360, s


def linear(rgb):
    return [(v / 255) ** 2.2 for v in (rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255)]


def role(who, rgb):
    """Which of a character's colours a value is: `who` the main one, SECOND + who the other, None neither"""
    h, s = hue(rgb)
    if s < 0.35:
        return None
    for part in [who] + ([SECOND + who] if who < 4 else []):
        away = abs(h - hue(linear(OWN[part]))[0])
        if min(away, 360 - away) < 26:
            return part
    return None


def collect(read, names):
    """[(file, data size, hash, [(who, three places)])]"""
    out = []

    def add(name, values):
        data = read(name)
        found = values(Bfres(data))
        h = 14695981039346656037
        for i in range(0, len(data) - 7, 8):   # (FNV-1a over 64-bit words, as wonder_palette.c)
            h = (h ^ struct.unpack_from("<Q", data, i)[0]) * 1099511628211 & (1 << 64) - 1
        owner = {}
        for who, at in found:
            for a in at:
                if owner.setdefault(a, who) != who:
                    raise SystemExit("%s: 0x%x is two characters' colour" % (name, a))
        out.append((name, len(data), h, found))

    def model(name, values):
        add("Model/%s.bfres.zs" % name, values)

    def triple(at):
        return [at, at + 4, at + 8]

    def keyed(names, wanted):   # an animation with a key a character
        def find(f):
            found = []
            for parts in f.animations().values():
                for material, params in parts:
                    for param, places in params.items():
                        if param not in wanted or not all(len(places.get(b, ())) >= len(names) for b in (0, 4, 8)):
                            continue
                        for i, n in enumerate(names):
                            if n:
                                found.append((WHO[n], [places[b][i] for b in (0, 4, 8)]))
                        for b in (0, 4, 8):   # (a curve whose last two keys are one frame's)
                            if len(places[b]) > len(names):
                                last = [places[c][min(len(names), len(places[c]) - 1)] for c in (0, 4, 8)]
                                found.append((WHO[names[-1]], last))
                                break
            return found
        return find

    def slime_body(f):   # one animation a character, its values constants. (Mario's are the model's own)
        return [(WHO[n], [places[b][0] for b in (0, 4, 8)]) for n, parts in f.animations().items() if n in WHO and n != "Mario"
                for _, params in parts for places in params.values()]

    def block(f):   # one animation a character, from its colour to one they all share: the first key is the colour
        found = []
        for n, parts in f.animations().items():
            who = n[:-5] if n.endswith("_Head") else n
            for material, params in parts:
                if who in WHO and re.fullmatch(r"PlayerBlockSinkMat\d\d|YoshiBlockSinkFaceMat|(Mario|Luigi)BlockSinkHeadMat", material):
                    found.append((WHO[who], [params["const_color0"][b][0] for b in (0, 4, 8)]))
        return found

    model("PlayerSlimeBodyAnm", slime_body)
    model("PlayerSlimeBody", lambda f: [(0, triple(f.material_value("MarioSlimeBodyMat", p))) for p in ("const_color6", "const_color7")])
    for name in ("Mario", "Luigi", "Peach", "Daisy", "Rosetta"):
        nose = ("const_color6", "const_color7") if name in ("Mario", "Luigi") else ()   # (the princesses have none)
        model("Player%sSlimeFace" % name, lambda f, name=name, nose=nose: [
            (WHO[name], triple(f.material_value(name + "SlimeBodyMat", p))) for p in nose] + [
            (WHO[name], triple(f.material_value(name + "SlimeEyeBodyMat", "const_color4")))])
        model("Player%sGhost" % name, lambda f, name=name: [
            (WHO[name], at) for m in f.materials() if m.startswith(name + "Ghost") for p in ("const_color2", "const_color3")
            for at in [triple(f.material_value(m, p))] if any(struct.unpack_from("<3f", f.d, at[0]))])
    yoshis, toads = ("YoshiGreen", "YoshiRed", "YoshiYellow", "YoshiBlue"), ("KinopioBlue", "KinopioYellow")
    model("PlayerYoshiSlimeFace", keyed(yoshis, ("const_color4", "const_color6", "const_color7")))
    model("PlayerKinopioSlimeFace", keyed(toads, ("const_color4",)))
    model("PlayerYoshiGhostAnm", keyed(yoshis, ("const_color2", "const_color3")))
    model("PlayerKinopioGhostAnm", keyed(toads, ("const_color2", "const_color3")))
    model("PlayerMarioGhostAnm", keyed(PLAYERS, ("const_color2", "const_color3")))
    for name in ("PlayerCommonAnm", "PlayerInterlockActorAnm"):   # (the ghost's eyes)
        model(name, keyed(PLAYERS, ("const_color5",)))
    model("PlayerBlockSinkAnm", block)

    def effect(f):
        found = []
        for group, emitter, at in emitters(f.d):
            who = EFFECT_WHO.get(group.rsplit("_", 1)[1])
            # (its two colours, and the keys of the first: the flash's emitter shows both, the others one)
            for place in [0xfe8] + ([0xff8] if emitter.startswith("VAT_Morph") else [0x6b0 + 16 * k for k in range(8)]):
                rgb = struct.unpack_from("<3f", f.d, at + place)
                part = role(WHO[who], rgb) if who and max(rgb) > 0 else None
                if part is not None:
                    found.append((part, triple(at + place)))
        return found

    for name in names:
        if re.fullmatch(r"Effect/WonderTransform(Ball|Balloon|BlockSink|Hoppin|Kuribo|Slime)(MarioLuigi|PeachDaisy|Rosetta|Kinopio|Yoshi)"
                        r"\.Nin_Ounce_NVN2\.esetb\.byml\.zs", name):
            add(name, effect)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", required=True)
    ap.add_argument("--out", default=os.path.join(ROOT, "host", "wonder_material_colours.h"))
    a = ap.parse_args()
    from nup import IndexedRomfs
    with IndexedRomfs(os.path.join(a.game, "wondershot_romfs.idx")) as romfs:
        files = collect(lambda name: unzstd(romfs.read(name)), sorted(romfs.entries))
    lines = ["/* Made by scripts/wonder_material_colours.py from the supported game: the size and hash of each file a Wonder transformation's",
             "   colours are in, and where it holds a character's colour (three floats, linear RGB). No game data. */", "#pragma once", "#include <stdint.h>", "",
             "typedef struct { const char *name; uint32_t size; uint64_t hash; uint16_t first, count; } WonderMaterialFile;",
             "typedef struct { uint8_t who; uint32_t at[3]; } WonderMaterialColour;   /* (who: HOS_OPT_WONDER_LOOK_COLOUR's) */", "",
             "static const WonderMaterialColour wonder_material_colours[] = {"]
    first, table = 0, []
    for name, size, h, values in files:
        lines.append("    /* %s */" % name.split("/")[1].split(".")[0])
        rows = ["{%d, {0x%x, 0x%x, 0x%x}}," % (who, *at) for who, at in values]
        lines += ["    " + " ".join(rows[i:i + 4]) for i in range(0, len(rows), 4)]
        table.append('    {"%s", %d, UINT64_C(0x%016x), %d, %d},' % (name, size, h, first, len(values)))
        first += len(values)
    lines += ["};", "static const WonderMaterialFile wonder_material_files[] = {", *table, "};", ""]
    with open(a.out, "w", newline="\n") as f:
        f.write("\n".join(lines))
    print("%d colours in %d files -> %s" % (first, len(files), a.out))


if __name__ == "__main__":
    main()
