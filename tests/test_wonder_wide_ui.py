"""Wonder's wide UI generator on made-up layouts: no game data."""
import importlib.util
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


def pane(tag, name, x=0.0, width=30.0, origin=0):
    body = bytearray(0x4C)
    body[1] = origin
    body[4:28] = name.encode().ljust(24, b"\0")
    struct.pack_into("<f", body, 0x24, x)
    struct.pack_into("<ff", body, 0x44, width, 40.0)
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


def only_layout(archive, name):
    return next(archive[start:end] for entry, _, start, end in ui.sarc_nodes(archive) if entry == name)


def main():
    start, end = section(b"pas1", b""), section(b"pae1", b"")
    hud = layout([pane(b"pan1", "RootPane", width=1920.0), start, pane(b"pan1", "N_HUD_LT"), start,
                  pane(b"txt1", "T_Coins", x=-860.0), end, pane(b"pan1", "N_BigRandomCoin00", x=1000.0), end])
    archive = sarc("blyt/GameDisplay.bflyt", hud)
    missing = []
    out = only_layout(ui.patch_archive("GameDisplay", archive, 12 / 5, 12 / 5, missing), "blyt/GameDisplay.bflyt")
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

    # both variants and the size table, from a folder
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
