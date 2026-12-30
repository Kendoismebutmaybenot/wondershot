"""The vendored Recomp Achievements SDK (third_party/recomp-achievements): its events part compiles and runs without
RetroAchievements, its licenses are present, and nx2/build.py builds every vendored .c. No game or launcher is involved.

    python -I -B tests/test_recomp_achievements_sdk.py [--cc clang]
"""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "third_party" / "recomp-achievements"
RUN_ALL_ARGS = ["--cc", "{cc}"]
CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

MAIN = r'''#include "rl_achievements.h"
int main(void) {
    rl_ach_init("", 0, 0);
    rl_ach_frame();
    rl_ach_event("recomp_achievements_test");
    rl_ach_shutdown();
    return 0;
}
'''

# (the launcher sends its list and hangs up before the game reads it: the game's answer finds nobody)
HUNG_UP = r'''#include "rl_achievements.h"
#include <stdio.h>
#ifdef _WIN32
#include <windows.h>
#define nap(ms) Sleep(ms)
#else
#include <unistd.h>
#define nap(ms) usleep((ms) * 1000)
#endif
int main(void) {
    printf("%d\n", rl_ach_init("", 0, 0));
    fflush(stdout);
    nap(700);
    for (int i = 0; i < 20; i++) rl_ach_frame(), nap(10);
    rl_ach_event("after");
    rl_ach_shutdown();
    puts("alive");
    return 0;
}
'''


def launcher_that_hangs_up(folder):
    """Its address, and a thread that answers the first line with a list and closes"""
    line = b'{"t":"list","game":"x","achievements":[]}\n'
    if os.name == "nt":
        import _winapi
        name = r"\\.\pipe\rl-ach-test-%d" % os.getpid()
        pipe = _winapi.CreateNamedPipe(name, 3, 0, 1, 65536, 65536, 0, 0)

        def serve():
            _winapi.ConnectNamedPipe(pipe, False)
            _winapi.ReadFile(pipe, 4096)
            _winapi.WriteFile(pipe, line)
            _winapi.CloseHandle(pipe)
    else:
        import socket
        name = str(folder / "rl.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(name)
        server.listen(1)

        def serve():
            game, _ = server.accept()
            game.recv(4096)
            game.sendall(line)
            game.close()
            server.close()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return name, thread


class RecompAchievementsSdk(unittest.TestCase):
    def test_a_launcher_that_hangs_up_does_not_crash_the_game(self):
        with tempfile.TemporaryDirectory(prefix="recomp-achievements-") as folder:
            folder = Path(folder)
            exe = self.build(folder, HUNG_UP)
            name, thread = launcher_that_hangs_up(folder)
            done = subprocess.run([str(exe)], cwd=folder, env=dict(os.environ, RL_SESSION=name), capture_output=True, text=True, timeout=60)
            thread.join(5)
            self.assertEqual((done.returncode, done.stdout.split()), (0, ["1", "alive"]), done.stderr)

    def build(self, folder, source):
        if not CC:
            self.skipTest("no C compiler (set CC or pass --cc)")
        includes = ["sdk/include", "sdk/src", "sdk/third_party/cjson",
                    "sdk/third_party/rcheevos/include", "sdk/third_party/rcheevos/src"]
        sources = sorted(SDK.joinpath("sdk").rglob("*.c"))
        self.assertTrue(sources)
        main = folder / "main.c"
        exe = folder / "sdk_test.exe" if os.name == "nt" else folder / "sdk_test"
        main.write_text(source, encoding="utf-8")
        unix = [] if os.name == "nt" else ["-pthread"]
        cmd = [CC, "-O1", "-g0", "-w", "-DRC_DISABLE_LUA", *unix,
               *["-I" + str(SDK / d) for d in includes], str(main), *map(str, sources), "-lm", "-o", str(exe)]
        built = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        return exe

    def test_events_part_compiles_and_runs_in_test_mode(self):
        with tempfile.TemporaryDirectory(prefix="recomp-achievements-") as folder:
            folder = Path(folder)
            exe = self.build(folder, MAIN)
            env = dict(os.environ, RL_ACH_TEST="1")
            done = subprocess.run([str(exe)], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn('Event "recomp_achievements_test"', done.stderr)
            self.assertIn("Test Mode: game closed", done.stderr)
            self.assertTrue((folder / "rl_achievements_test.log").is_file())

    def test_licenses_and_readme_present(self):
        for rel, want in (("LICENSE", "Recomp Achievements License"),
                          ("sdk/third_party/rcheevos/LICENSE", "MIT License"),
                          ("sdk/third_party/cjson/LICENSE", "Permission is hereby granted, free of charge")):
            path = SDK / rel
            self.assertTrue(path.is_file(), rel)
            self.assertIn(want, path.read_text(encoding="utf-8"), rel)
        readme = (SDK / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/elripalda/RecompAchievements", readme)
        self.assertIn("493eca89f4951a6055008bcdba83e00ed39aeae5", readme)

    def test_build_py_builds_every_vendored_source(self):
        source = (ROOT / "nx2" / "build.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        lists = [ast.literal_eval(node.value) for node in tree.body
                 if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == "RECOMP_ACH_SOURCES" for target in node.targets)]
        self.assertEqual(len(lists), 1)
        built = set(lists[0])
        vendored = {p.relative_to(SDK).as_posix() for p in (SDK / "sdk").rglob("*.c")}
        self.assertEqual(built, vendored)
        self.assertIn('os.path.join(RECOMP_ACH, "sdk", "include")', source)
        self.assertIn('"-lws2_32"', source)


if __name__ == "__main__":
    if "--cc" in sys.argv:
        at = sys.argv.index("--cc")
        CC = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    unittest.main()
