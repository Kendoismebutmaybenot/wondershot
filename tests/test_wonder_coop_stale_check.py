#!/usr/bin/env python3
"""A tick run with a wrong guess leaves no check behind (host/wonder_coop_sync.c wc_again). The real code, no game.

During a load the inputs are waited for before the tick run again has given its new check (wonder_coop.c tick_sure). The one from
its first run, with the wrong guess, was then compared with the others' and sent to them: "out of step" in a game that was not.
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]

HARNESS = r'''
#include "host/wonder_coop_sync.c"
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum { T = 1, RIGHT = 7, WRONG = 9 };
/* tick T ran with a guess, gave its check, turned out wrong and is run again; its inputs are known before the new check is given */
static int again(WcSync *s, int theirs_first) {
    memset(s, 0, sizeof *s);
    wc_start(s, 1, 0, 3, T, 0);
    s->guesses = 4, s->have[0] = T + 1, s->have[1] = T, s->next = T + 1, s->at = T;
    WcFrame f;
    CHECK(wc_again(s, &f) == 1);
    wc_check(s, T, WRONG);
    AT(s->log[1], T).buttons = 1, s->have[1] = T + 1;
    if (theirs_first) compare(s, 1, T, RIGHT);
    CHECK(wc_wrong(s) == T);
    CHECK(wc_again(s, &f) == 1 && f.in[1].buttons == 1);
    CHECK(wc_wrong(s) == WC_NEVER && s->sure == T + 1);
    CHECK(s->desync_slot < 0);                  /* (theirs is not held against the old one) */
    CHECK(AT(s->checks, T).tick != T);          /* (nor is the old one sent) */
    return 0;
}
int main(void) {
    static WcSync s;
    for (int first = 0; first < 2; first++) {
        if (again(&s, first)) return 1;
        if (!first) compare(&s, 1, T, RIGHT);
        CHECK(s.desync_slot < 0);
        wc_check(&s, T, RIGHT);
        CHECK(s.desync_slot < 0 && AT(s.checks, T).tick == T && AT(s.checks, T).sum == RIGHT);
    }
    if (again(&s, 1)) return 1;                 /* a real difference is still seen */
    wc_check(&s, T, RIGHT + 1);
    CHECK(s.desync_slot == 1 && s.desync_tick == T);
    puts("ok");
    return 0;
}
'''


class CoopStaleCheckTests(unittest.TestCase):
    def test_a_wrong_runs_check_is_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "stale.c", Path(tmp) / ("stale.exe" if os.name == "nt" else "stale")
            source.write_text(HARNESS, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT), str(source), "-o", str(program)], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stdout + done.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
