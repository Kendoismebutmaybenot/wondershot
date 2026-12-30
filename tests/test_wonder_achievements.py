"""Achievements (host/wonder_achievements.c): list sanity, saved file, coins, unlocks, notices, threads and the SDK.

    python -I -B tests/test_wonder_achievements.py [--cc clang] [--asan]
"""
import argparse
import ctypes
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zlib
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "gcc"]

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
HDR = b"wondershot-achievements 1"
KINDS = ("live", "before", "casual")

DRIVER = r"""
#include "wonder_achievements.h"
#ifdef ACH_STUB
#include "rl_achievements.h"
#endif
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <pthread.h>
#include <unistd.h>
#endif
#ifdef ACH_STUB
static int stub_connected = 1, stub_quiet;
static void slog(const char *fmt, ...) {
    const char *p = getenv("ACH_STUB_LOG");
    if (!p || !*p) return;
    FILE *f = fopen(p, "ab");
    if (!f) return;
    va_list ap;
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    fclose(f);
}
void rl_ach_set_info(const char *game, const char *version) { slog("SETINFO %s %s", game, version); }
int rl_ach_init(const char *console, rl_ach_read_fn read, void *ud) {
    (void)read; (void)ud;
    slog("INIT %s", console);
    return __atomic_load_n(&stub_connected, __ATOMIC_RELAXED);
}
void rl_ach_frame(void) {}
void rl_ach_event(const char *name) { slog("EVENT %s", name); }
void rl_ach_event_earlier(const char *name) { slog("EARLIER %s", name); }
void rl_ach_save_loaded(void) { slog("SAVE"); }
void rl_ach_casual(const char *reason) { slog("CASUAL %s", reason); }
int rl_ach_quiet_toasts(void) { return __atomic_load_n(&stub_quiet, __ATOMIC_RELAXED); }
int rl_ach_connected(void) { return __atomic_load_n(&stub_connected, __ATOMIC_RELAXED); }
void rl_ach_shutdown(void) { slog("SHUTDOWN"); }
#endif
void hos_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    fputs("log: ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    fflush(stderr);
    va_end(ap);
}
static void reply(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    putchar('\n');
    fflush(stdout);
}
static void pause_ms(int ms) {
#ifdef _WIN32
    Sleep((DWORD)ms);
#else
    usleep((useconds_t)ms * 1000u);
#endif
}
typedef struct { int id, iters; } Job;
#ifdef _WIN32
static DWORD WINAPI stress_main(LPVOID p) {
    Job *j = (Job *)p;
    for (int i = 0; i < j->iters; i++) hos_ach_coins(1);
    hos_ach_unlock(j->id);
    return 0;
}
#else
static void *stress_main(void *p) {
    Job *j = (Job *)p;
    for (int i = 0; i < j->iters; i++) hos_ach_coins(1);
    hos_ach_unlock(j->id);
    return NULL;
}
#endif
int main(void) {
    char line[1024];
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = 0;
        char *arg = strchr(line, ' ');
        if (arg) { *arg++ = 0; while (*arg == ' ') arg++; }
        else arg = line + strlen(line);
        if (!strcmp(line, "start")) {
            const char *dir = getenv("ACH_DIR"), *ver = getenv("ACH_VERSION");
            reply("start %d", hos_ach_start(dir ? dir : ".", ver ? ver : "0"));
        } else if (!strcmp(line, "stop")) {
            hos_ach_stop();
            hos_ach_stop();
            reply("stop");
        } else if (!strcmp(line, "unlock")) {
            hos_ach_unlock(atoi(arg)); reply("ok");
        } else if (!strcmp(line, "unlock_before")) {
            hos_ach_unlock_before(atoi(arg)); reply("ok");
        } else if (!strcmp(line, "progress")) {
            int idx = 0; unsigned v = 0; sscanf(arg, "%d %u", &idx, &v); hos_ach_progress(idx, v); reply("ok");
        } else if (!strcmp(line, "progress_before")) {
            int idx = 0; unsigned v = 0; sscanf(arg, "%d %u", &idx, &v); hos_ach_progress_before(idx, v); reply("ok");
        } else if (!strcmp(line, "streak")) {
            int idx = 0; unsigned v = 0; sscanf(arg, "%d %u", &idx, &v); hos_ach_streak(idx, v); reply("ok");
        } else if (!strcmp(line, "coins")) {
            hos_ach_coins((uint32_t)strtoul(arg, NULL, 10)); reply("ok");
        } else if (!strcmp(line, "note")) {
            char key[64]; int at = 0; sscanf(arg, "%63s %n", key, &at); hos_ach_note(key, arg + at); reply("ok");
        } else if (!strcmp(line, "note_get")) {
            char out[256]; const int r = hos_ach_note_get(arg, out, sizeof out); reply("note %d %s", r, out);
        } else if (!strcmp(line, "save_loaded")) {
            hos_ach_save_loaded(); reply("ok");
        } else if (!strcmp(line, "casual")) {
            hos_ach_casual(arg); reply("ok");
        } else if (!strcmp(line, "item")) {
            HosAchItem it; memset(&it, 0, sizeof it); it.index = atoi(arg);
            int r = hos_ach_item(&it);
            reply("item %d %d %lld %u %u", r, it.how, (long long)it.when, (unsigned)it.have, (unsigned)it.want);
        } else if (!strcmp(line, "totals")) {
            HosAchTotals t; hos_ach_totals(&t);
            reply("totals %d %d %d %d %d %llu", t.unlocked, t.count, t.points, t.points_all, t.percent,
                  (unsigned long long)t.coins);
        } else if (!strcmp(line, "notice_next")) {
            reply("notice %d", hos_ach_notice_next());
        } else if (!strcmp(line, "notices")) {
            reply("notices %d", hos_ach_notices(atoi(arg)));
        } else if (!strcmp(line, "ui_item")) {
            HosAchItem it; memset(&it, 0, sizeof it); it.index = atoi(arg);
            int r = wonder_ach_ui(HOS_ACH_UI_ITEM, &it, sizeof it);
            reply("ui_item %d %d %lld %u %u", r, it.how, (long long)it.when, (unsigned)it.have, (unsigned)it.want);
        } else if (!strcmp(line, "ui_totals")) {
            HosAchTotals t; memset(&t, 0, sizeof t);
            int r = wonder_ach_ui(HOS_ACH_UI_TOTALS, &t, sizeof t);
            reply("ui_totals %d %d %d %d %d %d %llu", r, t.unlocked, t.count, t.points, t.points_all, t.percent,
                  (unsigned long long)t.coins);
        } else if (!strcmp(line, "ui_notice_next")) {
            reply("ui_notice %d", wonder_ach_ui(HOS_ACH_UI_NOTICE_NEXT, NULL, 0));
        } else if (!strcmp(line, "ui_notices")) {
            int v = atoi(arg);
            int r = wonder_ach_ui(HOS_ACH_UI_NOTICES, &v, sizeof v);
            reply("ui_notices %d %d", r, v);
        } else if (!strcmp(line, "sleep")) {
            pause_ms(atoi(arg)); reply("ok");
        } else if (!strcmp(line, "stress")) {
            int nt = 0, it = 0; sscanf(arg, "%d %d", &nt, &it);
            if (nt > 16) nt = 16;
            Job jobs[16];
#ifdef _WIN32
            HANDLE th[16];
            for (int i = 0; i < nt; i++) { jobs[i].id = i; jobs[i].iters = it; th[i] = CreateThread(NULL, 0, stress_main, &jobs[i], 0, NULL); }
            for (int i = 0; i < nt; i++) WaitForSingleObject(th[i], INFINITE);
            for (int i = 0; i < nt; i++) CloseHandle(th[i]);
#else
            pthread_t th[16];
            for (int i = 0; i < nt; i++) { jobs[i].id = i; jobs[i].iters = it; pthread_create(&th[i], NULL, stress_main, &jobs[i]); }
            for (int i = 0; i < nt; i++) pthread_join(th[i], NULL);
#endif
            reply("stress ok");
        } else if (!strcmp(line, "churn")) {
            const char *dir = getenv("ACH_DIR");
            int n = atoi(arg), fail = 0;
            for (int i = 0; i < n; i++) {
                if (!hos_ach_start(dir ? dir : ".", "churn")) { fail++; break; }
                hos_ach_stop();
            }
            reply("churn %d", fail);
        } else if (!strcmp(line, "connect")) {
#ifdef ACH_STUB
            __atomic_store_n(&stub_connected, atoi(arg), __ATOMIC_RELAXED);
            reply("ok");
#else
            reply("no");
#endif
        } else if (!strcmp(line, "quiet")) {
#ifdef ACH_STUB
            __atomic_store_n(&stub_quiet, atoi(arg), __ATOMIC_RELAXED);
            reply("ok");
#else
            reply("no");
#endif
        } else if (!strcmp(line, "quit")) {
            break;
        } else {
            reply("unknown %s", line);
        }
    }
    return 0;
}
"""

