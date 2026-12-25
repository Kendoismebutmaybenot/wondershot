"""The title screen's "PC settings" button, made from the player's own files.

The Switch 2 Edition's title screen has a button that launches the Nintendo Switch edition (layout LSwitchBtn, result
"Switch"), which does nothing on a PC. It becomes a cogwheel that opens the game's own Options screen on PC Settings:

- Pack/PostResident.pack.zs: the title's sequence runs its own Options module (UISeq_Option, as the world map and the pause
  menu do) where it ran the launch confirmation, and returns to the title when that ends;
- RSDB/UIScreen and UI/LayoutArchiveCategory: the game creates the Options screen, and loads its layouts, only on the world
  map and in a course; the screen's entry and the title's layout list get the title too (without this the module waits for
  a screen that is not there). Every file keeps its size, so the game's resource size table stays as it is;
- Layout/LSwitchBtn: the Switch logo's picture is drawn over with a cogwheel (drawn here, no game art), same size and format;
- the button's label is changed by nx2/wonder_title_version.py, when this has run.

They are written to <game folder>/title_ui: Pack/, RSDB/ and UI/, the same for every shape, and <shape>/ (16x9 and wonder_wide_ui.py's).
host/wonder_title_button.c serves them, and tells the Options screen to open on PC Settings. Every name, hash and size is
checked first; on anything else (another version of the game) the button stays the game's. Nothing here holds game data.
The two tables' names have a number, another one with a newer add-on: they are made under the names this copy opens
(nx2/game_names.py), which files.txt tells the host.

    python nx2/wonder_title_button.py --game <game folder>     (after wonder_wide_ui.py: its layouts are the base)
"""

import argparse
import math
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_names  # noqa: E402
from wonder_wide_ui import SUFFIX, VARIANTS, compress, decompress, pane_name, sarc_nodes, sections  # noqa: E402

FOLDER = "title_ui"
STAMP = "version.txt"
VERSION = "3"
NAMES = "files.txt"   # (the tables, by the names the game opens: host/wonder_title_button.c)
PACK = "Pack/PostResident.pack.zs"
LAYOUT = "Layout/LSwitchBtn" + SUFFIX
# (without their number)
SCREENS = "RSDB/UIScreen.Product.rstbl.byml.zs"
CATEGORIES = "UI/LayoutArchiveCategory.Product.byml.zs"
FILES = (PACK, LAYOUT, SCREENS, CATEGORIES)
SCREEN, SCREEN_CATEGORIES = "Option", ("CourseMap", "WorldMap")
# (a list the table already has, on another screen: the Options screen's entry is pointed at it)
WITH_TITLE = ("Title", "CourseMap", "WorldMap")
# (in the title's list and in Common's, which is always loaded: their places go to the Options screen's layouts)
SPARE, NEEDED = ("LCmnBtn", "LZanki"), ("Option", "LOptionParts")

SEQUENCE = "Sequence/UISeq_Title_Main.module.ainb"
OPTION = "Sequence/UISeq_Option.module.ainb"
NODE_COUNT, NODE_INDEX = 9, 3
OLD_NAME = "_LocalModule_9e413e75cf31.module"
NEW_NAME = "UISeq_Option.module"
LINKS = ((1, 4), (4, 5))   # (node 3's transition links: back to the title on Cancel, on to the launch on ToSwitch)
RETURN = (1, 6)            # (to the title, on a transition with no command name: whatever the module ends with)
COMMANDS = {4: "Cancel", 5: "ToSwitch"}
TEXTURE = "SwitchLogo^s"
SIDE = 300
# (the cog on that canvas: the shape of the game's own Settings icon, 8 flat teeth round a ring with a hole)
OUTER, ROOT_RADIUS, HOLE, TEETH = 110.0, 83.0, 38.0, 8
TOOTH_TOP, TOOTH_BASE = 0.135, 0.215   # (half a tooth's width in radians, at its tip and at the ring)


