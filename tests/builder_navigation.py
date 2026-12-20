"""Run with python -I tests/builder_navigation.py on an interactive Windows desktop with .NET 8."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(tmp):
    project = tmp / "builder/WondershotBuilder"
    for name in ("art", "setup", "WondershotBuilder"):
        shutil.copytree(ROOT / "builder" / name, tmp / "builder" / name, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(ROOT / "tests/BuilderNavigation.cs", project)
    source = project / "MainWindow.xaml.cs"
    source.write_text(source.read_text("utf-8").replace("InitializeComponent();",
                      "InitializeComponent(); Loaded += (_, _) => Exercise();"), encoding="utf-8")
    app = tmp / "Builder (test)"
    subprocess.run([os.getenv("DOTNET", "dotnet"), "build", project, "-o", app, "-p:NuGetAudit=false"], check=True)
    game = tmp / "Test Install"
    (game / "build-workspace/sa").mkdir(parents=True)
    (app / "settings.json").write_text(json.dumps({"Out": str(game)}))
    if os.environ.get("BUILDER_TEST_SDL"):
        folder = app / "tools/third_party/sdl2"
        folder.mkdir(parents=True)
        shutil.copy(os.environ["BUILDER_TEST_SDL"], folder / "SDL2.dll")
        (app / "tools/nx2").mkdir()
        (app / "tools/nx2/make_wonder.py").touch()
    subprocess.run([app / "WondershotBuilder.exe"], cwd=app, check=True, timeout=35)
    if (app / "failed.txt").exists():
        raise AssertionError((app / "failed.txt").read_text("utf-8"))
    print((app / "passed.txt").read_text("utf-8"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
