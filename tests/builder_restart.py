"""Windows process test. Run python -I tests/builder_restart.py <offline Builder ZIP> with .NET 8.

Only the bundled interpreter is extracted. No game, network, real settings or player data.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import contextlib
import io

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = "v1.0.0", "v1.0.1"

# Test driver runs in both real WPF processes. The update helper and ticket path are unmodified.
DRIVER = r"""
    async void Fixture()
    {
        var test = Environment.GetEnvironmentVariable("CASE");
        var root = AppContext.BaseDirectory;
        var result = Path.Combine(root, "result");
        try
        {
            var boot = Path.Combine(root, "boot");
            var second = File.Exists(boot);
            File.AppendAllText(boot, Environment.ProcessId + "\n");
            if (!second)
            {
                while (checker != null || (!Managed && !checkSucceeded && !checkFailed)) await Task.Delay(25);
                if (test is "managed" or "none" or "offline")
                {
                    if (PrimaryUpdate.IsVisible || PrimaryUpdate.Visibility == Visibility.Visible ||
                        UpdateAlert.IsVisible || UpdateRing.BorderBrush != null) throw new Exception("false positive");
                }
                else
                {
                    var expected = test == "game" ? "Update Game" : test == "app" ? "Update Builder" : "Update Builder & Game";
                    if ((string)PrimaryUpdate.Content != expected || !UpdateAlert.IsVisible) throw new Exception("bad offer");
                    Page("update");
                    Page("advanced", AdvancedButton);
                    Back();
                    if (!AdvancedButton.IsKeyboardFocused) throw new Exception("advanced focus");
                    PrimaryUpdate_Click(this, new());
                    if (test == "missing")
                    {
                        if (view != "game" || building || updatingBuilder) throw new Exception("missing source");
                    }
                    else
                    {
                        PrimaryUpdate_Click(this, new());
                        if (updatingBuilder) return;
                    }
                }
            }
            if (second && test == "app" && AppVersion() != "v1.0.1") throw new Exception("builder stamp");
            if (test is "both" or "game" or "retry" or "wrong")
            {
                while (waiting != null || building) await Task.Delay(40);
                if (test is "retry" or "wrong")
                {
                    if (view != "error" || !RetryGame.IsVisible) throw new Exception("no retry");
                    RetryGame_Click(this, new());
                    while (building) await Task.Delay(40);
                }
                if (view != "build" || !ReadyPlay.IsVisible || ReadStamp(outDir)?["version"] != "v1.0.1")
                    throw new Exception(view + " " + ErrorBox.Text);
            }
            File.WriteAllText(result, "ok");
        }
        catch (Exception e) { File.WriteAllText(result, e.ToString()); }
        Close();
    }
"""

FAKE = r"""
if __name__ == "__main__":
    from pathlib import Path
    import json
    root = Path(__file__).resolve().parents[2]
    test = os.environ["CASE"]
    args = sys.argv[1:]
    if "--check" in args:
        print("@@check ok fixture")
    elif "--check-update" in args:
        if test == "offline":
            print("@@update unknown offline")
        else:
            if test not in ("none", "game"):
                print("@@builder-update v1.0.1")
            print("@@update current v1.0.1")
    elif "--update-builder" in args:
        assert args[-1] == "v1.0.1"
        print("@@builder-ready", root.parent / "WondershotBuilder-updates/v1.0.1-abcdefgh/WondershotBuilder.exe")
    elif "--relink" in args:
        sys.exit(1)
    else:
        assert "--update-to" not in args and "--accept-nvidia-license" in args, args
        assert args[args.index("--game-files")+1] == "direct"
        out = Path(args[args.index("--out")+1])
        assert Path(args[args.index("--work")+1]) == out / "build-workspace"
        log = root / "attempts"
        retry = log.exists()
        with log.open("a") as file:
            print(json.dumps(args), file=file)
        if test == "retry" and not retry:
            sys.exit(1)
        if test != "wrong" or retry:
            stamp = out / "wondershot_version.txt"
            stamp.write_text(stamp.read_text().replace("v1.0.0", "v1.0.1"))
        print("@@done", out)
    sys.exit()
