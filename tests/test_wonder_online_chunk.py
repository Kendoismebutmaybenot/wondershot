"""The chunk with Wonder's discovery initializer call is looked for, not known by its number (nx2/wonder_online.py)."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import wonder_online

DECLARED = "void f_83e23480(Ctx *A64_NOESC);\nvoid f_81997d40(Ctx *A64_NOESC);\n"
CALLER = "void f_81997d40(Ctx *__restrict A64_NOESC c) {\nc->x[30] = 1ULL; f_83e23480(c);\n}\n"
OTHER = "void f_81990000(Ctx *__restrict A64_NOESC c) {\nc->x[30] = 2ULL; f_83e23480(c);\n}\n"
SDK = "void f_83e23480(Ctx *__restrict A64_NOESC c) {\n}\n"


class DiscoveryChunk(unittest.TestCase):
    def chunk(self, **files):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                (Path(tmp) / (name + ".c")).write_text("#include <x.h>\n" + text, encoding="ascii")
            return wonder_online.discovery_chunk(tmp)

    def test_it_is_found_wherever_it_is(self):
        for name in ("code_019", "code_017", "code_007_1"):
            self.assertEqual(self.chunk(**{name: DECLARED + CALLER, "code_034": DECLARED + OTHER, "code_035": DECLARED + SDK}), name)

    def test_another_call_beside_it_or_none_is_refused(self):
        for text in (DECLARED + CALLER + OTHER, DECLARED + CALLER + SDK, DECLARED, DECLARED + CALLER.replace("f_83e23480", "f_1")):
            with self.assertRaises(ValueError):
                self.chunk(code_019=text)
        with self.assertRaises(ValueError):
            self.chunk(code_019=DECLARED + CALLER, code_020=DECLARED + CALLER)


if __name__ == "__main__":
    unittest.main()
