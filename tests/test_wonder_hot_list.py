"""Wonder's hot list (assets/profiles/wonder_hot_funcs.txt), game-free.

  - the committed list: one f_<8 hex digits> a line, LF, none twice, with its note in assets/profiles/README.md;
  - which list a build takes (nx2/make_wonder.py hot_list): none with LONGSHOT_HOT_LIST=0, else an explicit A64_HOT_FUNCS,
    else the committed one, never hot_funcs.txt (another game's); the lift gets it with A64_HOT_CHUNK and split_hot.py runs
    after it, without which code_hot.c would be one -O2 unit of the whole list;
  - a patched function stays in the numbered chunks (nx2/guest_locals.py keep_out_of_hot): the patches edit the written C
    after the lift, and one of them wants several functions' places in one file;
  - the list's making (scripts/wonder_hot_list.py): self time only, a split giant's pieces charged to the giant, the
    hottest per byte first, small callees after them, within the size bound;
  - the Builder's package carries assets/profiles/.

    python -I -B tests/test_wonder_hot_list.py
"""
import importlib.util
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "assets" / "profiles" / "wonder_hot_funcs.txt"
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "scripts")]
import kit  # noqa: E402,F401  (a64-kit on the path, for guest_locals)
import guest_locals  # noqa: E402
import a64_lift  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


make_wonder = load("make_wonder_under_test", ROOT / "nx2" / "make_wonder.py")
hot_tool = load("wonder_hot_list_under_test", ROOT / "scripts" / "wonder_hot_list.py")


class TheCommittedList(unittest.TestCase):
    def test_its_lines(self):
        data = LIST.read_bytes()
        self.assertNotIn(b"\r", data, "LF line ends")
        self.assertTrue(data.endswith(b"\n"), "a newline at the end")
        names = data.decode("ascii").split("\n")[:-1]
        self.assertEqual([n for n in names if not re.fullmatch(r"f_8[0-9a-f]{7}", n)], [], "guest addresses only")
        self.assertEqual(len(names), len(set(names)), "a function twice")
        self.assertIn("## wonder_hot_funcs.txt", (LIST.parent / "README.md").read_text(encoding="utf-8"))


class WhichList(unittest.TestCase):
    def test_choice(self):
        shipped = str(ROOT / "assets" / "profiles" / "wonder_hot_funcs.txt")
        self.assertEqual(make_wonder.hot_list({}), shipped)
        self.assertEqual(make_wonder.hot_list({"LONGSHOT_HOT_LIST": "0", "A64_HOT_FUNCS": "mine.txt"}), "")
        self.assertEqual(make_wonder.hot_list({"A64_HOT_FUNCS": "mine.txt"}), "mine.txt")
        self.assertEqual(make_wonder.hot_list({"A64_HOT_FUNCS": ""}), "")

    def test_never_the_other_games_list(self):
        with tempfile.TemporaryDirectory() as tree:
            profiles = Path(tree) / "assets" / "profiles"
            profiles.mkdir(parents=True)
            (profiles / "hot_funcs.txt").write_text("f_80000000\n")
            self.assertEqual(make_wonder.hot_list({}, tree), "")

    def test_the_build_splits_the_hot_file(self):
        text = (ROOT / "nx2" / "make_wonder.py").read_text(encoding="utf-8")
        lift, build = text.index('os.path.join(HERE, "lift.py")'), text.index('os.path.join(HERE, "build.py"), "--standalone"')
        self.assertIn('env["A64_HOT_CHUNK"] = "1"', text[:lift])
        self.assertIn('os.path.join(HERE, "split_hot.py")', text[lift:build])


class Lifter:
    def __init__(self, funcs):
        self.funcs = {e: ({pc: None for pc in body}, set()) for e, body in funcs.items()}

    def fname(self, e):
        return "f_%08x" % e


class PatchedFunctionsStayInTheChunks(unittest.TestCase):
    def test_by_entry_and_by_an_address_inside(self):
        lifter = Lifter({0x80001000: (0x80001000, 0x80001004), 0x80002000: (0x80002000, 0x80002008),
                         0x80003000: (0x80003000,)})
        listed = {"f_80001000", "f_80002000", "f_80003000"}
        with mock.patch.object(a64_lift, "hot_functions", lambda: set(listed)):
            self.assertEqual(guest_locals.keep_out_of_hot(lifter, {0x80001000, 0x80002008, 0x80009000}), 2)
            self.assertEqual(a64_lift.hot_functions(), {"f_80003000"})

    def test_the_lift_asks_for_wonder(self):
        text = (ROOT / "nx2" / "lift.py").read_text(encoding="utf-8")
        self.assertIn("local_regs.keep_out_of_hot(L, patched_addresses()", text)


class MakingTheList(unittest.TestCase):
    def test_self_time(self):
        game = ([0x100, 0x200, 0x300, 0x400], ["f_80000001", "s_80000002_3", "a64_fpx_mul32_fma32", "host_call"])
        stacks = ["wonder.exe+110",                                   # its own
                  "wonder.exe+210;wonder.exe+110",                    # a giant's piece: the giant
                  "wonder.exe+310;wonder.exe+210",                    # a helper: its caller
                  "wonder.exe+410;wonder.exe+110",                    # a host function: not the lifted code's
                  "ntdll.dll+10;wonder.exe+110"]                      # a wait
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "prof.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("".join("1 sead::MainThread|%s\n" % s for s in stacks) + "1 mkw_vk_replay|wonder.exe+110\n")
            self.assertEqual(hot_tool.self_time([path], game), {"f_80000001": 1, "f_80000002": 2})

    def test_choose(self):
        time = {"f_1": 60, "f_2": 30, "f_3": 9, "f_4": 1}
        size = {"f_1": 1000, "f_2": 100000, "f_3": 1000, "f_4": 1000, "f_5": 2000, "f_6": 9000}
        calls = {"f_1": ["f_5", "f_6"]}
        # (per byte: f_1, f_3, f_4, then f_2, until 95 % of 100 samples; f_5 is a small callee, f_6 is not)
        self.assertEqual(hot_tool.choose(time, size, calls, share=0.95), ["f_1", "f_3", "f_4", "f_2", "f_5"])
        self.assertEqual(hot_tool.choose(time, size, calls, share=0.6), ["f_1", "f_5"])
        self.assertEqual(hot_tool.choose(time, size, calls, max_mb=0.004), ["f_1", "f_3", "f_4"])


class ThePackage(unittest.TestCase):
    def test_carries_the_list(self):
        text = (ROOT / "scripts" / "wonder_builder_package.py").read_text(encoding="utf-8")
        self.assertRegex(text, r'SOURCES = \([^)]*"assets/profiles"')


if __name__ == "__main__":
    unittest.main()