STUB_H = r"""
#pragma once
#include <stdint.h>
typedef uint32_t (*rl_ach_read_fn)(uint32_t, uint8_t*, uint32_t, void*);
void rl_ach_set_info(const char*, const char*);
int rl_ach_init(const char*, rl_ach_read_fn, void*);
void rl_ach_frame(void);
void rl_ach_event(const char*);
void rl_ach_event_earlier(const char*);
void rl_ach_save_loaded(void);
void rl_ach_casual(const char*);
int rl_ach_quiet_toasts(void);
int rl_ach_connected(void);
void rl_ach_shutdown(void);
"""


def fail(what):
    raise SystemExit("FAIL: " + what)


def check(ok, what):
    if not ok:
        fail(what)


def parse_list():
    text = (ROOT / "host/wonder_achievement_list.h").read_text(encoding="utf-8")
    cats = re.findall(r'^ACH_CAT\((\w+),\s*"([^"]*)",\s*"([^"]*)"\)', text, re.M)
    rows = []
    pat = re.compile(r'^ACH\((\d+),\s*"([^"]*)",\s*"([^"]*)",\s*"([^"]*)",\s*(\w+),\s*(\d+),\s*(\w+),\s*(\d+),\s*(\d+),\s*(\d+),\s*"([^"]*)"\)')
    for line in text.splitlines():
        if line.startswith("ACH("):
            m = pat.match(line)
            check(m, "unparsed ACH line: " + line)
            r = m.groups()
            rows.append(dict(id=int(r[0]), event=r[1], title=r[2], desc=r[3], cat=r[4], points=int(r[5]),
                             kind=r[6], bonus=int(r[7]), secret=int(r[8]), target=int(r[9]), icon=r[10]))
    return cats, rows


def sanity():
    cats, rows = parse_list()
    check(cats, "no categories")
    check(40 <= len(rows) <= 50, "40-50 entries: %d" % len(rows))
    check(sorted(r["id"] for r in rows) == list(range(1, len(rows) + 1)), "ids 1..N")
    check(len({r["event"] for r in rows}) == len(rows), "events unique")
    for r in rows:
        check(re.fullmatch(r"[a-z0-9_]+", r["event"]), "event name " + r["event"])
        check(r["points"] in (5, 10, 25, 50), "points " + str(r["points"]))
        check(r["kind"] in ("PROGRESSION", "WIN", "NONE"), "type " + r["kind"])
        check(r["target"] >= 1, "target " + r["event"])
        check(len(r["title"]) <= 40, "title length " + r["title"])
        check(len(r["desc"]) <= 130, "description length " + r["event"])
        check(r["cat"] in [c[0] for c in cats], "category " + r["cat"])
    check(sum(1 for r in rows if r["kind"] == "WIN") == 1, "one WIN")
    coins = [r["target"] for r in rows if r["cat"] == "COINS"]
    check(sorted(coins) == [100, 1000, 10000, 100000], "coin targets " + repr(coins))
    return rows


def build_stub(cc, tmp, asan):
    stub = tmp / "stub"
    stub.mkdir()
    (stub / "rl_achievements.h").write_text(STUB_H, encoding="ascii")
    (tmp / "driver.c").write_text(DRIVER, encoding="utf-8")
    exe = tmp / ("driver-stub" + (".exe" if WINDOWS else ""))
    env = dict(os.environ)
    env["PATH"] = str(Path(cc).parent) + os.pathsep + env.get("PATH", "")
    flags = [cc, "-std=gnu11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-DACH_STUB",
             "-I", str(ROOT / "host"), "-I", str(stub)]
    exe_flags = []
    if asan:
        flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        exe_flags += ["-fsanitize=address,undefined"]
    if WINDOWS:
        flags += ["-D_CRT_SECURE_NO_WARNINGS"]
        sources = [str(tmp / "driver.c"), str(ROOT / "host/wonder_achievements.c")]
        link = exe_flags
    else:
        obj = tmp / "win32_posix.o"
        subprocess.run([cc, "-std=gnu11", "-O1", "-w", "-I", str(ROOT / "host/posix"), "-c",
                        str(ROOT / "host/posix/win32_posix.c"), "-o", str(obj)], check=True, env=env)
        flags = [f if f != str(ROOT / "host") else str(ROOT / "host") for f in flags]
        sources = [str(tmp / "driver.c"), str(ROOT / "host/wonder_achievements.c"), str(obj)]
        link = exe_flags + ["-lpthread", "-ldl"]
        flags += ["-I", str(ROOT / "host/posix")]
    subprocess.run(flags + sources + ["-o", str(exe)] + link, check=True, env=env)
    return exe


def make_env(dirpath, logpath=None, extra=None):
    env = {k: v for k, v in os.environ.items() if k not in ("RL_SESSION", "RL_ACH_TEST", "RL_ACH_TEST_LOG", "ACH_STUB_LOG")}
    env["ACH_DIR"] = str(dirpath)
    env["ACH_VERSION"] = "1.2.3-test"
    if logpath is not None:
        env["ACH_STUB_LOG"] = str(logpath)
    if extra:
        env.update(extra)
    return env


