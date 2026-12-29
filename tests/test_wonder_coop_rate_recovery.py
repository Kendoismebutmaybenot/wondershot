"""A transient expensive but completed in-course settle must not impose half a second at 60 Hz.
The scene guard stays authoritative; movies and startup must still get the usual quiet interval."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]

FIXTURE = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
static int64_t settled;
static uint32_t tick = 100, newest, sure;
static int over, scene, load, guesses, primes;
enum { WC_CERTAIN_NONE, WC_CERTAIN_LOAD, WC_CERTAIN_TIRED, WC_CERTAIN_SCENE };
enum { SEEDED = 100, PARTS = 16 };
static int parts_most = PARTS, calm, hos_rewind_on = 1;
static int asked = 120, movie;
static int films(const char *n) { (void)n; return 0; }
static int hos_threads_settle(int (*which)(const char *), int wait, const char **busy) {
    (void)which; (void)wait; (void)busy;
    return movie ? -1 : 0;
}
static int hos_vi_wanted(void) { return asked; }
static int hos_wonder_course_scene(void) { return scene; }
static int loading(void) { return load; }
static int wcn_guesses(void) { return guesses; }
static void hos_rewind_prime(uint32_t at) { assert(at == tick && sure > at); primes++; }
@RATE@
@PRIME@
static int reason(int course, int kept, int tired) {
    const char *busy = NULL;
@CERTAIN@
    return certain;
}
int main(void) {
    calm = 120; settled = 8000000;
    assert(rate_now(1) == 120 && calm == 121);
    /* No prolonged fallback after an unusually costly completed settle.
       next_picture, not rate_now, decides whether there is time for the next one. */
    for (unsigned i = 0; i < 60; i++) assert(rate_now(1) == 120);
    /* A load or non-gameplay scene must retain the recovery gate. */
    assert(rate_now(0) == 60 && calm == 1);
    assert(rate_now(1) == 60 && calm == 1);
    settled = 0;
    for (int i = 0; i < 28; ++i) assert(rate_now(1) == 60);
    assert(rate_now(1) == 120 && calm == 30);
    /* An actual movie still suppresses the rate even in a course. */
    movie = 1;
    assert(rate_now(1) == 60 && calm == 1);
    movie = 0; calm = 100;
    settled = -1;
    assert(rate_now(1) == 60 && calm == 1);
    settled = 0; calm = 100; asked = 240;
    assert(rate_now(1) == 240);
    asked = 2000;
    assert(rate_now(1) == 0);
    asked = 60;
    assert(rate_now(1) == 60);
    tick = 1; asked = 144;
    assert(rate_now(1) == 60);
    tick = newest = 104; sure = 105; asked = 120; scene = 0;
    prime_course(0); assert(primes == 0); /* map */
    scene = 1; sure = tick;
    prime_course(0); assert(primes == 0); /* unconfirmed input */
    sure = tick + 1; newest++;
    prime_course(0); assert(primes == 0); /* replay */
    newest = tick; asked = 60; guesses = 0;
    prime_course(0); assert(primes == 0); /* Standard 60 has no need */
    guesses = 8;
    prime_course(0); assert(primes == 1);
    tick = newest = 105; sure = 106;
    prime_course(0); assert(primes == 1); /* bounded cadence */
    tick = newest = 108; sure = 109;
    prime_course(1); prime_course(0); assert(primes == 1); /* pause in course */
    load = 1;
    prime_course(0); assert(primes == 2); /* another part of the course */
    over = 1; prime_course(0); assert(primes == 2);
    tick = 200; load = movie = 0; guesses = 0;
    assert(reason(0, 0, 0) == WC_CERTAIN_SCENE); /* Standard still shares confirmed scene reason */
    assert(reason(1, 0, 0) == WC_CERTAIN_NONE);
    guesses = 8;
    assert(reason(1, 0, 0) == WC_CERTAIN_SCENE); /* rollback base not ready */
    assert(reason(1, 1, 0) == WC_CERTAIN_NONE);
    assert(reason(1, 1, 1) == WC_CERTAIN_TIRED);
    load = 1; assert(reason(1, 1, 0) == WC_CERTAIN_LOAD);
    puts("ok");
    return 0;
}
"""

class Recovery(unittest.TestCase):
    def test_only_real_boundaries_reset_established_rate(self):
        s = (ROOT / "host/wonder_coop.c").read_text(encoding="utf-8")
        start = s.index("static int rate_now(int course)")
        end = s.index("/* The ticks are paced here", start)
        prime = s.index("static void prime_course(int course)")
        prime_end = s.index("/* A picture between two ticks", prime)
        code = FIXTURE.replace("@RATE@", s[start:end]).replace("@PRIME@", s[prime:prime_end])
        certain = s.index("        const int certain = tick <= SEEDED")
        certain_end = s.index("        const int got = wcn_frame", certain)
        code = code.replace("@CERTAIN@", s[certain:certain_end])
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "rate.c")
            exe = Path(tmp, "rate.exe" if os.name == "nt" else "rate")
            source.write_text(code, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", str(source), "-o", str(exe)], check=True)
            got = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
            self.assertEqual((got.returncode, got.stdout.strip()), (0, "ok"), got.stderr)

if __name__ == "__main__":
    import sys
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
