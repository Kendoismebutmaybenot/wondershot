#!/usr/bin/env python3
"""Writes gpu/vk/outfit_textures.h: how the renderer knows the Mario, Luigi, Peach, Daisy, Rosalina and Toad textures it may recolour
(gpu/vk/outfit_colour.h), as scripts/wonder_yoshi_textures.py does for the Yoshis'. Hashes only: no game data is in the header.
Run by a developer when the supported game version changes:

    python scripts/wonder_outfit_textures.py --game <a built game folder with wondershot_romfs.idx, or a dump>

Needs the zstandard package.
"""

import argparse
import fnmatch
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "nx2")]
from wonder_yoshi_textures import romfs_roots, sarc, textures, unzstd, xxh64  # noqa: E402

WHO = ("Mario", "Luigi", "Peach", "Daisy", "Rosalina", "BlueToad", "YellowToad")   # outfit_colour::Who's order
KINDS = ("Cap", "Body", "Elephant", "Flower", "AllCap", "Jump", "Letter", "Flag", "GoalFlag", "Picture", "Spots", "SpotsJump",
         "Hair", "Metal", "Trim", "PowerCap", "Power", "Drill")
POSES = {"00": 0, "01": 1, "02": 2, "03": 3, "04": 4, "08": 5, "09": 6, "10": 7, "11": 8}
POWERS = {"05": 11, "06": 12, "07": 13}   # (fire, bubble, drill: not the Toads')
PORTRAIT, ICON = 9, 10
PICTURED = {"Mario": 0, "Luigi": 1, "Peach": 2, "Daisy": 3, "Rosetta": 4, "KinopioBlue": 5, "KinopioYellow": 6}
TOAD = 5


def standee(who, number):
    pose = POSES.get(number, POWERS.get(number) if who < TOAD else None)
    return None if pose is None else (who, "Picture", pose)


