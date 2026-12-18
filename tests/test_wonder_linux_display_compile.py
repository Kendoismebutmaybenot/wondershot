"""Compile the actual Linux SDL window code without a game dump or a display."""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "{cc}"]
RUN_ALL_SKIP = {"windows": "compiles the POSIX SDL display backend"}

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("host/posix/display_sdl.c", "host/hos_sdl.c")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--source-root", type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-linux-display-") as tmp:
        work = Path(tmp)
        # Neither translation unit calls the guest's generated arithmetic helpers.
        for header in ("a64_suyu.h", "a64_fpx.h"):
            (work / header).touch()
        for source in SOURCES:
            defines = ["-D_GNU_SOURCE"] if source == "host/hos_sdl.c" else []
            subprocess.run([args.cc, "-std=gnu11", "-DA64_POLLING", *defines,
                            "-Ihost/posix", "-Ihost", "-Ithird_party/a64-kit/rt", "-I", tmp,
                            "-O2", "-c", source, "-o", str(work / (Path(source).stem + ".o"))],
                           cwd=args.source_root, check=True, timeout=60)
    print("Linux SDL display and wrapper compiled")


if __name__ == "__main__":
    main()
