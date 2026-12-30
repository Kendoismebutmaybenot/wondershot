"""The Achievements and Quit Game buttons of Wonder's own pause menus (issue #76), and the achievements' rows, made from the
player's own files.

The course's pause menu (layout Pause) and the world map's Main Menu (layout MainMenu) make their buttons from a table in
Pack/Bootup: a pane of the layout, and what a press writes. Here each gets two more, last in its table, so every button of
the game's keeps its pane and its action:

- the layout: copies of the game's own buttons (Exit Course and Settings' icon, Return to Title), and the panes around moved
  to make room. The moves are of whole panes that no animation of the menu writes up or down;
- the table: an entry for each whose press writes a result the game does not have (host/wonder_quit_button.c takes it: Quit
  Game asks with the game's own question and closes the game, Achievements opens the game's Options screen on their page).

The Options screen's row (layout LOptionParts) gets one more pane, N_Ach, hidden until a row shows an achievement
(host/wonder_pc_menu.c): its icon, title, description and state, each a copy of one of the row's own panes, so they have the
game's fonts, colours and pill.

They are written to <game folder>/quit_ui: Pack/, the same for every shape, and <shape>/ (16x9 and wonder_wide_ui.py's) with
the three layouts and the size table; sizes.txt what its entries grew by. The host reads them in place of the game's, under
any mod's; without them the menus are the game's. Nothing here holds game data.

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
VERSION = "2"
PACK = "Pack/Bootup.Nin_Ounce_NVN2.pack.zs"
PARAM = "Gyml/UIExtraScreenParam/%s.game__UIExtraScreenParam.bgyml"
# the new buttons, in the order they come last in each table: (pane, name, {menu: result}) (host/wonder_quit_button.c reads
# the results)
BUTTONS = (
    ("L_AchBtn", "AchBtn", {"Pause": "Achievements", "MainMenu": "Achievements"}),
    ("L_QuitBtn", "QuitBtn", {"Pause": "QuitGameOut", "MainMenu": "QuitGameTitle"}),
)
# layout: ({pane: how far it moves right and up}, {new pane: (the button it is a copy of, how far right and up of that button once
# moved)}, {pane: its size as a part of the game's}). Canvas units: the screen is 1080 high. The steps are the game's own (130
# and 128)
SMALL = 0.9   # (the course menu's icons: five of them in the row that has room for four)
ICONS = ("L_PlayerChangeBtn", "L_OptionBtn", "L_HelpBtn", "L_AmiiboBtn")
MENUS = {
    # (one column: Continue, Restart, Exit, Quit, then the row of icons, Achievements last in it)
    "Pause": ({"L_BtnContinue": (0.0, 30.0), "L_RetryBtn": (0.0, 50.0), "L_BtnExit": (0.0, 50.0), **{p: (0.0, -15.0) for p in ICONS}},
              {"L_AchBtn": ("OptionBtn", 0.0, 0.0), "L_QuitBtn": ("BtnExit", 0.0, -130.0)},
              {**{p: SMALL for p in ICONS}, "L_AchBtn": SMALL}),
    # (two rows of two: Save and Achievements, Return to Title and Quit Game)
    "MainMenu": ({"L_SaveBtn": (-235.0, 0.0), "L_TitleBtn": (-235.0, 0.0)},
                 {"L_AchBtn": ("TitleBtn", 470.0, 128.0), "L_QuitBtn": ("TitleBtn", 470.0, 0.0)}, {}),
}
# The course menu's icons are placed by an animation with a frame for each set of them that shows: without amiibo, Player Options
# alone, all of them. {pane: its place across in each}, the new button last in every set
STATE = "StateBtnS"
PLACES = {"L_PlayerChangeBtn": (-200.0, -65.0, -239.0), "L_OptionBtn": (-71.0, 0.0, -123.0), "L_HelpBtn": (58.0, 58.0, -7.0),
          "L_AmiiboBtn": (109.0, 109.0, 109.0), "L_AchBtn": (187.0, 65.0, 225.0)}
LABEL_ROOM = 128   # (bytes of UTF-16 in an icon's name)
ROW = "LOptionParts"
ROW_PANE = "N_Ach"
# N_Ach's panes: (name, the row's own pane it is a copy of, x, y, width, height, {what else}). The row is 1550 wide, 94 high, its
# middle 0. "white": a colour of its own (in a material of its own), "size": the text's size as a part of the font's, "room": bytes of
# UTF-16 its text has room for (the game's own are made with a word's and grow), "centre": in the middle, not from the left.
# Two of each text: on a row, and on the row the cursor is on
ROW_PARTS = (
    ("P_AchIcon", "P_Icon", -714.0, 0.0, 80.0, 80.0, {"white": 0xFFFFFFFF}),
    ("T_AchTitle", "T_Subject", -141.0, 18.0, 1020.0, 46.0, {"size": 0.76, "room": 160}),
    ("T_AchTitleSel", "T_SubjectSelect", -141.0, 18.0, 1020.0, 46.0, {"size": 0.76, "room": 160}),
    ("T_AchText", "T_Subject", -141.0, -21.0, 1020.0, 36.0, {"size": 0.56, "room": 512}),
    ("T_AchTextSel", "T_SubjectSelect", -141.0, -21.0, 1020.0, 36.0, {"size": 0.56, "room": 512}),
    ("P_AchPill", "P_SelectionBG", 560.0, 0.0, 310.0, 60.0, {}),
    ("P_AchPillDone", "P_SelectionBG", 560.0, 0.0, 310.0, 60.0, {"white": 0x096457FF}),
    ("T_AchValue", "T_Selection", 560.0, 1.0, 280.0, 50.0, {"size": 0.74, "room": 80}),
    ("T_AchValueDone", "T_Subject", 560.0, 1.0, 280.0, 50.0, {"size": 0.74, "room": 80, "centre": 1}),
)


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
    """The menu's table with the new buttons last: each the entry of the button it is a copy of, with its own pane, name and
    result"""
    version, root = byml_load(param)
    buttons = root[1]["ButtonInfoGenerateTable"][1]
    named = {b[1]["UniqueName"][1]: b[1] for b in buttons}
    for pane, button, results in BUTTONS:
        source = MENUS[name][1][pane][0]
        if source not in named:
            raise ValueError("%s: no %s" % (name, source))
        if button in named:
            raise ValueError("%s: a %s is there already" % (name, button))
        entry = dict(named[source])
        decide = dict(entry["DecideInfoGenerateTable"][1])
        decide["EnumValue"] = STRING, results[name]
        entry.update(PaneName=(STRING, pane), UniqueName=(STRING, button), DecideInfoGenerateTable=(DICT, decide))
        buttons.append((DICT, entry))
    return byml_save(version, root)


def move(data, at, right, up):
    x, y = struct.unpack_from("<ff", data, at + 0x2C)
    struct.pack_into("<ff", data, at + 0x2C, x + right, y + up)


def panes_of(name, layout, wanted, new):
    """(sections, {pane name: its place in them}); every pane wanted is there and none of the new"""
    table = list(sections(layout))
    panes = {pane_name(layout, at): i for i, (at, tag, _) in enumerate(table) if tag in PANE_TAGS}
    lacking = [p for p in wanted if p not in panes]
    if lacking:
        raise ValueError("%s: no pane %s" % (name, ", ".join(lacking)))
    if any(p in panes for p in new):
        raise ValueError("%s: it has the new panes already" % name)
    return table, panes


def add_pane(name, layout, param):
    """The menu's layout with the panes moved and each new button's pane right after the one it copies"""
    moves, places, scales = MENUS[name]
    named = {b[1]["UniqueName"][1]: b[1]["PaneName"][1] for b in byml_load(param)[1][1]["ButtonInfoGenerateTable"][1]}
    out = bytearray(layout)
    table, panes = panes_of(name, out, (*(named[button] for button, _, _ in places.values()), *moves), places)
    for pane, (right, up) in moves.items():
        move(out, table[panes[pane]][0], right, up)
    for pane, (button, right, up) in reversed(places.items()):
        table = list(sections(out))
        i = next(k for k, (at, tag, _) in enumerate(table) if tag in PANE_TAGS and pane_name(out, at) == named[button])
        start, tag, size = table[i]
        if tag != b"prt1":
            raise ValueError("%s: %s is no part" % (name, named[button]))
        j = children_end(table, i)[1]
        end = table[j][0]
        copy = bytearray(out[start:end])
        copy[0xC:0x24] = pane.encode().ljust(24, b"\0")
        move(copy, 0, right, up)
        text = copy.find(b"txt1", 0, size)
        if text >= 0:   # (a text of its own, an icon's name: made with a word's room)
            struct.pack_into("<H", copy, text + 0x54, LABEL_ROOM)
        out[end:end] = copy
        struct.pack_into("<H", out, 0x10, struct.unpack_from("<H", out, 0x10)[0] + j - i)
    for at, tag, _ in sections(out):
        if tag in PANE_TAGS and pane_name(out, at) in scales:
            x, y = struct.unpack_from("<ff", out, at + 0x44)
            struct.pack_into("<ff", out, at + 0x44, x * scales[pane_name(out, at)], y * scales[pane_name(out, at)])
    for at, tag, size in list(sections(out)):   # (the group of the panes the icons' animation has)
        if name == "Pause" and tag == b"grp1" and out[at + 8:at + 42].split(b"\0")[0] == STATE.encode():
            count = struct.unpack_from("<H", out, at + 42)[0]
            out[at + size:at + size] = b"L_AchBtn".ljust(24, b"\0")
            struct.pack_into("<I", out, at + 4, size + 24)
            struct.pack_into("<H", out, at + 42, count + 1)
            break
    struct.pack_into("<I", out, 0xC, len(out))
    return bytes(out)


def place_icons(animation):
    """The course menu's icons' animation with their places of PLACES, and the new one's entry last"""
    pai = animation.index(b"pai1")
    size = struct.unpack_from("<I", animation, pai + 4)[0]
    count, table = struct.unpack_from("<HI", animation, pai + 14)
    starts = list(struct.unpack_from("<%dI" % count, animation, pai + table))

    def curve(kind, target, form, keys):
        return kind + struct.pack("<IIBBBxHxxI", 1, 12, 0, target, form, len(keys), 12) + b"".join(keys)

    entries, seen = [], {}
    for start, end in zip(starts, starts[1:] + [size]):
        entry = animation[pai + start:pai + end]
        name = entry[:28].split(b"\0")[0].decode()
        tags = [entry[a:b] for a, b in zip(*(lambda o: (o, o[1:] + [len(entry)]))(list(
            struct.unpack_from("<%dI" % entry[28], entry, 32))))]
        seen[name] = {t[:4]: t for t in tags}
        if set(seen[name]) != {b"FLPA", b"FLVI"}:
            raise ValueError("%s: %s has other curves" % (STATE, name))
        entries.append(name)
    if sorted(entries + ["L_AchBtn"]) != sorted(PLACES):
        raise ValueError("%s: other panes: %s" % (STATE, ", ".join(entries)))
    seen["L_AchBtn"] = {b"FLVI": curve(b"FLVI", 0, 1, [struct.pack("<fI", 0.0, 1)])}   # (always there)
    blobs = []
    for name in entries + ["L_AchBtn"]:
        a, b, c = PLACES[name]
        # (a frame's own place holds from it to the next: two keys at each step, as the game's)
        keys = [struct.pack("<fff", frame, x, 0.0) for frame, x in ((0, a), (1, a), (1, b), (2, b), (2, c))]
        place, shown = curve(b"FLPA", 0, 2, keys), seen[name][b"FLVI"]
        blobs.append(name.encode().ljust(28, b"\0") + struct.pack("<BBxxII", 2, 0, 40, 40 + len(place)) + place + shown)
    head = bytearray(animation[pai:pai + table])
    at = table + 4 * len(blobs)
    offsets = []
    for blob in blobs:
        offsets.append(at)
        at += len(blob)
    struct.pack_into("<I", head, 4, at)
    struct.pack_into("<H", head, 14, len(blobs))
    out = bytearray(animation[:pai]) + head + struct.pack("<%dI" % len(offsets), *offsets) + b"".join(blobs) + animation[pai + size:]
    struct.pack_into("<I", out, 0xC, len(out))
    return bytes(out)


