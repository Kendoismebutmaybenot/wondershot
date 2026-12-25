"""Wonder's UI for screens wider or taller than 16:9, made from the player's own layout files.

Changes to each Switch 2 Edition layout:

- its canvas (the lyt1 size the game builds the UI's projection from) takes the screen's shape: wider
  variants widen the canvas, taller variants (4:3, 16:10) keep 1920 wide and raise it to 1440 or 1200;
- backgrounds, bars, fades and wipes that span the 16:9 canvas are made as wide (wider variants) or as
  tall (taller variants) as the new one; painted tall pictures keep their proportions by scaling both
  axes uniformly and cropping the extra width at the sides;
- a screen capture (wipes, zooms, blurred backdrops) takes the whole canvas and is shown at the same size;
- a scissor that spans the 16:9 canvas (the course card, banners) clips at the new one's edges;
- what sits at a side of the screen gets a parent pane that moves it out to that side (wider variants).
  Taller variants do the same vertically for the top/bottom anchor table (ANCHOR_Y): headers, footers,
  corner prompts and dialogue boxes move to the taller canvas's edges while full 16:9 content stays centred.
  A parent, not the pane's own position, because animations write the position.

The pane tables are SuperWonders v1.1.1's (third_party/superwonders; tools/wonder_uw_screen_backgrounds.py and
wonder_uw_map_hud.py, MIT, Copyright (c) 2026 BelmanteGu, https://github.com/vfjoo888/SuperWonders),
with the Switch 2 Edition's renamed and new layouts added. Nothing here holds game data.

    python nx2/wonder_wide_ui.py --game <game folder>     writes <game folder>/wide_ui
"""

import argparse
import fnmatch
import glob
import math
import os
import re
import shutil
import struct
import sys
import zlib

SUFFIX = ".Nin_Ounce_NVN2.blarc.zs"
TABLES = "ResourceSizeTable.*Nin_Ounce_NVN2.rsizetable.zs"
# folder: (the canvas's shape, the shape backgrounds cover). 21:9 screens are 64:27, 43:18 and 12:5:
# the canvas takes the middle one, the backgrounds the widest. Taller shapes keep the 1920-wide canvas and
# raise its height (4:3: 1440, 16:10: 1200); their backgrounds cover the same canvas shape.
VARIANTS = {
    "21x9": (43 / 18, 12 / 5),
    "32x9": (32 / 9, 32 / 9),
    "4x3": (4 / 3, 4 / 3),
    "16x10": (16 / 10, 16 / 10),
}
STAMP = "version.txt"
VERSION = "3"

_HF = ("P_Header", "P_ColorLineH01", "P_ColorLineH02", "P_ColorLineH03", "P_Footer")
_RESULT_BARS = tuple("P_ColorLine%s%02d" % (side, i) for side in "HF" for i in range(1, 5)) + \
    tuple("P_ColorBar%s%02d" % (side, i) for side in "HF" for i in range(5))
_HEADER_TITLE = (("T_HeaderTitle", -1), ("T_HeaderTitleSub", -1))
_ZIGZAG = (("P_ZigZagBG", -1),) + _HEADER_TITLE

# layout: panes made wider
WIDEN = {
    "AccountSelect01": ("P_Header", "P_Footer", "P_BG"),
    "BadgeChallengeIntro": ("P_BG",),
    "BadgeSelect01": ("P_PtnBG", "P_ShuffleHeader", "P_ShuffleFooter"),
    "BadgeShop": ("W_ListBG", "P_HeaderEdge", "P_Header", "P_Footer"),
    "Boot": ("P_BG",),
    "CharacterSelect": ("P_BG", "P_CapEasyBG") + _HF,
    "CmnBlurBG": ("P_CapUse01", "P_CapUse"),
    "CmnErrorBlurBG": ("P_CapUse",),
    "CmnOnUIBlurBg": ("P_CapUse", "P_Dot"),
    "ControlGuide": ("P_BG", "P_Header", "P_Footer"),
    "CourseIn": ("P_BG", "P_Ground", "P_PtnJagStatic", "P_PtnJag",
                 "P_PtnJagParty"),
    "CourseInWindow": ("P_CapUse",),
    "CourseList": ("P_PtnBGCourseList",) + _HF,
    "CourseMiddleDemo": ("P_Header", "P_HeaderFlash", "P_Footer", "P_FooterFlash"),
    "CourseOut": ("P_BG_00",),
    "FadeBlack": ("P_Fade",),
    "FadeBlackDemo": ("P_Fade",),
    "FadeWhite": ("P_Fade",),
    "FadeWhiteDemo": ("P_Fade",),
    "GameOver": ("P_BG", "P_Ground", "P_PtnJagStatic"),
    "GetMotherSeed": ("P_Header", "P_Footer") + _RESULT_BARS,
    "GrandWorldMap": ("P_GrandWorldMap",),
    "KakashiCollection": ("P_TCap",) + _HF,
    "KakashiGet": ("P_CapUse", "P_Dot"),
    "LBadgeSelectHF00": _HF,
    "LBadgeSelectHF01": _HF,
    "LHeaderFooter": ("P_Header", "P_Footer"),
    "MainMenu": ("P_Header", "P_Header_00", "P_Footer", "P_Footer_00", "P_CapUse", "P_Dot",
                 "P_ColorLineH01", "P_ColorLineH02", "P_ColorLineH03"),
    "MemberList": ("P_PtnBGCourseList",) + _HF,
    "MissZanki": ("P_BG",),
    "Option": ("P_BG", "P_Header", "P_Footer"),
    "PlayerNumSelect": ("P_Header", "P_Footer"),
    "QuizStart": ("P_BG",),
    "RaceFinish": ("P_BG", "P_Header", "P_Footer"),
    "RaceFrame": ("P_Header", "P_Footer"),
    "RescueFrame": ("W_Frame",),
    "Result": ("P_Header", "P_Footer") + _RESULT_BARS,
    "TalkFlowerCutIn": ("W_Glow",),
    "Title": (),
    "TitleBlurBG": ("P_CapUse", "P_Mask"),
    "Wipe": ("W_Wipe",),
    "WipeBadgeChallenge": ("W_Wipe",),
    "WipeCourseIn": ("P_CapUse", "W_Wipe"),
    "WipeMiss": ("W_Wipe",),
    "WipeToDown": ("P_Capture", "P_WipeToDown"),
    "WipeToLeft": ("P_Capture", "P_WipeToLeft"),
    "WipeToRight": ("P_Capture", "P_WipeToLeft"),
    "WipeToUp": ("P_Capture", "P_WipeToUp"),
    "WipeWarp": ("P_Capture", "P_WipeToUp"),
    "WipeWonder": ("W_Wipe_00", "W_Wipe_01", "W_Wipe_02"),
    "WorldName": ("P_BG",),
    "FlowerGetBlurBG": ("P_Ptn",),   # (its P_CapUse is widened as a capture)
}
# In a layout with no table of its own (the Switch 2 Edition's new screens), a picture or window that
# already spans the canvas and is named as a backdrop is widened too.
BACKDROP = re.compile(r"[PW]_(BG|Bg|Header|Footer|Fade|Wipe|CapUse|CapBGUse|Dot|Garland|ColorBar|"
                      r"ColorLine|Shuffle|PtnBG|EffBG|Blur)")

