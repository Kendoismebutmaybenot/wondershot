"""PC Settings, the game's own Options menu's page of the Insert menu's settings (gpu/vk/pc_settings_layout.h): every line names
a row or a section the Insert menu has, and every setting a player has in the Insert menu is on one of its categories.

A category lists rows by their key and headings by their section id; vk_menu.cpp pc_menu_* finds them in the menu as built and
leaves out what this PC's menu has not built. A key spelled wrong would leave its row out everywhere, silently, so each one is
checked here against the menu as built (tests/menu_model_fixture.py built_menu: the model and every module compiled and run,
no game). The Online tab's rows (host/wonder_online/menu.inc, made by vk_menu.cpp itself) are checked against that file's text.
Debug, developer and Mods rows stay in the Insert menu alone.

    python -I -B tests/test_pc_settings_layout.py [--cxx g++]
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from menu_model_fixture import built_menu  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "g++"]

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = ROOT / "gpu" / "vk" / "pc_settings_layout.h"
ONLINE = ROOT / "host" / "wonder_online" / "menu.inc"
# (the Insert menu's pages whose rows stay there alone: the debug tools, the developer's rows, the mods)
INSERT_ONLY_PAGES = {"debug", "mods"}
# (lines of PC Settings' own, no row of the Insert menu's: the bindings grid's page, the FPS counter details' page)
OWN = {"@bindings", ">fps_details"}
# (the Insert menu's rows not on PC Settings, and why)
LEFT_OUT = {
    "@Controls": "the Controls page's bindings grid: PC Settings' own Buttons and keys page (@bindings)",
    "@FPS counter details": "the FPS counter details' page: PC Settings' own line for it (>fps_details)",
}


def categories(text):
    lines = {}
    for name, body in re.findall(r"PCS_LINES\((k\w+),(.*?)\);", text, re.S):
        lines[name] = re.findall(r'\{"([^"]+)"\}', body)
    order = re.findall(r'\{PCS_ID\("(\w+)"\), "[^"]+", (k\w+), count_of\(k\w*\)\}', text)
    return lines, order


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="g++")
    a = ap.parse_args()
    text = LAYOUT.read_text(encoding="utf-8")
    lines, order = categories(text)
    own_headings = set(re.findall(r'\{PCS_ID\("(pcs_\w+)"\), "[^"]+"\}', text))
    pages, diags = built_menu(a.cxx)
    failures = list("menu build: " + d for d in diags)
    keys, sections = {}, set()
    for page, items in pages.items():
        for it in items:
            (sections.add(it.key) if it.heading else keys.setdefault(it.key, page))
    online = set(re.findall(r'\.key = "(\w+)"', ONLINE.read_text(encoding="utf-8")))
    if len(order) != 9 or [c for c, _ in order] != ["display", "graphics", "performance", "audio", "controls", "system",
                                                    "cheats", "character", "profile"]:
        failures.append("the categories, in order, are Display, Graphics, Performance, Audio, Controls, System, Cheats, Character customisation and Profile: "
                        "found %s" % [c for c, _ in order])
    placed = {}
    for cat, name in order:
        for ref in lines.get(name, []):
            if ref.startswith("#"):
                if ref[1:] not in sections and ref[1:] not in own_headings:
                    failures.append("%s: heading %s is no section of the Insert menu nor of PC Settings' own" % (cat, ref))
            elif ref in OWN:
                pass
            elif ref in keys or ref in online:
                if ref in placed:
                    failures.append("%s: %s is on %s already" % (cat, ref, placed[ref]))
                placed[ref] = cat
                if keys.get(ref) in INSERT_ONLY_PAGES:
                    failures.append("%s: %s is one of the Insert menu's %s rows, which stay there" % (cat, ref, keys[ref]))
            else:
                failures.append("%s: %s is no row of the Insert menu" % (cat, ref))
    for key, page in keys.items():
        if page in INSERT_ONLY_PAGES or key in placed or key in LEFT_OUT:
            continue
        if page == "fps_details":   # (its own page, opened from Performance)
            continue
        failures.append("the Insert menu's %s (%s) is on no PC Settings category" % (key, page))
    for key in online - set(placed):
        failures.append("the Online tab's %s is on no PC Settings category" % key)
    for f in failures:
        print("FAIL", f)
    print("pc settings layout: %d rows on %d categories, %s" % (len(placed), len(order), "FAILED" if failures else "ok"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