def add_material(out, source, name, white):
    """A copy of material number source at the end of the layout's materials, with its own name and white colour: its number"""
    at, _, size = next(s for s in sections(out) if s[1] == b"mat1")
    n = struct.unpack_from("<H", out, at + 8)[0]
    offsets = list(struct.unpack_from("<%dI" % n, out, at + 12))
    start = offsets[source]
    copy = bytearray(out[at + start:at + min([o for o in offsets if o > start] or [size])])
    copy[0:28] = name.encode().ljust(28, b"\0")
    struct.pack_into(">I", copy, 0x28, white)   # (28 the name, flags, unknown, black, white: R G B A)
    body = bytes(out[at + 12 + 4 * n:at + size])
    head = struct.pack("<%dI" % (n + 1), *(o + 4 for o in offsets), size + 4)
    new = bytearray(out[at:at + 12]) + head + body + copy
    struct.pack_into("<I", new, 4, len(new))
    struct.pack_into("<H", new, 8, n + 1)
    out[at:at + size] = new
    return n


def add_row_panes(layout):
    """The Options row's layout with N_Ach last under N_All"""
    out = bytearray(layout)
    names = [p[0] for p in ROW_PARTS]
    table, panes = panes_of(ROW, out, ["N_All", "N_Subject", "T_SubjectHD"] + [p[1] for p in ROW_PARTS], [ROW_PANE] + names)

    def material_at(at, tag):
        return at + (0x64 if tag == b"pic1" else 0x58)

    numbers = {}
    for name, source, _, _, _, _, more in ROW_PARTS:
        if "white" in more:
            at, tag, _ = table[panes[source]]
            numbers[name] = add_material(out, struct.unpack_from("<H", out, material_at(at, tag))[0], name, more["white"])
            table = list(sections(out))   # (each pane keeps its place among them)
    def user_data(pane):
        at, tag, size = table[panes[pane] + 1]
        return bytes(out[at:at + size]) if tag == b"usd1" else b""

    parts, count = b"", 0
    for name, source, x, y, width, height, more in ROW_PARTS:
        at, tag, size = table[panes[source]]
        # (its user data: a pill's round shape, and how far a text too long for its pane shrinks, as T_SubjectHD's does)
        data = user_data("T_SubjectHD" if tag == b"txt1" else source)
        pane = bytearray(out[at:at + size])
        pane[0xC:0x24] = name.encode().ljust(24, b"\0")
        struct.pack_into("<ff", pane, 0x2C, x, y)
        struct.pack_into("<ff", pane, 0x4C, width, height)
        pane[8] = pane[8] & ~1   # (hidden: the host shows what a row has)
        if name in numbers:
            struct.pack_into("<H", pane, material_at(0, tag), numbers[name])
        if tag == b"txt1":
            struct.pack_into("<H", pane, 0x54, more["room"])
            struct.pack_into("<ff", pane, 0x70, more["size"], more["size"])
            if more.get("centre"):
                pane[0x5C] = 0
        parts += pane + data
        count += 2 if data else 1
    group = bytearray(out[table[panes["N_Subject"]][0]:][:table[panes["N_Subject"]][2]])
    group[0xC:0x24] = ROW_PANE.encode().ljust(24, b"\0")
    group[8] &= ~1
    end = table[children_end(table, panes["N_All"])[1] - 1][0]   # (N_All's own pae1: last under it, over its other panes)
    out[end:end] = bytes(group) + b"pas1" + struct.pack("<I", 8) + parts + b"pae1" + struct.pack("<I", 8)
    struct.pack_into("<I", out, 0xC, len(out))
    struct.pack_into("<H", out, 0x10, struct.unpack_from("<H", out, 0x10)[0] + count + 3)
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
        for name in (*MENUS, ROW):
            archive, entry = decompress(base("Layout", name + SUFFIX, layouts)), "blyt/%s.bflyt" % name
            made_of = one(archive, entry)
            new = {entry: add_row_panes(made_of) if name == ROW else add_pane(name, made_of, params[name])}
            if name == "Pause":
                icons = "anim/Pause_%s.bflan" % STATE
                new[icons] = place_icons(one(archive, icons))
            grown = sarc_replace(archive, new)
            growth["Layout/" + (name + SUFFIX)[:-3]] = len(grown) - len(archive) + 0x2000
            write(os.path.join(out, shape, "Layout", name + SUFFIX), compress(grown))
        for name in tables:
            table = decompress(base(os.path.join("System", "Resource"), name, tables))
            write(os.path.join(out, shape, "System", "Resource", name), compress(grow_sizes(table, growth)))
        if shape == "16x9":   # (the one shape with a merged table: the wide UI is off with it)
            write(os.path.join(out, SIZES), "".join("%d %s\n" % (n, name) for name, n in growth.items()).encode())
    # (last: the host takes the folder only with it, so a run that stopped half way is not read)
    write(os.path.join(out, STAMP), (VERSION + "\n").encode())
    say("the pause menus' Achievements and Quit Game buttons: made")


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