# layout: panes moved to the left (-1) or right (+1) side
ANCHOR = {
    # the Switch 2 Edition's title: the key art holds the left side, the Bellabel Park panel the right
    "Title": (("P_NormalBG", -1), ("N_Eff", -1), ("P_WonderLogo", -1), ("P_PluseLogo", 1), ("N_Spred", 1),
              ("T_Version", 1), ("L_SwitchBtn", 1)),
    "AccountSelect01": (("N_DeleteSaveData", 1),),
    "AttractionSyncTimer": (("N_Cap", 1),),
    "WorldMapDisplay": (("N_Header01", -1), ("N_Footer01", 1), ("L_Pass", 1)),
    "GameDisplay": (("N_HUD_LT", -1), ("N_BigRandomCoin00", 1)),
    "GameDisplayLift": (("N_OverlapArea", 1),),
    "GameDisplayOverlay": (("N_State", -1), ("N_StateHertPoint", -1)),
    "GameDisplayRace": (("N_OverlapArea", -1),),
    "GameDisplayRank": (("N_OverlapArea", -1),),
    "GameDisplayTagLocal": (("N_HUD_LT", -1),),
    "Pause": (("N_Left", -1), ("N_Right", 1)),
    "FloorNum": (("N_Pos", 1),),
    "MusicTitle": (("W_BG", 1),),
    "NowSaving": (("N_Pos", 1),),
    "NowConnectingCmn": (("N_Pos", -1),),
    "LoadingIcon": (("L_WonderFlowerMorphing", 1),),
    "Wipe": (("L_WonderFlowerMorphing", 1),),
    "Boot": (("L_WonderFlowerMorphing", 1),),
    "CourseOut": (("N_LoadIcon", 1),),
    "Option": (("N_LoadIcon", 1),),
    "LBadgeSelectHF00": _ZIGZAG,
    "LBadgeSelectHF01": _ZIGZAG,
    "LHeaderFooter": _ZIGZAG,
    # (its row of big buttons is laid out by an alignment pane, which centres itself)
    "MainMenu": _HEADER_TITLE + (("L_PlayerCard", 1), ("N_ScreenshotPos", -1)),
    "CharacterSelect": _ZIGZAG,
    "CourseList": _ZIGZAG + (("L_GrandWorldMapBtn", 1),),
    "KakashiCollection": _ZIGZAG,
    # (the card's title ends up where the one over the course is, CourseInCourseName)
    "CourseIn": (("L_BadgeReccomend", -1), ("S_CourseName", -1), ("S_TrainingConditionName", -1)),
    "CourseInCourseName": (("N_Pos", -1),),
    "TalkFlowerCutIn": (("N_Anchor00", 1), ("N_Anchor01", -1), ("N_Anchor02", 1), ("N_Anchor03", -1)),
    "Result": (("N_FlashA", -1), ("N_FlashB", 1)),
    "MemberList": (("P_ZigZagBG", -1), ("T_HeaderTitle", -1), ("T_Title", -1)),
    "MemberListS": (("N_MemberList", -1),),
    "RaceTimer": (("N_All", 1),),
    "StaffCreditsDisplay": (("N_OverlapArea00", -1), ("N_Cap", -1), ("P_CapUse", -1),
                            ("N_OverlapArea01", 1), ("N_BestScore", 1)),
    # the collection books' side tabs, at the edges of the wider page
    "FlowerCollection": (("P_BGL", -1), ("P_BGR", 1)),
    "WappenCollection": (("P_pict_01", 1), ("P_pict_02", -1)),
}

# Pages narrower than the canvas that must still reach its sides: they gain the added width itself.
SIDE_ROOM = {"FlowerCollection": ("P_BG", "P_Collar"), "WappenCollection": ("P_BG", "P_Shadow")}
# Bellabel Park's coin walls: bands widened by the background factor. The turned ones span the screen with
# their height.
_LINES = {"P_Line00": "h", "P_Line01": "w", "P_Line02": "w"}
BANDS = {
    "AttractionResultClearCoin": dict(_LINES, P_Coins="w", P_Light00="h", P_Light01="h", P_Light03="h",
                                      P_Light04="h", P_LineBase01="w", P_LineBase01a="w", P_LineBase02="w",
                                      P_LineBase02a="w"),
    "AttractionResultClearJump": dict(P_Light00="h", P_Light01="h", P_Light02="h", P_Light03="h",
                                      P_Line00="w", P_Line02="w", P_LineBase00="w", P_LineBase00a="w",
                                      P_LineBase02="w", P_LineBase02a="w"),
}
# Brick-repeat textures are stretched with their pane unless the repeat grows too.
BRICKS = {"AttractionResultClearCoin": ("P_Coins",), "QuizStart": ("P_BG",)}
# Colour bars that wait off screen by their own width and slide in: a wider bar has to wait further out.
_SIDE_BARS = tuple("P_ColorBar%s%02d" % (side, i) for side in "HF" for i in range(5))
SLIDING_BARS = {"Result": _SIDE_BARS, "GetMotherSeed": _SIDE_BARS,
                "AttractionResultHF": tuple("P_ColorBarH%02d" % i for i in list(range(10, 31)) + [42, 43])}
# The directional wipes: (texture material that sweeps the edge across the screen, the picture it pushes).
SIDE_WIPES = {"WipeToLeft": "P_WipeToLeft", "WipeToRight": "P_WipeToLeft"}
UPRIGHT_WIPES = {"WipeToUp": "P_WipeToUp", "WipeToDown": "P_WipeToDown", "WipeWarp": "P_WipeToUp"}

# Taller variants (4:3, 16:10): full-height backgrounds, captures, fades, wipes, patterns and 9-slice frames
# that take the taller canvas's height. Each pane's height is multiplied by canvas_h / 1080; a pane held by
# its top or bottom edge also moves half the added height so that edge stays on the taller canvas's edge.
# Painted pictures and the patterns whose cells the stretch would visibly distort are in TALL_COVER instead.
TALL_STRETCH = {
    "CmnOnUIBlurBg": ("P_Dot",),
    "FlowerGetBlurBG": ("P_Ptn",),
    # the backdrop is the same check pattern in all states; only the state tint animates
    "ControlGuide": ("P_BG",),
    "FadeBlack": ("P_Fade",),
    "FadeBlackDemo": ("P_Fade",),
    "FadeWhite": ("P_Fade",),
    "FadeWhiteDemo": ("P_Fade",),
    # the right-hand lift-gauge strip: its backdrop spans the screen height, while its markers stay centred
    "GameDisplayLift": ("P_CapUse", "P_Under"),
    "KakashiGet": ("P_Dot",),
    "MainMenu": ("P_Dot",),
    # the check pattern fills the menu; there is no picture to distort
    "Option": ("P_BG",),
    # a 9-slice border/glow: keeping its frame flush to the screen edges matters more than its aspect
    "RescueFrame": ("W_Frame",),
    "TalkFlowerCutIn": ("W_Glow",),
    "TitleBlurBG": ("P_Mask",),
    # The title's tiling pattern and shadow panels cover the whole canvas height; the logo and menu prompts
    # stay at their 16:9 sizes, with the version and prompts anchored to the top/bottom edges in ANCHOR_Y.
    "Title": ("P_NormalSh", "P_NormalPtn", "P_PtnCompleteSh", "P_PtnComplete", "P_SpredPtn"),
    "WipeToDown": ("P_WipeToDown",),
    "WipeToLeft": ("P_WipeToLeft",),
    "WipeToRight": ("P_WipeToLeft",),
    "WipeToUp": ("P_WipeToUp",),
    "WipeWarp": ("P_WipeToUp",),
}
# Taller variants' full-screen painted/patterned backgrounds: scale both axes by canvas_h / 1080 ("cover")
# so proportions stay right, keeping the composition centred and cropping the extra width at the screen
# sides. The title's two key-art halves are one composition and share its horizontal pan (TALL_TITLE_PAN);
# Pause's left panel is pinned to the screen's left edge so its menu stays over it while the hidden overlap
# grows behind the right panels. GrandWorldMap also scales its overlay objects and keeps the world-name
# labels readable.
TALL_COVER = {
    "Boot": ("P_BG",),
    "CourseIn": ("P_BG",),
    "CourseOut": ("P_BG_00",),
    "GameOver": ("P_BG",),
    "GrandWorldMap": ("P_GrandWorldMap",),
    "MissZanki": ("P_BG",),
    "Pause": ("P_BGLeft",),
    "Title": ("P_NormalBG", "P_SpredBG"),
}
# Horizontal pan of the scaled title composition, in screen units, so the asymmetric crop keeps the
# characters near the right-hand panel's outer edge: 4:3 crops 320+160 original units left/right, 16:10
# crops 64+128. Keyed by canvas height.
TALL_TITLE_PAN = {
    1440.0: -320.0 / 3.0,
    1200.0: 320.0 / 9.0,
}
WORLD_NAME_MARGIN = 16.0
# In a layout with no table of its own, a full-height backdrop picture/window is stretched too (the vertical
# counterpart of BACKDROP).
TALL_BACKDROP = re.compile(r"[PW]_(BG|Bg|Header|Footer|Fade|Wipe|CapUse|CapBGUse|Dot|Garland|ColorBar|"
                           r"ColorLine|Shuffle|PtnBG|EffBG|Blur|Ptn|Mask|Sh)")

