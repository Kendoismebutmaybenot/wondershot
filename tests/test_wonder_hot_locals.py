"""Registers as C locals in Wonder's hot functions (nx2/guest_locals.py), game-free.

  - with a hot list, the listed functions may have locals besides those of nx2/ran_funcs.txt (another game's); without one
    (LONGSHOT_HOT_LIST=0) the set is as before;
  - the co-op rewind puts a waiting thread's context back, not its host C stack: after every call such a function reads
    x19-x29 and SP from the context again, so it has the values of the tick gone back to. Compiled and run here when there
    is a C compiler (CC, else clang or gcc): the callee stands for the go back.

    python -I -B tests/test_wonder_hot_locals.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2")]
import kit  # noqa: E402,F401  (a64-kit on the path, for guest_locals)
import chunks  # noqa: E402
import guest_locals  # noqa: E402
import a64_lift  # noqa: E402

CALL, BACK, RET = a64_lift.SYNC_CALL, a64_lift.SYNC_BACK, a64_lift.SYNC_RET
# a function as emit_function marks it: x19 and SP kept over a call, then used
TEXT = "\n".join(("void f_80000000(Ctx *__restrict c) {",
                  "c->x[19] = c->x[0] + 1; c->x[31] = c->x[31] - 16;",
                  CALL % 0 + "g(c);" + BACK % 0,
                  "c->x[0] = c->x[19] + c->x[31];",
                  RET % 1 + "return;",
                  "}"))
DIRTY = ([1 << 19 | 1 << 31, 1], [1 << 19 | 1 << 31, 1])


class Lifter:
    funcs = {0x80000000: None, 0x80000100: None, 0x80000200: None, 0x80000300: None}
    plt = {0x80000300: None}

    def __init__(self):
        self.no_local = set()

    def fname(self, e):
        return "f_%08x" % e


def localized(reload):
    os.environ.pop("A64_LOCAL_REGS", None)
    old, a64_lift.local_regs = a64_lift.local_regs, guest_locals.local_regs
    try:
        if reload:
            return guest_locals.reload_saved(TEXT, True, DIRTY, a64_lift.localize_regs)
        return a64_lift.localize_regs(TEXT, True, DIRTY)
    finally:
        a64_lift.local_regs = old


class WhichFunctions(unittest.TestCase):
    def test_hot_ones_too(self):
        L = Lifter()
        self.assertEqual(guest_locals.keep_not_ran(L, {0x80000000}, {"f_80000100", "f_80000999"}), 1)
        self.assertEqual(L.no_local, {0x80000200})

    def test_without_a_list_as_before(self):
        L = Lifter()
        self.assertEqual(guest_locals.keep_not_ran(L, {0x80000000}, set()), 2)
        self.assertEqual(L.no_local, {0x80000100, 0x80000200})

    def test_an_excluded_one_stays_excluded(self):
        L = Lifter()
        L.no_local = {0x80000100}
        guest_locals.keep_not_ran(L, set(), {"f_80000100"})
        self.assertIn(0x80000100, L.no_local)

    def test_the_new_emit_processes_get_the_flag(self):
        self.assertIn("reload_saved", chunks.EMIT_TABLES)


class AfterACall(unittest.TestCase):
    def after_call(self, text):
        return text.split("g(c);", 1)[1].split("\n", 1)[0]

    def test_read_again(self):
        self.assertNotIn("x19_ = c->x[19]", self.after_call(localized(False)))
        after = self.after_call(localized(True))
        self.assertIn("x19_ = c->x[19]; ", after)
        self.assertIn("x31_ = c->x[31]; ", after)
        self.assertNotIn("\x02", localized(True))

    def test_nothing_else_changes(self):
        with_it = localized(True).replace("x19_ = c->x[19]; x31_ = c->x[31]; \n", "\n")
        self.assertEqual(with_it, localized(False))

    def test_compiled(self):
        cc = os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")
        if not cc:
            self.skipTest("no C compiler")
        program = "\n".join((
            "#include <stdint.h>",
            "typedef struct { uint64_t x[32]; } Ctx;",
            "/* the go back: the context as an older tick had it */",
            "static void g(Ctx *c) { c->x[19] = 500; c->x[31] = 1000; }",
            "%s",
            "int main(void) { Ctx c = {{0}}; c.x[0] = 7; c.x[31] = 4096; f_80000000(&c); return c.x[0] != 1500; }"))
        with tempfile.TemporaryDirectory() as d:
            for reload, status in ((False, 1), (True, 0)):
                src, exe = Path(d, "t%d.c" % reload), Path(d, "t%d.exe" % reload)
                src.write_text(program % localized(reload), encoding="ascii")
                subprocess.run([cc, "-O2", "-o", str(exe), str(src)], check=True)
                self.assertEqual(subprocess.run([str(exe)]).returncode, status, "reload=%s" % reload)


if __name__ == "__main__":
    unittest.main()
