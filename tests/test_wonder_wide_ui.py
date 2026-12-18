"""Wonder's wide UI generator on made-up layouts: no game data."""
import importlib.util
import math
import os
from pathlib import Path
import struct
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("wonder_wide_ui", ROOT / "nx2/wonder_wide_ui.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def section(tag, body):
    return tag + struct.pack("<I", 8 + len(body)) + body


def pane(tag, name, x=0.0, width=30.0, origin=0, y=0.0, height=40.0, align=None, scale=(1.0, 1.0)):
    body = bytearray(0x4C)
    body[1] = origin if align is None else align
    body[4:28] = name.encode().ljust(24, b"\0")
    struct.pack_into("<ff", body, 0x24, x, y)
    struct.pack_into("<ff", body, 0x3C, scale[0], scale[1])
    struct.pack_into("<ff", body, 0x44, width, height)
    return section(tag, bytes(body))


def layout(parts):
    parts = [section(b"lyt1", struct.pack("<Iff", 0, 1920.0, 1080.0))] + parts
    body = b"".join(parts)
    head = bytearray(0x14)
    head[:8] = b"FLYT\xff\xfe\x14\x00"
    struct.pack_into("<IH", head, 0xC, 0x14 + len(body), len(parts))
    return bytes(head) + body


def sarc(name, data):
    names = name.encode() + b"\0"
    names += b"\0" * (-len(names) % 4)
    start = (0x20 + 0x10 + 8 + len(names) + 255) & ~255
    head = struct.pack("<4sHHIII", b"SARC", 0x14, 0xFEFF, start + len(data), start, 0x100)
    head += struct.pack("<4sHHI", b"SFAT", 0xC, 1, 0x65)
    head += struct.pack("<IIII", 0, 0x01000000, 0, len(data))
    head += struct.pack("<4sHH", b"SFNT", 8, 0) + names
    return head.ljust(start, b"\0") + data


def read(layout_bytes):
    found = {}
    for at, tag, _ in ui.sections(layout_bytes):
        if tag == b"lyt1":
            found["canvas"] = struct.unpack_from("<f", layout_bytes, at + 0xC)[0]
        elif tag in ui.PANE_TAGS:
            found[ui.pane_name(layout_bytes, at)] = (struct.unpack_from("<f", layout_bytes, at + 0x2C)[0],
                                                     struct.unpack_from("<f", layout_bytes, at + 0x4C)[0])
    return found


def read_tall(layout_bytes):
    found = {"canvas": None, "panes": {}, "scales": {}, "align": {}}
    for at, tag, _ in ui.sections(layout_bytes):
        if tag == b"lyt1":
            found["canvas"] = struct.unpack_from("<ff", layout_bytes, at + 0xC)
        elif tag in ui.PANE_TAGS:
            name = ui.pane_name(layout_bytes, at)
            x, y = struct.unpack_from("<ff", layout_bytes, at + 0x2C)
            w, h = struct.unpack_from("<ff", layout_bytes, at + 0x4C)
            found["panes"][name] = (x, y, w, h)
            found["scales"][name] = struct.unpack_from("<ff", layout_bytes, at + 0x44)
            found["align"][name] = layout_bytes[at + 9]
    return found


def only_layout(archive, name):
    return next(archive[start:end] for entry, _, start, end in ui.sarc_nodes(archive) if entry == name)


def only_entry(archive, name):
    return next(archive[start:end] for entry, _, start, end in ui.sarc_nodes(archive) if entry == name)


def sarc_many(files):
    names, placed, data = bytearray(), [], bytearray()
    for name, blob in files:
        offset = len(names)
        names += name.encode() + b"\0"
        names += b"\0" * (-len(names) % 4)
        start = len(data)
        data += blob
        data += b"\0" * (-len(data) % 0x10)
        placed.append((offset, start, start + len(blob)))
    start = (0x20 + 0x10 * len(placed) + 8 + len(names) + 0xFF) & ~0xFF
    head = struct.pack("<4sHHIII", b"SARC", 0x14, 0xFEFF, start + len(data), start, 0x100)
    head += struct.pack("<4sHHI", b"SFAT", 0xC, len(placed), 0x65)
    for offset, begin, end in placed:
        head += struct.pack("<IIII", 0, 0x01000000 | (offset // 4), begin, end)
    head += struct.pack("<4sHH", b"SFNT", 8, 0) + bytes(names)
    return head.ljust(start, b"\0") + bytes(data)


def window(name, width, height, scale_x=240.0, scale_y=240.0, frame=(8, 8, 8, 8)):
    body = bytearray(0xA4)
    body[4:28] = name.encode().ljust(24, b"\0")
    struct.pack_into("<ff", body, 0x3C, scale_x, scale_y)
    struct.pack_into("<ff", body, 0x44, width, height)
    struct.pack_into("<4H", body, 0x54, *frame)
    return section(b"wnd1", bytes(body))


def bflan(entry_name, size_x, size_y):
    targets = []
    for target, keys in ((8, size_x), (9, size_y)):
        blob = bytearray(struct.pack("<BBBBHHI", 0, target, 2, 0, len(keys), 0, 12))
        for frame, value, slope in keys:
            blob += struct.pack("<fff", frame, value, slope)
        targets.append(bytes(blob))
    first = 16
    tag = b"FLPA" + struct.pack("<B3xII", 2, first, first + len(targets[0])) + targets[0] + targets[1]
    entry = entry_name.encode().ljust(28, b"\0") + bytes([1, 0, 0, 0]) + struct.pack("<I", 0x24) + tag
    body = struct.pack("<HBBHHI", 85, 0, 0, 0, 1, 0x14) + struct.pack("<I", 0x18) + entry
    pai = b"pai1" + struct.pack("<I", 8 + len(body)) + body
    return b"FLAN\xff\xfe\x14\x00" + b"\0" * 12 + pai


def animation_keys(blob, target):
    pai = blob.find(b"pai1")
    count = struct.unpack_from("<H", blob, pai + 14)[0]
    table = struct.unpack_from("<I", blob, pai + 16)[0]
    for i in range(count):
        entry = pai + struct.unpack_from("<I", blob, pai + table + 4 * i)[0]
        if bytes(blob[entry:entry + 28]).split(b"\0")[0] != b"W_Wipe":
            continue
        tags = blob[entry + 28]
        for j in range(tags):
            tag = entry + struct.unpack_from("<I", blob, entry + 32 + 4 * j)[0]
            for k in range(blob[tag + 4]):
                a = tag + struct.unpack_from("<I", blob, tag + 8 + 4 * k)[0]
                if blob[a + 1] != target:
                    continue
                keys = struct.unpack_from("<H", blob, a + 4)[0]
                at = a + struct.unpack_from("<I", blob, a + 8)[0]
                return [struct.unpack_from("<f", blob, at + q * 12 + 4)[0] for q in range(keys)]
    return None


def main():
    start, end = section(b"pas1", b""), section(b"pae1", b"")
    hud = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"pan1", "N_HUD_LT"), start,
                  pane(b"txt1", "T_Coins", x=-860.0), end, pane(b"pan1", "N_BigRandomCoin00", x=1000.0),
                  pane(b"pan1", "N_StateTimer"), pane(b"pan1", "N_HelpMode"), end])
    hud_archive = sarc("blyt/GameDisplay.bflyt", hud)
    missing = []
    out = only_layout(ui.patch_archive("GameDisplay", hud_archive, 12 / 5, 12 / 5, missing), "blyt/GameDisplay.bflyt")
    got = read(out)
    assert not missing
    assert got["canvas"] == 2592.0
    assert got["UW_N_HUD_LT"][0] == -336.0 and got["UW_N_BigRandomCoin00"][0] == 336.0
    assert got["N_BigRandomCoin00"][0] == 1000.0 and got["T_Coins"][0] == -860.0, "positions animations write stay"
    assert struct.unpack_from("<I", out, 0xC)[0] == len(out)
    assert len(list(ui.sections(out))) == struct.unpack_from("<H", out, 0x10)[0]
    # the moved group keeps its child inside it
    names = [ui.pane_name(out, at) if tag in ui.PANE_TAGS else tag.decode() for at, tag, _ in ui.sections(out)]
    assert names[names.index("UW_N_HUD_LT"):][:7] == ["UW_N_HUD_LT", "pas1", "N_HUD_LT", "pas1", "T_Coins", "pae1", "pae1"]

    # the course intro's lives icon and count keep their 16:9 place as in main's layouts (not anchored to the left edge)
    course_in = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                        pane(b"pic1", "P_BG", width=1920.0), pane(b"pic1", "P_Ground", width=1920.0),
                        pane(b"pic1", "P_PtnJagStatic", width=1920.0), pane(b"pic1", "P_PtnJag", width=1920.0),
                        pane(b"pan1", "N_ZankiInOut", x=-1180.0), pane(b"prt1", "L_BadgeReccomend", x=-900.0),
                        pane(b"txt1", "S_CourseName", x=-800.0), pane(b"txt1", "S_TrainingConditionName", x=-800.0), end])
    del missing[:]
    got = read(only_layout(ui.patch_archive("CourseIn", sarc("blyt/CourseIn.bflyt", course_in), 43 / 18, 12 / 5, missing),
                           "blyt/CourseIn.bflyt"))
    assert not missing
    assert "UW_N_ZankiInOut" not in got and got["N_ZankiInOut"][0] == -1180.0

    # a fade fills the new canvas; a screen with no table widens only full-width backdrops
    fade = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"pic1", "P_Fade", width=1920.0), end])
    got = read(only_layout(ui.patch_archive("FadeBlack", sarc("blyt/FadeBlack.bflyt", fade), 32 / 9, 32 / 9, missing),
                           "blyt/FadeBlack.bflyt"))
    assert got["canvas"] == 3840.0 and got["P_Fade"] == (0.0, 3840.0)
    new = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"pic1", "P_BG", width=2000.0),
                  pane(b"pic1", "P_Icon", width=1920.0), pane(b"pic1", "P_BGSmall", width=400.0),
                  pane(b"pic1", "P_Footer", x=-960.0, width=1920.0, origin=1), end])
    got = read(only_layout(ui.patch_archive("NewScreen", sarc("blyt/NewScreen.bflyt", new), 32 / 9, 32 / 9, missing),
                           "blyt/NewScreen.bflyt"))
    assert got["P_BG"][1] == 4000.0 and got["P_Icon"][1] == 1920.0 and got["P_BGSmall"][1] == 400.0
    assert got["P_Footer"] == (-1920.0, 3840.0), "held by its left edge: it moves out too"
    assert not missing
    ui.patch_archive("Pause", sarc("blyt/Pause.bflyt", fade), 12 / 5, 12 / 5, missing)
    assert missing == ["Pause/N_Left", "Pause/N_Right"]
    # a row the game lays out itself is left alone: a wrapper would take the pane out of the row
    row = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"ali1", "A_Btn"), start,
                  pane(b"prt1", "N_Left"), end, pane(b"pan1", "N_Right"), end])
    del missing[:]
    got = read(only_layout(ui.patch_archive("Pause", sarc("blyt/Pause.bflyt", row), 12 / 5, 12 / 5, missing),
                           "blyt/Pause.bflyt"))
    assert missing == ["Pause/N_Left"] and "UW_N_Left" not in got and "UW_N_Right" in got

    # a screen capture and the picture of it take the same width: any difference stretches the picture
    wipe = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"pan1", "N_Cap", width=1920.0),
                   pane(b"pic1", "P_CapUse", width=1920.0), pane(b"pan1", "N_CapSmall", width=900.0), end])
    del missing[:]
    got = read(only_layout(ui.patch_archive("WipeCourseIn", sarc("blyt/WipeCourseIn.bflyt", wipe), 43 / 18, 12 / 5, []),
                           "blyt/WipeCourseIn.bflyt"))
    assert got["N_Cap"][1] == got["P_CapUse"][1] == got["canvas"] == 2580.0 and got["N_CapSmall"][1] == 900.0

    # WipeCourseIn's fractal iris is a 9-slice window (W_Wipe) around a transparent opening animated by
    # its bflan's SizeX/SizeY. Scale the opening with the canvas (so the fully-open key shows the whole
    # wide screen, like one picture), keep it round, and extend the frame outward enough to cover the
    # edges when closing, even with its map-positioned N_Pos off-centre. N_Cap/P_CapUse still fill the
    # canvas together (the #44 transition fill).
    size_x = [(0.0, 25.5, -1.1163), (15.0, 17.0, 0.0), (25.0, 17.25, 0.0), (65.0, 17.25, 0.0), (85.0, 16.0, 0.0)]
    size_y = [(0.0, 25.5, -1.1163), (15.0, 17.0, 0.0), (25.0, 17.25, 0.0), (65.0, 17.25, 0.0), (85.0, 16.0, 0.0)]
    wipe_in = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                      pane(b"pan1", "N_Cap", width=1920.0, height=1080.0),
                      pane(b"pic1", "P_CapUse", width=1920.0, height=1080.0),
                      window("W_Wipe", 16.0, 16.0, 240.0, 240.0, (8, 8, 8, 8)), end])
    for aspect, background in ((43 / 18, 12 / 5), (32 / 9, 32 / 9)):
        archive = sarc_many([("blyt/WipeCourseIn.bflyt", wipe_in),
                             ("anim/WipeCourseIn_In.bflan", bflan("W_Wipe", size_x, size_y)),
                             ("anim/WipeCourseIn_Out.bflan", bflan("W_Wipe", [(0.0, 16.0, 0.0)], [(0.0, 16.0, 0.0)]))])
        del missing[:]
        out_arc = ui.patch_archive("WipeCourseIn", archive, aspect, background, missing)
        assert not missing
        out_layout = only_layout(out_arc, "blyt/WipeCourseIn.bflyt")
        got = read(out_layout)
        assert got["canvas"] == got["N_Cap"][1] == got["P_CapUse"][1]
        at = ui.find_window(out_layout, "W_Wipe")
        width, height = struct.unpack_from("<ff", out_layout, at + 0x4C)
        scale_x, scale_y = struct.unpack_from("<ff", out_layout, at + 0x44)
        left, right, top, bottom = struct.unpack_from("<4H", out_layout, at + 0x5C)
        factor = got["canvas"] / 1920.0
        assert left == right == top == bottom and width == height == left + right == top + bottom
        assert width - left - right == 0.0 and height - top - bottom == 0.0, "rest form closes the opening"
        assert width * scale_x / 2 >= ui.WIPE_MARGIN * got["canvas"], "frame covers N_Pos anywhere on the canvas"
        changed_in = only_entry(out_arc, "anim/WipeCourseIn_In.bflan")
        got_x = animation_keys(changed_in, 8)
        got_y = animation_keys(changed_in, 9)
        for old_x, new_x, key_y in zip([k[1] for k in size_x], got_x, got_y):
            open_x = new_x - left - right
            open_y = key_y - top - bottom
            assert abs(open_x - (old_x - 16.0) * factor) < 1e-4
            assert abs(open_y - open_x) < 1e-4, "opening stays round"
            assert open_x >= 0.0
        assert abs(got_x[-1] - width) < 1e-4 and abs(got_y[-1] - height) < 1e-4, "last key closes the opening"
        full_open_w = (got_x[0] - left - right) * scale_x
        full_open_h = (got_y[0] - top - bottom) * scale_y
        assert full_open_w >= got["canvas"] + 360.0, "fully-open opening covers the wide canvas and N_Pos offset"
        assert full_open_h >= 1080.0, "fully-open opening covers the canvas height"
        assert abs(full_open_w - full_open_h) < 1e-3
        changed_out = only_entry(out_arc, "anim/WipeCourseIn_Out.bflan")
        assert animation_keys(changed_out, 8) == [width] and animation_keys(changed_out, 9) == [height]
    # Taller variants: the same round iris opening takes the taller axis (canvas_h / 1080), still covers the
    # whole tall canvas including the centre/edge margin, and the frame still closes over the taller edges.
    for aspect, canvas_h in ((4 / 3, 1440.0), (16 / 10, 1200.0)):
        archive = sarc_many([("blyt/WipeCourseIn.bflyt", wipe_in),
                             ("anim/WipeCourseIn_In.bflan", bflan("W_Wipe", size_x, size_y)),
                             ("anim/WipeCourseIn_Out.bflan", bflan("W_Wipe", [(0.0, 16.0, 0.0)], [(0.0, 16.0, 0.0)]))])
        del missing[:]
        out_arc = ui.patch_archive("WipeCourseIn", archive, aspect, aspect, missing)
        assert not missing
        out_layout = only_layout(out_arc, "blyt/WipeCourseIn.bflyt")
        got = read_tall(out_layout)
        assert got["canvas"] == (1920.0, canvas_h)
        assert got["panes"]["N_Cap"][2:] == (1920.0, canvas_h)
        assert got["panes"]["P_CapUse"][2:] == (1920.0, canvas_h)
        at = ui.find_window(out_layout, "W_Wipe")
        width, height = struct.unpack_from("<ff", out_layout, at + 0x4C)
        scale_x, scale_y = struct.unpack_from("<ff", out_layout, at + 0x44)
        left, right, top, bottom = struct.unpack_from("<4H", out_layout, at + 0x5C)
        factor = canvas_h / 1080.0
        assert left == right == top == bottom and width == height == left + right == top + bottom
        assert width - left - right == 0.0 and height - top - bottom == 0.0, "rest form closes the opening"
        assert width * scale_x / 2 >= ui.WIPE_MARGIN * math.hypot(1920.0, canvas_h) - 1e-3, \
            "frame covers N_Pos anywhere on the tall canvas"
        changed_in = only_entry(out_arc, "anim/WipeCourseIn_In.bflan")
        got_x = animation_keys(changed_in, 8)
        got_y = animation_keys(changed_in, 9)
        for old_x, new_x, key_y in zip([k[1] for k in size_x], got_x, got_y):
            open_x = new_x - left - right
            open_y = key_y - top - bottom
            assert abs(open_x - (old_x - 16.0) * factor) < 1e-4
            assert abs(open_y - open_x) < 1e-4, "opening stays round"
            assert open_x >= 0.0
        assert abs(got_x[-1] - width) < 1e-4 and abs(got_y[-1] - height) < 1e-4, "last key closes the opening"
        full_open_w = (got_x[0] - left - right) * scale_x
        full_open_h = (got_y[0] - top - bottom) * scale_y
        assert full_open_w >= 1920.0 + 360.0 and full_open_h >= canvas_h + 360.0
        assert abs(full_open_w - full_open_h) < 1e-3
        changed_out = only_entry(out_arc, "anim/WipeCourseIn_Out.bflan")
        assert animation_keys(changed_out, 8) == [width] and animation_keys(changed_out, 9) == [height]

    # a screen-wide scissor spans the new canvas by its parent's scale; its own width (animated) and its
    # contents' size and place stay
    card = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"scr1", "S_All", x=960.0, width=1920.0),
                   start, pane(b"pan1", "N_BG", x=-960.0), end, end])
    out = only_layout(ui.patch_archive("Card", sarc("blyt/Card.bflyt", card), 32 / 9, 32 / 9, []), "blyt/Card.bflyt")
    got = read(out)
    scales = {ui.pane_name(out, at): struct.unpack_from("<f", out, at + 0x44)[0]
              for at, tag, _ in ui.sections(out) if tag in ui.PANE_TAGS}
    assert got["S_All"] == (960.0, 1920.0) and scales["UWS_S_All"] == 2.0 and scales["UWI_S_All"] == 0.5
    outer, inner = scales["UWS_S_All"], scales["UWI_S_All"]
    assert outer * (got["S_All"][0] + got["UWI_S_All"][0] + inner * got["N_BG"][0]) == 0.0, "N_BG stays in the middle"
    names = [ui.pane_name(out, at) if tag in ui.PANE_TAGS else tag.decode() for at, tag, _ in ui.sections(out)]
    assert names[names.index("UWS_S_All"):][:9] == ["UWS_S_All", "pas1", "S_All", "pas1", "UWI_S_All", "pas1",
                                                    "N_BG", "pae1", "pae1"]
    assert len(list(ui.sections(out))) == struct.unpack_from("<H", out, 0x10)[0]

    # Taller variants (4:3 -> 1920 x 1440, 16:10 -> 1920 x 1200): the canvas grows in height, top/bottom pane groups
    # get a parent moved by +-(canvas_h-1080)/2 (animations still write the original positions), and full-height
    # backgrounds/captures take the taller height, with bottom-origin panes moved so their bottom edge stays at the
    # new screen edge.
    for aspect, canvas_h, shift in ((4 / 3, 1440.0, 180.0), (16 / 10, 1200.0, 60.0)):
        del missing[:]
        out = only_layout(ui.patch_archive("GameDisplay", hud_archive, aspect, aspect, missing), "blyt/GameDisplay.bflyt")
        got = read_tall(out)
        assert not missing
        assert got["canvas"] == (1920.0, canvas_h)
        for top_pane in ("UWY_N_HUD_LT", "UWY_N_BigRandomCoin00", "UWY_N_StateTimer"):
            assert got["panes"][top_pane][:2] == (0.0, shift)
            assert got["scales"][top_pane] == (1.0, 1.0)
        assert got["panes"]["UWY_N_HelpMode"][:2] == (0.0, -shift)
        assert got["panes"]["N_HUD_LT"][:2] == (0.0, 0.0)
        assert got["panes"]["N_BigRandomCoin00"][:2] == (1000.0, 0.0), "positions animations write stay"
        assert len(list(ui.sections(out))) == struct.unpack_from("<H", out, 0x10)[0]

        fade = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                       pane(b"pic1", "P_Fade", width=1920.0, height=1080.0), end])
        got = read_tall(only_layout(ui.patch_archive("FadeBlack", sarc("blyt/FadeBlack.bflyt", fade),
                                                     aspect, aspect, []), "blyt/FadeBlack.bflyt"))
        assert got["canvas"] == (1920.0, canvas_h) and got["panes"]["P_Fade"] == (0.0, 0.0, 1920.0, canvas_h)

        # a bottom-origin full-screen backdrop moves its bottom edge to the taller canvas's bottom edge
        option = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                         pane(b"pic1", "P_BG", y=-540.0, width=1920.0, height=1080.0, align=0x08),
                         pane(b"pan1", "N_Header"), pane(b"pan1", "N_Footer"), pane(b"pan1", "N_LoadIcon"), end])
        del missing[:]
        got = read_tall(only_layout(ui.patch_archive("Option", sarc("blyt/Option.bflyt", option), aspect, aspect, missing),
                                    "blyt/Option.bflyt"))
        assert not missing
        assert got["panes"]["P_BG"] == (0.0, -canvas_h / 2.0, 1920.0, canvas_h)
        assert got["panes"]["UWY_N_Header"][1] == shift and got["panes"]["UWY_N_Footer"][1] == -shift
        assert got["panes"]["UWY_N_LoadIcon"][1] == -shift

        # a full-width capture (pan1 N_*Cap + its picture) takes the taller height once, not scaled twice
        cap = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                      pane(b"pan1", "N_Cap", width=1920.0, height=1080.0),
                      pane(b"pic1", "P_CapUse", width=1920.0, height=1080.0), end])
        got = read_tall(only_layout(ui.patch_archive("NewCapture", sarc("blyt/NewCapture.bflyt", cap),
                                                     aspect, aspect, []), "blyt/NewCapture.bflyt"))
        assert got["canvas"] == (1920.0, canvas_h)
        assert got["panes"]["N_Cap"][2:] == (1920.0, canvas_h)
        assert got["panes"]["P_CapUse"][2:] == (1920.0, canvas_h)

        # Taller painted full-screen pictures scale in both axes by canvas_h / 1080 ("cover"): the
        # proportions stay right and the screen crops the excess width instead of stretching the picture.
        factor = canvas_h / 1080.0
        for layout_name, pane_name in (("Boot", "P_BG"), ("CourseIn", "P_BG"), ("CourseOut", "P_BG_00"),
                                       ("GameOver", "P_BG"), ("MissZanki", "P_BG")):
            cover = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                            pane(b"pic1", pane_name, width=1920.0, height=1080.0), end])
            got = read_tall(only_layout(ui.patch_archive(layout_name, sarc("blyt/%s.bflyt" % layout_name, cover),
                                                         aspect, aspect, []), "blyt/%s.bflyt" % layout_name))
            got_pane = got["panes"][pane_name]
            assert got_pane[:2] == (0.0, 0.0) and abs(got_pane[2] - 1920.0 * factor) < 1e-3 \
                and abs(got_pane[3] - 1080.0 * factor) < 1e-3, layout_name

        # The title's two key-art halves share the pan-and-scan offset that keeps the right-hand art in view,
        # while its decorative tiling patterns still stretch.
        title = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                        pane(b"pic1", "P_NormalBG", x=-960.0, width=1742.0, height=1620.0, origin=1),
                        pane(b"pic1", "P_SpredBG", x=960.0, width=1138.0, height=1620.0, origin=2),
                        pane(b"pic1", "P_NormalPtn", width=1920.0, height=1080.0), end])
        got = read_tall(only_layout(ui.patch_archive("Title", sarc("blyt/Title.bflyt", title), aspect, aspect, []),
                                    "blyt/Title.bflyt"))
        pan = ui.TALL_TITLE_PAN[canvas_h]
        for pane_name, old_x, width in (("P_NormalBG", -960.0, 1742.0), ("P_SpredBG", 960.0, 1138.0)):
            x, y, w, h = got["panes"][pane_name]
            assert abs(x - (old_x * factor + pan)) < 1e-4 and y == 0.0
            assert abs(w - width * factor) < 1e-4 and abs(h - 1620.0 * factor) < 1e-4
        assert got["panes"]["P_NormalPtn"] == (0.0, 0.0, 1920.0, canvas_h)

        # Pause's left panel stays pinned to the screen's left edge, so its menu container does not move.
        pause = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                        pane(b"pan1", "N_Left", x=-960.0), start,
                        pane(b"pic1", "P_BGLeft", width=668.0, height=1080.0, origin=1), start,
                        pane(b"pan1", "N_BGLeftPos", x=334.0), end, end,
                        pane(b"pan1", "N_Right", x=960.0), end])
        got = read_tall(only_layout(ui.patch_archive("Pause", sarc("blyt/Pause.bflyt", pause), aspect, aspect, []),
                                    "blyt/Pause.bflyt"))
        bgleft = got["panes"]["P_BGLeft"]
        assert bgleft[:2] == (0.0, 0.0) and abs(bgleft[2] - 668.0 * factor) < 1e-3 \
            and abs(bgleft[3] - 1080.0 * factor) < 1e-3
        assert got["panes"]["N_BGLeftPos"][0] == 334.0

        # 9-slice frame/glow windows and generic pattern backdrops still stretch only their height.
        for layout_name, pane_name in (("RescueFrame", "W_Frame"), ("TalkFlowerCutIn", "W_Glow")):
            frame = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                            pane(b"wnd1", pane_name, width=1920.0, height=1080.0), end])
            got = read_tall(only_layout(ui.patch_archive(layout_name, sarc("blyt/%s.bflyt" % layout_name, frame),
                                                         aspect, aspect, []), "blyt/%s.bflyt" % layout_name))
            assert got["panes"][pane_name] == (0.0, 0.0, 1920.0, canvas_h), layout_name
        backdrop = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                           pane(b"pic1", "P_BG", width=1920.0, height=1080.0), end])
        got = read_tall(only_layout(ui.patch_archive("NewTallBackdrop", sarc("blyt/NewTallBackdrop.bflyt", backdrop),
                                                     aspect, aspect, []), "blyt/NewTallBackdrop.bflyt"))
        assert got["panes"]["P_BG"] == (0.0, 0.0, 1920.0, canvas_h)

        # GrandWorldMap's pictures and layout-authored overlays (frames, arrow, world names) scale together:
        # N_Objects carries the scale to the children, while the world-name parts keep their 16:9 size and
        # are clamped inside the screen margins so the outer labels remain readable.
        world = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                        pane(b"pic1", "P_GrandWorldMap", width=1920.0, height=1080.0),
                        pane(b"pan1", "N_Objects"), start,
                        pane(b"pic1", "P_Arrow", width=140.0, height=80.0),
                        pane(b"prt1", "L_WorldName00", x=-510.0, width=496.0),
                        pane(b"prt1", "L_WorldName03", x=652.0, width=496.0),
                        pane(b"prt1", "L_WorldName07", x=-690.0, width=496.0), end, end])
        got = read_tall(only_layout(ui.patch_archive("GrandWorldMap", sarc("blyt/GrandWorldMap.bflyt", world),
                                                     aspect, aspect, []), "blyt/GrandWorldMap.bflyt"))
        map_pane = got["panes"]["P_GrandWorldMap"]
        assert map_pane[:2] == (0.0, 0.0) and abs(map_pane[2] - 1920.0 * factor) < 1e-3 \
            and abs(map_pane[3] - 1080.0 * factor) < 1e-3
        assert all(abs(v - factor) < 1e-6 for v in got["scales"]["N_Objects"])
        assert got["scales"]["P_Arrow"] == (1.0, 1.0)
        limit = 960.0 - ui.WORLD_NAME_MARGIN - 496.0 / 2.0
        for label, old_x in (("L_WorldName00", -510.0), ("L_WorldName03", 652.0), ("L_WorldName07", -690.0)):
            assert abs(got["scales"][label][0] - 1.0 / factor) < 1e-6
            assert abs(got["scales"][label][1] - 1.0 / factor) < 1e-6
            expected_x = max(-limit, min(limit, old_x * factor)) / factor
            assert abs(got["panes"][label][0] - expected_x) < 1e-4, label

        # a scissor spanning the 16:9 canvas height is scaled vertically by a parent wrapper; the contents get the
        # inverse scale inside so their 16:9 size and place stay (the vertical counterpart of widen_scissors)
        card_tall = layout([pane(b"pan1", "RootPane", width=1920.0), start,
                            pane(b"scr1", "S_All", x=960.0, y=0.0, width=1920.0, height=1080.0, origin=2), start,
                            pane(b"pan1", "N_BG", x=-960.0, y=-120.0, width=1920.0, height=1080.0), end, end])
        out = only_layout(ui.patch_archive("CardTall", sarc("blyt/CardTall.bflyt", card_tall), aspect, aspect, []),
                          "blyt/CardTall.bflyt")
        got = read_tall(out)
        assert got["canvas"] == (1920.0, canvas_h)
        assert got["scales"]["UWS_S_All"][0] == 1.0 and abs(got["scales"]["UWS_S_All"][1] - factor) < 1e-6
        assert got["scales"]["UWI_S_All"][0] == 1.0
        assert abs(got["scales"]["UWI_S_All"][1] - 1.0 / factor) < 1e-6
        assert got["panes"]["S_All"][2:] == (1920.0, 1080.0) and got["panes"]["N_BG"][2:] == (1920.0, 1080.0)
        outer, inner = got["scales"]["UWS_S_All"], got["scales"]["UWI_S_All"]
        final_y = outer[1] * (got["panes"]["S_All"][1] + got["panes"]["UWI_S_All"][1] +
                              inner[1] * got["panes"]["N_BG"][1])
        assert abs(final_y - (got["panes"]["S_All"][1] + got["panes"]["N_BG"][1])) < 1e-4
        names = [ui.pane_name(out, at) if tag in ui.PANE_TAGS else tag.decode() for at, tag, _ in ui.sections(out)]
        assert names[names.index("UWS_S_All"):][:9] == ["UWS_S_All", "pas1", "S_All", "pas1", "UWI_S_All", "pas1",
                                                        "N_BG", "pae1", "pae1"]

    # both wide and both tall variants and the size table, from a folder
    with tempfile.TemporaryDirectory(prefix="wide-ui-") as tmp:
        romfs, target = Path(tmp) / "romfs", Path(tmp) / "wide_ui"
        os.makedirs(romfs / "Layout")
        os.makedirs(romfs / "System/Resource")
        (romfs / "Layout" / ("GameDisplay" + ui.SUFFIX)).write_bytes(ui.compress(archive))
        key = "Layout/GameDisplay" + ui.SUFFIX[:-3]
        table = b"RESTBL" + struct.pack("<IIII", 1, 160, 1, 0) + struct.pack("<II", zlib.crc32(key.encode()), 1000)
        table_name = "System/Resource/ResourceSizeTable.Product.110.Nin_Ounce_NVN2.rsizetable.zs"
        (romfs / table_name).write_bytes(ui.compress(table))
        assert ui.generate(str(romfs), str(target), say=lambda line: None) == []
        for variant in ui.VARIANTS:
            made = ui.decompress((target / variant / "Layout" / ("GameDisplay" + ui.SUFFIX)).read_bytes())
            grown = struct.unpack_from("<I", ui.decompress((target / variant / table_name).read_bytes()), 0x1A)[0]
            assert grown >= 1000 + len(made) - len(archive)
        assert (target / ui.STAMP).read_text().strip() == ui.VERSION
    print("PASS: wide UI canvas, backdrops, side anchors, size table and both variants")


if __name__ == "__main__":
    main()