"""


def exercise(tmp, package, case):
    base = tmp / case
    app = base / "Builder (test)"
    install = base / "Game (test)"
    stage = base / "WondershotBuilder-updates/v1.0.1-abcdefgh"
    shutil.copytree(package, app)
    shutil.copytree(package, stage)
    (app / "builder_version.txt").write_text(NEW if case in ("game", "none") else OLD)
    if case not in ("game", "none", "offline", "managed"):
        (app / "tools/version.txt").write_text(OLD)
    sys.path.insert(0, str(ROOT / "nx2"))
    import builder_manifest as manifest
    import make_wonder
    manifest.generate(app, (app / "builder_version.txt").read_text())
    manifest.generate(stage, NEW)
    if case in ("both", "retry"):
        patch = manifest.make_delta(app, stage, base)
        shutil.rmtree(stage)
        with contextlib.redirect_stdout(io.StringIO()):
            make_wonder.extract_builder(patch, stage)
        manifest.prepare_patch(stage, app, OLD, NEW)
    (install / "build-workspace").mkdir(parents=True)
    (install / "build-workspace/keep").write_text("keep")
    (install / "wonder.exe").touch()
    source = install / "file (local).nup"
    if case != "missing":
        source.touch()
    version = NEW if case in ("none", "app", "offline", "managed") else OLD
    (install / "wondershot_version.txt").write_text(f"version={version}\nfiles=direct\ngame={source}\ndlss=1\n")
    (app / "settings.json").write_text(json.dumps(dict(Game=str(source), Out=str(install), Files="direct",
                                                      Dlss310916=True, PortableWorkspace=True)))
    env = dict(os.environ, CASE=case, RECOMPLAUNCHER="1" if case == "managed" else "0")
    subprocess.run([app / "WondershotBuilder.exe"], cwd=app, env=env, check=True, timeout=25)
    for _ in range(300):
        if (app / "result").exists():
            break
        time.sleep(.1)
    assert (app / "result").read_text() == "ok", (app / "result").read_text()
    pids = (app / "boot").read_text().splitlines()
    assert len(set(pids)) == (2 if case in ("both", "retry", "wrong", "app") else 1), pids
    assert not list(app.glob(".resume-*"))
    assert (install / "build-workspace/keep").read_text() == "keep"
    attempts = (app / "attempts").read_text().splitlines() if (app / "attempts").exists() else []
    assert len(attempts) == {"both": 1, "game": 1, "retry": 2, "wrong": 2}.get(case, 0), attempts
    print(case, "passed", pids, flush=True)


def run(tmp, archive):
    package = tmp / "package"
    for name in ("WondershotBuilder", "art", "setup"):
        shutil.copytree(ROOT / "builder" / name, tmp / "builder" / name, ignore=shutil.ignore_patterns("obj", "bin"))
    project = tmp / "builder/WondershotBuilder"
    window = project / "MainWindow.xaml.cs"
    code = window.read_text("utf-8").replace("else CheckForUpdate();", "else CheckForUpdate(); Fixture();")
    window.write_text(code.rstrip()[:-1] + DRIVER + "}\n", encoding="utf-8")
    subprocess.run([os.environ.get("DOTNET", "dotnet"), "build", project, "-o", package, "-p:NuGetAudit=false"], check=True)
    (package / "WondershotBuilder.pdb").unlink(missing_ok=True)
    nx = package / "tools/nx2"
    nx.mkdir(parents=True)
    shutil.copy(ROOT / "nx2/builder_update.py", nx)
    shutil.copy(ROOT / "nx2/builder_manifest.py", nx)
    source = (ROOT / "nx2/make_wonder.py").read_text("utf-8")
    (nx / "make_wonder.py").write_text(source[:source.rindex("if __name__")] + FAKE, encoding="utf-8")
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if "/tools/python/" in name and not name.endswith("/"):
                out = package / "tools/python" / name.split("/tools/python/")[1]
                assert out.resolve().is_relative_to(package)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(name))
    for stamp in ("builder_version.txt", "tools/version.txt"):
        (package / stamp).write_text(NEW)
    for case in ("both", "app", "game", "none", "retry", "wrong", "missing", "managed", "offline"):
        exercise(tmp, package, case)
    time.sleep(1)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Builder restart (fixture) ") as temp:
        run(Path(temp), sys.argv[1])