# Taller variants: panes moved to the top (+1) or bottom (-1) edge of the taller canvas, by half its added
# height (180 units at 4:3, 60 at 16:10). A wrapper around the pane (not its own position) carries the shift so
# entrance/exit animations keep writing the pane's own coordinates. Full 16:9 content without an edge stays
# centred: only bars, corner groups, prompts, and dialogue/window boxes that sit on an edge are listed here.
ANCHOR_Y = {
    "AccountSelect01": (("N_Header", 1), ("N_DeleteSaveData", 1), ("N_Footer", -1)),
    "AttractionSelect": (("N_Header", 1), ("N_Footer", -1)),
    "AttractionSyncTimer": (("N_Cap", 1), ("N_All", 1)),
    "AttractionTourSelect": (("N_Header", 1), ("N_Footer", -1)),
    "BadgeSelect01": (("P_ShuffleHeader", 1), ("P_ShuffleFooter", -1), ("N_KeyGuide", -1)),
    "BadgeSelectAttraction": (("P_ShuffleHeader", 1), ("P_ShuffleFooter", -1)),
    "BadgeShop": (("N_Header", 1), ("N_Footer", -1)),
    "Boot": (("L_WonderFlowerMorphing", -1),),
    "CharacterSelect": (("N_Header", 1), ("N_Footer", -1), ("N_Tico", 1), ("N_HelpMode", -1)),
    "ControlGuide": (("N_Header", 1), ("N_Footer", -1)),
    "CourseIn": (("N_ZankiInOut", 1), ("S_CourseName", 1), ("S_TrainingConditionName", 1),
                 ("N_BadgeInOut", -1), ("L_BadgeReccomend", -1)),
    "CourseList": (("N_Header", 1), ("N_Footer", -1)),
    "CourseMiddleDemo": (("P_Header", 1), ("P_HeaderFlash", 1), ("P_Footer", -1), ("P_FooterFlash", -1)),
    "CourseOut": (("N_Flash", 1), ("L_BadgeReccomend", -1), ("N_LoadIcon", -1), ("N_Tips", -1)),
    "FlowerShop": (("N_Header", 1), ("N_Footer", -1)),
    "FloorNum": (("N_Pos", -1),),
    "GameDisplay": (("N_HUD_LT", 1), ("N_BigRandomCoin00", 1), ("N_StateTimer", 1), ("N_HelpMode", -1)),
    "GameDisplayBomb": (("N_OverlapArea", 1), ("N_All", 1)),
    "GameDisplayExplain": (("N_All", 1),),
    "GameDisplayPitari": (("N_InOutPos", 1),),
    "GameDisplayTimer": (("N_OverlapArea", 1), ("N_All", 1), ("N_BestScore", 1)),
    "GameDisplayOverlay": (("N_State", -1), ("N_StateHertPoint", -1)),
    "GameDisplayRace": (("N_OverlapArea", 1), ("N_All", 1)),
    "GameDisplayRank": (("N_OverlapArea", 1), ("N_All", 1)),
    "GameDisplayTagLocal": (("N_HUD_LT", 1),),
    "GameOver": (("N_TipsAll", -1),),
    "GardeningHF": (("N_Header", 1), ("N_Footer", -1)),
    "GetMotherSeed": (("N_Header", 1), ("N_Footer", -1), ("N_ColorBarHeader", 1), ("N_ColorBarFooter", -1)),
    "KakashiCollection": (("N_Header", 1), ("N_Footer", -1)),
    "LBadgeSelectHF00": (("N_Header", 1), ("N_Footer", -1)),
    "LBadgeSelectHF01": (("N_Header", 1), ("N_Footer", -1)),
    "LCollectionTalkWindow": (("N_All", -1),),
    "LFlowerGetTalkWindow": (("N_All", -1),),
    "LHeaderFooter": (("N_Header", 1), ("N_Footer", -1)),
    "LoadingIcon": (("L_WonderFlowerMorphing", -1), ("L_LoadinIconS", -1)),
    "LoadingIconS": (("L_LoadingIcon", -1),),
    "MainMenu": (("N_Header", 1), ("N_Footer", -1)),
    "MemberList": (("N_Header", 1), ("N_Footer", -1)),
    "MissZanki": (("L_BadgeReccomend", -1),),
    "ModeSelect": (("N_Header", 1), ("N_Footer", -1)),
    "MusicTitle": (("W_BG", -1),),
    "NowConnectingCmn": (("N_Pos", -1),),
    "NowSaving": (("N_Pos", 1),),
    "OnlineSelect": (("N_Header", 1), ("N_Footer", -1)),
    "Option": (("N_Header", 1), ("N_Footer", -1), ("N_LoadIcon", -1)),
    "Pause": (("L_MMPGauge", 1), ("N_CourseInfo", 1), ("N_BadgeInfo", -1)),
    "PlayerNumSelect": (("N_Header", 1), ("N_Footer", -1)),
    "RaceFinish": (("P_Header", 1), ("P_Footer", -1)),
    "RaceFrame": (("P_Header", 1), ("P_Footer", -1)),
    "RaceTimer": (("N_All", 1),),
    "RescueFrameKeyGuide": (("A_ShortcutKey", -1),),
    "Result": (("N_Header", 1), ("N_Footer", -1), ("N_ColorBarHeader", 1), ("N_ColorBarFooter", -1),
               ("N_FlashA", 1), ("N_FlashB", 1), ("N_TitlePos", 1)),
    "SpecialWindow": (("N_All", -1),),
    "StaffCreditsDisplay": (("N_InOutPos", 1),),
    "TalkFlowerCutIn": (("N_Anchor00", 1), ("N_Anchor01", -1), ("N_Anchor02", -1), ("N_Anchor03", -1)),
    "TalkWindow": (("N_All", -1),),
    "TalkWindowImage": (("N_All", -1),),
    "TalkWindowMiniMap": (("N_All", -1),),
    "TeamSelect": (("N_Header", 1), ("N_Footer", -1)),
    "Title": (("T_Version", 1), ("N_PressStart", -1), ("N_Boot", -1)),
    "Wipe": (("L_WonderFlowerMorphing", -1),),
    "WorldMapDisplay": (("N_Header00", 1), ("N_Footer00", -1), ("N_null_00", -1), ("N_null_01", -1),
                        ("N_null_02", -1)),
}

