"""Linux save replacement and interrupted write regression tests."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    if sys.platform != "linux":
        print("SKIP: requires the Linux filesystem layer")
        return
    with tempfile.TemporaryDirectory(prefix="wonder-save-") as tmp:
        work = Path(tmp)
        # No generated arithmetic helpers are called by the filesystem.
        for header in ("a64_suyu.h", "a64_fpx.h"):
            (work / header).touch()
        exe = work / "save_publish_test"
        subprocess.run([args.cc, "-std=gnu11", "-D_GNU_SOURCE", "-O2", "-ffunction-sections",
                        "-fdata-sections", "-Wl,--gc-sections", "-I", tmp, "-Ihost/posix",
                        "-Ihost", "-Ithird_party/a64-kit/rt", "tests/save_publish_test.c",
                        "host/posix/win32_posix.c", "-pthread", "-ldl", "-o", str(exe)],
                       cwd=ROOT, check=True, timeout=90)
        subprocess.run([str(exe)], cwd=work, check=True, timeout=20)


if __name__ == "__main__":
    main()
