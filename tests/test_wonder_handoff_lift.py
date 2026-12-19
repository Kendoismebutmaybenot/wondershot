"""Game-free structural contract for the two course readiness sites and the regular-pause exit hook."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import oot_patches as patch


class HandoffLift(unittest.TestCase):
    def test_exact_sites_or_no_signal(self):
        for address, guard, site, replacement in patch.WONDER_LOAD_OBSERVERS:
            with self.subTest(address=address):
                # Small synthetic fixture rather than redistributing lifted game files.
                head = "void f_%s(Ctx *__restrict A64_NOESC c) {\n" % address
                unit = '#include "a64.h"\n' + head + guard + "\n" + site + "\n}\n"
                out = patch.patch_wonder_load_signal(unit)
                self.assertIn(replacement, out)
                self.assertEqual(out.count(patch.WONDER_LOAD_DECL), 1)
                self.assertEqual(patch.patch_wonder_load_signal(out), out)
                for stale in (unit.replace(site, "\n/* no match */\n", 1),
                              unit.replace(guard, "/* obsolete layout */", 1)):
                    self.assertEqual(patch.patch_wonder_load_signal(stale), stale)

    def test_only_positive_confirmed_pause_results_get_an_observer(self):
        head = '#include "a64.h"\n' + patch.WONDER_EXIT_HEAD
        guard, value, target = patch.WONDER_EXIT_SHAPES
        unit = head + "\n".join((guard, value, patch.WONDER_EXIT_WRITE, target, "}")) + "\n"
        out = patch.patch_wonder_pause_exit(unit)
        self.assertIn(patch.WONDER_EXIT_CALL + patch.WONDER_EXIT_WRITE, out)
        self.assertIn("if (c->x[20] && ", patch.WONDER_EXIT_CALL)  # false/Cancel does not call
        self.assertEqual(out.count(patch.WONDER_EXIT_DECL), 1)
        self.assertEqual(patch.patch_wonder_pause_exit(out), out)
        for required in (guard, value, target, patch.WONDER_EXIT_WRITE):
            stale = unit.replace(required, "/* unknown native shape */")
            self.assertEqual(patch.patch_wonder_pause_exit(stale), stale)

    def test_collision_completion_not_submission(self):
        _, _, _, code = patch.WONDER_LOAD_OBSERVERS[0]
        self.assertLess(code.index("hos_wonder_load_watch"), code.index("A64_ICALL"))
        self.assertGreater(code.index("hos_wonder_load_observe"), code.index("A64_ICALL"))
        self.assertIn("_t == 0x8269de40ULL", code)


if __name__ == "__main__":
    unittest.main()