PANE_TAGS = (b"pan1", b"pic1", b"prt1", b"wnd1", b"txt1", b"bnd1", b"ali1", b"scr1", b"cpt1")


def decompress(data):
    import zstandard
    return zstandard.ZstdDecompressor().decompress(data, max_output_size=1 << 28)


def compress(data):
    import zstandard
    return zstandard.ZstdCompressor(level=9).compress(data)


def sarc_nodes(d):
    """[(name, node offset, data start, data end)] of a little-endian SARC."""
    if d[:4] != b"SARC" or d[6:8] != b"\xff\xfe":
        raise ValueError("not a little-endian SARC")
    data, count = struct.unpack_from("<I", d, 0xC)[0], struct.unpack_from("<H", d, 0x1A)[0]
    names = 0x20 + count * 0x10 + 8
    out = []
    for i in range(count):
        node = 0x20 + i * 0x10
        _, attr, start, end = struct.unpack_from("<IIII", d, node)
        at = names + (attr & 0xFFFF) * 4
        out.append((d[at:d.index(b"\0", at)].decode(), node, data + start, data + end))
    return out


def sarc_replace(d, files):
    """A file of the same size goes where it was. A grown one goes at the end (0x2000 aligned), so every
    other file keeps its offset and the alignment the game relies on."""
    out = bytearray(d)
    data = struct.unpack_from("<I", d, 0xC)[0]
    for name, node, start, end in sarc_nodes(d):
        if name not in files:
            continue
        new = files[name]
        if len(new) == end - start:
            out[start:end] = new
            continue
        out += b"\0" * (-len(out) % 0x2000)
        at = len(out)
        out += new
        struct.pack_into("<II", out, node + 8, at - data, len(out) - data)
    struct.pack_into("<I", out, 8, len(out))
    return bytes(out)


def sections(d):
    at, count = struct.unpack_from("<H", d, 6)[0], struct.unpack_from("<H", d, 0x10)[0]
    for _ in range(count):
        size = struct.unpack_from("<I", d, at + 4)[0]
        yield at, bytes(d[at:at + 4]), size
        at += size


# Panes that the add-on 1.2.1's files have under other names: the tables here use the older ones
RENAMED = {"N_UpdateBG": "N_Spred", "P_UpdateBG": "P_SpredBG", "P_UpdateBGPtn": "P_SpredPtn"}


def pane_name(d, at):
    name = bytes(d[at + 0xC:at + 0x24]).split(b"\0")[0].decode("latin1")
    return RENAMED.get(name, name)


def widen_canvas(layout, canvas):
    for at, tag, _ in sections(layout):
        if tag == b"lyt1" and struct.unpack_from("<ff", layout, at + 0xC) == (1920.0, 1080.0):
            struct.pack_into("<f", layout, at + 0xC, canvas)
            return True
    return False


def widen_captures(layout, scale):
    """A screen capture: a plain N_...Cap... pane says what is photographed, a picture of the same size shows it.
    Both take the canvas's width by the same amount, or the picture is stretched. Returns their names."""
    panes = [(at, tag, pane_name(layout, at), struct.unpack_from("<f", layout, at + 0x4C)[0])
             for at, tag, _ in sections(layout) if tag in (b"pan1", b"pic1")]
    wide = [(at, tag, name, width) for at, tag, name, width in panes if "Cap" in name and width >= 1900.0]
    if not any(tag == b"pan1" and name.startswith("N_") for _, tag, name, _ in wide):
        return set()
    for at, _, _, width in wide:
        struct.pack_into("<f", layout, at + 0x4C, width * scale)
    return {name for _, _, name, _ in wide}


def materials(layout):
    """{material name: offset} of the layout's mat1 section"""
    for at, tag, _ in sections(layout):
        if tag == b"mat1":
            count = struct.unpack_from("<H", layout, at + 8)[0]
            offsets = [at + struct.unpack_from("<I", layout, at + 12 + 4 * i)[0] for i in range(count)]
            return {bytes(layout[o:o + 28]).split(b"\0")[0].decode("latin1"): o for o in offsets}
    return {}


def scale_texture(layout, material, field, factor):
    """Multiplies one field (0 x, 1 y, 2 turn, 3 scale x, 4 scale y) of the material's first texture transform."""
    flags = struct.unpack_from("<I", layout, material + 28)[0]
    if flags >> 2 & 3:
        at = material + 44 + 4 * (flags & 3) + 4 * field
        struct.pack_into("<f", layout, at, struct.unpack_from("<f", layout, at)[0] * factor)


def scale_float(layout, at, factor):
    struct.pack_into("<f", layout, at, struct.unpack_from("<f", layout, at)[0] * factor)


def reshape(name, layout, background, canvas, missing):
    """The panes of a wide canvas that need more than the table's plain width change."""
    pictures = {pane_name(layout, at): at for at, tag, _ in sections(layout) if tag == b"pic1"}
    found = materials(layout)
    wanted = set(SIDE_ROOM.get(name, ())) | set(BANDS.get(name, {})) | set(BRICKS.get(name, ()))
    wanted |= set(SLIDING_BARS.get(name, ()))
    if name in SIDE_WIPES:
        wanted |= {SIDE_WIPES[name], "P_Capture"}
    missing += ["%s/%s" % (name, p) for p in sorted(wanted - set(pictures))]
    for pane in SIDE_ROOM.get(name, ()):
        if pane in pictures:
            at = pictures[pane] + 0x4C
            struct.pack_into("<f", layout, at, struct.unpack_from("<f", layout, at)[0] + canvas - 1920.0)
    for pane, axis in BANDS.get(name, {}).items():
        if pane in pictures:
            scale_float(layout, pictures[pane] + (0x4C if axis == "w" else 0x50), background)
    for pane in BRICKS.get(name, ()):
        if pane in pictures:
            index = struct.unpack_from("<H", layout, pictures[pane] + 0x64)[0]
            scale_texture(layout, list(found.values())[index], 3, background)
    for pane in SLIDING_BARS.get(name, ()):
        if pane in pictures:
            scale_float(layout, pictures[pane] + 0x2C, background)
    if name in SIDE_WIPES:
        if "P_Capture" in pictures:
            scale_float(layout, pictures["P_Capture"] + 0x2C, canvas / 1920.0)
        if SIDE_WIPES[name] in found:
            scale_texture(layout, found[SIDE_WIPES[name]], 1, canvas / 1920.0)


