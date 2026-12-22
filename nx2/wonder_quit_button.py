"""The Quit Game button of Wonder's own pause menus, made from the player's own files (issue #76).

The course's pause menu (layout Pause) and the world map's Main Menu (layout MainMenu) make their buttons from a table in
Pack/Bootup: a pane of the layout, and what a press writes. Here each gets one more, last in its table, so every button of
the game's keeps its place, its pane and its action:

- the layout: a copy of the button above it (Exit Course, Return to Title) one step under it, and the panes around moved
  by a few units to make room. The moves are of whole panes that no animation of the menu writes up or down;
- the table: an entry for it whose press writes a result the game does not have (host/wonder_quit_button.c takes it, asks
  with the game's own question and closes the game).

They are written to <game folder>/quit_ui: Pack/, the same for every shape, and <shape>/ (16x9 and wonder_wide_ui.py's) with
the two layouts and the size table; sizes.txt what its entries grew by. The host reads them in place of the game's, under any
mod's; without them the menus are the game's. Nothing here holds game data.

    python nx2/wonder_quit_button.py --game <game folder>     (after wonder_wide_ui.py: its layouts are the base)
"""

import argparse
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wonder_wide_ui import (PANE_TAGS, SUFFIX, VARIANTS, children_end, compress, decompress, folder_files, grow_sizes,  # noqa: E402
                            index_files, pane_name, sarc_nodes, sarc_replace, sections)

FOLDER = "quit_ui"
STAMP = "version.txt"
SIZES = "sizes.txt"   # (what each file's entry in the size table grows by: host/mods.c, for a table merged with mods')
VERSION = "1"
PACK = "Pack/Bootup.Nin_Ounce_NVN2.pack.zs"
PARAM = "Gyml/UIExtraScreenParam/%s.game__UIExtraScreenParam.bgyml"
PANE, BUTTON = "L_QuitBtn", "QuitBtn"
RESULTS = {"Pause": "QuitGameOut", "MainMenu": "QuitGameTitle"}   # (host/wonder_quit_button.c reads them)
# layout: (the button above the new one, how far under it, {pane: its move up}). Canvas units: the screen is 1080 high.
# The steps are the game's own (130 and 128)
MENUS = {
    "Pause": ("BtnExit", 130.0, {"L_BtnContinue": 30.0, "L_RetryBtn": 50.0, "L_BtnExit": 50.0, "L_PlayerChangeBtn": -15.0,
                                 "L_OptionBtn": -15.0, "L_HelpBtn": -15.0, "L_AmiiboBtn": -15.0}),
    "MainMenu": ("TitleBtn", 128.0, {"A_Btn": 54.0, "L_SaveBtn": 77.0, "L_TitleBtn": 77.0, "N_BtnB": -32.0}),
}


# ---- BYML: the game's parameter files. Every value keeps its type, so a file read and written again says the same
STRING, ARRAY, DICT, STRINGS = 0xA0, 0xC0, 0xC1, 0xC2
PLAIN = (0xD0, 0xD1, 0xD2, 0xD3, 0xFF)   # (bool, int, float, unsigned, null: the 4 bytes in place)
WIDE = (0xD4, 0xD5, 0xD6)                # (64 bits, kept elsewhere)


def byml_load(d):
    """(version, root): a value is (type, content); a dict's content {key: value}, an array's [value]"""
    if d[:2] != b"YB":
        raise ValueError("not a little-endian BYML")
    version, keys_at, strings_at, root = struct.unpack_from("<HIII", d, 2)

    def u24(at):
        return int.from_bytes(d[at:at + 3], "little")

    def table(at):
        if not at:
            return []
        if d[at] != STRINGS:
            raise ValueError("BYML: not a string table")
        return [d[at + o:d.index(b"\0", at + o)].decode() for o in struct.unpack_from("<%dI" % u24(at + 1), d, at + 4)]

    keys, strings = table(keys_at), table(strings_at)

    def value(kind, raw):
        if kind == STRING:
            return kind, strings[raw]
        if kind in (ARRAY, DICT):
            return node(raw)
        if kind in PLAIN:
            return kind, raw
        if kind in WIDE:
            return kind, bytes(d[raw:raw + 8])
        raise ValueError("BYML: a value of type %#x" % kind)

    def node(at):
        kind, n = d[at], u24(at + 1)
        if kind == DICT:
            return kind, {keys[u24(at + 4 + 8 * i)]: value(d[at + 7 + 8 * i], struct.unpack_from("<I", d, at + 8 + 8 * i)[0])
                          for i in range(n)}
        if kind == ARRAY:
            first = at + 4 + (n + 3 & ~3)
            return kind, [value(d[at + 4 + i], struct.unpack_from("<I", d, first + 4 * i)[0]) for i in range(n)]
        raise ValueError("BYML: a node of type %#x" % kind)

    return version, node(root)


