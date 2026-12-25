"""Run with python -I tests/builder_mods.py on an interactive Windows desktop with .NET 8.

The Builder's Mods page against tests/fake_wonder_mods.py, driven by the controller's keys: no network, no game. The
window is moved off the screen but takes the keyboard while it runs. BUILDER_MODS_SHOTS=<folder> writes screenshots."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(tmp):
    project = tmp / "builder/WondershotBuilder"
    for name in ("art", "setup", "WondershotBuilder"):
        shutil.copytree(ROOT / "builder" / name, tmp / "builder" / name, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(ROOT / "tests/BuilderMods.cs", project)
    source = project / "MainWindow.xaml.cs"
    source.write_text(source.read_text("utf-8").replace("InitializeComponent();",
                      "InitializeComponent(); Loaded += (_, _) => ExerciseMods();"), encoding="utf-8")
    app = tmp / "Builder (test)"
    subprocess.run([os.getenv("DOTNET", "dotnet"), "build", project, "-o", app, "-p:NuGetAudit=false"], check=True)
    (app / "tools/nx2").mkdir(parents=True)
    (app / "tools/nx2/make_wonder.py").touch()
    shutil.copy(ROOT / "tests/fake_wonder_mods.py", app / "tools/nx2/wonder_mods.py")
    game = tmp / "Test Install"
    game.mkdir()
    (game / "wonder.exe").touch()
    (game / "wondershot_version.txt").write_text("version=dev\n")
    (app / "settings.json").write_text(json.dumps({"Out": str(game)}))
    if shots := os.environ.get("BUILDER_MODS_SHOTS"):
        Path(shots).mkdir(parents=True, exist_ok=True)
    # (the packaged layout without a Python of its own runs the one on PATH)
    env = {**os.environ, "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]}
    subprocess.run([app / "WondershotBuilder.exe"], cwd=app, env=env, check=False, timeout=240)
    if (app / "failed.txt").exists():
        raise AssertionError((app / "failed.txt").read_text("utf-8"))
    print((app / "passed.txt").read_text("utf-8"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
