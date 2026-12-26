#!/usr/bin/env python3
"""The input delay through Online Campaign's room (host/wonder_coop_room.c), without the game or the room service.

The file's own code is cut out: what a host keeps in <user>/coop/delay.txt, what its roster and MSG_BEGIN tell, what a guest
takes from them, and the start.txt a session then reads.
"""
import argparse, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOM = (ROOT / "host" / "wonder_coop_room.c").read_text(encoding="utf-8")

HARNESS = r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <sys/stat.h>
#include <unistd.h>
typedef pthread_mutex_t SRWLOCK;
#define SRWLOCK_INIT PTHREAD_MUTEX_INITIALIZER
#define AcquireSRWLockExclusive pthread_mutex_lock
#define ReleaseSRWLockExclusive pthread_mutex_unlock
#define CreateDirectoryA(path, how) mkdir(path, 0777)
#define Sleep(ms) usleep((ms) * 1000)
#endif
#include "host/wonder_coop_sync.h"
#include "host/wonder_coop_room.h"
#define WCS_BLOB_MAX 4096
#define PROTOCOL 1
#define hos_log(...) (void)0
typedef int Found;
const char *hos_user_dir;
static struct { int on, slot, players; uint8_t key[16], meet[16], token[COOP_SEATS][16]; uint64_t own; int delay; } session;
static char session_save[1100];
static int over_says;
static uint64_t wcs_sum(const char *dir) { (void)dir; return 1; }
static void to_hex(const uint8_t *b, int n, char *out) { for (int i = 0; i < n; i++) sprintf(out + 2 * i, "%02x", b[i]); }
static int from_hex(const char *s, uint8_t *b, int n) { for (int i = 0; i < n; i++) { unsigned v; if (sscanf(s + 2 * i, "%2x", &v) != 1) return 0; b[i] = (uint8_t)v; } return 1; }
@PATH@
@DELAY@
@LOOK@
@GLOBALS@
static uint8_t said[8][2 + COOP_SEATS * 34 + 64];
static unsigned said_size[8];
static void tell(int node, int kind, const void *data, unsigned n) {
    (void)node;
    if (kind >= 8) return;
    said[kind][0] = 'L', said[kind][1] = 'C', said[kind][2] = PROTOCOL, said[kind][3] = (uint8_t)kind;
    if (n) memcpy(said[kind] + HEAD, data, n);
    said_size[kind] = HEAD + n;
}
static void say(int phase, int says) { (void)says; if (phase >= 0) view.phase = phase; }
static void leave(int says) { (void)says; }
static void forget_start(void) {}
static void clean_name(char *out, const uint8_t *in) { memcpy(out, in, 32), out[32] = 0; }
static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static uint32_t get32(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static int wcs_unpack(const char *dir, const uint8_t *b, unsigned n) { (void)dir, (void)b, (void)n; return 1; }
static void wonder_online_disconnect(void) {}
static void start_again(void) {}
static uint8_t new_key[16], new_meet[16];
@WRITE@
@HOST@
@TAKE@
static const char *kept(void) {
    static char text[64];
    char path[1100];
    coop_path(path, sizeof path, "delay.txt");
    FILE *f = fopen(path, "r");
    if (!f) return "";
    const size_t n = fread(text, 1, sizeof text - 1, f);
    fclose(f);
    text[n] = 0;
    return text;
}
/* (a restart: the file is read again) */
static int restarted(void) { delay_known = -1; return delay_here(); }
static void file_holds(const char *text) {
    char path[1100];
    coop_path(path, sizeof path, "delay.txt");
    FILE *f = fopen(path, "w");
    if (f) fputs(text, f), fclose(f);
}
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (%d)\n", __LINE__, #x, v); return 1; } } while (0)
int main(int argc, char **argv) {
    static const char *const rubbish[] = {"", "x\n", "-1\n", "5\n", "255\n", "auto\n", "Auto"};
    int v = -1;
    char path[1100];
    hos_user_dir = argv[argc - 1];
    CHECK(restarted() == WC_DELAY_AUTO);   /* no file */
    for (unsigned i = 0; i < sizeof rubbish / sizeof *rubbish; i++) {
        snprintf(path, sizeof path, "%s/coop", hos_user_dir), CreateDirectoryA(path, NULL);
        file_holds(rubbish[i]), v = (int)i;
        CHECK(restarted() == WC_DELAY_AUTO);
    }
    for (v = 0; v <= WC_FLOOR_MAX; v++) {
        delay_set(v);
        CHECK(restarted() == v);
    }
    delay_set(WC_DELAY_AUTO), v = 0;
    CHECK(!strcmp(kept(), "auto\n") && restarted() == WC_DELAY_AUTO);
    delay_set(0);
    CHECK(restarted() == 0 && !strcmp(kept(), "0\n"));   /* a chosen 0 stays 0 */

    static const int choices[] = {WC_DELAY_AUTO, 0, 1, 2, 3, 4};
    for (unsigned i = 0; i < sizeof choices / sizeof *choices; i++) {
        v = choices[i];
        delay_set(v), delay_known = -1;
        /* the host: its roster, and as the session starts its BEGIN */
        memset(guest, 0, sizeof guest), memset(&view, 0, sizeof view), memset(said_size, 0, sizeof said_size);
        view.is_host = 1, view.phase = COOP_STARTING, guest[1].heard = 1, guest[1].ready = 0, seats_of[1] = 1;
        begin_players = 2, begin_delay = delay_here(), start_at = 1000000000LL * (i + 1), blob_size = 100;
        host_step(start_at + 500000000);
        CHECK(said_size[MSG_ROSTER] && said_size[MSG_BEGIN]);
        /* a guest, whose own file says something else */
        file_holds("3\n");
        memset(&view, 0, sizeof view), memset(guest, 0, sizeof guest), begun = 0, room_delay = -2, begin_delay = -2;
        take(0, said[MSG_ROSTER], said_size[MSG_ROSTER], 2000000000);
        CHECK(room_delay == v);
        take(0, said[MSG_BEGIN], said_size[MSG_BEGIN], 2000000000);
        CHECK(begun == 1 && begin_delay == v);
        CHECK(session_write(begin_slot, begin_players, new_key, new_meet));
        session.delay = -2, looked_again = 1;
        session_look();
        CHECK(session.delay == v);
    }
    /* a delay no room has: the roster's is taken for the most, a BEGIN with it is refused */
    for (v = 5; v < 255; v += 37) {
        said[MSG_ROSTER][HEAD + 1] = (uint8_t)v, said[MSG_BEGIN][HEAD + 58] = (uint8_t)v, begun = 0;
        take(0, said[MSG_ROSTER], said_size[MSG_ROSTER], 3000000000LL);
        take(0, said[MSG_BEGIN], said_size[MSG_BEGIN], 3000000000LL);
        CHECK(room_delay == WC_FLOOR_MAX && !begun);
    }
    return 0;
}
'''


def between(start, end):
    return ROOM[ROOM.index(start):ROOM.index(end)]


class CoopRoomTests(unittest.TestCase):
    def test_the_input_delay_from_the_file_to_the_session(self):
        # (session_look reads once a process: the test asks it to read again)
        look = between("/* <user>/coop/start.txt, written as", "static void start_again(void)")
        once = "static volatile int looked;"
        self.assertIn(once, look)
        look = "static int looked_again;\n" + look.replace(once, "static volatile int looked; if (looked_again) looked = looked_again = 0;")
        code = HARNESS
        for name, text in {
            "PATH": between("static void coop_path(", "\n\n/* Standard or Rollback"),
            "DELAY": between("/* The input delay of rooms this PC hosts", "/* <user>/coop/start.txt, written as"),
            "LOOK": look[:look.index("/* end")] if "/* end" in look else look,
            "GLOBALS": between("enum { MSG_HELLO = 1", "static uint32_t mine;"),
            "WRITE": between("static int session_write(", "int hos_fs_own_save("),
            "HOST": between("static void host_step(", "static void guest_step("),
            "TAKE": between("static void take(", "static DWORD WINAPI lobby("),
        }.items():
            code = code.replace("@" + name + "@", text)
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / "room.c", Path(tmp) / ("room.exe" if os.name == "nt" else "room")
            source.write_text(code, encoding="utf-8")
            flags = ["-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-variable", "-I", str(ROOT)]
            subprocess.run([CC, *flags, str(source), str(ROOT / "host" / "wonder_coop_sync.c"), "-o", str(program)], check=True)
            result = subprocess.run([str(program), tmp], capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_menu_goes_through_every_choice(self):
        self.assertIn("delay_set(delay_here() == WC_DELAY_AUTO ? 0 : delay_here() < WC_FLOOR_MAX ? delay_here() + 1 : WC_DELAY_AUTO)", ROOM)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default=CC)
    args, rest = parser.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