def byml_save(version, root):
    keys, strings = set(), set()

    def collect(v):
        if v[0] == STRING:
            strings.add(v[1])
        elif v[0] == ARRAY:
            for each in v[1]:
                collect(each)
        elif v[0] == DICT:
            keys.update(v[1])
            for each in v[1].values():
                collect(each)

    collect(root)
    keys, strings = (sorted(names, key=str.encode) for names in (keys, strings))
    key_at, string_at = ({name: i for i, name in enumerate(names)} for names in (keys, strings))
    out = bytearray(16)

    def table(names):
        if not names:
            return 0
        at, offset, body = len(out), 4 + 4 * (len(names) + 1), b"".join(name.encode() + b"\0" for name in names)
        out.extend(struct.pack("<I", STRINGS | len(names) << 8))
        for name in names:
            out.extend(struct.pack("<I", offset))
            offset += len(name.encode()) + 1
        out.extend(struct.pack("<I", offset) + body)
        out.extend(b"\0" * (-len(out) % 4))
        return at

    def raw(v):
        """The 4 bytes that stand for v, what they point at written first"""
        if v[0] == STRING:
            return string_at[v[1]]
        if v[0] in (ARRAY, DICT):
            return node(v)
        if v[0] in WIDE:
            out.extend(b"\0" * (-len(out) % 8))
            out.extend(v[1])
            return len(out) - 8
        return v[1]

    def node(v):
        kind, content = v
        items = sorted(content.items(), key=lambda kv: key_at[kv[0]]) if kind == DICT else [(None, each) for each in content]
        raws = [raw(each) for _, each in items]
        at = len(out)
        out.extend(struct.pack("<I", kind | len(items) << 8))
        if kind == DICT:
            for (key, each), r in zip(items, raws):
                out.extend(struct.pack("<II", key_at[key] | each[0] << 24, r))
        else:
            out.extend(bytes(each[0] for _, each in items))
            out.extend(b"\0" * (-len(out) % 4))
            out.extend(struct.pack("<%dI" % len(raws), *raws))
        return at

    keys_at, strings_at = table(keys), table(strings)
    top = node(root)
    struct.pack_into("<2sHIII", out, 0, b"YB", version, keys_at, strings_at, top)
    return bytes(out)


def add_entry(name, param):
    """The menu's table with the new button last: the entry of the button above it, with its own pane, name and result"""
    above = MENUS[name][0]
    version, root = byml_load(param)
    buttons = root[1]["ButtonInfoGenerateTable"][1]
    named = {b[1]["UniqueName"][1]: b[1] for b in buttons}
    if BUTTON in named:
        raise ValueError("%s: a %s is there already" % (name, BUTTON))
    if above not in named:
        raise ValueError("%s: no %s" % (name, above))
    entry = dict(named[above])
    decide = dict(entry["DecideInfoGenerateTable"][1])
    decide["EnumValue"] = STRING, RESULTS[name]
    entry.update(PaneName=(STRING, PANE), UniqueName=(STRING, BUTTON), DecideInfoGenerateTable=(DICT, decide))
    buttons.append((DICT, entry))
    return byml_save(version, root)