def key_edits(name, background, canvas):
    """{(pane or material, section, target): (factor, addend)} for the animations of a wide canvas."""
    edits = {(p, b"FLPA", 0): (background, 0.0) for p in SLIDING_BARS.get(name, ())}
    edits.update({(p, b"FLPA", 8): (1.0, canvas - 1920.0) for p in SIDE_ROOM.get(name, ())})
    if name == "WorldName":
        edits[("P_BG", b"FLPA", 8)] = (background, 0.0)   # (the band's width sweeps 0 to the screen's)
    if name in SIDE_WIPES:
        edits[("P_Capture", b"FLPA", 0)] = (canvas / 1920.0, 0.0)
        edits[(SIDE_WIPES[name], b"FLTS", 1)] = (canvas / 1920.0, 0.0)
    return edits


def edit_keys(blob, edits):
    """Applies key_edits to one bflan's Hermite curves (values and slopes)."""
    pai = blob.find(b"pai1")
    if pai < 0 or not edits:
        return False
    count = struct.unpack_from("<H", blob, pai + 14)[0]
    table = struct.unpack_from("<I", blob, pai + 16)[0]
    changed = False
    for i in range(count):
        entry = pai + struct.unpack_from("<I", blob, pai + table + 4 * i)[0]
        pane = bytes(blob[entry:entry + 28]).split(b"\0")[0].decode("latin1")
        for j in range(blob[entry + 28]):
            tag = entry + struct.unpack_from("<I", blob, entry + 32 + 4 * j)[0]
            if blob[entry + 29] == 2:
                tag += 4
            kind = bytes(blob[tag:tag + 4])
            for k in range(blob[tag + 4]):
                a = tag + struct.unpack_from("<I", blob, tag + 8 + 4 * k)[0]
                edit = edits.get((pane, kind, blob[a + 1]))
                if not edit or blob[a + 2] != 2:
                    continue
                keys = struct.unpack_from("<H", blob, a + 4)[0]
                at = a + struct.unpack_from("<I", blob, a + 8)[0]
                for q in range(keys):
                    value, slope = struct.unpack_from("<ff", blob, at + q * 12 + 4)
                    struct.pack_into("<ff", blob, at + q * 12 + 4, value * edit[0] + edit[1], slope * edit[0])
                changed = True
    return changed


def widen_panes(name, layout, factor, missing, done=()):
    wanted = WIDEN.get(name)
    shift = 960.0 * (factor - 1.0)
    found = set()
    for at, tag, _ in sections(layout):
        if tag not in (b"pic1", b"wnd1"):
            continue
        pane = pane_name(layout, at)
        width = struct.unpack_from("<f", layout, at + 0x4C)[0]
        if wanted is None:
            if width < 1900.0 or not BACKDROP.match(pane):
                continue
        elif pane not in wanted:
            continue
        found.add(pane)
        if pane in done:
            continue
        struct.pack_into("<f", layout, at + 0x4C, width * factor)
        # a pane held by its left or right edge moves half the added width, so both sides stay covered
        origin = layout[at + 9] & 3
        if origin and width >= 1900.0:
            x = struct.unpack_from("<f", layout, at + 0x2C)[0]
            struct.pack_into("<f", layout, at + 0x2C, x - shift if origin == 1 else x + shift)
    missing += ["%s/%s" % (name, p) for p in (wanted or ()) if p not in found]


def widen_title(layout, shift, missing):
    """The cream pattern between the title's halves. It tiles, and its wavy edge stays the same distance from
    the pane's middle at any width: moved with the right panel, and wide enough to still reach the left side."""
    found = 0
    for at, tag, _ in sections(layout):
        if tag == b"pic1" and pane_name(layout, at) in ("P_NormalSh", "P_NormalPtn", "P_PtnCompleteSh", "P_PtnComplete"):
            x = struct.unpack_from("<f", layout, at + 0x2C)[0]
            struct.pack_into("<f", layout, at + 0x2C, x + shift)
            struct.pack_into("<f", layout, at + 0x4C, 1920.0 + 4 * shift)
            found += 1
    if found != 4:
        missing.append("Title/pattern")


def in_alignment(layout, table, index):
    """Whether the pane at table[index] is a direct child of an alignment pane, which places its children itself."""
    parents, last = [], b""
    for at, tag, _ in table[:index]:
        if tag == b"pas1":
            parents.append(last)
        elif tag == b"pae1":
            parents.pop()
        elif tag in PANE_TAGS:
            last = tag
    return bool(parents) and parents[-1] == b"ali1"


def children_end(table, i):
    """(the index after the pane at table[i] and its user data, the index after its whole subtree)"""
    j = i + 1
    if j < len(table) and table[j][1] == b"usd1":
        j += 1
    first = j
    if j < len(table) and table[j][1] == b"pas1":
        depth = 0
        while j < len(table):
            depth += {b"pas1": 1, b"pae1": -1}.get(table[j][1], 0)
            j += 1
            if not depth:
                break
    return first, j


def wrap(out, start, end, name, x, scale_x, y=0.0, scale_y=1.0):
    """Puts the sections in out[start:end] under a new pane at (x, y), scaled by scale_x and scale_y."""
    root = next((at, size) for at, tag, size in sections(out) if tag == b"pan1" and pane_name(out, at) == "RootPane")
    parent = bytearray(out[root[0]:root[0] + root[1]])   # the root pane's format
    parent[0xC:0x24] = name.encode().ljust(24, b"\0")[:24]
    struct.pack_into("<fff", parent, 0x2C, x, y, 0.0)
    struct.pack_into("<fff", parent, 0x38, 0.0, 0.0, 0.0)
    struct.pack_into("<ff", parent, 0x44, scale_x, scale_y)
    out[start:end] = parent + b"pas1" + struct.pack("<I", 8) + out[start:end] + b"pae1" + struct.pack("<I", 8)
    struct.pack_into("<I", out, 0xC, len(out))
    struct.pack_into("<H", out, 0x10, struct.unpack_from("<H", out, 0x10)[0] + 3)


def widen_scissors(layout, scale):
    """A screen-wide scissor is scaled to the canvas by a parent, so that the size its animations write still counts
    (the course card wipes off by its width). A pane inside takes the scale off its contents again."""
    out = bytearray(layout)
    names = [pane_name(out, at) for at, tag, _ in sections(out) if tag == b"scr1"
             and struct.unpack_from("<f", out, at + 0x4C)[0] >= 1900.0
             and pane_name(out, at).startswith(("S_All", "S_BG"))]
    for name in names:
        table = list(sections(out))
        i = next(i for i, (at, tag, _) in enumerate(table) if tag == b"scr1" and pane_name(out, at) == name)
        x = struct.unpack_from("<f", out, table[i][0] + 0x2C)[0]
        first, end = children_end(table, i)
        if end > first:   # inside the scissor's own pas1 ... pae1
            start, stop = table[first][0] + table[first][2], table[end - 1][0]
            wrap(out, start, stop, "UWI_" + name, x * (1.0 - scale) / scale, 1.0 / scale)
        table = list(sections(out))
        i = next(i for i, (at, tag, _) in enumerate(table) if tag == b"scr1" and pane_name(out, at) == name)
        end = children_end(table, i)[1]
        wrap(out, table[i][0], table[end][0] if end < len(table) else len(out), "UWS_" + name, 0.0, scale)
    return out


def anchor(name, layout, shift, missing):
    """Each listed pane, with its children, under a new pane moved by +-shift."""
    out = bytearray(layout)
    for target, side in ANCHOR.get(name, ()):
        table = list(sections(out))
        found = [i for i, (at, tag, _) in enumerate(table) if tag in PANE_TAGS and pane_name(out, at) == target]
        if len(found) != 1 or in_alignment(out, table, found[0]):
            missing.append("%s/%s" % (name, target))
            continue
        end = children_end(table, found[0])[1]
        wrap(out, table[found[0]][0], table[end][0] if end < len(table) else len(out), "UW_" + target, side * shift, 1.0)
    return out


