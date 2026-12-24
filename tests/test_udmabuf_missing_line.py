"""A /dev/udmabuf that does not open is said with errno's reason, and a missing one with what loads it.

python -I -B tests/test_udmabuf_missing_line.py [--cc gcc]
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "gcc"]
ROOT = Path(__file__).resolve().parents[1]

PREFIX = r'''
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define hos_log(...) (printf(__VA_ARGS__), putchar('\n'))
static void say(int usable, const char *e, int why) {
'''
SUFFIX = r'''
}
int main(void) {
    say(0, NULL, ENOENT);
    say(0, NULL, EIO);
    say(0, "0", ENOENT);   /* HOS_GUEST_MEMFD set: nothing */
    say(1, NULL, 0);       /* opened: nothing */
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    src = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    start = src.index("if (!usable && !e)\n                hos_log(")
    line = src[start:src.index(";\n", start) + 1]
    if os.name == "nt":
        assert "ENOENT" in line and "modprobe udmabuf" in line and "strerror(why)" in line
        print("PASS: the line's wiring (the compiled check needs a POSIX C compiler)")
        return
    with tempfile.TemporaryDirectory(prefix="udmabuf-line-") as tmp:
        c, exe = Path(tmp) / "f.c", Path(tmp) / "f"
        c.write_text(PREFIX + line + SUFFIX, encoding="utf-8")
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(out) == 2, out
    assert os.strerror(2) in out[0] and "modprobe udmabuf" in out[0] and "docs/user/advanced.md" in out[0], out
    assert os.strerror(5) in out[1] and "modprobe" not in out[1], out
    print("PASS: ENOENT names modprobe and the docs, another error its reason only; quiet when set or opened")


if __name__ == "__main__":
    main()
