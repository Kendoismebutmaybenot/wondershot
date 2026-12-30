"""The Builder's "Update Wondershot": the old make_wonder.py installs the release's sources, then a new Python runs the downloaded
make_wonder.py for the build. Run for real here (processes, ZIP, folders), with a fake release and a fake build step in each script.

The old process used to build in itself after the update, with the modules it had loaded before the sources changed: alpha.93's
nup_dump built "alpha.94", without alpha.94's add-on fix. These checks make the old and new scripts mark their own builds."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile
import importlib.util
import contextlib
import io

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("WONDER_HANDOFF_SCRIPT") or ROOT / "nx2" / "make_wonder.py")   # (a packaged Builder's, to smoke-test it)
PYTHON = os.environ.get("WONDER_HANDOFF_PYTHON") or sys.executable
OLD, NEW = "v0.1.1-alpha.93", "v0.1.1-alpha.94"
URL = "https://github.com/Kendoismebutmaybenot/wondershot/archive/refs/tags/%s.zip" % NEW

# Each script's build step: marks what it was given (and which script it is), then does what the test asks of it.
FIXTURE = r'''
# ---- tests/test_wonder_update_handoff.py ----
import json as _json


def _mark(**fields):
    with open(os.environ["WONDER_HANDOFF_MARKS"], "a", encoding="utf-8") as f:
        f.write(_json.dumps(dict(fields, script=%(kind)r, pid=os.getpid(), argv=sys.argv[1:])) + "\n")


class _Reply:
    def __init__(self, data):
        self.data, self.headers = io.BytesIO(data), {"Content-Length": str(len(data))}

    def read(self, n=-1):
        return self.data.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _urlopen(request, timeout=None):
    _mark(event="download", url=getattr(request, "full_url", request))
    with open(os.environ["WONDER_HANDOFF_ZIP"], "rb") as f:
        return _Reply(f.read())


import io
urllib.request.urlopen = _urlopen


def build(game, out, work, tools, jobs, files="link", dlss=False, fsr4=False, xess=False, ray_reconstruction=False,
          frame_generation=False, fsr_frame_generation=False):
    _mark(event="build", game=game, out=out, work=work, tools=tools, jobs=jobs, files=files, dlss=dlss, fsr4=fsr4, xess=xess,
          ray_reconstruction=ray_reconstruction, frame_generation=frame_generation,
          fsr_frame_generation=fsr_frame_generation,
          version=installed_version(tools))
    stage("tools", "Getting the build tools")
    if os.environ.get("WONDER_HANDOFF_HANG"):
        stage("compile", "Compiling the game for your PC")
        time.sleep(120)
    if os.path.exists(os.environ.get("WONDER_HANDOFF_FAIL", "")):
        fail("%(kind)s build stopped on purpose")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "wondershot_version.txt"), "w", encoding="utf-8") as f:
        f.write("version=%%s\n" %% installed_version(tools))
    say("@@marker %(kind)s")
    say("@@done", out)


'''


def script(kind):
    text = SOURCE.read_text(encoding="utf-8")
    guard = '\nif __name__ == "__main__":'
    at = text.rindex(guard)
    return text[:at] + FIXTURE % {"kind": kind} + text[at:]


class UpdateHandoffTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="handoff ")))
        self.tools = self.base / "Wondershot Builder (test 1)" / "tools"
        (self.tools / "nx2").mkdir(parents=True)
        (self.tools / "python").mkdir()   # (a packaged Builder: default_tools() is the folder the script is in)
        (self.tools / "nx2" / "make_wonder.py").write_text(script("old"), encoding="utf-8")
        (self.tools / "nx2" / "stale_module.py").write_text("OLD = True\n", encoding="utf-8")
        (self.tools / "version.txt").write_text(OLD + "\n", encoding="utf-8")
        self.game = self.base / "My Games (Switch 2)" / "Wonder (base + add-on).nup"
        self.game.parent.mkdir()
        self.game.write_bytes(b"not a real game")
        self.out = self.base / "Wondershot (4K) game"
        self.work = self.base / "build workspace (cache)"
        self.marks_file = self.base / "marks.jsonl"
        self.fail_flag = self.base / "fail the build"
        self.zip = self.base / "release (fake).zip"
        self.new_script = script("new")
        with zipfile.ZipFile(self.zip, "w") as z:
            top = "Kendoismebutmaybenot-wondershot-0123abc/"
            z.writestr(top + "nx2/make_wonder.py", self.new_script)
            z.writestr(top + "scripts/readme.txt", "new scripts")
            z.writestr(top + "tools.lock", "# new lock\n")
            z.writestr(top + "tests/not_shipped.py", "")
        self.env = dict(os.environ, WONDER_HANDOFF_MARKS=str(self.marks_file), WONDER_HANDOFF_ZIP=str(self.zip),
                        WONDER_HANDOFF_FAIL=str(self.fail_flag), PYTHONIOENCODING="utf-8")
        for key in ("WONDERSHOT_TOOLS", "WONDERSHOT_UPDATED_TO", "RECOMPLAUNCHER", "WONDER_HANDOFF_HANG"):
            self.env.pop(key, None)

    # the command line the Windows Builder app makes (MainWindow.StartBuild + Tools.StartInfo)
    def command(self, update=True):
        args = [PYTHON, "-I", "-u", "-X", "utf8", str(self.tools / "nx2" / "make_wonder.py"),
                "--game", str(self.game), "--out", str(self.out), "--work", str(self.work), "--game-files", "copy",
                "--accept-nvidia-license", "--ray-reconstruction", "--frame-generation", "--jobs", "3"]
        if sys.platform == "win32":
            args.extend(["--accept-amd-license", "--fsr-frame-generation", "--accept-intel-license"])  # synthetic build: no vendor code or downloads
        return args + (["--update-to", NEW, "--update-url", URL] if update else [])

    def run_builder(self, update=True, env=None):
        r = subprocess.run(self.command(update), cwd=self.tools, env=env or self.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def read_marks(self):
        if not self.marks_file.is_file():
            return []
        return [json.loads(line) for line in self.marks_file.read_text(encoding="utf-8").splitlines()]

    def assert_new_build(self, mark):
        self.assertEqual(mark["script"], "new")
        self.assertEqual(mark["version"], NEW)
        self.assertEqual(mark["game"], str(self.game))
        self.assertEqual(mark["out"], str(self.out))
        self.assertEqual(mark["work"], str(self.work))
        self.assertEqual(Path(mark["tools"]), self.tools)
        self.assertEqual((mark["jobs"], mark["files"], mark["dlss"]), (3, "copy", True))
        self.assertTrue(mark["ray_reconstruction"])
        self.assertTrue(mark["frame_generation"])
        self.assertEqual(mark["fsr_frame_generation"], sys.platform == "win32")
        self.assertEqual(mark["xess"], sys.platform == "win32")
        self.assertEqual("--accept-intel-license" in mark["argv"], sys.platform == "win32")
        self.assertEqual(mark["fsr4"], sys.platform == "win32")
        self.assertEqual("--accept-amd-license" in mark["argv"], sys.platform == "win32")
        self.assertNotIn("--update-to", mark["argv"])
        self.assertNotIn("--update-url", mark["argv"])

    def test_first_rebuild_runs_the_downloaded_script(self):
        code, lines, err = self.run_builder()
        self.assertEqual(code, 0, "\n".join(lines) + err)
        marks = self.read_marks()
        downloads = [m for m in marks if m["event"] == "download"]
        builds = [m for m in marks if m["event"] == "build"]
        self.assertEqual(len(downloads), 1, marks)
        self.assertEqual(downloads[0]["script"], "old")
        self.assertEqual(len(builds), 1, marks)   # (the old script built nothing)
        self.assert_new_build(builds[0])
        self.assertNotEqual(builds[0]["pid"], downloads[0]["pid"])   # (a fresh Python, not the one that installed)
        # the app's lines: the old process's update stage, then the new one's build, in order, on the same output
        self.assertIn("@@stage update Downloading Wondershot %s" % NEW, lines)
        self.assertLess(lines.index("@@stage update Downloading Wondershot %s" % NEW), lines.index("@@marker new"))
        self.assertNotIn("@@marker old", lines)
        self.assertEqual(lines[-1], "@@done %s" % self.out)
        self.assertEqual((self.tools / "nx2" / "make_wonder.py").read_text(encoding="utf-8"), self.new_script)
        self.assertFalse((self.tools / "nx2" / "stale_module.py").exists())
        self.assertEqual((self.tools / "version.txt").read_text(encoding="utf-8").strip(), NEW)
        self.assertFalse((self.tools / "tests").exists())
        self.assertFalse((self.tools / ".update").exists())
        self.assertEqual((self.out / "wondershot_version.txt").read_text(encoding="utf-8"), "version=%s\n" % NEW)

    def test_failed_rebuild_then_retry_without_downloading_again(self):
        self.out.mkdir()
        (self.out / "wondershot_version.txt").write_text("version=%s\n" % OLD, encoding="utf-8")
        self.fail_flag.write_text("x")
        code, lines, err = self.run_builder()
        self.assertEqual(code, 1, "\n".join(lines) + err)   # (the new process's exit code)
        self.assertIn("@@error new build stopped on purpose", lines)
        self.assertEqual([m["script"] for m in self.read_marks()], ["old", "new"])
        # the sources stay installed; the game still says the release it was built with, so the app offers the update again
        self.assertEqual((self.tools / "version.txt").read_text(encoding="utf-8").strip(), NEW)
        self.assertEqual((self.out / "wondershot_version.txt").read_text(encoding="utf-8"), "version=%s\n" % OLD)

        self.fail_flag.unlink()
        # the app's retry: tools\version.txt is the update's tag now, so it starts a plain build (no update arguments)
        code, lines, err = self.run_builder(update=False)
        self.assertEqual(code, 0, "\n".join(lines) + err)
        # an older app that passes the update arguments again: the installed sources are used, nothing is downloaded
        code2, lines2, err2 = self.run_builder(update=True)
        self.assertEqual(code2, 0, "\n".join(lines2) + err2)
        self.assertIn("Wondershot %s's sources are in place already" % NEW, lines2)
        marks = self.read_marks()
        self.assertEqual(sum(m["event"] == "download" for m in marks), 1, marks)
        builds = [m for m in marks if m["event"] == "build"]
        self.assertEqual(len(builds), 3)
        for mark in builds:
            self.assert_new_build(mark)
        self.assertEqual((self.out / "wondershot_version.txt").read_text(encoding="utf-8"), "version=%s\n" % NEW)

    def test_handed_off_build_never_downloads_again(self):
        """Even given the update arguments, the process an update started builds with what is installed."""
        (self.tools / "nx2" / "make_wonder.py").write_text(self.new_script, encoding="utf-8")
        code, lines, err = self.run_builder(env=dict(self.env, WONDERSHOT_UPDATED_TO=NEW))
        self.assertEqual(code, 0, "\n".join(lines) + err)
        self.assertEqual([m["event"] for m in self.read_marks()], ["build"])

    @unittest.skipUnless(sys.platform == "win32", "the Windows Builder's Cancel: Process.Kill(entireProcessTree)")
    def test_cancel_stops_the_handed_off_build(self):
        env = dict(self.env, WONDER_HANDOFF_HANG="1")
        p = subprocess.Popen(self.command(), cwd=self.tools, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace")
        try:
            for line in p.stdout:
                if line.startswith("@@stage compile"):
                    break
            else:
                self.fail("the new build never started")
            child = [m for m in self.read_marks() if m["event"] == "build"][0]["pid"]
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=True)
            p.wait(timeout=30)
            for _ in range(50):
                alive = str(child) in subprocess.run(["tasklist", "/FI", "PID eq %d" % child, "/NH"], capture_output=True,
                                                     text=True).stdout
                if not alive:
                    break
                time.sleep(0.1)
            self.assertFalse(alive, "the new build kept running after Cancel")
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()


class StampTests(unittest.TestCase):
    """The game folder's wondershot_version.txt names the new release only once the whole build went through."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("make_wonder_stamp", SOURCE)
        self.wonder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.wonder)
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="stamp ")))
        self.tools, self.out = self.base / "tools", self.base / "out (game)"
        self.tools.mkdir()
        self.out.mkdir()
        (self.tools / "version.txt").write_text(NEW + "\n", encoding="utf-8")
        (self.out / "wondershot_version.txt").write_text("version=%s\n" % OLD, encoding="utf-8")
        game = self.base / "game"
        for sub in ("exefs", "romfs"):
            (game / sub).mkdir(parents=True)
        self.game = str(game)

    def build(self, shaders):
        w = self.wonder
        steps = dict(ensure_tools=lambda tools: None, check_modules=lambda exefs: None,
                     module_id=lambda path: w.SUPPORTED_BUILD, romfs_boot_error=lambda romfs, dlc: None,
                     needs_layering=lambda romfs, dlc: False, tool_env=lambda *a: {}, run=lambda *a, **k: None,
                     assemble=lambda *a, **k: None, make_wide_ui=lambda out: None, make_hdr=lambda out, tools: None,
                     make_shaders=shaders)
        with contextlib.ExitStack() as stack:
            for name, value in steps.items():
                stack.enter_context(patch.object(w, name, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            w.build(self.game, str(self.out), str(self.base / "work"), str(self.tools), 1)

    def stamp(self):
        return (self.out / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()[0]

    def test_stamp_waits_for_the_last_step(self):
        def broken(out):
            raise RuntimeError("shaders")
        with self.assertRaises(RuntimeError):
            self.build(broken)
        self.assertEqual(self.stamp(), "version=" + OLD)
        self.build(lambda out: True)
        self.assertEqual(self.stamp(), "version=" + NEW)
        self.assertFalse((self.out / "wondershot_version.txt.part").exists())


if __name__ == "__main__":
    unittest.main()