def resize_canvas(layout, width, height):
    """Taller variants' canvas: the same 1920-wide layout at a taller height."""
    for at, tag, _ in sections(layout):
        if tag == b"lyt1" and struct.unpack_from("<ff", layout, at + 0xC) == (1920.0, 1080.0):
            struct.pack_into("<ff", layout, at + 0xC, width, height)
            return True
    return False


def stretch_height(layout, at, height, factor, shift):
    """Multiplies a full-height pane's height by factor; with a top/bottom origin, moves it so that edge stays on
    the taller canvas's edge."""
    struct.pack_into("<f", layout, at + 0x50, height * factor)
    origin_y = (layout[at + 9] >> 2) & 3
    if origin_y and height >= 1000.0:
        y = struct.unpack_from("<f", layout, at + 0x30)[0]
        struct.pack_into("<f", layout, at + 0x30, y + shift if origin_y == 1 else y - shift)


def stretch_captures(layout, factor, shift):
    """A screen capture's pane and the picture of it take the canvas's height by the same amount, or the picture
    is stretched. Returns their names."""
    panes = [(at, tag, pane_name(layout, at), struct.unpack_from("<f", layout, at + 0x4C)[0],
              struct.unpack_from("<f", layout, at + 0x50)[0])
             for at, tag, _ in sections(layout) if tag in (b"pan1", b"pic1")]
    full = [(at, tag, name, width, height) for at, tag, name, width, height in panes
            if "Cap" in name and width >= 1900.0]
    if not any(tag == b"pan1" and name.startswith("N_") for _, tag, name, _, _ in full):
        return set()
    for at, _, _, _, height in full:
        stretch_height(layout, at, height, factor, shift)
    return {name for _, _, name, _, _ in full}


def stretch_panes(name, layout, factor, shift, missing, done=()):
    """Taller variants' full-height backgrounds/wipes: the explicit TALL_STRETCH panes, or for a layout with no
    table of its own any full-height backdrop picture/window."""
    wanted = TALL_STRETCH.get(name)
    if wanted is None and name in TALL_COVER:
        return   # cover-only layout: do not let the generic backdrop rule stretch its picture too
    explicit = wanted is not None
    found = set()
    for at, tag, _ in sections(layout):
        if tag not in (b"pic1", b"wnd1"):
            continue
        pane = pane_name(layout, at)
        height = struct.unpack_from("<f", layout, at + 0x50)[0]
        if explicit:
            if pane not in wanted:
                continue
        elif name in WIDEN or height < 1070.0 or not TALL_BACKDROP.match(pane):
            continue
        found.add(pane)
        if pane in done:
            continue
        stretch_height(layout, at, height, factor, shift)
    if explicit:
        missing += ["%s/%s" % (name, p) for p in wanted if p not in found]


def cover_pane(layout, at, factor, shift):
    """Scales a picture uniformly in both axes; a top/bottom edge also moves so it stays on the taller canvas."""
    width, height = struct.unpack_from("<ff", layout, at + 0x4C)
    struct.pack_into("<f", layout, at + 0x50, height * factor)
    struct.pack_into("<f", layout, at + 0x4C, width * factor)
    origin_y = (layout[at + 9] >> 2) & 3
    if origin_y and height >= 1000.0:
        y = struct.unpack_from("<f", layout, at + 0x30)[0]
        struct.pack_into("<f", layout, at + 0x30, y + shift if origin_y == 1 else y - shift)


def cover_panes(name, layout, factor, shift, missing, done=()):
    """Taller variants' full-screen backgrounds (TALL_COVER): scale both axes by canvas_h / 1080 and crop the
    extra width at the screen sides. The title halves also move by the shared pan that keeps its key art."""
    wanted = TALL_COVER.get(name)
    if wanted is None:
        return
    pan = TALL_TITLE_PAN.get(float(round(1080.0 * factor)), 0.0) if name == "Title" else 0.0
    found = set()
    for at, tag, _ in sections(layout):
        if tag not in (b"pic1", b"wnd1"):
            continue
        pane = pane_name(layout, at)
        if pane not in wanted:
            continue
        found.add(pane)
        if pane in done:
            continue
        cover_pane(layout, at, factor, shift)
        if name == "Title":
            x = struct.unpack_from("<f", layout, at + 0x2C)[0]
            struct.pack_into("<f", layout, at + 0x2C, x * factor + pan)
    missing += ["%s/%s" % (name, p) for p in wanted if p not in found]


def cover_world_map_objects(layout, factor):
    """GrandWorldMap's frames, arrow cursor and world-name parts are layout panes under N_Objects, siblings
    of the map picture. Scale that parent so all their positions and sizes follow the enlarged map (and its
    animations); keep the world-name labels at their readable 16:9 size, clamped inside the screen margins."""
    for at, tag, _ in sections(layout):
        if tag == b"pan1" and pane_name(layout, at) == "N_Objects":
            sx, sy = struct.unpack_from("<ff", layout, at + 0x44)
            struct.pack_into("<ff", layout, at + 0x44, sx * factor, sy * factor)
        elif tag == b"prt1" and pane_name(layout, at).startswith("L_WorldName"):
            sx, sy = struct.unpack_from("<ff", layout, at + 0x44)
            struct.pack_into("<ff", layout, at + 0x44, sx / factor, sy / factor)
            x = struct.unpack_from("<f", layout, at + 0x2C)[0]
            width = struct.unpack_from("<f", layout, at + 0x4C)[0]
            half = abs(width * sx) / 2.0
            limit = 960.0 - WORLD_NAME_MARGIN - half
            struct.pack_into("<f", layout, at + 0x2C, max(-limit, min(limit, x * factor)) / factor)


def follow_world_map(layout, factor):
    """Wide canvases: GrandWorldMap's outlines, arrow and world names move sideways with the widened map picture they
    point at; the names (with their Wonder Seeds) keep their own width."""
    for at, tag, _ in sections(layout):
        if tag == b"pan1" and pane_name(layout, at) == "N_Objects":
            scale_float(layout, at + 0x44, factor)
        elif tag == b"prt1" and pane_name(layout, at).startswith("L_WorldName"):
            scale_float(layout, at + 0x44, 1.0 / factor)


def anchor_y(name, layout, shift, missing):
    """Each listed pane, with its children, under a new pane moved by +shift (top) or -shift (bottom)."""
    out = bytearray(layout)
    for target, side in ANCHOR_Y.get(name, ()):
        table = list(sections(out))
        found = [i for i, (at, tag, _) in enumerate(table) if tag in PANE_TAGS and pane_name(out, at) == target]
        if len(found) != 1 or in_alignment(out, table, found[0]):
            missing.append("%s/%s" % (name, target))
            continue
        end = children_end(table, found[0])[1]
        wrap(out, table[found[0]][0], table[end][0] if end < len(table) else len(out), "UWY_" + target,
             0.0, 1.0, side * shift, 1.0)
    return out


