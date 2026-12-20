"""The Builder's SDL2.dll is sdl2-compat, which loads "SDL3.dll" by bare name. Windows looks for that name beside the exe,
in System32 and on PATH, never beside SDL2.dll, so the Builder must load the bundled SDL3.dll by its full path first.
Without it, a PC with no SDL3 on PATH shows sdl2-compat's "Failed loading SDL3 library" error instead of the Builder."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = ROOT / "builder/WondershotBuilder/Controller.cs"
VERSION = ROOT / "third_party/sdl2/VERSION.txt"


class BundledSdl3(unittest.TestCase):
    def test_the_bundled_sdl2_is_sdl2_compat(self):
        self.assertRegex(VERSION.read_text("utf-8"), r"(?m)^SDL2\.dll: sdl2-compat ")

    def test_sdl3_is_loaded_by_full_path_before_sdl2(self):
        source = CONTROLLER.read_text("utf-8")
        loads = re.findall(r"NativeLibrary\.TryLoad\(Path\.Combine\((\w+), (\"SDL3\.dll\"|Lib)\)", source)
        self.assertEqual([name for _, name in loads], ['"SDL3.dll"', "Lib"], loads)
        self.assertEqual(len({folder for folder, _ in loads}), 1, "both libraries come from the same folder")
        self.assertIn('const string Lib = "SDL2.dll";', source)


if __name__ == "__main__":
    unittest.main()
