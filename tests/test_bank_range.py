"""Texture handles are checked again when a draw reads more of the c2 bank than the read before (Longshot #3875).

uniform_range (vk_draw.cpp) reuses the last c2 upload while the stage's texture bindings stand, or when the new bytes match. A
narrow read whose bytes matched set the bindings' generation but kept the wider size, so the next wider read took the
generation path and returned a stale texture past the narrow range. The real BankCache, reuse block and driver_bank_fill
(vk_bank.cpp) are cut out and run on: wide read, rebind a slot outside the narrow range, narrow read, wide read again
(tests/bank_range_test.cpp). Two mutants must fail it. No game or GPU.
python -I -B tests/test_bank_range.py [--cxx clang++]
"""
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [
    ("the narrow read keeps the unchecked tail", "            c.size = n;   // Only the compared prefix belongs to this generation.\n", ""),
    ("the wider read is not compared", "c.bytes.size() >= n", "c.size >= n && c.bytes.size() >= n"),
]


def between(text, a, b):
    start = text.index(a)
    return text[start:text.index(b, start)]


def run(cxx, folder, draw, bank):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bank_cache.inc").write_text(between(draw, "struct BankCache {", "TLS_OBJECT(bank_cache,"), encoding="utf-8")
    (folder / "bank_cache_range.inc").write_text(
        between(draw, "        const bool grid_same = st.nvn_stage", "\n    }\n    if (index == 1) {\n        FINE_SCOPE(FT_C1);"),
        encoding="utf-8")
    (folder / "bank_texture_fill.inc").write_text(between(bank, "void driver_bank_fill(", "    if (bank != 0) return;"),
                                                  encoding="utf-8")
    exe = folder / "bank.exe"
    built = subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-I" + str(folder),
                            str(ROOT / "tests/bank_range_test.cpp"), "-o", str(exe)], capture_output=True, text=True)
    if built.returncode:
        return 2, built.stdout + built.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    return ran.returncode, ran.stdout + ran.stderr


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    args = ap.parse_args()
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    bank = (ROOT / "gpu/vk/vk_bank.cpp").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="bank-range-") as tmp:
        code, out = run(args.cxx, Path(tmp) / "real", draw, bank)
        if code:
            raise SystemExit("bank range:\n" + out)
        survived = []
        for i, (name, old, new) in enumerate(MUTANTS):
            if draw.count(old) != 1:
                raise SystemExit("mutant '%s': its text is not in vk_draw.cpp once" % name)
            if run(args.cxx, Path(tmp) / ("m%d" % i), draw.replace(old, new), bank)[0] == 0:
                survived.append(name)
        if survived:
            raise SystemExit("mutants not caught: " + "; ".join(survived))
    print("bank range: ok (%d mutants caught)" % len(MUTANTS))


if __name__ == "__main__":
    main()
