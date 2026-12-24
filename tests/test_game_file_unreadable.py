"""A game file the drive cannot read is said with its place and reason, and the player is told once (Longshot #4411).

python -I -B tests/test_game_file_unreadable.py [--cc gcc]
No game or GPU: the report's code from host/nn_fs.c, compiled with a counting message box.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "gcc"]
ROOT = Path(__file__).resolve().parents[1]

PREFIX = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef long LONG;
typedef unsigned DWORD;
typedef void *HANDLE, *LPVOID;
#define WINAPI
static int boxes, logs;
static char shown[1024], line[1024];
static int MessageBoxA(void *w, const char *text, const char *caption, unsigned type) {
    (void)w, (void)caption, (void)type;
    boxes++;
    snprintf(shown, sizeof shown, "%s", text);
    return 1;
}
static HANDLE CreateThread(void *a, int s, DWORD (*f)(LPVOID), void *p, int fl, void *id) {
    (void)a, (void)s, (void)fl, (void)id;
    f(p);
    return &boxes;
}
static void CloseHandle(HANDLE h) { (void)h; }
static LONG InterlockedIncrement(volatile LONG *p) { return ++*p; }
static LONG InterlockedCompareExchange(volatile LONG *p, LONG v, LONG cmp) {
    const LONG was = *p;
    if (was == cmp) *p = v;
    return was;
}
#define MB_OK 0
#define MB_ICONWARNING 0
#define MB_TOPMOST 0
#define hos_log(...) (logs++, snprintf(line, sizeof line, __VA_ARGS__))
static int env_on(const char *name) { return getenv(name) != NULL; }
'''
SUFFIX = r'''
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(void) {
    char text[768];
    /* every fault has words and something to do; a full Windows sentence fits */
    const unsigned long win[] = {23, 27, 30, 31, 121, 483, 1117, 1392, 21, 1167, 32, 33, 8, 6, 9999};
    for (unsigned i = 0; i < sizeof win / sizeof *win; i++) {
        game_file_text(text, sizeof text, 1, win[i]);
        CHECK(strlen(text) < sizeof text - 1 && strstr(text, "Wondershot could not read") && strstr(text, "\n\n"));
    }
    game_file_text(text, sizeof text, 1, 33);
    CHECK(strstr(text, "locked") && strstr(text, "antivirus"));
    game_file_text(text, sizeof text, 0, 6);
    CHECK(strstr(text, "Reconnect"));
    game_file_text(text, sizeof text, 0, 5);
    CHECK(strstr(text, "back up your saves"));
    /* no memory: the log alone */
    hos_romfs_unreadable(3u << 20, 100, ON_WINDOWS ? 8 : 12);
    CHECK(boxes == 0 && logs == 1 && strstr(line, "3 MB"));
    /* a drive's error: told once, however often it comes back; one line in 256 after the first 8 */
    logs = 0;
    for (int i = 0; i < 600; i++) hos_romfs_unreadable(5u << 20, 4096, 5);
    CHECK(boxes == 1 && strstr(shown, "error 5"));
    CHECK(logs == 8 + 2 + 1);   /* (8, the 256th and 512th, and the line saying the player is told) */
    puts("ok");
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    fs = (ROOT / "host/nn_fs.c").read_text(encoding="utf-8")
    report = fs[fs.index("/* (whose fault it is. OURS"):fs.index("static int writes_open;")]
    index = (ROOT / "host/romfs_index.c").read_text(encoding="utf-8")
    # the game's data goes through the telling read; the index's own reads do not
    assert index.count("romfs_game_read(ix->file") == 3
    assert "romfs_os_read(f, 0, ix->raw" in index
    with tempfile.TemporaryDirectory(prefix="unreadable-") as tmp:
        c, exe = Path(tmp) / "f.c", Path(tmp) / "f.exe"
        c.write_text(PREFIX + report + SUFFIX, encoding="utf-8")
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
        env = {k: v for k, v in __import__("os").environ.items() if k != "HOS_HEADLESS"}
        run = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
        assert run.returncode == 0, run.stdout
    print("PASS: a refused read of the game's data is logged with its place and told once; no memory is logged alone")


if __name__ == "__main__":
    main()