def tall_scissors(layout, scale_y):
    """A scissor that spans the whole 16:9 canvas height is scaled vertically to the taller canvas by a parent,
    and a pane inside takes the scale off its contents again (the vertical counterpart of widen_scissors)."""
    out = bytearray(layout)
    names = [pane_name(out, at) for at, tag, _ in sections(out) if tag == b"scr1"
             and struct.unpack_from("<f", out, at + 0x50)[0] >= 1070.0
             and pane_name(out, at).startswith(("S_All", "S_BG"))]
    for name in names:
        table = list(sections(out))
        i = next(i for i, (at, tag, _) in enumerate(table) if tag == b"scr1" and pane_name(out, at) == name)
        y = struct.unpack_from("<f", out, table[i][0] + 0x30)[0]
        first, end = children_end(table, i)
        if end > first:   # inside the scissor's own pas1 ... pae1
            start, stop = table[first][0] + table[first][2], table[end - 1][0]
            wrap(out, start, stop, "UWI_" + name, 0.0, 1.0, y * (1.0 - scale_y) / scale_y, 1.0 / scale_y)
        table = list(sections(out))
        i = next(i for i, (at, tag, _) in enumerate(table) if tag == b"scr1" and pane_name(out, at) == name)
        end = children_end(table, i)[1]
        wrap(out, table[i][0], table[end][0] if end < len(table) else len(out), "UWS_" + name, 0.0, 1.0, 0.0, scale_y)
    return out


# WipeCourseIn's fractal background is the 9-slice window W_Wipe: an 8-unit frame scaled by 240 around
# a transparent centre for the captured map. Its bflan animates SizeX and SizeY, and the centre opening
# is the pane size less the frame: at full open it must show the whole canvas like one wide picture, then
# close to nothing. Scale that opening with the canvas (SizeX and SizeY by canvas/1920, keeping it round);
# give the frame integer sides that put its closed outer edge at least WIPE_MARGIN canvases out from N_Pos,
# so even an off-centre N_Pos never exposes the captured map beside the fractal frame.
# The other round wipes close on the player (or a place on the map) the same way. Their frame reaches as far; only the
# widest opening grows, so an opening held on the player keeps its size.
WIPE_WINDOW = "W_Wipe"
ROUND_WIPES = {"WipeCourseIn": (WIPE_WINDOW,), "Wipe": (WIPE_WINDOW,), "WipeMiss": (WIPE_WINDOW,),
               "WipeBadgeChallenge": (WIPE_WINDOW,), "WipeParty": (WIPE_WINDOW,),
               "WipePartyCouseIn": (WIPE_WINDOW,), "WipeWonder": ("W_Wipe_00", "W_Wipe_01", "W_Wipe_02")}
WIPE_MARGIN = 1.25


def find_window(layout, name):
    for at, tag, _ in sections(layout):
        if tag == b"wnd1" and pane_name(layout, at) == name:
            return at
    return None


def wipe_window_geometry(archive, name, canvas, height=None):
    if name not in ROUND_WIPES:
        return None
    for entry, _, start, end in sarc_nodes(archive):
        if entry != "blyt/%s.bflyt" % name:
            continue
        layout = archive[start:end]
        at = find_window(layout, ROUND_WIPES[name][0])   # (a layout's round windows are alike)
        if at is None:
            return None
        width, height_px = struct.unpack_from("<ff", layout, at + 0x4C)
        scale_x = struct.unpack_from("<f", layout, at + 0x44)[0]
        if scale_x <= 0.0 or width <= 0.0 or height_px <= 0.0:
            return None
        left, right, top, bottom = struct.unpack_from("<4H", layout, at + 0x5C)
        if height is None:
            factor = canvas / 1920.0
            extent = canvas
        else:
            factor = height / 1080.0
            # a round opening scaled by the taller axis still covers the whole canvas from any map point
            extent = math.hypot(canvas, height)
        side = max(1, int(math.ceil(WIPE_MARGIN * extent / scale_x)))
        offset_x = 2.0 * side - factor * (left + right)
        offset_y = 2.0 * side - factor * (top + bottom)
        return {"factor": factor, "side": side, "offset_x": offset_x, "offset_y": offset_y,
                "width": width, "height": height_px, "windows": ROUND_WIPES[name],
                "whole": name == "WipeCourseIn"}


def widen_wipe_window(old, layout, geom):
    if not geom:
        return
    for window in geom["windows"]:
        old_at, at = find_window(old, window), find_window(layout, window)
        if old_at is None or at is None:
            continue
        width, height = struct.unpack_from("<ff", old, old_at + 0x4C)
        factor, side = geom["factor"], geom["side"]
        struct.pack_into("<ff", layout, at + 0x4C,
                         factor * width + geom["offset_x"], factor * height + geom["offset_y"])
        struct.pack_into("<4H", layout, at + 0x5C, side, side, side, side)


def widen_wipe_animation(blob, geom):
    """Scales W_Wipe's FLPA SizeX and SizeY keys (values and slopes) and moves their rest size with the
    frame, keeping the opening round, scaled with the canvas and fully closed at the last key."""
    pai = blob.find(b"pai1")
    if pai < 0 or not geom:
        return False
    count = struct.unpack_from("<H", blob, pai + 14)[0]
    table = struct.unpack_from("<I", blob, pai + 16)[0]
    factor = geom["factor"]
    offsets = {8: geom["offset_x"], 9: geom["offset_y"]}
    changed = False
    for i in range(count):
        entry = pai + struct.unpack_from("<I", blob, pai + table + 4 * i)[0]
        if bytes(blob[entry:entry + 28]).split(b"\0")[0].decode("latin1") not in geom["windows"]:
            continue
        tags = blob[entry + 28]
        target_type = blob[entry + 29]
        for j in range(tags):
            tag = entry + struct.unpack_from("<I", blob, entry + 32 + 4 * j)[0]
            if target_type == 2:
                tag += 4
            if bytes(blob[tag:tag + 4]) != b"FLPA":
                continue
            targets = blob[tag + 4]
            for k in range(targets):
                a = tag + struct.unpack_from("<I", blob, tag + 8 + 4 * k)[0]
                target = blob[a + 1]
                if target not in offsets or blob[a + 2] != 2:   # SizeX/SizeY, Hermite curve
                    continue
                keys = struct.unpack_from("<H", blob, a + 4)[0]
                at = a + struct.unpack_from("<I", blob, a + 8)[0]
                rest = geom["width"] if target == 8 else geom["height"]
                widest = max(struct.unpack_from("<f", blob, at + q * 12 + 4)[0] for q in range(keys))
                for q in range(keys):
                    value_off, slope_off = at + q * 12 + 4, at + q * 12 + 8
                    value = struct.unpack_from("<f", blob, value_off)[0]
                    slope = struct.unpack_from("<f", blob, slope_off)[0]
                    grow = factor if geom["whole"] or value == widest else 1.0
                    struct.pack_into("<f", blob, value_off, (value - rest) * grow + rest * factor + offsets[target])
                    struct.pack_into("<f", blob, slope_off, slope * grow)
                changed = True
    return changed


