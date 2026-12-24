"""The Linux text window: it says no without a display, and with one (Xvfb and a window manager, where they are installed) a
controller types, deletes, accepts and cancels in it."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.platform != "linux":
        print("SKIP: the Windows text window is another one")
        return
    with tempfile.TemporaryDirectory(prefix="text-dialog-") as folder:
        exe = os.path.join(folder, "dialog")
        subprocess.run([shutil.which("clang") or "gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-Wno-unused-parameter", "-Wno-missing-field-initializers", str(ROOT / "tests" / "text_dialog_linux_test.c"),
                        "-o", exe, "-ldl"], check=True)

        def run(script, text="", **env):
            clean = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
            p = subprocess.run([exe, script, text], env={**clean, **env}, capture_output=True, text=True, timeout=30)
            return p.stdout.strip().splitlines()[-1]
        assert run("a") == "result 0 []"
        print("PASS: no display, no text")
        if not shutil.which("Xvfb") or not shutil.which("openbox"):
            print("SKIP: the window itself (no Xvfb and openbox here)")
            return
        screen = ":97"
        x = subprocess.Popen(["Xvfb", screen, "-screen", "0", "1280x800x24"], stderr=subprocess.DEVNULL)
        time.sleep(1)
        wm = subprocess.Popen(["openbox"], env={**os.environ, "DISPLAY": screen}, stderr=subprocess.DEVNULL)
        time.sleep(.5)
        try:
            for script, text, want in (
                    ("ardas", "", "result 1 [1Q]"),          # 1, right to 2, down to Q; Start accepts
                    ("aabs", "", "result 1 [1]"),            # B takes the last one off
                    ("b", "", "result 0 []"),                # B with nothing typed: cancelled
                    ("a" * 12 + "s", "", "result 1 [11111111]"),   # no more than the most
                    ("dddda", "AB12", "result 1 [AB12]"),    # down to OK
                    ("ddddra", "AB12", "result 0 []")):      # and to Cancel
                got = run(script, text, DISPLAY=screen)
                assert got == want, (script, got, want)
        finally:
            wm.terminate()
            x.terminate()
            x.wait()
        print("PASS: a controller types, deletes, accepts and cancels")


if __name__ == "__main__":
    main()