def mm3(data, seed=0):
    """MurmurHash3 x86-32: what an AINB keeps beside each node's name"""
    h, n = seed, len(data)

    def mix(x):
        x = x * 0xCC9E2D51 & 0xFFFFFFFF
        return (x << 15 | x >> 17) * 0x1B873593 & 0xFFFFFFFF

    for i in range(0, n & ~3, 4):
        h ^= mix(struct.unpack_from("<I", data, i)[0])
        h = (h << 13 | h >> 19) & 0xFFFFFFFF
        h = (h * 5 + 0xE6546B64) & 0xFFFFFFFF
    if n & 3:
        h ^= mix(int.from_bytes(data[n & ~3:], "little"))
    h ^= n
    h ^= h >> 16
    h = h * 0x85EBCA6B & 0xFFFFFFFF
    h ^= h >> 13
    h = h * 0xC2B2AE35 & 0xFFFFFFFF
    return h ^ h >> 16


def patch_sequence(data):
    """The title's sequence with node 3 running UISeq_Option and going back to the title; ValueError unless it is the one
    this was written against"""
    out = bytearray(data)

    def u32(at):
        return struct.unpack_from("<I", out, at)[0]

    def need(ok, what):
        if not ok:
            raise ValueError("title sequence: " + what)

    need(out[:4] == b"AIB " and u32(4) == 0x408, "not an AINB of version 4.8")
    strings, transitions, modules = u32(0x24), u32(0x50), u32(0x5C)

    def text(offset):
        at = strings + offset
        return bytes(out[at:out.index(0, at)]).decode("latin1")

    need(u32(0x10) == NODE_COUNT, "another node count")
    node = 0x74 + 24 * u32(0x0C) + 0x3C * NODE_INDEX
    index, name_at, name_hash = struct.unpack_from("<H", out, node + 2)[0], u32(node + 8), u32(node + 12)
    need(index == NODE_INDEX and text(name_at) == OLD_NAME, "node %d is not %s" % (NODE_INDEX, OLD_NAME))
    need(name_hash == mm3(OLD_NAME.encode()), "another name hash")
    need(out[node + 6] == 6, "node 3 is not a module with transitions")
    body = u32(node + 20)
    links = body + 48 + 96
    counts = [(out[links + 2 * k], out[links + 2 * k + 1]) for k in range(10)]
    need([c for c, _ in counts] == [0, 0, 0, len(LINKS), 0, 0, 0, 0, 0, 0], "node 3 has other links")
    entries = [u32(links + 20 + 4 * i) for i in range(len(LINKS))]
    need(tuple(struct.unpack_from("<2I", out, e) for e in entries) == LINKS, "node 3 goes elsewhere")
    table = [u32(transitions + 4 * i) for i in range((u32(transitions) - transitions) // 4)]
    for i, command in COMMANDS.items():
        need(u32(table[i]) & 0xFF == 0 and text(u32(table[i] + 4)) == command, "transition %d is not %s" % (i, command))
    need(u32(table[RETURN[1]]) & 0xFF == 1, "transition %d names a command" % RETURN[1])
    count = u32(modules)
    paths = [modules + 4 + 12 * i for i in range(count)]
    found = [at for at in paths if text(u32(at)) == OLD_NAME + ".ainb"]
    need(len(found) == 1 and text(u32(found[0] + 4)) == "Sequence", "no %s in the module table" % OLD_NAME)

    def rename(offset, old, new):
        at = strings + offset
        out[at:at + len(old)] = new.encode().ljust(len(old), b"\0")

    rename(name_at, OLD_NAME, NEW_NAME)
    struct.pack_into("<I", out, node + 12, mm3(NEW_NAME.encode()))
    rename(u32(found[0]), OLD_NAME + ".ainb", NEW_NAME + ".ainb")
    # (one link: the counts of the later kinds start one entry earlier)
    out[links + 2 * 3] = 1
    for k in range(4, 10):
        out[links + 2 * k + 1] -= 1
    struct.pack_into("<2I", out, entries[0], *RETURN)
    return bytes(out)


def members(archive):
    return {name: (start, end) for name, _, start, end in sarc_nodes(archive)}


def patch_pack(pack):
    """The (decompressed) PostResident pack, patched: the same size"""
    named = members(pack)
    if SEQUENCE not in named or OPTION not in named:
        raise ValueError("no %s in %s" % (SEQUENCE if SEQUENCE not in named else OPTION, PACK))
    start, end = named[SEQUENCE]
    out = bytearray(pack)
    out[start:end] = patch_sequence(pack[start:end])
    if len(out) != len(pack):
        raise ValueError("the pack's size changed")
    return bytes(out)


# ---- the screen table and the layout lists (BYML version 7, little endian: just what these two files have)
class Byml:
    def __init__(self, data, what):
        self.data, self.what = data, what
        self.need(data[:4] == b"YB\x07\x00", "not a BYML of version 7")
        self.keys, self.strings, self.root = self.table(self.u32(4)), self.table(self.u32(8)), self.u32(12)

    def need(self, ok, message):
        if not ok:
            raise ValueError("%s: %s" % (self.what, message))

    def u32(self, at):
        return struct.unpack_from("<I", self.data, at)[0]

    def count(self, at, kind):
        head = self.u32(at)
        self.need(head & 0xFF == kind, "another node type at 0x%x" % at)
        return head >> 8

    def table(self, at):
        out = []
        for i in range(self.count(at, 0xC2)):
            start = at + self.u32(at + 4 + 4 * i)
            out.append(self.data[start:self.data.index(0, start)].decode())
        return out

    def dictionary(self, at):
        """{key: (value type, where the value is)}"""
        out = {}
        for i in range(self.count(at, 0xC1)):
            head = self.u32(at + 4 + 8 * i)
            out[self.keys[head & 0xFFFFFF]] = (head >> 24, at + 8 + 8 * i)
        return out

    def array(self, at):
        """[(value type, where the value is)]"""
        n = self.count(at, 0xC0)
        base = at + 4 + (n + 3 & ~3)
        return [(self.data[at + 4 + i], base + 4 * i) for i in range(n)]

    def names(self, at):
        """The strings of an array of strings"""
        items = self.array(at)
        self.need(all(kind == 0xA0 for kind, _ in items), "not a list of names at 0x%x" % at)
        return tuple(self.strings[self.u32(where)] for _, where in items)


def patch_screens(data):
    """The (decompressed) screen table with the Options screen made on the title too: the same size"""
    t = Byml(data, SCREENS)
    entry, lists = None, {}
    for kind, where in t.array(t.root):
        row = t.dictionary(t.u32(where))
        t.need("Name" in row and "ArchiveCategory" in row, "a screen with no name or no categories")
        value = row["ArchiveCategory"][1]
        lists[t.names(t.u32(value))] = t.u32(value)
        if t.strings[t.u32(row["Name"][1])] == SCREEN:
            entry = value
    t.need(entry is not None, "no %s screen" % SCREEN)
    t.need(t.names(t.u32(entry)) == SCREEN_CATEGORIES, "%s is in other categories" % SCREEN)
    t.need(WITH_TITLE in lists, "no list of %s" % ", ".join(WITH_TITLE))
    out = bytearray(data)
    struct.pack_into("<I", out, entry, lists[WITH_TITLE])
    return bytes(out)


def patch_categories(data):
    """The (decompressed) layout lists with the title loading the Options screen's layouts: the same size"""
    t = Byml(data, CATEGORIES)
    lists = t.dictionary(t.root)
    t.need("Title" in lists and "Common" in lists, "no Title or Common list")
    common = t.names(t.u32(lists["Common"][1]))
    at = t.u32(lists["Title"][1])
    title = t.names(at)
    t.need(all(n in common and n in title for n in SPARE), "%s are not in both lists" % ", ".join(SPARE))
    t.need(not any(n in title for n in NEEDED) and all(n in t.strings for n in NEEDED), "another Title list")
    out = bytearray(data)
    for spare, needed in zip(SPARE, NEEDED):
        struct.pack_into("<I", out, t.array(at)[title.index(spare)][1], t.strings.index(needed))
    return bytes(out)


# ---- the cogwheel
def cog_covers(x, y):
    """Is the point (from the cog's centre) on the cog"""
    r = math.hypot(x, y)
    if r < HOLE or r > OUTER:
        return False
    if r <= ROOT_RADIUS:
        return True
    step = 2 * math.pi / TEETH
    off = abs((math.atan2(y, x) + step / 2) % step - step / 2)   # (from the nearest tooth's middle)
    return off <= TOOTH_BASE + (TOOTH_TOP - TOOTH_BASE) * (r - ROOT_RADIUS) / (OUTER - ROOT_RADIUS)


def draw_cog(side=SIDE, supersample=4):
    """side*side bytes of coverage: the cog in the middle"""
    out = bytearray(side * side)
    offsets = [(i + 0.5) / supersample for i in range(supersample)]
    centre = side / 2
    for py in range(side):
        for px in range(side):
            d = math.hypot(px + 0.5 - centre, py + 0.5 - centre)
            if d > OUTER + 1 or d < HOLE - 1:
                continue
            if HOLE + 1 < d < ROOT_RADIUS - 1:
                out[py * side + px] = 255
                continue
            hit = sum(cog_covers(px + ox - centre, py + oy - centre) for oy in offsets for ox in offsets)
            out[py * side + px] = round(255 * hit / (supersample * supersample))
    return bytes(out)


# ---- BC4 in the Switch 2 Edition's tiling
def bc4_block(values):
    """8 bytes for a 4x4 block of 16 values, by rows"""
    low, high = min(values), max(values)
    if low == high:
        return bytes((low, low, 0, 0, 0, 0, 0, 0))
    palette = [high, low] + [((7 - i) * high + i * low) // 7 for i in range(1, 7)]
    bits = 0
    for j, v in enumerate(values):
        bits |= min(range(8), key=lambda i: abs(palette[i] - v)) << 3 * j
    return bytes((high, low)) + bits.to_bytes(6, "little")


def gob_offset(x, y):
    """Where byte (x, y) of a 64x8 GOB sits: the Switch 2 order, not the Switch 1's"""
    return (x & 15) | (y & 1) << 4 | (y >> 1 & 1) << 5 | (x >> 4 & 1) << 6 | (y >> 2 & 1) << 7 | (x >> 5 & 1) << 8


def block_offset(bx, by, blocks_wide, block_height):
    """Where the 8-byte BC4 block (bx, by) sits in a block-linear surface"""
    x, gobs_wide = bx * 8, (blocks_wide * 8 + 63) // 64
    return ((by // (8 * block_height)) * 512 * block_height * gobs_wide + (x // 64) * 512 * block_height
            + (by % (8 * block_height) // 8) * 512 + gob_offset(x % 64, by % 8))


def surface_blocks(width, height, block_log2):
    """(blocks across, blocks down, GOBs per block: less for a surface too short for the file's)"""
    wide, high = (width + 3) // 4, (height + 3) // 4
    block = 1 << block_log2
    while block > 1 and high <= block * 4:
        block //= 2
    return wide, high, block


def encode_bc4(image, width, height, block_log2):
    wide, high, block = surface_blocks(width, height, block_log2)
    gobs_wide, rows = (wide * 8 + 63) // 64, (high + 8 * block - 1) // (8 * block)
    out = bytearray(gobs_wide * 512 * block * rows)
    for by in range(high):
        for bx in range(wide):
            values = [image[min(by * 4 + j // 4, height - 1) * width + min(bx * 4 + j % 4, width - 1)] for j in range(16)]
            at = block_offset(bx, by, wide, block)
            out[at:at + 8] = bc4_block(values)
    return bytes(out)


def decode_bc4(data, width, height, block_log2):
    """width*height bytes back (tests, and a look at what was made)"""
    wide, high, block = surface_blocks(width, height, block_log2)
    image = bytearray(width * height)
    for by in range(high):
        for bx in range(wide):
            at = block_offset(bx, by, wide, block)
            r0, r1 = data[at], data[at + 1]
            bits = int.from_bytes(data[at + 2:at + 8], "little")
            if r0 > r1:
                palette = [r0, r1] + [((7 - i) * r0 + i * r1) // 7 for i in range(1, 7)]
            else:
                palette = [r0, r1] + [((5 - i) * r0 + i * r1) // 5 for i in range(1, 5)] + [0, 255]
            for j in range(16):
                px, py = bx * 4 + j % 4, by * 4 + j // 4
                if px < width and py < height:
                    image[py * width + px] = palette[bits >> 3 * j & 7]
    return bytes(image)


def texture(bntx, name):
    """(data offset, byte size, block height log2) of a 2D, one-level BC4 texture of SIDE x SIDE in a BNTX"""
    at = bntx.find(b"BRTI")
    while at >= 0:
        names = struct.unpack_from("<Q", bntx, at + 0x60)[0]
        length = struct.unpack_from("<H", bntx, names)[0]
        if bntx[names + 2:names + 2 + length] == name.encode():
            dim, tile = bntx[at + 0x11], struct.unpack_from("<H", bntx, at + 0x12)[0]
            mips = struct.unpack_from("<H", bntx, at + 0x16)[0]
            fmt, _, width, height, depth, layers, layout = struct.unpack_from("<7I", bntx, at + 0x1C)
            size = struct.unpack_from("<I", bntx, at + 0x50)[0]
            if (dim, tile, mips, fmt, width, height, depth, layers) != (2, 0, 1, 0x1D01, SIDE, SIDE, 1, 1):
                raise ValueError("%s is not the %d x %d BC4 picture it was" % (name, SIDE, SIDE))
            data = struct.unpack_from("<Q", bntx, struct.unpack_from("<Q", bntx, at + 0x70)[0])[0]
            return data, size, layout & 7
        at = bntx.find(b"BRTI", at + 4)
    raise ValueError("no %s" % name)


def center_balloon(layout):
    """Align both line groups with the cog, keeping the game's AdjustToTextOn sizing."""
    if layout[:4] != b"FLYT" or len(layout) < 20 or struct.unpack_from("<I", layout, 12)[0] != len(layout):
        raise ValueError("unexpected LSwitchBtn layout")
    # At full selection the cog is at -6 relative to N_Front01. N_Balloon is at -8,
    # the text at -16 inside each line, so the line needs x=18. The window is
    # two units to the right of the text, as in the original layout.
    lines = {"N_LineOne", "N_LineTwo"}
    edits = []
    for at, tag, size in sections(layout):
        if size < 8 or at + size > len(layout):
            raise ValueError("invalid LSwitchBtn section")
        if tag == b"pan1" and pane_name(layout, at) in lines:
            if size != 84 or struct.unpack_from("<ff", layout, at + 44) != (-6, -140):
                raise ValueError("unexpected balloon line position")
            lines.remove(pane_name(layout, at))
            edits.append((at + 44, 18))
        if tag == b"mat1":
            if size < 12 + 28 * 4 or struct.unpack_from("<H", layout, at + 8)[0] < 28:
                raise ValueError("incomplete balloon material table")
            # The tail is part of the centre texture. Cancel its horizontal
            # translation on both the window and its shadow as the body moves.
            for index, name, shift in ((8, b"W_BGC ", -0.5), (11, b"W_BGShC ", -0.5),
                                       (24, b"W_BGTwoC ", -0.7), (27, b"W_BGShTwoC ", -0.7)):
                offset = struct.unpack_from("<I", layout, at + 12 + index * 4)[0]
                mat = at + offset
                if (offset < 12 + 28 * 4 or offset + 104 > size or layout[mat:mat + 28] != name.ljust(28, b"\0")
                        or layout[mat + 48:mat + 68] != struct.pack("<5f", shift, 0, 0, 1.2, 1.2)):
                    raise ValueError("unexpected balloon material")
                edits.append((mat + 48, 0))
    if lines or len(edits) != 6:
        raise ValueError("missing balloon panes or materials")
    out = bytearray(layout)
    for at, value in edits:
        struct.pack_into("<f", out, at, value)
    return bytes(out)


def patch_layout(archive, cog):
    """The (decompressed) LSwitchBtn layout with the cog over the Switch logo: the same size"""
    named = members(archive)
    if "blyt/LSwitchBtn.bflyt" not in named:
        raise ValueError("missing LSwitchBtn layout")
    first, last = named["blyt/LSwitchBtn.bflyt"]
    balloon = center_balloon(archive[first:last])
    found = [(a, b) for n, (a, b) in named.items() if n.endswith(".bntx")]
    if len(found) != 1:
        raise ValueError("%s: not one texture file" % LAYOUT)
    start, end = found[0]
    bntx = archive[start:end]
    data, size, block_log2 = texture(bntx, TEXTURE)
    pixels = encode_bc4(cog, SIDE, SIDE, block_log2)
    if len(pixels) != size or data + size > len(bntx):
        raise ValueError("%s: another size" % TEXTURE)
    out = bytearray(archive)
    out[first:last] = balloon
    out[start + data:start + data + size] = pixels
    return bytes(out)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def same(readers, what):
    """One file's bytes from the game and its add-on (whichever has it); they must agree, as the host serves one for both"""
    found = [read() for read in readers]
    if not found:
        raise ValueError("no %s" % what)
    if any(each != found[0] for each in found[1:]):
        raise ValueError("%s differs between the game and its add-on" % what)
    return found[0]


def generate(readers, wide, out, opens, say=print):
    """title_ui/ at out: readers is {each of FILES: [reader of each copy the game has]}, opens the names it opens the tables by"""
    shutil.rmtree(out, ignore_errors=True)
    if not all(rel in opens for rel in (SCREENS, CATEGORIES)):
        raise ValueError("this copy does not say which tables it opens")
    pack = patch_pack(decompress(same(readers[PACK], PACK)))
    screens = patch_screens(decompress(same(readers[SCREENS], SCREENS)))
    categories = patch_categories(decompress(same(readers[CATEGORIES], CATEGORIES)))
    layout = same(readers[LAYOUT], LAYOUT)
    cog = draw_cog()
    made = {"16x9": patch_layout(decompress(layout), cog)}
    for shape in VARIANTS:
        path = os.path.join(wide, shape, LAYOUT)
        if os.path.isdir(os.path.join(wide, shape)):
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    made[shape] = patch_layout(decompress(f.read()), cog)
            else:
                made[shape] = made["16x9"]
    for rel, data in ((PACK, pack), (opens[SCREENS], screens), (opens[CATEGORIES], categories)):
        write(os.path.join(out, rel), compress(data))
    for shape, data in made.items():
        write(os.path.join(out, shape, LAYOUT), compress(data))
    write(os.path.join(out, NAMES), "".join(opens[rel] + "\n" for rel in (SCREENS, CATEGORIES)).encode())
    # (last: the host takes the folder only with it, so a run that stopped half way is not read)
    write(os.path.join(out, STAMP), (VERSION + "\n").encode())
    say("the title screen's PC settings button: made")


def game_files(game):
    """({rel: [reader of each copy]}, opens for generate(), closer) of a game folder: romfs and dlc, or the .nup's through its
    indexes"""
    import nup
    opens = game_names.of(game).opens
    readers, opened = {rel: [] for rel in FILES}, []
    for folder, index in (("romfs", nup.ROMFS_INDEX), ("dlc", nup.DLC_INDEX)):
        path = os.path.join(game, index)
        if os.path.isfile(path):   # (direct reads: no romfs folder)
            ix = nup.IndexedRomfs(path)
            opened.append(ix)
            for rel in readers:
                name = opens.get(rel, rel)
                if name in ix.entries:
                    readers[rel].append(lambda ix=ix, name=name: ix.read(name))
        else:
            for rel in readers:
                p = os.path.join(game, folder, *opens.get(rel, rel).split("/"))
                if os.path.isfile(p):
                    def read(p=p):
                        with open(p, "rb") as f:
                            return f.read()
                    readers[rel].append(read)
    return readers, opens, lambda: [ix.close() for ix in opened]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", required=True, help="the game folder (it holds romfs or wondershot_romfs.idx)")
    args = parser.parse_args(argv)
    readers, opens, close = game_files(args.game)
    try:
        generate(readers, os.path.join(args.game, "wide_ui"), os.path.join(args.game, FOLDER), opens)
    finally:
        close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
