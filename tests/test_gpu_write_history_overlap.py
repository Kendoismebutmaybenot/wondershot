"""A read finds every GPU write it overlaps (gpu/vk/gpu_write_history.h).

Compiles tests/test_gpu_write_history_overlap.cpp. A guard: our history never had upstream's missed-write fault.

python -I -B tests/test_gpu_write_history_overlap.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="write-history-") as temp:
        exe = Path(temp) / "overlap.exe"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/test_gpu_write_history_overlap.cpp"), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
