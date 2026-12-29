"""Local users (host/wonder_profiles.c, issue 85): the first user stays where the install has it, every other one has an
identity and saves of its own, one game plays a user at a time, a switch takes one restart, and nothing damaged falls back
to another user's saves. Temporary folders only: no game, no install, no real save.

    python -I -B tests/test_wonder_local_profiles.py [--cc clang]
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "gcc"]

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import make_wonder as builder  # noqa: E402
FIRST_SAVE = "5a3c9e1f0b7d24680000000000000001"

DRIVER = r"""
#include "wonder_profiles.h"
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <process.h>
#define getpid _getpid
#else
#include <unistd.h>
#endif
static const char *env(const char *name) { const char *v = getenv(name); return v ? v : ""; }
int wonder_profile_set_name(const char *name) { return name && *name; }
int main(int argc, char **argv) {
    const char *verb = argv[1], *root = argv[2];
    if (!strcmp(verb, "cmd")) return hos_profiles_command(root, argc - 3, argv + 3, stdout);
    const char *requested = strcmp(argv[3], "-") ? argv[3] : NULL;
    if (!hos_profiles_start(root, requested, strtoul(argv[4], NULL, 10))) {
        printf("refused %s\n", hos_profiles_error());
        return 4;
    }
    const char *then = argc > 5 ? argv[5] : "";
    if (!strcmp(then, "switch")) printf("switch %d\n", hos_profiles_menu(HOS_PROFILES_SWITCH, atoi(argv[6]), NULL, 0));
    if (!strcmp(then, "add")) printf("add %d\n", hos_profiles_menu(HOS_PROFILES_CREATE, 0, NULL, 0));
    if (!strcmp(then, "restart")) hos_profiles_restarting();
    if (!strcmp(then, "rename")) printf("rename %d\n", hos_profiles_menu(HOS_PROFILES_RENAME, 0, argv[6], 0));
    char name[64] = "";
    const int at = hos_profiles_menu(HOS_PROFILES_CURRENT, 0, NULL, 0);
    hos_profiles_menu(HOS_PROFILES_NAME, at, name, sizeof name);
    printf("playing\t%d\t%s\t%s\t%s\t%d\n", at, name, env("WONDER_PROFILE_DIR"), env("HOS_PROFILE_SAVE_ID"), (int)getpid());
    fflush(stdout);
    if (!strcmp(then, "hold")) getchar();
    return 0;
}
"""


def png(path):
    """A 2 x 2 picture"""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"\0" + b"\xff\0\0" * 2 + b"\0" + b"\0\xff\0" * 2
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def check(ok, what):
    if not ok:
        raise SystemExit("FAIL: " + what)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"))
    args = parser.parse_args()
    cc = shutil.which(args.cc)
    check(cc, "C compiler not found: " + args.cc)
    env = {k: v for k, v in os.environ.items() if k not in ("WONDERSHOT_PROFILE", "WONDER_PROFILE_DIR", "HOS_PROFILE_ENV")}
    env["PATH"] = str(Path(cc).parent) + os.pathsep + env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="wonder-users-") as folder:
        tmp = Path(folder)
        (tmp / "driver.c").write_text(DRIVER, encoding="utf-8")
        exe = tmp / ("users.exe" if os.name == "nt" else "users")
        subprocess.run([cc, "-std=gnu11", "-O0", "-DWONDER_WITH_ONLINE", "-D_CRT_SECURE_NO_WARNINGS", "-D_GNU_SOURCE",
                        "-I" + str(ROOT / "host"), str(tmp / "driver.c"), str(ROOT / "host/wonder_profiles.c"),
                        str(ROOT / "host/wonder_avatar.c"), "-o", str(exe)] +
                       (["-lbcrypt"] if os.name == "nt" else ["-lm"]), check=True, env=env)
        game = tmp / "game"
        (game / "user").mkdir(parents=True)
        first = game / "user/online/profile.json"

        def run(*words, extra=None):
            return subprocess.run([str(exe), *words], cwd=game, env=dict(env, **(extra or {})), capture_output=True,
                                  text=True, encoding="utf-8", timeout=30)

        def command(*words, fails=False):
            result = run("cmd", "user", *words)
            check((result.returncode != 0) == fails, "%r: %s%s" % (words, result.stdout, result.stderr))
            line = result.stdout.strip().splitlines()[-1]
            if fails:
                check(line.startswith("@@error "), line)
                return line
            check(line.startswith("@@profiles "), line)
            return json.loads(line[len("@@profiles "):])

        def play(requested="-", came_from=0, *then, extra=None):
            result = run("start", "user", requested, str(came_from), *then, extra=extra)
            line = result.stdout.strip().splitlines()[-1]
            if line.startswith("refused "):
                return None, line
            _, at, name, online, save, pid = line.split("\t")
            return {"at": int(at), "name": name, "online": online, "save": save, "pid": int(pid)}, result.stdout

        # one user: nothing is made, nothing moves, any command line as before
        users = command("list")
        check([u["id"] for u in users["users"]] == ["default"] and users["selected"] == "default", "a fresh install")
        state, _ = play()
        check(state and state["online"] == "" and state["save"] == "", "the first user keeps its own folders")
        check(not (game / "user/profiles.txt").exists(), "one user needs no list")

        # a second user, fresh, its own identity
        first.parent.mkdir(parents=True)
        first.write_text(json.dumps({"version": 1, "network_id": "1" * 32, "save_id": FIRST_SAVE, "name": "Mari"}),
                         encoding="utf-8")
        original = first.read_bytes()
        (game / "user/save" / FIRST_SAVE).mkdir(parents=True)
        users = command("create", 'A "quoted" \\ name')
        check(users["users"][1]["name"] == 'A "quoted" \\ name' and users["selected"] == "default", "create")
        other = users["users"][1]["id"]
        made = json.loads((game / "user/profiles" / other / "online/profile.json").read_text(encoding="utf-8"))
        check(made["save_id"] != FIRST_SAVE and made["network_id"] != "1" * 32, "a user of its own")
        check(first.read_bytes() == original, "the first user's identity is left as it is")
        # Rebuild and recover around two different saves. Every play is a fresh process.
        progress = game / "user/save" / FIRST_SAVE / "progress"
        progress.write_bytes(b"legacy")
        second = game / "user/save" / made["save_id"]
        check(not second.exists(), "a new user has no progress")
        second.mkdir()
        (second / "progress").write_bytes(b"second")
        for interrupted in (True, False):
            try:
                with builder.install_transaction(game, builder.GAME_OUTPUTS, "game"):
                    (game / "wondershot_version.txt").write_text("version=v2.0.0\n")
                    if interrupted:
                        raise InterruptedError()
            except InterruptedError:
                check(interrupted, "unexpected interruption")
            for chosen, expected in (("default", b"legacy"), (other, b"second")):
                command("select", chosen)
                current, _ = play()
                slot = game / "user/save" / (current["save"] or FIRST_SAVE)
                check((slot / "progress").read_bytes() == expected, "save after rebuild and restart")
        (second / "progress").unlink()
        second.rmdir()
        command("create", "mari", fails=True)
        for bad in ("", "   ", "x" * 33, "tab\there"):
            command("create", bad, fails=True)
        command("select", "../x", fails=True)

        # an explicit choice is remembered; the first user's folders come back on the way back
        state, _ = play(other)
        check(state["save"] == made["save_id"] and state["online"].endswith("profiles/%s/online" % other), "--profile")
        check(command("list")["selected"] == other, "remembered")
        check("rename -1" in play(other, 0, "rename", "Mari")[1], "duplicate in-game name refused")
        state, _ = play()
        check(state["at"] == 1, "the remembered user plays")
        state, _ = play("default", extra={"WONDER_PROFILE_DIR": state["online"], "HOS_PROFILE_ENV": "1",
                                          "HOS_PROFILE_SAVE_ID": made["save_id"]})
        check(state["online"] == "" and state["save"] == "", "another user's environment is not inherited")
        state, _ = play(extra={"WONDERSHOT_PROFILE": other})
        check(state["at"] == 1, "WONDERSHOT_PROFILE")
        check(play("0123456789abcdef")[0] is None, "an unknown user starts nothing")
        if os.name != "nt":
            slot = game / "user/save" / made["save_id"]
            slot.symlink_to(game / "user/save" / FIRST_SAVE, target_is_directory=True)
            check(play(other)[0] is None, "a linked save must not open the original user's progress")
            slot.unlink()
            identity = game / "user/profiles" / other / "online"
            saved = identity.with_name("original")
            identity.rename(saved)
            identity.symlink_to(first.parent, target_is_directory=True)
            command("rename", other, "Wrong user", fails=True)
            check(first.read_bytes() == original, "a redirected identity was not modified")
            identity.unlink()
            saved.rename(identity)

        # one game per user; a running one cannot be changed or deleted
        for user in (other, "default"):
            held = subprocess.Popen([str(exe), "start", "user", user, "0", "hold"], cwd=game, env=env, text=True,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            try:
                check(held.stdout.readline().startswith("playing"), "held")
                check(play(user)[0] is None, "a second game of %s" % user)
                command("rename", user, "Renamed", fails=True)
                check(any(u["running"] for u in command("list")["users"] if u["id"] == user), "shown as running")
            finally:
                held.communicate("\n", timeout=30)

        # the menu's switch: the restart takes it over its --profile, a later plain start does not
        state, _ = play("default", 0, "switch", "1")
        switched_by = state["pid"]
        check(play("default", switched_by + 100000)[0]["at"] == 0, "another start ignores the switch")
        state, _ = play("default", 0, "switch", "1")
        state, _ = play("default", state["pid"])
        check(state["at"] == 1, "the restart plays the chosen user")
        # any restart stays on the user playing, whatever the command line says
        state, _ = play(other, 0, "restart")
        state, _ = play("default", state["pid"])
        check(state["at"] == 1, "a restart stays on its user")

        # pictures and names
        picture = tmp / "picture.png"
        png(picture)
        users = command("picture", other, str(picture))
        check(Path(users["users"][1]["picture"]).is_file(), "picture")
        check(command("remove-picture", other)["users"][1]["picture"] == "", "picture removed")
        command("picture", other, str(first), fails=True)
        check(command("rename", "default", "Marina")["users"][0]["name"] == "Marina", "rename")
        check(json.loads(first.read_text(encoding="utf-8"))["save_id"] == FIRST_SAVE, "rename keeps the identity")

        # damaged or shared identities never open another user's saves
        their = game / "user/profiles" / other / "online/profile.json"
        good = their.read_text(encoding="utf-8")
        for bad in ("{", good.replace(made["save_id"], FIRST_SAVE), None):
            if bad is None:
                their.unlink()
            else:
                their.write_text(bad, encoding="utf-8")
            check(play(other)[0] is None, "a damaged user starts nothing: %r" % (bad,))
        their.write_text(good, encoding="utf-8")
        listed = (game / "user/profiles.txt").read_bytes()
        (game / "user/profiles.txt").write_bytes(b"version=1\nselected=" + other.encode() + b"\n")
        check(play()[0] is None, "a truncated list must not silently select the default")
        (game / "user/profiles.txt").write_text("nonsense\n", encoding="utf-8")
        check(play()[0] is None, "a damaged list starts nothing")
        command("create", "New", fails=True)
        check((game / "user/profiles.txt").read_text(encoding="utf-8") == "nonsense\n", "and is left as it is")
        (game / "user/profiles.txt").write_bytes(listed)

        # delete: confirmed by id, never the first, set aside rather than erased
        (game / "user/save" / made["save_id"]).mkdir(parents=True)
        (game / "user/save" / made["save_id"] / "progress").write_text("x", encoding="utf-8")
        command("delete", other, fails=True)
        command("delete", other, "--confirm", "default", fails=True)
        command("delete", "default", "--confirm", "default", fails=True)
        users = command("delete", other, "--confirm", other)
        check([u["id"] for u in users["users"]] == ["default"] and users["selected"] == "default", "deleted")
        check((game / "user/profiles-deleted" / other / "save" / made["save_id"] / "progress").is_file(), "saves set aside")
        check((game / "user/save" / FIRST_SAVE).is_dir(), "the first user's saves stay")
        state, _ = play("default", 0, "add")
        check(command("list")["users"][1]["name"] == "Player 2", "added from the menu")
    print("PASS: local users")


if __name__ == "__main__":
    main()
