"""The romfs index's compare in folded case (host/romfs_index.c compare_folded, which open sorts every entry by) returns
what folding both names whole returns, and folds only from where two names first differ.

    python -I -B tests/test_romfs_folded_compare.py [--cc clang]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]

HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static long folds;
static int hos_romfs_fold(int c) { folds++; return c >= 'A' && c <= 'Z' ? c + 32 : c; }
%s
static int sign(int x) { return (x > 0) - (x < 0); }
static int whole(const char *a, size_t an, const char *b, size_t bn) {
    for (size_t i = 0; i < an && i < bn; i++) {
        const int x = a[i] >= 'A' && a[i] <= 'Z' ? a[i] + 32 : (unsigned char)a[i];
        const int y = b[i] >= 'A' && b[i] <= 'Z' ? b[i] + 32 : (unsigned char)b[i];
        if (x != y) return x - y;
    }
    return (an > bn) - (an < bn);
}
static unsigned seed = 12345;
static unsigned rnd(void) { seed = seed * 1103515245u + 12345u; return seed >> 8; }
int main(void) {
    static const char alphabet[] = "aAbBzZ09/._[\\]^`yY\x80\xff\xc3";
    char a[64], b[64];
    for (int t = 0; t < 200000; t++) {
        const size_t an = rnd() %% 41, bn = rnd() %% 41, common = rnd() %% 41;
        for (size_t i = 0; i < an; i++) a[i] = alphabet[rnd() %% (sizeof alphabet - 1)];
        for (size_t i = 0; i < bn; i++) b[i] = i < common && i < an ? a[i] : alphabet[rnd() %% (sizeof alphabet - 1)];
        if (t %% 3 == 0)
            for (size_t i = 0; i < bn && i < an; i++) b[i] = (rnd() & 1) && a[i] >= 'a' && a[i] <= 'z' ? (char)(a[i] - 32) : a[i];
        if (sign(compare_folded(a, an, b, bn)) != sign(whole(a, an, b, bn)) || compare_folded(a, an, a, an)) {
            printf("FAIL: the order differs from folding both whole (case %%d)\n", t);
            return 1;
        }
    }
    const char *x = "Model/Npc/Village/Character/Texture/Common_Mat_Alb.bntx.zs";
    const char *y = "Model/Npc/Village/Character/Texture/Common_Mat_Nrm.bntx.zs";
    folds = 0;
    if (compare_folded(x, strlen(x), y, strlen(y)) >= 0 || folds > 4) {
        printf("FAIL: %%ld bytes folded to compare two names sharing 47\n", folds);
        return 1;
    }
    puts("PASS: romfs folded compare");
    return 0;
}
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="clang")
    args = ap.parse_args()
    source = (ROOT / "host" / "romfs_index.c").read_text(encoding="utf-8")
    start = source.index("static int compare_folded(const char *a, size_t an, const char *b, size_t bn) {")
    function = source[start:source.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / "t.c"
        c.write_text(HARNESS % function, encoding="utf-8")
        exe = Path(tmp) / "t.exe"
        subprocess.run([args.cc, "-std=c11", "-O2", "-o", str(exe), str(c)], check=True)
        return subprocess.run([str(exe)]).returncode


if __name__ == "__main__":
    sys.exit(main())
