"""Offline Linux integration check. Run python3 tests/builder_appimage_restart.py <Builder.AppImage>.

Requires unsquashfs, mksquashfs and Qt's runtime libraries. Only the disposable extracted
copy has a driver, local download and fake compiler. Real AppImage runtime and Qt processes.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = r"""
    def drive():
        base = Path(os.environ["FIXTURE"])
        with (base / "starts").open("a") as f:
            print(version, os.getpid(), file=f)
        if version == "v1.0.0":
            assert window.valid
            image = Path(os.environ["APPIMAGE"])
            target = base / "next.AppImage"
            with target.open("rb") as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
            window.offer_update((image, ("v1.0.1", target.as_uri(), target.stat().st_size, sha)))
            window.update_action.click()
            window.primary_update.click()
        else:
            if window.busy or window.process:
                QTimer.singleShot(200, check)
            else:
                check()

    def check():
        if window.busy or window.process:
            QTimer.singleShot(200, check)
            return
        if window.pages.currentWidget() is window.progress_page and window.stage.text() == "Ready to play":
            (Path(os.environ["FIXTURE"]) / "verified").touch()
        window.close()

    QTimer.singleShot(1200, drive)
"""
FAKE = r"""
if __name__ == "__main__":
    from pathlib import Path
    import os, sys
    if "--check" in sys.argv:
        print("@@check ok fixture")
    else:
        base = Path(os.environ["FIXTURE"])
        assert "--update-to" not in sys.argv
        assert "--accept-nvidia-license" in sys.argv
        assert sys.argv[sys.argv.index("--game-files") + 1] == "direct"
        assert sys.argv[sys.argv.index("--work") + 1] == str(base / "Game (test)" / "build-workspace")
        with (base / "build").open("x") as log:
            print(sys.argv, file=log)
        stamp = base / "Game (test)/wondershot_version.txt"
        stamp.write_text(stamp.read_text().replace("v1.0.0", "v1.0.1"))
    sys.exit()
"""


def run(image, tmp):
    app = tmp / "app"
    offset = int(subprocess.check_output([image, "--appimage-offset"]))
    subprocess.run(["unsquashfs", "-q", "-no-progress", "-o", str(offset), "-d", app, image], check=True)
    root = app / "usr/share/longshot"
    ui = root / "builder/linux"
    for name in ("wondershot.py", "wonder_gui.py", "wonder_pad.py", "wonder_home.py"):
        shutil.copy(ROOT / "builder/linux" / name, ui)
    code = (ui / "wonder_gui.py").read_text()
    (ui / "wonder_gui.py").write_text(code.replace("    return app.exec()", DRIVER + "\n    return app.exec()"))
    launcher = ui / "wondershot.py"
    launcher.write_text(launcher.read_text().replace("def find_update(have):", "def find_update(have):\n    return None"))
    source = (ROOT / "nx2/make_wonder.py").read_text()
    (root / "nx2/make_wonder.py").write_text(source[:source.rindex("if __name__")] + FAKE)
    current = tmp / "My Builder (test).AppImage"
    for tag, dest in (("v1.0.0", current), ("v1.0.1", tmp / "next.AppImage")):
        (root / "version.txt").write_text(tag)
        sq = tmp / (tag + ".squashfs")
        subprocess.run(["mksquashfs", app, sq, "-noappend", "-all-root", "-comp", "zstd", "-Xcompression-level",
                        "3", "-processors", "4", "-no-progress", "-quiet"], check=True)
        with image.open("rb") as original, dest.open("wb") as out, sq.open("rb") as data:
            out.write(original.read(offset))
            shutil.copyfileobj(data, out)
        dest.chmod(0o755)
    folder = tmp / "Game (test)"
    (folder / "build-workspace").mkdir(parents=True)
    for name in ("wonder", "image.bin", "wonder_vk.so", "libSDL2-2.0.so.0", "source.nup"):
        (folder / name).touch()
    (folder / "wondershot_version.txt").write_text("version=v1.0.0\ngame=source.nup\nfiles=direct\ndlss=1\n")
    config = tmp / "config/wondershot"
    config.mkdir(parents=True)
    (config / "builder.json").write_text(json.dumps(dict(game=str(folder / "source.nup"), out=str(folder),
                                                         portable=True, files="direct", dlss310916=True)))
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPIMAGE_EXTRACT_AND_RUN="1", XDG_CONFIG_HOME=str(config.parent),
               XDG_DATA_HOME=str(tmp / "data"), FIXTURE=str(tmp), HOME=str(tmp))
    subprocess.run([current, "--out", str(folder)], env=env, cwd=tmp, check=True, timeout=100)
    boots = (tmp / "starts").read_text().splitlines()
    assert [line.split()[0] for line in boots] == ["v1.0.0", "v1.0.1"], boots
    assert (tmp / "verified").exists() and (tmp / "build").exists() and not list(config.glob(".resume-*"))
    print("APPIMAGE_RESTART_PASS", boots)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="AppImage test (offline) ") as folder:
        run(Path(sys.argv[1]).resolve(), Path(folder))
