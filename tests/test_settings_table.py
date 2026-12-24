"""Compare the Wondershot settings table with the built Insert menu. Main settings
and the Controls page must match one-for-one in the displayed order; Debug and
Cheats document selected rows. Compile the menu model without the game.

    python -I -B tests/test_settings_table.py [--cxx g++]
"""
import argparse
from functools import lru_cache
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from menu_model_fixture import built_menu  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "g++"]

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "docs" / "user" / "graphics-and-controls.md").read_text(encoding="utf-8")
ACTIONS = {"Restart", "Quit"}

PAGES = {"GRAPHICS": "graphics", "AUDIO": "audio", "GAMEPLAY": "gameplay", "CONTROLS": "controls", "PAGE": "controls_page",
         "NFC": "nfc", "DEBUG": "debug", "CHEATS": "cheats", "CHARACTER": "character"}
TABLE_TABS = {"Graphics": "GRAPHICS", "Audio": "AUDIO", "Gameplay": "GAMEPLAY", "Controls": "CONTROLS",
              "Controls page": "PAGE", "NFC": "NFC", "Debug": "DEBUG", "Cheats": "CHEATS",
              "Character customisation": "CHARACTER"}
CXX = "g++"


@lru_cache(maxsize=None)
def built():
    pages, diags = built_menu(CXX)
    if diags:
        raise SystemExit("the menu as built has diagnostics: %s" % diags)
    return pages


def headings():
    return [it.label for items in built().values() for it in items if it.heading]


def menu_rows(tabs="GRAPHICS|AUDIO|GAMEPLAY|CONTROLS|PAGE|NFC"):
    """(tab, label) of the tabs' rows, each tab's in the menu's order, the tabs as named"""
    return [(tab, it.label) for tab in tabs.split("|") for it in built().get(PAGES[tab], []) if not it.heading]


def table_lines(include_extra=False):
    start = PAGE.index("| Tab | Option | Choices | Default |")
    lines = PAGE[start:PAGE.index("\n\n", start)].split("\n")[2:]
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines]
    tab = ""
    for cells in rows:
        tab = cells[0] or tab
        cells[0] = TABLE_TABS[tab]
    return [cells for cells in rows if include_extra or cells[0] not in {"DEBUG", "CHEATS", "CHARACTER"}]


class SettingsTableTests(unittest.TestCase):
    def test_the_tables_are_found(self):
        self.assertGreater(len(menu_rows()), 40)
        self.assertGreater(len(table_lines()), 40)
        self.assertIn(("GRAPHICS", "Output resolution"), menu_rows())
        self.assertIn("Resolution and upscaling", headings())

    def test_every_main_setting_is_documented_in_menu_order(self):
        expected = [(tab, name) for tab, name in menu_rows() if name not in ACTIONS]
        documented = [(tab, name) for tab, name, _, _ in table_lines()]
        self.assertEqual(documented, expected)

    def test_selected_debug_and_cheat_options_are_documented(self):
        expected = {
            ("DEBUG", "Show console"): ("Off or On (console on Windows, in-game log panel on Linux)", "Off"),
            ("DEBUG", "Threaded rendering"): (
                "Auto, On, Off. Auto uses both threads with 6 or more cores, just the render thread with 4 or 5, "
                "and Off below that (after a restart).", "Auto"),
            ("CHEATS", "Yoshi & Nabbit damage"): ("Off, 1 hit, 2 hits", "Off"),
            ("CHEATS", "99 Lives"): ("Off or On (offline only, every local player; unavailable while playing online)", "Off"),
            ("CHEATS", "Invincibility"): ("Off or On (offline only, every local player; unavailable while playing online)", "Off"),
            ("CHEATS", "Moon Jump"): ("Off or On (offline only, every local player; unavailable while playing online)", "Off"),
            ("CHEATS", "Super Speed"): (
                "Off or On (offline only, every local player; unavailable while playing online)", "Off"),
            ("CHEATS", "Speed"): ("How many times the normal speed Super Speed is, 2x to 10x; shown while it is on", "2x"),
            ("CHEATS", "Duplicate characters"): (
                "Off or On (offline only, every local player; unavailable while playing online)", "Off"),
            ("CHARACTER", "Blue Toad colour"): (
                "Off or On, then a preset, hex colour, hue, saturation and brightness for the circles on the cap (seen by everyone online; locked during Online Campaign)", "Off"),
            ("CHARACTER", "Yellow Toad colour"): (
                "Off or On, then a preset, hex colour, hue, saturation and brightness for the circles on the cap (seen by everyone online; locked during Online Campaign)", "Off"),
            ("CHARACTER", "Mario skin"): (
                "Default, White, Blue, Wario, Black, Green, Custom (seen by everyone online; locked during Online Campaign)", "Default"),
            ("CHARACTER", "Luigi skin"): (
                "Default, Orange, Pink, Light blue, White, Waluigi, Custom (seen by everyone online; locked during Online Campaign)", "Default"),
            ("CHARACTER", "Peach skin"): (
                "Default, Daisy, Red, Blue, Green, White, Custom (seen by everyone online; locked during Online Campaign)", "Default"),
            ("CHARACTER", "Daisy skin"): (
                "Default, Green, Pink, Blue, Red, Purple, White, Black, Custom (seen by everyone online; locked during Online Campaign)", "Default"),
            ("CHARACTER", "Rosalina skin"): (
                "Default, Pink, Yellow, Green, Red, Purple, Black, White, Custom (seen by everyone online; locked during Online Campaign)", "Default"),            ("CHARACTER", "Part"): (
                "Custom skin colours, shown while a skin is set to Custom: which character's hat and shirt, overalls, dress or trim, then its "
                "preset, hex colour, hue, saturation and brightness (seen by everyone online; locked during Online Campaign)", "The game's colours"),
            ("CHARACTER", "Different colours for duplicates"): (
                "Off or On: with Duplicate characters, the second, third and fourth local player of one character each wear another skin "
                "or colour (not used online, where two players of one character share one look)", "On"),
        }
        extras = [cells for cells in table_lines(include_extra=True) if cells[0] in {"DEBUG", "CHEATS", "CHARACTER"}]
        self.assertEqual({(tab, name): (choices, default) for tab, name, choices, default in extras}, expected)
        self.assertEqual(len(extras), len(expected), "duplicate documentation rows")
        self.assertLessEqual(expected.keys(), set(menu_rows("DEBUG|CHEATS|CHARACTER")))

    def test_every_line_has_its_four_cells_and_a_default(self):
        for cells in table_lines(include_extra=True):
            with self.subTest(option=cells[1]):
                self.assertEqual(len(cells), 4)
                self.assertTrue(cells[2])
                self.assertTrue(cells[3] or cells[1] in ("Controls", "Tap tag", "Remove tag", "Scan tag on controller",
                                                       "Choose amiibo folder", "Use default amiibo folder"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cxx", default="g++")
    known, rest = parser.parse_known_args()
    CXX = known.cxx
    unittest.main(argv=[sys.argv[0]] + rest)