def model(name):
    """(who, kind, pose) of a model's texture, or None"""
    found = re.fullmatch(r"(Mario|Luigi|Peach|Daisy|Rosetta|KinopioBlue|KinopioYellow)(\d\d)_BoardMat_Alb", name)
    if found:
        return standee(PICTURED[found[1]], found[2])
    found = re.fullmatch(r"(Mario|Luigi)(\w+?)Mat_Alb(?:\.(\d+))?", name)
    if found:
        who, part, number = PICTURED[found[1]], found[2], int(found[3] or 0)
        if part in ("BallCap", "BalloonCap", "BlockSinkCap", "ChibiCap", "ElpCap", "FlowerCap", "KuriboCap", "SlimeCap"):
            return who, "Cap", 0
        if part in ("SuperCap", "SuperBody", "SuperDrill") and (number or part == "SuperDrill"):   # (1-3: fire, bubble, drill)
            return who, "PowerCap" if part == "SuperCap" else "Drill" if number in (0, 3) else "Power", 0
        if part in ("ChibiBody", "GhostBody", "BalloonSphere", "SuperBody"):
            return who, "Body", 0
        return {"ElpBody": (who, "Elephant", 0), "FlowerBody": (who, "Flower", 0), "BallFace": (who, "AllCap", 0),
                "JumpUniCap": (who, "Letter", 0), "SlimeEyeBody": (who, "AllCap", 0)}.get(part)
    found = re.fullmatch(r"(Peach|Daisy|Rosetta)(\w+?)Mat_Alb(?:\.(\d+))?", name)
    if found:   # (a super body's 1-3 and hair's 1: the power-ups')
        who, part, number = PICTURED[found[1]], found[2], int(found[3] or 0)
        if part in ("SuperBody", "SuperDrill") and (number or part == "SuperDrill"):   # (their pose says which power-up)
            return who, "Drill" if number in (0, 3) else "Power", 10 + (number or 3)
        kind = {"SlimeEyeBody": "AllCap", "BallFace": "Hair", "FlowerBody": "Flower", "ElpHead": "Hair"}.get(part)
        if part in ("SuperBody", "ChibiBody", "GhostBody", "ElpBody", "BalloonSphere"):
            kind = "Body"
        for ending, named in (("Parachute", "Cap"), ("Hair", "Hair"), ("Metal", "Metal")):
            kind = named if part.endswith(ending) else kind
        if found[1] == "Rosetta" and (kind == "Metal" or (kind == "Hair" and part not in ("BallFace", "ElpHead"))):
            return None   # (her crown stays silver and her hair as it is)
        if found[1] == "Rosetta" and part == "ElpBody":
            kind = "Elephant"
        return (who, kind, 0) if kind and not (number and kind == "Body") else None
    found = re.fullmatch(r"(?:Kinopio|(?=KinopicoBlockSink)Kinopico)(\w+?)Mat_Alb\.(\d+)", name)
    if found:   # (a cap's variants are blue and yellow; a super Toad's 1-3 and 5-9 are the power-ups')
        part, number = found[1], int(found[2])
        order = {"BalloonHead": (0, 1), "ChibiHead": (0, 1), "ElpPileus": (0, 1), "SlimeCap": (0, 1), "BlockSinkHead": (0, 1),
                 "KuriboHead": (5, 4), "SuperHead": (0, 4), "ChibiParachute": (0, 1), "FlowerParachute": (0, 1),
                 "FlowerHead": (0, 1)}.get(part, ())
        return (TOAD + order.index(number), "Spots", 0) if number in order else None
    found = re.fullmatch(r"JumpUni(?:Super)?SpikeMat_Alb\.(\d+)", name)
    if found:   # (the band round the bouncing form's teeth. Mario's and Luigi's are one shared texture, the creature's own cyan)
        who = {2: 2, 3: 3, 12: 4, 4: 5, 5: 6}.get(int(found[1]))
        return (who, "AllCap", 0) if who else None
    found = re.fullmatch(r"BallNeedleMat_Alb\.(02|03|12)", name)
    if found:   # (a princess's spikes. The others' are a colour of the ball's own)
        return {"02": 2, "03": 3, "12": 4}[found[1]], "Trim", 0
    for prefix, order, kinds in (("BallBodyMat_Alb.", (0, 1, 2, 3, 12, 4, 5), ("AllCap", "Spots")),
                                 ("JumpUniBodyMat_Alb.", (0, 1, 2, 3, 12, 4, 5), ("Jump", "SpotsJump")),
                                 ("JumpUniSuperBodyMat_Alb.", (0, 1, 2, 3, 12, 4, 5), ("Jump", "SpotsJump")),
                                 ("BlockCharaBMat_Alb.", (1, 2, None, None, None, 6, 5), ("Letter", "Spots")),
                                 ("FlagMiddleSymbolMat_Alb.", (1, 2, 6, 7, 13, 3, 4), ("Flag", "Spots")),
                                 ("GoalFlagMat_Alb.", (2, 3, 7, 8, 15, 4, 5), ("GoalFlag", "Spots"))):
        if name.startswith(prefix) and name[len(prefix):].isdigit() and int(name[len(prefix):]) in order:
            who = order.index(int(name[len(prefix):]))
            return who, kinds[who >= TOAD], 0
    return None


def picture(name):
    """(who, kind, pose) of a UI picture, or None"""
    name = name.split("^")[0]
    name = {"IconPlayer": "IconPlayerMario", "IconPlayerBridge": "IconPlayerBridgeMario"}.get(name, name)
    found = re.fullmatch(r"(CharaImgBridge|CharaImg|IconPlayerBridge|IconPlayer|IconDummyKakashi|Kakashi)"
                         r"(Mario|Luigi|Peach|Daisy|Rosetta|KinopioBlue|KinopioYellow)(\d\d)?", name)
    if not found:
        return None
    what, who, number = found[1], PICTURED[found[2]], found[3]
    if what == "Kakashi":
        return standee(who, number)
    if what in ("CharaImg", "IconPlayer"):
        return who, "Picture", PORTRAIT if what == "CharaImg" else ICON
    return who, "Spots" if who >= TOAD and what != "IconDummyKakashi" else "AllCap", 0


MODELS = ("PlayerMario*", "PlayerLuigi*", "PlayerPeach*", "PlayerDaisy*", "PlayerRosetta*", "PlayerKinopio*", "PlayerBall*", "PlayerRubberBall*", "PlayerKuribo*",
          "PlayerBlockSink*", "PlayerJumpUni*", "PlayerSlime*", "KakashiTexMario*", "KakashiTexLuigi*", "KakashiTexKinopio*",
          "KakashiTexPeach*", "KakashiTexDaisy*", "KakashiTexRosetta*",
          "ObjectFlagMiddle", "ObjectGoalFlag", "ObjectBlockChara")
