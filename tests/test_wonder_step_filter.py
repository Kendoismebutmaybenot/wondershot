"""Game speed Real time's frame-time filter (host/wonder_step_filter.h) on recorded frame times, game-free.

tests/wonder_step_frames.txt.gz: 60 s of present-to-present times (microseconds, a line a frame rate cap; 0: uncapped)
recorded in a course with HOS_PRESENT_TRACE. At 240 the PC held about 125 a second, with 8 frames over 66 ms.

For each cap the game clock (the sum of the steps) must keep to the wall clock within 0.1% (a frame past 4/60 s counts as
4/60 s: the game is meant to lose the rest), and after one 200 ms hitch no frame may step more than a quarter longer than
the longest step without it. The mean of the last 5 frames it replaced is run on the same times: its figures are printed,
and it must run the frames after the hitch fast (the check has teeth).

python -I -B tests/test_wonder_step_filter.py [--cc gcc]
"""
import argparse
import gzip
import os
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "gcc"]

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wonder_step_filter.h"

static double mean5(double dt, double target, double shortest) {   /* (the step as it was) */
    static double ws[5];
    static unsigned wc, wn;
    double secs = 0;
    ws[wn++ % 5] = dt;
    if (wc < 5) wc++;
    for (unsigned i = 0; i < wc; i++) secs += ws[i];
    secs /= wc;
    if (secs > target * 0.94 && secs < target * 1.06) secs = target;
    return secs > 1.0 / 15.0 ? 1.0 / 15.0 : secs < shortest ? shortest : secs;
}

int main(int argc, char **argv) {
    (void)argc;
    const int old = atoi(argv[1]), cap = atoi(argv[2]);
    const double target = 1.0 / cap, shortest = 1.0 / (cap > 240 ? cap : 240);
    static WonderStepFilter f;
    double dt;
    wonder_step_reset(&f, cap);
    while (scanf("%lf", &dt) == 1)
        printf("%.9f\n", old ? mean5(dt, target, shortest) : wonder_step_update(&f, dt, cap, shortest, target));
    return 0;
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cc", default="gcc")
    args = ap.parse_args()
    lines = gzip.decompress((ROOT / "tests/wonder_step_frames.txt.gz").read_bytes()).decode().splitlines()
    traces = {int(l.split()[0]): [int(v) / 1e6 for v in l.split()[1:]] for l in lines}
    assert set(traces) >= {60, 90, 120, 137, 240, 0}
    failed, old_fast = [], 0.0
    with tempfile.TemporaryDirectory(prefix="wonder-step-") as tmp:
        src, exe = Path(tmp) / "step.c", Path(tmp) / ("step.exe" if os.name == "nt" else "step")
        src.write_text(HARNESS, encoding="utf-8")
        subprocess.run([args.cc, "-O1", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "host"), str(src), "-o", str(exe)],
                       check=True)

        def steps(old, cap, times):
            out = subprocess.run([str(exe), str(old), str(cap)], input="\n".join("%.6f" % t for t in times),
                                 capture_output=True, text=True, check=True).stdout
            return [float(v) for v in out.split()]

        for name, times in sorted(traces.items()):
            cap = name or 1000
            at = len(times) // 2
            hitched = times[:at] + [0.2] + times[at:]
            row = []
            for old in (1, 0):
                got = steps(old, cap, times)
                wall = sum(min(t, 4 / 60) for t in times)
                error = (sum(got) - wall) / wall
                after = max(steps(old, cap, hitched)[at + 1:at + 30]) / max(got[at:at + 29])
                row.append((error, after))
            print("cap %4d: %5d frames; clock error mean of 5 %+.3f%%, filter %+.3f%%; longest step after a hitch "
                  "(against without it) mean of 5 %.2f, filter %.2f"
                  % (name, len(times), 100 * row[0][0], 100 * row[1][0], row[0][1], row[1][1]))
            old_fast = max(old_fast, row[0][1])
            if abs(row[1][0]) >= 0.001:
                failed.append("cap %d: the game clock is off by %.3f%%" % (name, 100 * row[1][0]))
            if row[1][1] > 1.25:
                failed.append("cap %d: a frame after the hitch steps %.2f times as long" % (name, row[1][1]))
    assert old_fast > 2, "the mean of 5 no longer runs fast after a hitch: the check has lost its teeth"
    if failed:
        raise SystemExit("FAIL: " + "; ".join(failed))
    print("PASS")


if __name__ == "__main__":
    main()
