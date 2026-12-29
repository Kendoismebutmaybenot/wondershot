"""A Builder release's two version files, builder_version.txt and tools/version.txt, must both name the release: its file list
is not made otherwise. (v0.6.2 went out with v0.6.1 in tools/version.txt: no update was offered, and built games said v0.6.1.)

    python -I -B tests/test_wonder_builder_stamps.py
"""

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nx2"))
import builder_manifest as manifest


def main():
    with tempfile.TemporaryDirectory(prefix="wonder-builder-stamps-") as tmp:
        folder = Path(tmp)
        (folder / "tools").mkdir()
        for app, tools, fits in (("v2.0.0", "v2.0.0", True), ("v2.0.0", "v1.9.9", False), ("v1.9.9", "v2.0.0", False)):
            (folder / "builder_version.txt").write_text(app + "\n", encoding="utf-8")
            (folder / "tools" / "version.txt").write_text(tools + "\n", encoding="utf-8")
            (folder / manifest.MANIFEST).unlink(missing_ok=True)
            try:
                manifest.generate(folder, "v2.0.0")
            except ValueError as error:
                assert not fits and "v1.9.9" in str(error), error
            else:
                assert fits, "a file list was made for version files that say %s and %s" % (app, tools)
            assert (folder / manifest.MANIFEST).exists() == fits
    print("PASS: a release's two version files name it.")


if __name__ == "__main__":
    main()
