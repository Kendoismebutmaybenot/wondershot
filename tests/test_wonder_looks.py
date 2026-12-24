"""Skins and colours while playing online (host/wonder_looks.h): whose look a character has, that every PC agrees, what another PC
may send, and that they come over a room that loses, repeats and mixes up its datagrams. No game data.

python -I -B tests/test_wonder_looks.py [--cc gcc]"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = r'''
#include "wonder_looks.h"
#include <stdio.h>
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum { MARIO, LUIGI, PEACH, DAISY, YELLOW_TOAD = 4, BLUE_TOAD, TOADETTE, NABBIT, GREEN_YOSHI, ROSALINA = 12 };   /* (the game's) */
static WonderLook plain(void) { WonderLook l; wl_plain(&l); return l; }

static int whose(void) {
    WonderLook a = plain(), b = plain(), out;
    a.v[0] = 2, a.v[1] = 5, b.v[0] = 3, b.v[1] = 2, b.v[4] = 8, b.v[WL_CUSTOM + 8] = 0x123456, b.v[WL_CUSTOM + 9] = 0x654321;
    a.v[WL_SPOTS] = 0x111111, b.v[WL_SPOTS + 1] = 0x222222, a.v[WL_YOSHI] = 0x333333, b.v[WL_YOSHI] = 0x444444;
    WonderLook both[2] = {a, b};
    uint32_t who[2] = {LUIGI, MARIO};
    wl_shown(&out, both, who, 2);
    CHECK(out.v[1] == 5 && out.v[0] == 3);              /* each their own player's, whatever the other chose for it */
    CHECK(out.v[4] == 8 && out.v[WL_CUSTOM + 8] == 0x123456 && out.v[WL_CUSTOM + 9] == 0x654321);   /* nobody plays her */
    CHECK(out.v[WL_SPOTS] == 0x111111 && out.v[WL_SPOTS + 1] == 0x222222 && out.v[WL_YOSHI] == 0x333333);
    who[1] = GREEN_YOSHI, wl_shown(&out, both, who, 2);
    CHECK(out.v[WL_YOSHI] == 0x444444 && out.v[0] == 2);
    who[1] = ROSALINA, both[1].v[4] = 0, wl_shown(&out, both, who, 2);
    CHECK(out.v[4] == 0);                               /* (her player wants her as she is) */
    who[0] = YELLOW_TOAD, who[1] = BLUE_TOAD, both[1].v[WL_SPOTS] = 0x999999, wl_shown(&out, both, who, 2);
    CHECK(out.v[WL_SPOTS] == 0x999999 && out.v[WL_SPOTS + 1] == -1);
    who[0] = who[1] = MARIO, wl_shown(&out, both, who, 2);
    CHECK(out.v[0] == 2);                               /* two of one character: the first's */
    who[0] = TOADETTE, who[1] = WS_NOBODY, wl_shown(&out, both, who, 2);
    CHECK(out.v[0] == 2 && out.v[1] == 5);
    return 0;
}
static int bytes(void) {
    uint8_t b[WL_BYTES];
    WonderLook l;
    srand(7);
    for (int n = 0; n < 20000; n++) {                   /* anything at all: only what the menu could choose comes out */
        for (int i = 0; i < WL_BYTES; i++) b[i] = (uint8_t)rand();
        wl_read(&l, b);
        for (int i = 0; i < WL_VALUES; i++) CHECK(i < WL_SKINS ? l.v[i] >= 0 && l.v[i] <= WL_SKIN_MAX[i] : l.v[i] >= -1 && l.v[i] <= 0xffffff);
        uint8_t again[WL_BYTES];
        WonderLook same;
        wl_write(&l, again), wl_read(&same, again);
        CHECK(!memcmp(&same, &l, sizeof l));
    }
    return 0;
}
static int room(int loss) {
    enum { PCS = 4, LINE = 64 };
    static WonderLooks pc[PCS];
    static struct { int to, from, wait; unsigned n; uint8_t m[WL_PACKET]; } line[LINE];
    memset(line, 0, sizeof line);
    int sent_late = 0;
    for (int i = 0; i < PCS; i++) {
        WonderLook l = plain();
        l.v[i] = 1 + i, l.v[WL_YOSHI + i] = 0x101010 * (i + 1);
        wl_start(&pc[i]), wl_mine(&pc[i], &l, (uint32_t)i), wl_peers(&pc[i], 0xfu & ~(1u << i));
    }
    for (int round = 0; round < 400; round++) {
        if (round == 200) { WonderLook l = pc[2].mine; l.v[2] = 5; wl_mine(&pc[2], &l, PEACH); }   /* (chosen again in play) */
        for (int k = 0; k < LINE; k++)
            if (line[k].n && !line[k].wait--) {
                wl_receive(&pc[line[k].to], line[k].from, line[k].m, line[k].n);
                line[k].n = rand() % 10 ? 0 : line[k].n, line[k].wait = 3;                          /* (some come twice) */
            }
        for (int i = 0; i < PCS; i++)
            for (int j = 0; j < PCS; j++) {
                uint8_t m[WL_PACKET];
                const unsigned n = wl_send(&pc[i], j, m);
                if (n && (round >= 390 || (round > 180 && round < 200))) sent_late++;
                if (!n || rand() % 100 < loss) continue;
                for (int k = 0; k < LINE; k++) if (!line[k].n) { line[k].to = j, line[k].from = i, line[k].wait = rand() % 4, line[k].n = n, memcpy(line[k].m, m, n); break; }
            }
    }
    WonderLook first, out;
    wl_room(&pc[0], &first);
    for (int i = 0; i < PCS; i++) {
        wl_room(&pc[i], &out);
        CHECK(!memcmp(&out.v, &first.v, sizeof(int32_t) * WL_CUSTOM));
        for (int k = 0; k < 4; k++) CHECK(out.v[k] == (k == 2 ? 5 : 1 + k));
    }
    CHECK(sent_late == 0);                              /* and once all have it nothing more is sent */
    wl_peers(&pc[0], 0x4), wl_room(&pc[0], &out);
    CHECK(out.v[1] == 0 && out.v[2] == 5);              /* (one that left takes its look along) */
    return 0;
}
static int older(void) {   /* a Wondershot from before this: silent, so a few datagrams and no more; and rubbish is not taken */
    WonderLooks s;
    WonderLook l = plain();
    uint8_t m[WL_PACKET] = {'L', 'K', WL_VERSION};
    l.v[0] = 1;
    wl_start(&s), wl_mine(&s, &l, MARIO), wl_peers(&s, 2);
    int n = 0;
    for (int k = 0; k < 1000; k++) n += wl_send(&s, 1, m) != 0;
    CHECK(n == WL_TRIES);
    CHECK(!wl_send(&s, 2, m) && !wl_send(&s, 0, m) && !wl_send(&s, -1, m) && !wl_send(&s, WL_PEERS, m));
    m[4] = 9;
    CHECK(!wl_receive(&s, 2, m, WL_PACKET) && !wl_receive(&s, 1, m, WL_PACKET - 1) && !wl_receive(&s, -1, m, WL_PACKET) && !wl_receive(&s, 8, m, WL_PACKET));
    m[2] = WL_VERSION + 1;
    CHECK(!wl_receive(&s, 1, m, WL_PACKET));
    return 0;
}
int main(void) { return whose() || bytes() || room(0) || room(40) || older(); }
'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cc", default=None)
    cc = p.parse_args().cc or shutil.which("gcc") or shutil.which("clang") or shutil.which("cc")
    if not cc:
        print("SKIP: no C compiler")
        return 0
    skins = re.search(r"constexpr int kSkins\[kSkinned\] = \{([^}]*)\}", (ROOT / "gpu/vk/outfit_colour.h").read_text(encoding="utf-8"))
    ours = re.search(r"WL_SKIN_MAX\[WL_SKINS\] = \{([^}]*)\}", (ROOT / "host/wonder_looks.h").read_text(encoding="utf-8"))
    if skins.group(1) != ours.group(1):
        print("FAIL: WL_SKIN_MAX is not the menu's number of skins")
        return 1
    with tempfile.TemporaryDirectory() as d:
        source, exe = Path(d) / "t.c", Path(d) / "t.exe"
        source.write_text(MAIN, encoding="utf-8")
        subprocess.run([cc, "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(ROOT / "host"), str(source), "-o", str(exe)], check=True)
        r = subprocess.run([str(exe)], capture_output=True, text=True)
    print(r.stdout + ("PASS" if not r.returncode else "FAIL"))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
