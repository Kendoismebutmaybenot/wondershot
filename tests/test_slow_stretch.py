"""Which seconds of play are a slow stretch, its one log line and its limits (Longshot #4460), and this PC's reading.

python -I -B tests/test_slow_stretch.py [--cc gcc]
No game or GPU. Also: the presenting thread only counts, and the line holds numbers about the PC, no names or paths.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "gcc"]
ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    watch = (ROOT / "host/slow_stretch.c").read_text(encoding="utf-8")
    present = watch[watch.index("void hos_slow_stretch_present"):watch.index("static DWORD WINAPI watch")]
    assert "hos_log" not in present and "Lock" not in present
    state = (ROOT / "host/pc_state.c").read_text(encoding="utf-8")
    for private in ("GetUserName", "GetComputerName", "getenv", "getlogin", "hos_log"):
        assert private not in state, private
    with tempfile.TemporaryDirectory(prefix="slow-stretch-") as tmp:
        exe = Path(tmp) / "f.exe"
        # (the sources beside a hos.h with the one call they use: the game's own needs the lift's headers)
        host = Path(tmp) / "host"
        host.mkdir()
        for name in ("pc_state.c", "pc_state.h", "slow_stretch.h"):
            (host / name).write_text((ROOT / "host" / name).read_text(encoding="utf-8"), encoding="utf-8")
        (host / "hos.h").write_text("#include <stdint.h>\nint64_t hos_now_ns(void);\n", encoding="utf-8")
        if os.name == "nt":
            extra = ["-static"]
        else:
            extra = ["-D_GNU_SOURCE", "-I", str(ROOT / "host/posix")]
        subprocess.run([args.cc, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", tmp,
                        "-I", str(ROOT / "tests"), *extra, str(ROOT / "tests/slow_stretch_test.c"), "-o", str(exe)], check=True)
        run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
        assert run.returncode == 0, run.stdout + run.stderr
    print("PASS: slow stretches, their line and limits, and this PC's reading")


if __name__ == "__main__":
    main()