def add_pane(name, layout, param):
    """The menu's layout with the panes moved and the new button's pane right after the one it copies"""
    above, step, moves = MENUS[name]
    source = next(b[1]["PaneName"][1] for b in byml_load(param)[1][1]["ButtonInfoGenerateTable"][1]
                  if b[1]["UniqueName"][1] == above)
    out = bytearray(layout)
    table = list(sections(out))
    panes = {pane_name(out, at): i for i, (at, tag, _) in enumerate(table) if tag in PANE_TAGS}
    lacking = [p for p in (source, *moves) if p not in panes]
    if lacking or PANE in panes:
        raise ValueError("%s: %s" % (name, "no pane " + ", ".join(lacking) if lacking else PANE + " is there already"))
    for pane, up in moves.items():
        at = table[panes[pane]][0]
        struct.pack_into("<f", out, at + 0x30, struct.unpack_from("<f", out, at + 0x30)[0] + up)
    i = panes[source]
    start, tag, _ = table[i]
    if tag != b"prt1":
        raise ValueError("%s: %s is no part" % (name, source))
    j = children_end(table, i)[1]
    end = table[j][0]
    copy = bytearray(out[start:end])
    copy[0xC:0x24] = PANE.encode().ljust(24, b"\0")
    struct.pack_into("<f", copy, 0x30, struct.unpack_from("<f", copy, 0x30)[0] - step)
    out[end:end] = copy
    struct.pack_into("<I", out, 0xC, len(out))
    struct.pack_into("<H", out, 0x10, struct.unpack_from("<H", out, 0x10)[0] + j - i)
    return bytes(out)


def one(archive, entry):
    found = [archive[start:end] for name, _, start, end in sarc_nodes(archive) if name == entry]
    if len(found) != 1:
        raise ValueError("no %s" % entry)
    return found[0]


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def generate(files, read_pack, wide, out, say=print):
    """quit_ui/ at out, from the game's files (folder_files, index_files) and wide_ui/'s, where it has a shape"""
    shutil.rmtree(out, ignore_errors=True)
    layouts, tables = files
    pack = decompress(read_pack())
    params = {name: one(pack, PARAM % name) for name in MENUS}
    changed = {PARAM % name: add_entry(name, param) for name, param in params.items()}
    new = sarc_replace(pack, changed)
    # (the pack, and the two files' own entries in the table)
    pack_growth = {PACK[:-3]: len(new) - len(pack) + 0x2000, **{name: 0x1000 for name in changed}}
    write(os.path.join(out, PACK), compress(new))
    for shape in ("16x9", *VARIANTS):
        made = os.path.join(wide, shape)
        if shape != "16x9" and not os.path.isdir(made):
            continue

        def base(folder, name, game):
            path = os.path.join(made, folder, name)
            if not os.path.isfile(path):
                return game[name]()
            with open(path, "rb") as f:
                return f.read()

        growth = dict(pack_growth)   # (of the shape's own files)
        for name in MENUS:
            archive, entry = decompress(base("Layout", name + SUFFIX, layouts)), "blyt/%s.bflyt" % name
            grown = sarc_replace(archive, {entry: add_pane(name, one(archive, entry), params[name])})
            growth["Layout/" + (name + SUFFIX)[:-3]] = len(grown) - len(archive) + 0x2000
            write(os.path.join(out, shape, "Layout", name + SUFFIX), compress(grown))
        for name in tables:
            table = decompress(base(os.path.join("System", "Resource"), name, tables))
            write(os.path.join(out, shape, "System", "Resource", name), compress(grow_sizes(table, growth)))
        if shape == "16x9":   # (the one shape with a merged table: the wide UI is off with it)
            write(os.path.join(out, SIZES), "".join("%d %s\n" % (n, name) for name, n in growth.items()).encode())
    # (last: the host takes the folder only with it, so a run that stopped half way is not read)
    write(os.path.join(out, STAMP), (VERSION + "\n").encode())
    say("the pause menus' Quit Game button: made")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", required=True, help="the game folder (it holds romfs or wondershot_romfs.idx)")
    args = parser.parse_args(argv)
    romfs, out, wide = (os.path.join(args.game, name) for name in ("romfs", FOLDER, "wide_ui"))
    index = os.path.join(args.game, "wondershot_romfs.idx")
    if os.path.isfile(index):   # (direct reads: no romfs folder)
        import nup
        with nup.IndexedRomfs(index) as game:
            generate(index_files(game), lambda: game.read(PACK), wide, out)
    else:
        def read_pack():
            with open(os.path.join(romfs, PACK), "rb") as f:
                return f.read()
        generate(folder_files(romfs), read_pack, wide, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