WANTED = (["Model/%s.bfres.zs" % m for m in MODELS] + ["UI/Tex/Icon/Icon*.bntx.zs", "UI/Tex/Kakashi/Kakashi*.bntx.zs"] +
          ["Layout/*.Nin_Ounce_NVN2.blarc.zs"])


def files(game):
    """(name, bytes) of the wanted files, from a built game folder's indexes or a dump"""
    indexes = [os.path.join(game, "wondershot_%s.idx" % part) for part in ("romfs", "dlc")]
    if os.path.isfile(indexes[0]):
        from nup import IndexedRomfs
        for index in filter(os.path.isfile, indexes):
            with IndexedRomfs(index) as romfs:
                for name in sorted(romfs.entries):
                    if any(fnmatch.fnmatchcase(name, w) for w in WANTED):
                        yield name, romfs.read(name)
        return
    for root in romfs_roots(game):
        for want in WANTED:
            for path in glob.glob(os.path.join(root, want)):
                with open(path, "rb") as f:
                    yield os.path.relpath(path, root).replace(os.sep, "/"), f.read()


def collect(game):
    for name, data in files(game):
        if data[:4] == b"\x28\xb5\x2f\xfd":
            data = unzstd(data)
        if name.startswith("Layout/"):
            for inner, member in sarc(data):
                if inner.endswith(".bntx"):
                    yield picture, member
        else:
            yield model if name.startswith("Model/") else picture, data


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--game", required=True)
    ap.add_argument("--out", default=os.path.join(ROOT, "gpu", "vk", "outfit_textures.h"))
    a = ap.parse_args()
    found = {}   # (hash, width, height) -> (who, kind, pose, name)
    for classify, data in collect(a.game):
        for name, width, height, _, pixels in textures(data):
            what = classify(name)
            if not what:
                continue
            key = xxh64(pixels), width, height
            if key in found and found[key][:3] != what:
                sys.exit("%s and %s are the same picture for two purposes" % (name, found[key][3]))
            found.setdefault(key, (*what, name))
    if not found:
        sys.exit("no Mario, Luigi or Toad textures under " + a.game)
    lines = ["// Made by scripts/wonder_outfit_textures.py from the supported game: XXH64 of each texture's top level as the game",
             "// holds it, its size, whose it is, its kind and its pose (outfit_colour.h). Hashes only, no game data.",
             "#pragma once", "#include \"outfit_colour.h\"", "", "namespace outfit_colour {", "",
             "struct Texel { uint64_t hash; uint16_t width, height; Who who; Kind kind; uint8_t pose; };",
             "inline constexpr Texel kTextures[] = {   // (sorted by hash)"]
    for (h, width, height), (who, kind, pose, name) in sorted(found.items()):
        lines.append("    {0x%016xull, %d, %d, %s, %s, %d},   // %s" % (h, width, height, WHO[who], kind, pose, name.split("^")[0]))
    sizes = sorted({(width, height) for _, width, height in found})
    lines += ["};", "", "/// Any of these textures this size? (before a texture's bytes are hashed)",
              "inline bool size_known(uint32_t w, uint32_t h) {", "    return %s;" % " || ".join(
                  "(w == %d && h == %d)" % s for s in sizes), "}",
              "/// Its place in kTextures, -1 none",
              "inline int find(uint64_t hash, uint32_t w, uint32_t h) {",
              "    const Texel* end = kTextures + sizeof kTextures / sizeof kTextures[0];",
              "    const Texel* t = std::lower_bound(kTextures, end, hash, [](const Texel& a, uint64_t v) { return a.hash < v; });",
              "    return t != end && t->hash == hash && t->width == w && t->height == h ? (int)(t - kTextures) : -1;",
              "}", "", "} // namespace outfit_colour", ""]
    with open(a.out, "w", newline="\n") as f:
        f.write("\n".join(lines))
    print("%d textures -> %s" % (len(found), a.out))
    for who, label in enumerate(WHO):
        mine = [k for (w, k, _, _) in found.values() if w == who]
        print("  %-10s %s" % (label, ", ".join("%s %d" % (k, mine.count(k)) for k in KINDS if k in mine)))


if __name__ == "__main__":
    main()
