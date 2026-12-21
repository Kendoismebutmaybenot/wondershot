"""Windows-only controller smoke of the real picker on a private, invisible desktop."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if os.name != "nt":
        print("SKIP: Windows-only private-desktop picture-dialog smoke")
        return
    with tempfile.TemporaryDirectory(prefix="wonder-picture-dialog-") as tmp:
        folder = args.screenshots.resolve() if args.screenshots else Path(tmp)
        folder.mkdir(parents=True, exist_ok=True)
        exe = Path(tmp) / "dialog-test.exe"
        subprocess.run([args.cc, "-std=c17", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "host"),
                        str(ROOT / "tests" / "wonder_portrait_win_dialog.c"), "-municode",
                        "-lgdi32", "-luser32", "-o", str(exe)], check=True)
        subprocess.run([str(exe)], cwd=folder, timeout=50, check=True)


if __name__ == "__main__":
    main()