class Driver:
    def __init__(self, exe, env):
        self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding="utf-8", env=env, bufsize=1)
        self.closed = False
        self.err_lines = []
        self.err_reader = threading.Thread(target=self._read_err, daemon=True)
        self.err_reader.start()

    def _read_err(self):
        try:
            for line in self.p.stderr:
                self.err_lines.append(line)
        except Exception:
            pass

    def cmd(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        r = self.p.stdout.readline()
        if not r:
            self.err_reader.join(0.5)
            raise RuntimeError("driver ended on %r: %s" % (line, "".join(self.err_lines)))
        return r.rstrip("\r\n")

    def close(self):
        if self.closed:
            return "", "".join(self.err_lines)
        self.closed = True
        try:
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
        except Exception:
            pass
        try:
            out = self.p.stdout.read()
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            out = ""
            self.p.wait()
        self.err_reader.join(1)
        return out, "".join(self.err_lines)

    def kill(self):
        if self.closed:
            return
        self.closed = True
        self.p.kill()
        self.p.wait()
        self.err_reader.join(1)


def stub_lines(path):
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def wait_for(fn, timeout=4.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = fn()
        except OSError:
            v = None
        if v:
            return v
        time.sleep(0.01)
    fail("timed out waiting for " + what)


def parse_file(path):
    data = Path(path).read_bytes()
    check(data.endswith(b"\n"), "file ends with LF")
    lines = data[:-1].split(b"\n")
    check(lines[0] == HDR, "file header: %r" % lines[0])
    check(lines[-1].startswith(b"end "), "file end line: %r" % lines[-1])
    end_start = len(data) - len(lines[-1]) - 1
    crc = zlib.crc32(data[:end_start]) & 0xffffffff
    try:
        want = int(lines[-1][4:].decode("ascii"), 16)
    except Exception:
        fail("bad end hex: %r" % lines[-1])
    check(crc == want, "file crc %08x != %08x" % (crc, want))
    out = {"coins": 0, "notices": 1, "unlocks": {}, "progress": {}, "extras": [], "lines": lines}
    for raw in lines[1:-1]:
        s = raw.decode("utf-8")
        t = s.split(" ")
        if t[0] == "coins":
            out["coins"] = int(t[1])
        elif t[0] == "notices":
            out["notices"] = int(t[1])
        elif t[0] == "unlock":
            out["unlocks"][t[1]] = (t[2], int(t[3]))
        elif t[0] == "progress":
            out["progress"][t[1]] = int(t[2])
        else:
            out["extras"].append(s)
    return data, out


def make_file(lines):
    body = (HDR.decode() + "\n" + "\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    crc = zlib.crc32(body) & 0xffffffff
    return body + ("end %08x\n" % crc).encode("ascii")


def total_totals(rows):
    nonbonus = [r for r in rows if not r["bonus"]]
    return len(nonbonus), sum(r["points"] for r in nonbonus), sum(r["points"] for r in rows)


def test_coins_restart_profiles(exe, tmp):
    rows = parse_list()[1]
    idx = {r["event"]: i for i, r in enumerate(rows)}
    p1 = tmp / "profiles" / "wonder-ä profile"
    p2 = tmp / "profiles" / "second-é"
    p1.mkdir(parents=True)
    p2.mkdir(parents=True)
    log1 = tmp / "coins.log"
    d = Driver(exe, make_env(p1, log1))
    try:
        check(d.cmd("start") == "start 1", "start p1")
        check(d.cmd("totals") == "totals 0 48 0 %d 0 0" % sum(r["points"] for r in rows), "fresh totals")
        check(d.cmd("coins 0") == "ok", "zero coins")
        check(d.cmd("totals").endswith(" 0"), "zero ignored")
        d.cmd("coins 99")
        check(d.cmd("item %d" % idx["coins_100"]).split()[2] == "0", "99 locked")
        d.cmd("coins 1")
        check(d.cmd("item %d" % idx["coins_100"]).split()[2] == "1", "100 unlocks")
        d.cmd("coins 899")
        check(d.cmd("item %d" % idx["coins_1000"]).split()[2] == "0", "999 locked")
        d.cmd("coins 1")
        check(d.cmd("item %d" % idx["coins_1000"]).split()[2] == "1", "1000 unlocks")
        d.cmd("coins 8999")
        check(d.cmd("item %d" % idx["coins_10000"]).split()[2] == "0", "9999 locked")
        d.cmd("coins 1")
        check(d.cmd("item %d" % idx["coins_10000"]).split()[2] == "1", "10000 unlocks")
        d.cmd("coins 89999")
        check(d.cmd("item %d" % idx["coins_100000"]).split()[2] == "0", "99999 locked")
        d.cmd("coins 1")
        check(d.cmd("item %d" % idx["coins_100000"]).split()[2] == "1", "100000 unlocks")
        notices = [int(d.cmd("notice_next").split()[1]) for _ in range(5)]
        check(notices == [idx["coins_100"], idx["coins_1000"], idx["coins_10000"], idx["coins_100000"], -1],
              "coin notices in order: %r" % (notices,))
        # a single jump over several thresholds unlocks each
        d.cmd("stop")
        d.close()
    finally:
        d.close()
    data1, f1 = parse_file(p1 / "achievements.txt")
    check(f1["coins"] == 100000, "saved coins")
    check(len(f1["unlocks"]) == 4 and all(v[0] == "live" for v in f1["unlocks"].values()), "coin locks live")
    check(f1["progress"].get("coins_100") == 100 and f1["progress"].get("coins_100000") == 100000, "coin progress")
    # restart: totals stay, startup replays earlier, no notices
    log1.unlink()
    d = Driver(exe, make_env(p1, log1))
    try:
        check(d.cmd("start") == "start 1", "restart p1")
        t = d.cmd("totals").split()
        check(t[1] == "4" and t[6] == "100000", "restart totals: %r" % t)
        check(d.cmd("notice_next") == "notice -1", "no notice from replay")
        wait_for(lambda: sum(1 for l in stub_lines(log1) if l.startswith("EARLIER ")) == 4, what="4 earlier replays")
        events = [l.split(" ")[1] for l in stub_lines(log1) if l.startswith("EARLIER ")]
        check(set(events) == {"coins_100", "coins_1000", "coins_10000", "coins_100000"}, "replayed events")
        d.cmd("stop")
    finally:
        d.close()
    # jump over several: fresh profile starts at 99950, +100 -> 10000 and 100000 both
    p3 = tmp / "profiles" / "jump"
    p3.mkdir(parents=True)
    d = Driver(exe, make_env(p3))
    try:
        check(d.cmd("start") == "start 1", "start jump")
        d.cmd("coins 99950")
        check(d.cmd("item %d" % idx["coins_10000"]).split()[2] == "1", "10000 live")
        check(d.cmd("item %d" % idx["coins_100000"]).split()[2] == "0", "100000 not yet")
        got = [int(d.cmd("notice_next").split()[1]) for _ in range(3)]
        check(got == [idx["coins_100"], idx["coins_1000"], idx["coins_10000"]], "jump notices %r" % got)
        d.cmd("coins 50")
        check(d.cmd("item %d" % idx["coins_100000"]).split()[2] == "1", "jump unlocks 100000")
        check(int(d.cmd("notice_next").split()[1]) == idx["coins_100000"], "second jump notice")
        d.cmd("stop")
    finally:
        d.close()
    # second profile does not mix
    d = Driver(exe, make_env(p2))
    try:
        check(d.cmd("start") == "start 1", "start p2")
        check(d.cmd("totals") == "totals 0 48 0 %d 0 0" % sum(r["points"] for r in rows), "p2 empty")
        d.cmd("coins 5")
        check(d.cmd("totals").endswith(" 5"), "p2 coins")
        d.cmd("stop")
    finally:
        d.close()
    _, f2 = parse_file(p2 / "achievements.txt")
    check(f2["coins"] == 5 and not f2["unlocks"], "profiles separate")
    check(parse_file(p1 / "achievements.txt")[0] == data1, "p1 untouched")


def test_unlocks_state(exe, tmp, rows):
    idx = {r["event"]: i for i, r in enumerate(rows)}
    a, b = idx["story_first_course"], idx["seeds_30"]
    p = tmp / "profiles" / "unlock"
    p.mkdir(parents=True)
    log = tmp / "unlock.log"
    d = Driver(exe, make_env(p, log))
    try:
        check(d.cmd("start") == "start 1", "start")
        check(d.cmd("unlock %d" % a) == "ok", "unlock")
        wait_for(lambda: any(l == "EVENT " + rows[a]["event"] for l in stub_lines(log)), what="live event")
        t1 = d.cmd("item %d" % a).split()
        check(t1[1] == "1" and t1[2] == "1", "live item: %r" % t1)
        when1 = int(t1[3])
        check(when1 > 0 and t1[4] == "1" and t1[5] == "1", "time/have/want")
        check(d.cmd("notice_next") == "notice %d" % a, "first notice")
        wait_for(lambda: (p / "achievements.txt").exists(), what="file")
        before = (p / "achievements.txt").read_bytes()
        wait_for(lambda: parse_file(p / "achievements.txt")[1]["unlocks"].get(rows[a]["event"], (None,))[0] == "live", what="file live")
        before = (p / "achievements.txt").read_bytes()
        time.sleep(0.05)
        check(d.cmd("unlock %d" % a) == "ok", "duplicate unlock")
        check(d.cmd("notice_next") == "notice -1", "no second notice")
        time.sleep(0.05)
        t2 = d.cmd("item %d" % a).split()
        check(t2[3] == str(when1), "time unchanged")
        check((p / "achievements.txt").read_bytes() == before, "no second write")
        events = [l for l in stub_lines(log) if l == "EVENT " + rows[a]["event"]]
        check(len(events) == 1, "one live event only")
        # BEFORE: no notice, then LIVE upgrades without a second notice, first time kept
        log.write_text("", encoding="utf-8")
        check(d.cmd("save_loaded") == "ok", "save_loaded")
        check(d.cmd("progress_before %d 30" % b) == "ok", "progress_before")
        check(d.cmd("unlock_before %d" % idx["story_world_1"]) == "ok", "unlock_before")
        check(d.cmd("notice_next") == "notice -1", "BEFORE does not notice")
        bi = d.cmd("item %d" % b).split()
        check(bi[2] == "2" and bi[4] == "30", "BEFORE item: %r" % bi)
        wait_for(lambda: sum(1 for l in stub_lines(log) if l.startswith("EARLIER ")) == 2, what="earlier events")
        lines = stub_lines(log)
        check(lines.index("SAVE") < lines.index("EARLIER " + rows[b]["event"]), "save_loaded before earlier")
        wait_for(lambda: parse_file(p / "achievements.txt")[1]["unlocks"].get(rows[b]["event"], (None,))[0] == "before",
                 what="file before")
        _data, fb = parse_file(p / "achievements.txt")
        bw = fb["unlocks"][rows[idx["story_world_1"]]["event"]][1]
        # the game saves: all the save holds is told again, which earns nothing that was there before
        check(d.cmd("progress %d 31" % b) == "ok", "a commit after before")
        check(d.cmd("item %d" % b).split()[2] == "2", "a commit leaves BEFORE")
        log.write_text("", encoding="utf-8")
        check(d.cmd("unlock %d" % idx["story_world_1"]) == "ok", "live over before")
        wait_for(lambda: "EVENT " + rows[idx["story_world_1"]]["event"] in stub_lines(log), what="live event over before")
        check(d.cmd("notice_next") == "notice -1", "live over BEFORE no notice")
        li = d.cmd("item %d" % idx["story_world_1"]).split()
        check(li[2] == "1" and li[3] == str(bw), "live over BEFORE keeps time: %r" % li)
        # BEFORE never overwrites LIVE
        check(d.cmd("unlock_before %d" % a) == "ok", "before over live")
        check(d.cmd("progress_before %d 1" % a) == "ok", "progress before over live")
        check(d.cmd("item %d" % a).split()[2] == "1", "still live")
        # progress clamps and keeps the highest; streak can go down
        sd = idx["seeds_120"]
        check(d.cmd("progress %d 5" % sd) == "ok", "progress 5")
        check(d.cmd("progress %d 3" % sd) == "ok", "progress 3")
        check(d.cmd("item %d" % sd).split()[4] == "5", "highest progress kept")
        check(d.cmd("streak %d 4" % sd) == "ok", "streak 4")
        check(d.cmd("streak %d 2" % sd) == "ok", "streak down")
        si = d.cmd("item %d" % sd).split()
        check(si[4] == "2" and si[2] == "0", "streak goes down, still locked")
        # target 1 progress 0/1
        c = idx["story_world_2"]
        check(d.cmd("progress %d 0" % c) == "ok", "target1 progress 0")
        check(d.cmd("item %d" % c).split()[4] == "0", "target1 0")
        check(d.cmd("progress %d 99" % c) == "ok", "target1 progress 99")
        ci = d.cmd("item %d" % c).split()
        check(ci[2] == "1" and ci[4] == "1" and ci[5] == "1", "target1 1: %r" % ci)
        d.cmd("stop")
    finally:
        d.close()
    data, f = parse_file(p / "achievements.txt")
    check(f["unlocks"][rows[a]["event"]][0] == "live", "saved live")
    check(f["unlocks"][rows[idx["story_world_1"]]["event"]][0] == "live", "saved upgraded live")
    check(f["unlocks"][rows[b]["event"]][0] == "before", "saved before")
    check(f["progress"][rows[idx["seeds_120"]]["event"]] == 2, "saved streak down")
    check(f["progress"][rows[c]["event"]] == 1, "saved target1 1")
    # casual stored then upgraded live next run, no notice on upgrade
    pc = tmp / "profiles" / "casual_upgrade"
    pc.mkdir(parents=True)
    logc = tmp / "casual_up.log"
    d = Driver(exe, make_env(pc, logc))
    try:
        d.cmd("start")
        d.cmd("casual cheats")
        d.cmd("unlock %d" % a)
        wait_for(lambda: "EVENT " + rows[a]["event"] in stub_lines(logc), what="casual unlock event")
        check(d.cmd("item %d" % a).split()[2] == "3", "casual item")
        check(d.cmd("notice_next") == "notice %d" % a, "casual notice")
        d.cmd("progress %d 30" % b)
        check(d.cmd("item %d" % b).split()[2] == "3", "casual count")
        check(d.cmd("notice_next") == "notice %d" % b, "casual count's notice")
        d.cmd("coins 100")
        check(d.cmd("item %d" % idx["coins_100"]).split()[2] == "3", "casual coins")
        check(d.cmd("notice_next") == "notice %d" % idx["coins_100"], "casual coins' notice")
        wait_for(lambda: parse_file(pc / "achievements.txt")[1]["unlocks"].get(rows[a]["event"], (None,))[0] == "casual",
                 what="casual file")
        cw = parse_file(pc / "achievements.txt")[1]["unlocks"][rows[a]["event"]][1]
        d.cmd("stop")
    finally:
        d.close()
    logc.write_text("", encoding="utf-8")
    d = Driver(exe, make_env(pc, logc))
    try:
        d.cmd("start")
        check(d.cmd("item %d" % a).split()[2] == "3", "loaded casual")
        check(d.cmd("notice_next") == "notice -1", "no notice replay")
        # (without the cheat: the save's next commit and the next coin make none of it live)
        d.cmd("progress %d 30" % b)
        d.cmd("coins 1")
        check(d.cmd("item %d" % b).split()[2] == "3", "a commit leaves CASUAL")
        check(d.cmd("item %d" % idx["coins_100"]).split()[2] == "3", "a coin leaves CASUAL")
        d.cmd("unlock %d" % a)
        wait_for(lambda: "EVENT " + rows[a]["event"] in stub_lines(logc), what="live upgrade event")
        check(d.cmd("notice_next") == "notice -1", "no notice on CASUAL->LIVE")
        ui = d.cmd("item %d" % a).split()
        check(ui[2] == "1" and ui[3] == str(cw), "CASUAL->LIVE keeps time: %r" % ui)
        d.cmd("stop")
    finally:
        d.close()
    check(parse_file(pc / "achievements.txt")[1]["unlocks"][rows[a]["event"]][0] == "live", "casual upgraded saved")


def test_casual_ordering(exe, tmp, rows):
    p = tmp / "profiles" / "order"
    p.mkdir(parents=True)
    log = tmp / "order.log"
    d = Driver(exe, make_env(p, log))
    try:
        d.cmd("start")
        wait_for(lambda: "INIT " in log.read_text(encoding="utf-8") if log.exists() else False, what="init")
        log.write_text("", encoding="utf-8")
        a, b = 0, 1
        d.cmd("unlock %d" % a)
        d.cmd("casual mods")
        wait_for(lambda: "CASUAL mods" in stub_lines(log) and ("EVENT " + rows[a]["event"]) in stub_lines(log), what="a then casual")
        lines = stub_lines(log)
        check(lines.index("EVENT " + rows[a]["event"]) < lines.index("CASUAL mods"), "live before casual: %r" % lines)
        d.cmd("casual mods")  # duplicate told once
        d.cmd("casual cheats")
        d.cmd("unlock %d" % b)
        wait_for(lambda: ("CASUAL cheats" in stub_lines(log)) and ("EVENT " + rows[b]["event"]) in stub_lines(log), what="casual then b")
        time.sleep(0.05)
        lines = stub_lines(log)
        check(lines.count("CASUAL mods") == 1, "duplicate reason ignored")
        check(lines.index("CASUAL cheats") < lines.index("EVENT " + rows[b]["event"]), "casual before live after: %r" % lines)
        check(d.cmd("item %d" % b).split()[2] == "3", "unlock after casual is CASUAL")
        # reason limit and length limit
        for i in range(12):
            d.cmd("casual reason_%02d_%s" % (i, "x" * 100))
        wait_for(lambda: sum(1 for l in stub_lines(log) if l.startswith("CASUAL reason_")) >= 6, what="reasons")
        time.sleep(0.08)
        reasons = [l for l in stub_lines(log) if l.startswith("CASUAL ")]
        check(len(reasons) == 8, "at most 8 reasons total: %r" % len(reasons))
        check(all(len(l) - 7 <= 63 for l in reasons), "reasons bounded")
        d.cmd("stop")
    finally:
        d.close()
    # pre-start reasons are remembered and applied at start
    p2 = tmp / "profiles" / "precasual"
    p2.mkdir(parents=True)
    log2 = tmp / "precasual.log"
    d = Driver(exe, make_env(p2, log2))
    try:
        d.cmd("casual presave")
        check(d.cmd("start") == "start 1", "start after pre-casual")
        d.cmd("unlock %d" % a)
        wait_for(lambda: ("CASUAL presave" in stub_lines(log2)) and ("EVENT " + rows[a]["event"]) in stub_lines(log2),
                 what="pre-start reason applied")
        lines = stub_lines(log2)
        check(lines.index("CASUAL presave") < lines.index("EVENT " + rows[a]["event"]), "pre-casual order")
        check(d.cmd("item %d" % a).split()[2] == "3", "pre-casual unlock CASUAL")
        d.cmd("stop")
    finally:
        d.close()


def test_notes(exe, tmp):
    p = tmp / "profiles" / "notes"
    p.mkdir(parents=True)
    d = Driver(exe, make_env(p, tmp / "notes.log"))
    try:
        d.cmd("start")
        check(d.cmd("note_get streak").split() == ["note", "0"], "no note yet")
        d.cmd("note streak 1.3 2.4")
        d.cmd("note streak_two x")
        d.cmd("note streak 1.3 2.4 9.1")
        d.cmd("note Bad y")
        check(d.cmd("note_get streak") == "note 1 1.3 2.4 9.1", "note replaced")
        d.cmd("stop")
    finally:
        d.close()
    _, f = parse_file(p / "achievements.txt")
    check(sorted(f["extras"]) == ["note_streak 1.3 2.4 9.1", "note_streak_two x"], "notes saved: %r" % f["extras"])
    d = Driver(exe, make_env(p, tmp / "notes.log"))
    try:
        d.cmd("start")
        check(d.cmd("note_get streak") == "note 1 1.3 2.4 9.1", "note read again")
        d.cmd("stop")
    finally:
        d.close()


def test_notices_totals_ui(exe, tmp, rows):
    nonbonus, points_nonbonus, points_all = total_totals(rows)
    p = tmp / "profiles" / "notices"
    p.mkdir(parents=True)
    log = tmp / "notices.log"
    d = Driver(exe, make_env(p, log))
    try:
        check(d.cmd("notices -1") == "notices 1", "default notices on")
        check(d.cmd("start") == "start 1", "start")
        check(d.cmd("notices 0") == "notices 0", "notices off")
        d.cmd("unlock 0")
        check(d.cmd("notice_next") == "notice -1", "off drops notices")
        check(d.cmd("ui_notice_next") == "ui_notice -1", "ui notice")
        check(d.cmd("notices -1") == "notices 0", "off persisted in run")
        d.cmd("stop")
    finally:
        d.close()
    _, f = parse_file(p / "achievements.txt")
    check(f["notices"] == 0, "notices off saved")
    d = Driver(exe, make_env(p, log))
    try:
        d.cmd("start")
        check(d.cmd("notices -1") == "notices 0", "off reloaded")
        d.cmd("stop")
    finally:
        d.close()
    # quiet mirror drops notices, not shown later
    p2 = tmp / "profiles" / "quiet"
    p2.mkdir(parents=True)
    log2 = tmp / "quiet.log"
    d = Driver(exe, make_env(p2, log2))
    try:
        d.cmd("start")
        d.cmd("quiet 1")
        d.cmd("sleep 80")  # let a frame mirror quiet
        d.cmd("unlock 0")
        check(d.cmd("notice_next") == "notice -1", "quiet returns -1")
        d.cmd("quiet 0")
        d.cmd("sleep 80")
        check(d.cmd("notice_next") == "notice -1", "quiet-skipped notice dropped")
        d.cmd("unlock 1")
        check(d.cmd("notice_next") == "notice 1", "later notice works")
        d.cmd("notices 0")
        d.cmd("unlock 2")
        check(d.cmd("notice_next") == "notice -1", "turning off drops pending")
        check(d.cmd("notices 1") == "notices 1", "turn on again")
        d.cmd("unlock 3")
        check(d.cmd("notice_next") == "notice 3", "notice after on")
        # UI totals/item and totals formula on this profile
        t = d.cmd("ui_totals").split()
        check(t[0] == "ui_totals" and t[1] == "1" and t[2] == "4" and t[3] == "48", "ui totals: %r" % t)
        check(t[4] == "35" and t[5] == str(points_all) and t[6] == str(100 * 4 // nonbonus), "ui totals points/percent: %r" % t)
        u = d.cmd("ui_item 0").split()
        check(u[1] == "1" and u[2] == "1", "ui item: %r" % u)
        check(d.cmd("ui_notices -1") == "ui_notices 1 1", "ui notices")
        check(d.cmd("ui_notices 0") == "ui_notices 0 0", "ui notices off")
        check(d.cmd("ui_notices 1") == "ui_notices 1 1", "ui notices on")
        d.cmd("stop")
    finally:
        d.close()
    # all achievements: percent 100 only with all non-bonus; bonus points separate
    p3 = tmp / "profiles" / "totals"
    p3.mkdir(parents=True)
    d = Driver(exe, make_env(p3))
    try:
        d.cmd("start")
        for i, r in enumerate(rows):
            if not r["bonus"]:
                d.cmd("unlock %d" % i)
        t = d.cmd("totals").split()
        check(t[1] == str(nonbonus) and t[2] == "48" and t[3] == str(points_nonbonus), "all nonbonus: %r" % t)
        check(t[4] == str(points_all) and t[5] == "100", "percent 100 without the bonus ones: %r" % t)
        bonus_idx = next(i for i, r in enumerate(rows) if r["bonus"])
        d.cmd("unlock %d" % bonus_idx)
        t2 = d.cmd("totals").split()
        check(t2[1] == str(nonbonus + 1) and t2[5] == "100", "bonus unlocked counts, percent stays 100")
        check(t2[3] == str(points_nonbonus + rows[bonus_idx]["points"]) and t2[4] == str(points_all), "a bonus one's points count")
        for i, r in enumerate(rows):
            d.cmd("unlock %d" % i)
        t3 = d.cmd("totals").split()
        check(t3[1] == "48" and t3[2] == "48" and t3[5] == "100" and t3[3] == t3[4] == str(points_all), "all: %r" % t3)
        d.cmd("stop")
    finally:
        d.close()


def test_file_robustness(exe, tmp, rows):
    idx = {r["event"]: i for i, r in enumerate(rows)}
    # backup only at first write of a run
    p = tmp / "profiles" / "backup"
    p.mkdir(parents=True)
    main = p / "achievements.txt"
    bak = p / "achievements.bak"
    d = Driver(exe, make_env(p, tmp / "backup.log"))
    try:
        d.cmd("start")
        d.cmd("coins 50")
        d.cmd("unlock 0")
        d.cmd("stop")
        d.close()
        run1 = main.read_bytes()
        d = Driver(exe, make_env(p, tmp / "backup.log"))
        d.cmd("start")
        d.cmd("coins 10")
        d.cmd("stop")
        d.close()
        run2 = main.read_bytes()
        check(bak.read_bytes() == run1, "bak is previous run file")
        d = Driver(exe, make_env(p, tmp / "backup.log"))
        d.cmd("start")
        d.cmd("coins 10")
        d.cmd("coins 10")
        d.cmd("stop")
        d.close()
        run3 = main.read_bytes()
        check(run3 != run2 and bak.read_bytes() == run2, "bak is run2, not replaced again within run")
        d = Driver(exe, make_env(p, tmp / "backup.log"))
        try:
            d.cmd("start")
            d.cmd("coins 1")
            d.cmd("stop")
            d.close()
        finally:
            d.close()
        check(bak.read_bytes() == run3, "bak is previous good run")
    finally:
        d.close()

    # unknown lines kept and damaged salvage
    pu = tmp / "profiles" / "unknown"
    pu.mkdir(parents=True)
    mainu = pu / "achievements.txt"
    raw = make_file([
        "coins 500",
        "unlock story_first_course live 1700000000",
        "progress seeds_30 7",
        "unlock future_event live 1700000001",
        "progress future_event 5",
        "badge 42 unlocked",
        "future kind 1 2 3 4 5 6 7 8",
    ])
    mainu.write_bytes(raw)
    d = Driver(exe, make_env(pu))
    try:
        d.cmd("start")
        check(d.cmd("totals").split()[6] == "500", "unknown file coins")
        check(d.cmd("item 0").split()[2] == "1", "unknown file unlock")
        d.cmd("coins 1")
        d.cmd("stop")
    finally:
        d.close()
    datau, fu = parse_file(mainu)
    for keep in ("unlock future_event live 1700000001", "progress future_event 5", "badge 42 unlocked",
                 "future kind 1 2 3 4 5 6 7 8"):
        check(keep.encode() in datau, "unknown kept: " + keep)
    check(fu["coins"] == 501 and fu["unlocks"]["story_first_course"][0] == "live", "known merged")

    # damaged main with good .bak: loads .bak, keeps damaged copy
    pb = tmp / "profiles" / "damagedbak"
    pb.mkdir(parents=True)
    mainb, bakb, dmgb = pb / "achievements.txt", pb / "achievements.bak", pb / "achievements.damaged.txt"
    baseline = make_file(["coins 77", "unlock story_world_1 before 1600000000", "progress seeds_30 9"])
    bakb.write_bytes(baseline)
    bad = make_file(["coins 999", "unlock story_first_course live 1700000000"])
    bad = bad[:-8] + b"deadbeef\n"  # wrong crc, same length
    mainb.write_bytes(bad)
    d = Driver(exe, make_env(pb))
    try:
        d.cmd("start")
        check(d.cmd("totals").split()[6] == "77", "loaded bak coins")
        check(d.cmd("item %d" % idx["story_world_1"]).split()[2] == "2", "loaded bak unlock")
        check(d.cmd("item 0").split()[2] == "0", "did not use damaged main")
        d.cmd("coins 1")
        d.cmd("stop")
    finally:
        d.close()
    check(dmgb.read_bytes() == bad, "damaged file kept as achievements.damaged.txt")
    _, fb = parse_file(mainb)
    check(fb["coins"] == 78 and fb["unlocks"]["story_world_1"][0] == "before", "repaired main from bak")

    # corpse at every truncation length, good .bak: no crash, bak state not lost
    pt = tmp / "profiles" / "trunc"
    pt.mkdir(parents=True)
    sample = make_file(["coins 123", "unlock story_first_course live 1700000000", "progress seeds_30 12"])
    base = make_file(["coins 77", "unlock story_world_1 before 1600000000", "progress seeds_30 9", "xkind 1 2"])
    (pt / "achievements.bak").write_bytes(base)
    d = Driver(exe, make_env(pt))
    try:
        for L in range(len(sample)):
            (pt / "achievements.txt").write_bytes(sample[:L])
            check(d.cmd("start") == "start 1", "trunc start %d" % L)
            check(d.cmd("totals").split()[6] == "77", "trunc bak coins %d" % L)
            check(d.cmd("item %d" % idx["story_world_1"]).split()[2] == "2", "trunc bak unlock %d" % L)
            d.cmd("stop")
        # full sample is whole: main wins over bak
        (pt / "achievements.txt").write_bytes(sample)
        d.cmd("start")
        check(d.cmd("totals").split()[6] == "123", "whole main wins")
        d.cmd("stop")
    finally:
        d.close()

    # no .bak: damaged file salvages each valid line and damages are kept
    ps = tmp / "profiles" / "salvage"
    ps.mkdir(parents=True)
    mains = ps / "achievements.txt"
    mixed = (b"wondershot-achievements 1\ncoins 500\nunlock story_first_course live 1700000000\n"
             b"progress seeds_30 7\nfuture kind 1 2 3 4 5 6 7 8\nBROKEN\n\x00\xff\xfe\n"
             b"unlock future_event live 1700000001\nend deadbeef\n")
    mains.write_bytes(mixed)
    d = Driver(exe, make_env(ps))
    try:
        d.cmd("start")
        check(d.cmd("totals").split()[6] == "500", "salvaged coins")
        check(d.cmd("item 0").split()[2] == "1", "salvaged unlock")
        check(d.cmd("progress %d 1" % idx["story_world_1"]) == "ok", "change")
        d.cmd("stop")
    finally:
        d.close()
    check((ps / "achievements.damaged.txt").read_bytes() == mixed, "salvage damaged copy")
    datas, fs = parse_file(mains)
    check(fs["coins"] == 500 and b"future kind 1 2 3 4 5 6 7 8" in datas and
          b"unlock future_event live 1700000001" in datas, "salvaged extras written back")
    # garbage/truncated with no bak does not crash and still loads what is whole
    for L in range(len(sample)):
        mains.write_bytes(sample[:L])
        if (ps / "achievements.bak").exists():
            (ps / "achievements.bak").unlink()
        d = Driver(exe, make_env(ps))
        try:
            check(d.cmd("start") == "start 1", "no-bak trunc start %d" % L)
            d.cmd("stop")
        finally:
            d.close()


def test_unreadable(exe, tmp, rows):
    p = tmp / "profiles" / "locked"
    p.mkdir(parents=True)
    main = p / "achievements.txt"
    original = make_file(["coins 12", "unlock story_first_course live 1700000000"])
    main.write_bytes(original)
    if WINDOWS:
        GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
        OPEN_EXISTING = 3
        INVALID = ctypes.c_void_p(-1).value
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                  ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.CreateFileW(str(main), GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None)
        check(h not in (None, INVALID), "exclusive open for test")
        try:
            t0 = time.time()
            d = Driver(exe, make_env(p))
            try:
                check(d.cmd("start") == "start 1", "starts read-only")
                elapsed = time.time() - t0
                check(elapsed >= 0.12, "retried sharing violation: %.3fs" % elapsed)
                d.cmd("coins 1000")
                d.cmd("stop")
                _out, err = d.close()
            finally:
                d.close()
            check("cannot be opened" in err and "not save" in err, "logged unreadable: " + err)
        finally:
            k.CloseHandle(h)
    else:
        main.chmod(0)
        try:
            if os.geteuid() == 0:
                return  # root reads it anyway
            d = Driver(exe, make_env(p))
            try:
                check(d.cmd("start") == "start 1", "starts read-only")
                d.cmd("coins 1000")
                d.cmd("stop")
                _out, err = d.close()
            finally:
                d.close()
            check("cannot be opened" in err, "logged unreadable: " + err)
        finally:
            main.chmod(0o600)
    check(main.read_bytes() == original, "unreadable file is not overwritten")
    check(not (p / "achievements.bak").exists(), "no backup from read-only run")


def test_crash(exe, tmp, rows):
    for k in range(3):
        p = tmp / "profiles" / ("crash%d" % k)
        p.mkdir(parents=True)
        log = tmp / ("crash%d.log" % k)
        d = Driver(exe, make_env(p, log))
        try:
            d.cmd("start")
            wait_for(lambda: "INIT" in log.read_text(encoding="utf-8") if log.exists() else False, what="init")
            d.cmd("unlock %d" % k)
            wait_for(lambda: any(l.startswith("EVENT ") for l in stub_lines(log)), what="event before crash")
            d.kill()
        finally:
            d.kill()
        data, f = parse_file(p / "achievements.txt")
        check(rows[k]["event"] in f["unlocks"] and f["unlocks"][rows[k]["event"]][0] == "live",
              "crash file has unlock")
        check(not (p / "achievements.txt.hosnew").exists(), "no temp left after whole write")


def test_threads_and_churn(exe, tmp, rows):
    p = tmp / "profiles" / "threads"
    p.mkdir(parents=True)
    d = Driver(exe, make_env(p))
    try:
        d.cmd("start")
        check(d.cmd("stress 8 250") == "stress ok", "8 threads")
        t = d.cmd("totals").split()
        check(t[6] == "2000", "exact coin sum %r" % t)
        d.cmd("stop")
    finally:
        d.close()
    _, f = parse_file(p / "achievements.txt")
    check(f["coins"] == 2000, "file exact coins")
    check(len(f["unlocks"]) == 10, "8 unlocks + 2 coin thresholds: %d" % len(f["unlocks"]))

    # calls before start are ignored; casual remembered; stop safe before start
    p2 = tmp / "profiles" / "before"
    p2.mkdir(parents=True)
    d = Driver(exe, make_env(p2))
    try:
        check(d.cmd("unlock 0") == "ok", "unlock ignored before start")
        check(d.cmd("coins 100") == "ok", "coins ignored")
        check(d.cmd("stop") == "stop", "stop before start")
        check(d.cmd("notice_next") == "notice -1", "notice before start")
        check(d.cmd("item 0").split()[1] == "0", "item before start")
        check(d.cmd("totals") == "totals 0 0 0 0 0 0", "totals before start")
        d.cmd("casual prestart")
        check(d.cmd("start") == "start 1", "start")
        check(d.cmd("totals").split()[6] == "0", "pre-start coins not counted")
        d.cmd("unlock 0")
        check(d.cmd("item 0").split()[2] == "3", "pre-start casual applied")
        d.cmd("stop")
        d.cmd("stop")
        check(d.cmd("coins 50") == "ok", "coins ignored after stop")
        check(d.cmd("totals") == "totals 0 0 0 0 0 0", "totals after stop zero")
    finally:
        d.close()

    # thousands of start/stop do not hang or leak (no stub log)
    p3 = tmp / "profiles" / "churn"
    p3.mkdir(parents=True)
    env = make_env(p3)
    t0 = time.time()
    d = Driver(exe, env)
    try:
        check(d.cmd("churn 2000") == "churn 0", "2000 start/stop")
    finally:
        d.close()
    dt = time.time() - t0
    check(dt < 20, "churn took %.1fs" % dt)


# ---- optional: the real SDK (third_party/recomp-achievements) ----
def build_real(cc, tmp, asan):
    sdkroot = ROOT / "third_party/recomp-achievements"
    rs = sdkroot / "sdk"
    if not (rs / "src/rl_achievements.c").is_file():
        return None
    (tmp / "driver.c").write_text(DRIVER, encoding="utf-8")
    exe = tmp / ("driver-real" + (".exe" if WINDOWS else ""))
    srcs = [str(tmp / "driver.c"), str(ROOT / "host/wonder_achievements.c")] + \
           [str(p) for p in sorted(rs.rglob("*.c"))]
    flags = [cc, "-std=gnu11", "-O0", "-g", "-w", "-DRC_DISABLE_LUA",
             "-I", str(ROOT / "host"), "-I", str(rs / "include"), "-I", str(rs / "src"),
             "-I", str(rs / "third_party/rcheevos/include"), "-I", str(rs / "third_party/rcheevos/src"),
             "-I", str(rs / "third_party/cjson")]
    env = dict(os.environ)
    env["PATH"] = str(Path(cc).parent) + os.pathsep + env.get("PATH", "")
    link = []
    if asan:
        flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        link += ["-fsanitize=address,undefined"]
    if WINDOWS:
        flags += ["-D_CRT_SECURE_NO_WARNINGS"]
    else:
        obj = tmp / "win32_posix.o"
        if not obj.exists():
            subprocess.run([cc, "-std=gnu11", "-O1", "-w", "-I", str(ROOT / "host/posix"), "-c",
                            str(ROOT / "host/posix/win32_posix.c"), "-o", str(obj)], check=True, env=env)
        srcs.append(str(obj))
        flags += ["-I", str(ROOT / "host/posix")]
        link += ["-lpthread", "-ldl", "-lm"]
    subprocess.run(flags + srcs + ["-o", str(exe)] + link, check=True, env=env)
    return exe


def test_real_sdk_temode(exe, tmp, rows):
    if not exe:
        print("SKIP: third_party/recomp-achievements is not present (real SDK test mode)")
        return
    p = tmp / "profiles" / "realtest"
    p.mkdir(parents=True)
    lst = tmp / "real_list.json"
    ach = [{"id": r["id"], "title": r["title"], "description": r["desc"], "event": r["event"]} for r in rows]
    import json
    lst.write_text(json.dumps({"format": 1, "game": "wondershot", "source": "events", "achievements": ach}),
                   encoding="utf-8")
    log = tmp / "real_test.log"
    env = make_env(p, None, {"RL_ACH_TEST": str(lst), "RL_ACH_TEST_LOG": str(log)})
    d = Driver(exe, env)
    try:
        check(d.cmd("start") == "start 1", "real start")
        for i in range(len(rows)):
            d.cmd("unlock %d" % i)
        d.cmd("save_loaded")
        d.cmd("sleep 400")
        d.cmd("stop")
    finally:
        d.close()
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    for r in rows:
        check('from event "%s"' % r["event"] in text, "real SDK event " + r["event"])
    check("PROBLEM: event" not in text, "no unknown events in test log")
    check("Test Mode: game closed" in text, "real SDK shutdown")
    parse_file(p / "achievements.txt")


def test_real_sdk_reconnect(exe, tmp, rows):
    if not exe:
        print("SKIP: third_party/recomp-achievements is not present (real launcher reconnect)")
        return
    log, stop, session = start_fake_launcher()
    try:
        p = tmp / "profiles" / "realconn"
        p.mkdir(parents=True)
        env = make_env(p, None, {"RL_SESSION": session})
        d = Driver(exe, env)
        try:
            check(d.cmd("start") == "start 1", "real conn start")
            wait_for(lambda: any(m.get("t") == "hello" for m in log("conn0")), timeout=5, what="hello")
            d.cmd("unlock 0")
            wait_for(lambda: any(m.get("t") == "event" and m.get("name") == rows[0]["event"] and not m.get("earlier")
                                 for m in log("conn0")), timeout=5, what="live event conn0")
            stop("conn0")  # close the first connection
            d.cmd("sleep 200")
            d.cmd("unlock 1")  # live unlock while disconnected -> must arrive earlier after reconnect
            wait_for(lambda: any(m.get("t") == "event" and m.get("name") == rows[1]["event"] and m.get("earlier") is True
                                 for m in log("conn1")), timeout=8, what="offline event replayed earlier")
            check(not any(m.get("t") == "event" and m.get("name") == rows[1]["event"] and not m.get("earlier")
                          for m in log("conn1")), "offline unlock not claimed live on reconnect")
            d.cmd("unlock 2")
            wait_for(lambda: any(m.get("t") == "event" and m.get("name") == rows[2]["event"] and not m.get("earlier")
                                 for m in log("conn1")), timeout=5, what="live event conn1")
            d.cmd("stop")
        finally:
            d.close()
        _, f = parse_file(p / "achievements.txt")
        check(f["unlocks"][rows[1]["event"]][0] == "live", "offline live kept as live in file")
    finally:
        stop("all")


def start_fake_launcher():
    """A tiny launcher side: two connections, hello -> quiet, records every JSON line."""
    import json
    got = {"conn0": [], "conn1": []}
    state = {"close0": False, "all": False, "handle": None, "sock": None}
    if WINDOWS:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateNamedPipeW.restype = ctypes.c_void_p
        k.CreateNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                       ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        k.ConnectNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.PeekNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                               ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        INVALID = ctypes.c_void_p(-1).value
        name = "wondershot-ach-%d-%d" % (os.getpid(), int(time.time() * 1000) & 0xffff)
        full = "\\\\.\\pipe\\" + name
        session = name

        def serve_pipe():
            for idx in range(2):
                if state["all"]:
                    break
                label = "conn%d" % idx
                h = k.CreateNamedPipeW(full, 3, 0, 2, 4096, 4096, 0, None)
                if h in (None, INVALID):
                    break
                state["handle"] = h
                ok = k.ConnectNamedPipe(h, None)
                if not ok and ctypes.get_last_error() != 535:  # ERROR_PIPE_CONNECTED
                    k.CloseHandle(h)
                    continue
                buf = b""
                while not state["all"] and not (idx == 0 and state["close0"]):
                    avail = ctypes.c_uint32(0)
                    if not k.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None):
                        break
                    if avail.value == 0:
                        time.sleep(0.004)
                        continue
                    rbuf = ctypes.create_string_buffer(4096)
                    gotn = ctypes.c_uint32(0)
                    if not k.ReadFile(h, rbuf, 4096, ctypes.byref(gotn), None) or gotn.value == 0:
                        break
                    buf += rbuf.raw[:gotn.value]
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            m = json.loads(line.decode("utf-8"))
                        except Exception:
                            continue
                        got[label].append(m)
                        if m.get("t") == "hello":
                            msg = b'{"t":"quiet"}\n'
                            w = ctypes.c_uint32(0)
                            k.WriteFile(h, msg, len(msg), ctypes.byref(w), None)
                k.CloseHandle(h)
                state["handle"] = None
                if idx == 0 and not state["all"]:
                    time.sleep(1.0)  # the launcher is away for a moment
        t = threading.Thread(target=serve_pipe, daemon=True)
        t.start()

        def stop(which):
            if which == "conn0":
                state["close0"] = True
            elif which == "all":
                state["all"] = True
        return (lambda label: list(got[label])), stop, session
    import socket
    name = tempfile.mktemp(prefix="wonder-ach-", suffix=".sock")
    state["sock"] = None

    def listen_sock():
        try:
            os.unlink(name)
        except OSError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(name)
        s.listen(1)
        return s

    def serve_sock():
        for idx in range(2):
            if state["all"]:
                break
            s = listen_sock()
            try:
                c, _ = s.accept()
            except OSError:
                break
            finally:
                s.close()
            state["sock"] = c
            label = "conn%d" % idx
            f = c.makefile("rwb")
            try:
                while not state["all"] and not (idx == 0 and state["close0"]):
                    try:
                        raw = f.readline()
                    except OSError:
                        break
                    if not raw:
                        break
                    try:
                        m = json.loads(raw.decode("utf-8"))
                    except Exception:
                        continue
                    got[label].append(m)
                    if m.get("t") == "hello":
                        try:
                            f.write(b'{"t":"quiet"}\n')
                            f.flush()
                        except OSError:
                            break
            finally:
                try:
                    f.close()
                    c.close()
                except Exception:
                    pass
                state["sock"] = None
            if idx == 0 and not state["all"]:
                time.sleep(1.0)  # the launcher is away for a moment
        try:
            os.unlink(name)
        except OSError:
            pass

    t = threading.Thread(target=serve_sock, daemon=True)
    t.start()

    def stop_sock(which):
        if which == "conn0":
            state["close0"] = True
            s = state["sock"]
            if s is not None:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
        elif which == "all":
            state["all"] = True
            s = state["sock"]
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
            try:
                os.unlink(name)
            except OSError:
                pass
    return (lambda label: list(got[label])), stop_sock, name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"))
    parser.add_argument("--asan", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    cc = shutil.which(args.cc)
    check(cc, "C compiler not found: " + args.cc)
    os.environ["PATH"] = str(Path(cc).parent) + os.pathsep + os.environ.get("PATH", "")
    rows = sanity()
    with tempfile.TemporaryDirectory(prefix="wonder-ach-") as folder:
        tmp = Path(folder)
        exe = build_stub(cc, tmp, args.asan)
        test_coins_restart_profiles(exe, tmp)
        test_unlocks_state(exe, tmp, rows)
        test_casual_ordering(exe, tmp, rows)
        test_notes(exe, tmp)
        test_notices_totals_ui(exe, tmp, rows)
        test_file_robustness(exe, tmp, rows)
        test_unreadable(exe, tmp, rows)
        test_crash(exe, tmp, rows)
        test_threads_and_churn(exe, tmp, rows)
        real = None
        try:
            real = build_real(cc, tmp, args.asan)
        except subprocess.CalledProcessError as e:
            print("NOTE: real SDK build failed: %s" % e)
        if real:
            test_real_sdk_temode(real, tmp, rows)
            test_real_sdk_reconnect(real, tmp, rows)
        else:
            print("SKIP: third_party/recomp-achievements is not present (real SDK tests)")
    print("PASS: achievements")


if __name__ == "__main__":
    main()
