"""nn::crypto::GenerateCryptographicallyRandomBytes is answered by the host (host/nn_applet.c, Longshot #3959): the SDK's own
asks a service the runtime does not serve and aborts. The cut code over stand-ins: the OS's bytes alone; in a co-op session
the same bytes on every PC (the session's seed) and again after a rewind puts the count of draws back."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

HEAD = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef void Ctx;
typedef long LONG;
typedef long long LONG64;
static LONG64 InterlockedExchangeAdd64(volatile LONG64 *p, LONG64 v) { LONG64 was = *p; *p += v; return was; }
static uint64_t args[2], seed = 0x1234;
static int session, registered, os_calls, marked;
static uint8_t guest[256];
#define ARG(i) args[i]
#define GP(a) ((void *)(guest + (a)))
#define HOS_WRITTEN(p, n) (marked += (int)(n))
#define ENTRY_HOOK_SYM(sym) static int entry_##sym(Ctx *c)
static int hos_guest_range(uint64_t a, uint64_t n) { return a + n <= sizeof guest; }
static int hos_coop_session(void) { return session; }
static uint64_t hos_coop_seed(void) { return seed; }
static void *host_at;
static void hos_rewind_host(void *at, size_t size) { if (size == 8) host_at = at, registered++; }
static int os_random(uint8_t *out, uint64_t n) { os_calls++; memset(out, 0xab, n); return 1; }
"""

TAIL = r"""
#define CHECK(x) do { if (!(x)) { printf("FAIL:%d %s\n", __LINE__, #x); return 1; } } while (0)
static int ask(uint64_t at, uint64_t n) {
    args[0] = at, args[1] = n;
    return entry__ZN2nn6crypto36GenerateCryptographicallyRandomBytesEPvm(0);
}
int main(void) {
    CHECK(ask(0, 16) == 1 && os_calls == 1 && guest[15] == 0xab && guest[16] == 0 && marked == 16 && !registered);
    CHECK(ask(0, 0) == 1 && ask(250, 16) == 0 && os_calls == 1);
    session = 1;
    hos_crypto_rewind_state();   /* (where the session starts) */
    CHECK(registered == 1);
    uint8_t first[13], next[13], other[13];
    CHECK(ask(32, 13) == 1 && os_calls == 1 && registered == 1 && guest[45] == 0);
    memcpy(first, guest + 32, 13);
    uint64_t kept;
    memcpy(&kept, host_at, 8);   /* (a tick kept here) */
    CHECK(ask(32, 13) == 1 && registered == 1);
    memcpy(next, guest + 32, 13);
    CHECK(memcmp(first, next, 13));
    memcpy(host_at, &kept, 8);   /* (the tick run again) */
    ask(64, 13);
    CHECK(!memcmp(guest + 64, next, 13));
    session_draws = 0, ask(96, 13);   /* (another PC of the session) */
    CHECK(!memcmp(guest + 96, first, 13));
    session_draws = 0, seed = 0x9999, ask(96, 13);
    memcpy(other, guest + 96, 13);
    CHECK(memcmp(other, first, 13));
    puts("ok: the OS's random bytes alone, the session's own in a session, and the same again after a rewind");
    return 0;
}
"""


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--cc", default="clang")
    a.add_argument("--source", default=str(ROOT), type=Path)
    args = a.parse_args()
    text = (args.source / "host/nn_applet.c").read_text(encoding="utf-8")
    if "static uint64_t session_draws;" not in text:
        raise SystemExit("FAIL: host/nn_applet.c does not answer GenerateCryptographicallyRandomBytes")
    start = text.index("static uint64_t session_draws;")
    cut = text[start:text.index("static int os_random(", start)]
    start = text.index("ENTRY_HOOK_SYM(_ZN2nn6crypto36GenerateCryptographicallyRandomBytesEPvm)")
    cut += text[start:text.index("\n}\n", start) + 3]
    with tempfile.TemporaryDirectory(prefix="crypto-random-") as tmp:
        src = Path(tmp) / "t.c"
        src.write_text(HEAD + cut + TAIL, encoding="utf-8")
        exe = Path(tmp) / "t.exe"
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