def patch_archive_tall(name, archive, aspect, missing):
    canvas_w = 1920.0
    canvas_h = float(round(1920.0 / aspect))
    factor = canvas_h / 1080.0
    shift = (canvas_h - 1080.0) / 2.0
    wipe_geom = wipe_window_geometry(archive, name, canvas_w, canvas_h)
    sweep = UPRIGHT_WIPES.get(name)
    edits = {("P_Capture", b"FLPA", 1): (factor, 0.0), (sweep, b"FLTS", 1): (factor, 0.0)} if sweep else {}
    changed = {}
    for entry, _, start, end in sarc_nodes(archive):
        if entry.startswith("anim/") and entry.endswith(".bflan") and (wipe_geom or edits):
            old = archive[start:end]
            blob = bytearray(old)
            if (widen_wipe_animation(blob, wipe_geom) | edit_keys(blob, edits)):
                changed[entry] = bytes(blob)
            continue
        if not entry.startswith("blyt/") or not entry.endswith(".bflyt"):
            continue
        old = archive[start:end]
        layout = bytearray(old)
        resize_canvas(layout, canvas_w, canvas_h)
        captures = stretch_captures(layout, factor, shift)
        if entry == "blyt/%s.bflyt" % name:
            stretch_panes(name, layout, factor, shift, missing, captures)
            cover_panes(name, layout, factor, shift, missing, captures)
            if sweep:
                for at, tag, _ in sections(layout):
                    if tag == b"pic1" and pane_name(layout, at) == "P_Capture":
                        scale_float(layout, at + 0x30, factor)
                if sweep in materials(layout):
                    scale_texture(layout, materials(layout)[sweep], 1, factor)
            if name == "GrandWorldMap":
                cover_world_map_objects(layout, factor)
            layout = anchor_y(name, layout, shift, missing)
            if wipe_geom:
                widen_wipe_window(old, layout, wipe_geom)
        layout = tall_scissors(layout, factor)
        if bytes(layout) != old:
            changed[entry] = bytes(layout)
    return sarc_replace(archive, changed) if changed else None


def patch_archive(name, archive, aspect, background, missing):
    if aspect < 16.0 / 9.0 - 1e-6:
        return patch_archive_tall(name, archive, aspect, missing)
    canvas = float(round(1080 * aspect))
    wipe_geom = wipe_window_geometry(archive, name, canvas)
    edits = key_edits(name, background / (16 / 9), canvas)
    changed = {}
    for entry, _, start, end in sarc_nodes(archive):
        if entry.startswith("anim/") and entry.endswith(".bflan") and (wipe_geom or edits):
            old = archive[start:end]
            blob = bytearray(old)
            if (widen_wipe_animation(blob, wipe_geom) | edit_keys(blob, edits)):
                changed[entry] = bytes(blob)
            continue
        if not entry.startswith("blyt/") or not entry.endswith(".bflyt"):
            continue
        old = archive[start:end]
        layout = bytearray(old)
        widen_canvas(layout, canvas)
        captures = widen_captures(layout, canvas / 1920.0)
        if entry == "blyt/%s.bflyt" % name:
            widen_panes(name, layout, background / (16 / 9), missing, captures)
            reshape(name, layout, background / (16 / 9), canvas, missing)
            if name == "GrandWorldMap":
                follow_world_map(layout, background / (16 / 9))
            if name == "Title":
                widen_title(layout, (canvas - 1920.0) / 2, missing)
            layout = anchor(name, layout, (canvas - 1920.0) / 2, missing)
            if wipe_geom:
                widen_wipe_window(old, layout, wipe_geom)
        layout = widen_scissors(layout, canvas / 1920.0)
        if bytes(layout) != old:
            changed[entry] = bytes(layout)
    return sarc_replace(archive, changed) if changed else None


def grow_sizes(table, growth):
    """The game sizes each file's load buffer from RESTBL: a grown file needs its entry grown."""
    if table[:6] != b"RESTBL":
        raise ValueError("not a RESTBL")
    _, name_length, crcs, names = struct.unpack_from("<IIII", table, 6)
    out = bytearray(table)
    left = {zlib.crc32(path.encode()): (path, size) for path, size in growth.items()}
    for i in range(crcs):
        crc, size = struct.unpack_from("<II", table, 0x16 + 8 * i)
        if crc in left:
            struct.pack_into("<I", out, 0x16 + 8 * i + 4, size + left.pop(crc)[1])
    at = 0x16 + 8 * crcs
    for _ in range(names):
        path = table[at:at + name_length].split(b"\0")[0].decode()
        crc = zlib.crc32(path.encode())
        if crc in left:
            size = struct.unpack_from("<I", table, at + name_length)[0]
            struct.pack_into("<I", out, at + name_length, size + left.pop(crc)[1])
        at += name_length + 4
    if left:
        raise ValueError("not in the size table: %s" % sorted(path for path, _ in left.values()))
    return bytes(out)


def folder_files(romfs):
    """({layout name: its reader}, {size table name: its reader}) of a romfs folder"""
    def reader(path):
        def read():
            with open(path, "rb") as f:
                return f.read()
        return read

    def named(*parts):
        return {os.path.basename(p): reader(p) for p in sorted(glob.glob(os.path.join(glob.escape(romfs), *parts)))}

    return named("Layout", "*" + SUFFIX), named("System", "Resource", TABLES)


def index_files(index):
    """The same of a direct-read game folder: the files in the .nup, through its index (nx2/nup.py IndexedRomfs)"""
    def named(folder, pattern):
        return {name: (lambda path=folder + name: index.read(path))
                for name, is_dir in index.listdir(folder) if not is_dir and fnmatch.fnmatchcase(name, pattern)}

    return named("Layout/", "*" + SUFFIX), named("System/Resource/", TABLES)


def generate(romfs, out, say=print, files=None):
    """Both variants under out/. Returns the panes the tables name that this game does not have."""
    sources, tables = files or folder_files(romfs)
    if not sources or not tables:
        raise ValueError("no Switch 2 Edition layouts in %s" % romfs)
    shutil.rmtree(out, ignore_errors=True)
    archives = {name: decompress(read()) for name, read in sources.items()}
    missing = []
    for variant, (aspect, background) in VARIANTS.items():
        folder = os.path.join(out, variant)
        os.makedirs(os.path.join(folder, "Layout"))
        growth, written, absent = {}, 0, []
        for filename, archive in archives.items():
            name = filename[:-len(SUFFIX)]
            new = patch_archive(name, archive, aspect, background, absent)
            if new is None:
                continue
            with open(os.path.join(folder, "Layout", filename), "wb") as f:
                f.write(compress(new))
            written += 1
            if len(new) > len(archive):
                growth["Layout/" + filename[:-3]] = len(new) - len(archive) + 0x2000
        for table_name, read in tables.items():
            table = grow_sizes(decompress(read()), growth)
            target = os.path.join(folder, "System", "Resource", table_name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(compress(table))
        say("wide UI %s: %d layouts, %d moved panes grew them" % (variant, written, len(growth)))
        missing = absent
    with open(os.path.join(out, STAMP), "w", encoding="ascii") as f:
        f.write(VERSION + "\n")
    return missing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", required=True, help="the game folder (it holds romfs)")
    parser.add_argument("--marked", action="store_true", help=argparse.SUPPRESS)   # (v0.1.1-alpha.62's builds pass it)
    args = parser.parse_args(argv)
    romfs, out = os.path.join(args.game, "romfs"), os.path.join(args.game, "wide_ui")
    index = os.path.join(args.game, "wondershot_romfs.idx")
    if os.path.isfile(index):   # (direct reads: no romfs folder)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import nup
        with nup.IndexedRomfs(index) as game:
            missing = generate(index, out, files=index_files(game))
    else:
        missing = generate(romfs, out)
    if missing:
        print("panes not found (left as they are):", ", ".join(missing))
    return 0


if __name__ == "__main__":
    sys.exit(main())
