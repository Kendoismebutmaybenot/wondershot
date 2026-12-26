"""A lifted wait loop ends at the hot pieces' flags: A64_POLL keeps the guest load inside it (nx2/rtgen.py), game-free.

A guest loop that reads plain memory another thread writes reads it every turn. In C it is recomp_load32 (a memcpy) in a
backward goto with A64_POLL before it, and clang -O2 may take the load for loop-invariant: where the word was already read
or written before the loop, the loop then keeps that value and reads again only after a poll that was taken. With no
interrupt it never ends. -O1 does not do it, so only the hot pieces did.

This writes the runtime header as the build does (rtgen.write), compiles two such loops in the lifter's shape at
build.hot_flags, and runs them while a second thread sets the word. A watchdog ends a loop that does not. The same with
the fence taken out of the macro is run too and only reported: whether that one hangs depends on the compiler (it does
with clang 22).

python -I -B tests/test_poll_hoist.py [--cc clang]

Skipped (exit 0) without clang.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
os.environ.setdefault("RX_MARCH", "x86-64-v2")     # (importing the planner then probes no compiler)
os.environ["LONGSHOT_SPLIT_GIANTS"] = "0"         # (two small functions: nothing to cut)
import build  # noqa: E402
import rtgen  # noqa: E402
import test_fpx_sticky as fs  # noqa: E402

FENCE = "__atomic_signal_fence(__ATOMIC_SEQ_CST); \\"

C = r"""
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32   /* (the MSVC target has no pthread.h) */
#include <windows.h>
#define THREAD(name) static DWORD WINAPI name(void *arg)
static int start(LPTHREAD_START_ROUTINE run, void *arg) { return CreateThread(NULL, 0, run, arg, 0, NULL) != NULL; }
static void wait_ms(unsigned ms) { Sleep(ms); }
#else
#include <pthread.h>
#include <unistd.h>
#define THREAD(name) static void *name(void *arg)
static int start(void *(*run)(void *), void *arg) { pthread_t t; return !pthread_create(&t, NULL, run, arg); }
static void wait_ms(unsigned ms) { usleep(ms * 1000); }
#endif
#include "a64.h"

void a64_poll_cur(void) {}

/* looked at once before the wait, as `if (!flag) do ... while (!flag)` is laid out */
__attribute__((noinline)) static void wait_set(Ctx *__restrict A64_NOESC c) {
    c->x[8] = recomp_load32(c, c->x[0]);
    if ((uint32_t)c->x[8]) return;
L_1:; c->x[8] = recomp_load32(c, c->x[0]);
    if (!(uint32_t)c->x[8]) { { A64_POLL(c); goto L_1; } }
}

/* waits for a word to change from what it was */
__attribute__((noinline)) static void wait_change(Ctx *__restrict A64_NOESC c) {
    c->x[9] = recomp_load32(c, c->x[0]);
L_1:; c->x[8] = recomp_load32(c, c->x[0]);
    if ((uint32_t)c->x[8] == (uint32_t)c->x[9]) { { A64_POLL(c); goto L_1; } }
}

static uint32_t word;

THREAD(other) {
    wait_ms(100);
    __atomic_store_n(&word, 1, __ATOMIC_RELEASE);
    wait_ms(5000);
    printf("HANG in %s\n", (const char *)arg);
    fflush(stdout);
    _exit(3);
    return 0;
}

int main(int argc, char **argv) {
    static Ctx c;
    c.x[0] = (uint64_t)(uintptr_t)&word;   /* (A64_MEM_ZERO: a guest address is a host address) */
    if (!start(other, argc > 1 ? "wait_change" : "wait_set")) return 2;
    (argc > 1 ? wait_change : wait_set)(&c);
    if ((uint32_t)c.x[8] != 1) return 1;
    return 0;
}
"""


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--cc")
    a = a.parse_args()
    cc = fs.compiler(a.cc, "CC", ("clang",), "clang")
    if not cc or "clang" not in os.path.basename(cc).lower():
        print("SKIP: no clang")
        return
    with tempfile.TemporaryDirectory() as tmp:
        rt = Path(rtgen.write(os.path.join(tmp, "rt")))
        header = (rt / "a64.h").read_text(encoding="utf-8")
        if header.count(FENCE) != 2:
            raise SystemExit("FAIL: both polling forms of A64_POLL must have the signal fence (%d do)" % header.count(FENCE))
        for name in ("a64_suyu.h", "a64_fpx.h"):   # (rt/a64.h includes them; the loops use neither)
            (rt / name).write_text("", encoding="utf-8")
        bare = Path(tmp) / "bare"
        bare.mkdir()
        for name in ("a64_suyu.h", "a64_fpx.h"):
            (bare / name).write_text("", encoding="utf-8")
        (bare / "a64.h").write_text(header.replace(FENCE, "\\"), encoding="utf-8")
        src = Path(tmp) / "wait.c"
        src.write_text(C, encoding="utf-8")
        flags = build.hot_flags(["-O1", "-fno-strict-aliasing", "-mllvm", "-rotation-max-header-size=0",
                                 "-ffunction-sections", "-DA64_POLLING"])
        flags += ["-DA64_MEM_ZERO", "-fno-delete-null-pointer-checks", "-Wno-everything"]
        if os.name != "nt":
            flags += ["-pthread"]
        for name, inc in (("fenced", rt), ("bare", bare)):
            exe = os.path.join(tmp, name + ".exe")
            fs.build([cc] + fs.target_flags(cc, tmp) + flags + ["-I" + str(inc), "-o", exe, str(src)], name)
            for args, loop in (([], "wait_set"), (["x"], "wait_change")):
                r = fs.run([exe] + args, timeout=60)
                if name == "fenced" and r.returncode:
                    print(r.stdout)
                    raise SystemExit("FAIL: %s did not end (exit %d)" % (loop, r.returncode))
                if name == "bare":
                    print("without the fence, %s %s" % (loop, "hangs" if r.returncode == 3 else "ends (exit %d)" % r.returncode))
    print("PASS: the wait loops end with the fence in A64_POLL")


if __name__ == "__main__":
    main()
