"""Build or play Wondershot from your own Switch 2 Edition dump."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = Path.home() / "Games" / "Wondershot"
sys.path.insert(0, str(ROOT / "nx2"))
import make_wonder as builder

ASSET = "Wondershot-Builder-x86_64.AppImage"


def latest(releases, have):
    """Select only the standalone Linux image published by this repository."""
    best = None
    for release in releases:
        tag = release.get("tag_name")
        if (release.get("draft") or not isinstance(tag, str) or not builder.BUILDER_TAG.fullmatch(tag)
                or not builder.newer(tag, best[0] if best else have)):
            continue
        url = f"https://github.com/{builder.REPO}/releases/download/{tag}/{ASSET}"
        for asset in release.get("assets", []):
            size, digest = asset.get("size"), asset.get("digest") or ""
            if (asset.get("name") == ASSET and asset.get("state") == "uploaded"
                    and asset.get("browser_download_url") == url and type(size) is int
                    and 0 < size <= builder.BUILDER_MAX and re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
                best = tag, url, size, digest[7:]
    return best


def install(image, update):
    tag, url, size, digest = update
    print(f"Downloading Wondershot {tag} for Linux…", flush=True)
    original = image.stat()
    with tempfile.TemporaryDirectory(dir=image.parent, prefix=".wondershot-") as tmp:
        candidate = Path(tmp) / ASSET
        sha = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=30) as response, candidate.open("xb") as out:
            while chunk := response.read(1 << 20):
                if out.tell() + len(chunk) > size:
                    raise ValueError("Download exceeds the release size")
                sha.update(chunk)
                out.write(chunk)
            if out.tell() != size or sha.hexdigest() != digest:
                raise ValueError("Linux download failed verification")
            out.flush()
            os.fsync(out.fileno())
        with candidate.open("rb") as f:
            if f.read(11) != b"\x7fELF\x02\x01\x01\x00AI\x02":
                raise ValueError("Expected a 64-bit type 2 AppImage")
        candidate.chmod((original.st_mode & 0o755) | 0o700)
        if not os.path.samestat(original, image.stat()):
            raise ValueError("Another process updated the AppImage")
        os.replace(candidate, image)


def auto_update(have):
    path = os.environ.get("APPIMAGE")
    if not path or not builder.BUILDER_TAG.fullmatch(have) or os.environ.pop("WONDERSHOT_UPDATED_TO", "") == have:
        return
    image = Path(path)
    try:
        if image.is_symlink() or not image.is_file() or image.stat().st_uid != os.getuid():
            return
        with image.open("rb") as f:
            if f.read(11) != b"\x7fELF\x02\x01\x01\x00AI\x02":
                return
        url = f"https://api.github.com/repos/{builder.REPO}/releases?per_page=30"
        with urllib.request.urlopen(url, timeout=4) as response:
            update = latest(json.load(response), have)
        if not update:
            return
        install(image, update)
        env = dict(os.environ, WONDERSHOT_UPDATED_TO=update[0])
        if not os.path.ismount(ROOT.parents[2]):
            env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
        for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "WONDERSHOT_TOOLS", "LONGSHOT_TOOLS"):
            env.pop(key, None)
        os.execve(image, [str(image), *sys.argv[1:]], env)
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException) as exc:
        print(f"Update unavailable ({exc}). Continuing with {have}.", file=sys.stderr)


def rebuild_args(folder, have):
    try:
        lines = (folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    data = dict(line.split("=", 1) for line in lines if "=" in line)
    version, mode = data.get("version", ""), data.get("files", "")
    if not (builder.BUILDER_TAG.fullmatch(version) and builder.newer(have, version) and mode in ("copy", "link")):
        return None
    game = Path(data.get("game", ""))
    if not game.is_absolute() or not game.exists():
        print("Original dump unavailable. Keeping the existing game build.", file=sys.stderr)
        return None
    return game, mode


def play(folder):
    if not all((folder / f).is_file() for f in ("wonder", "wonder_vk.so", "image.bin", "libSDL2-2.0.so.0")):
        raise SystemExit(f"No complete Wondershot build in {folder}. Run with --game first.")
    os.chdir(folder)
    for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS"):
        os.environ.pop(key, None)
    os.environ["LONGSHOT_NO_UPDATE_CHECK"] = "1"
    os.execv("./wonder", ["./wonder"])


def main():
    ap = argparse.ArgumentParser(prog=ASSET, description=__doc__)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--game", type=Path, help="Build from a .nup or extracted game directory")
    action.add_argument("--play", action="store_true", help="Play the game in --out")
    ap.add_argument("--out", type=Path, default=DEFAULT, help="Game folder (default ~/Games/Wondershot)")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--check", action="store_true", help="Check the dump without building")
    ap.add_argument("--no-update", action="store_true", help="Skip automatic downloads and rebuilds this time")
    ap.add_argument("--game-files", choices=["copy", "link"], default="link")
    a = ap.parse_args()
    folder = a.out.expanduser().resolve()
    if a.check and not a.game:
        ap.error("--check requires --game")
    have = builder.installed_version(str(ROOT))
    updates = not a.no_update and not a.check and builder.BUILDER_TAG.fullmatch(have)
    if updates:
        auto_update(have)
    gui = not a.game and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")) and shutil.which("zenity")
    resume = not a.game and (a.play or (folder / "wondershot_version.txt").is_file())
    if resume:
        rebuild = rebuild_args(folder, have) if updates else None
        if not rebuild:
            play(folder)
        a.game, a.game_files = rebuild
        print(f"Rebuilding your game for {have}…", flush=True)
    if not a.game:
        if not gui:
            ap.print_help()
            return 0
        choice = subprocess.run(["zenity", "--file-selection", "--title=Choose your Wonder Switch 2 Edition .nup",
                                 "--file-filter=*.nup *.NUP"], capture_output=True, text=True)
        if choice.returncode:
            return 0
        a.game = Path(choice.stdout.rstrip("\n"))
    game = a.game.expanduser().resolve()
    if a.jobs < 1:
        ap.error("--jobs must be positive")
    if not game.exists():
        ap.error("Game path does not exist")
    if not a.check:
        if (folder / "wonder.exe").exists():
            ap.error("Choose a separate output folder for the Linux build")
        if game == folder or (game.is_dir() and game in folder.parents) or folder in game.parents:
            ap.error("Keep the dump and output in separate folders")
        if folder.exists() and any(folder.iterdir()) and not (folder / "wondershot_version.txt").is_file():
            if any(p.name not in ("build-workspace", "build.log") for p in folder.iterdir()):
                ap.error("Choose an empty folder or an existing Wondershot build")
    cmd = [sys.executable, "-I", "-B", "-u", str(ROOT / "nx2/make_wonder.py"), "--game", str(game),
           "--out", str(folder), "--jobs", str(a.jobs), "--game-files", a.game_files]
    if a.check:
        checked = subprocess.run(cmd + ["--check"], stdout=subprocess.PIPE, text=True)
        print(checked.stdout, end="")
        return checked.returncode or int("@@check ok " not in checked.stdout)
    if not gui:
        result = subprocess.call(cmd)
        if resume and not result:
            play(folder)
        return result
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "build.log"
    with log.open("w", encoding="utf-8") as stream:
        panel = subprocess.Popen(["zenity", "--progress", "--pulsate", "--auto-close", "--no-cancel",
                                  "--title=Wondershot", "--text=Building your game. The first build can take a while."],
                                 stdin=subprocess.PIPE)
        try:
            result = subprocess.call(cmd, stdout=stream, stderr=subprocess.STDOUT)
        finally:
            panel.communicate()
    if result:
        subprocess.run(["zenity", "--error", "--no-markup", "--text=Build failed. See " + str(log)])
        return result
    play(folder)


if __name__ == "__main__":
    sys.exit(main())
