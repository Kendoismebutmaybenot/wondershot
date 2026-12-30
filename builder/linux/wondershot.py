"""Build or play Wondershot from your own Switch 2 Edition dump."""
import argparse
import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import subprocess
import stat
import time
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
# (the AppImage's mount: usr/share/longshot is two folders below it. A checkout nearer the top of the disk has no such folder)
APPDIR = ROOT.parents[min(2, len(ROOT.parents) - 1)]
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
                delta = builder.builder_asset(release, f"BuilderPatch-Linux-{have}-to-{tag}.wsdelta")
                if delta:
                    link, sha256, length = delta
                    best += ((link, length, sha256),)
    return best


def prune_old_downloads(parent, now=None):
    """Remove orphaned Linux downloads, not portable AppImages or unrelated files."""
    if not sys.platform.startswith("linux"):
        return
    now = time.time() if now is None else now
    uid = os.getuid()
    for stage in parent.iterdir():
        if not re.fullmatch(r"\.wondershot-[a-z0-9_]{8}", stage.name):
            continue
        try:
            folder = stage.lstat()
            if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != uid or now - folder.st_mtime < 86400:
                continue
            image = stage / ASSET
            if list(stage.iterdir()) != [image]:
                continue
            info = image.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or now - info.st_mtime < 86400:
                continue
            with os.fdopen(os.open(image, os.O_RDONLY | os.O_NOFOLLOW), "rb") as archive:
                if not os.path.samestat(info, os.fstat(archive.fileno())):
                    continue
                if archive.read(11) != b"\x7fELF\x02\x01\x01\x00AI\x02":
                    continue
            if os.path.samestat(folder, stage.lstat()) and os.path.samestat(info, image.lstat()):
                image.unlink()
                stage.rmdir()
        except OSError:
            pass


def download(path, asset, progress):
    url, size, digest = asset
    sha, shown = hashlib.sha256(), -1
    with urllib.request.urlopen(url, timeout=30) as response, path.open("xb") as out:
        while chunk := response.read(1 << 20):
            if out.tell() + len(chunk) > size:
                raise ValueError("Download exceeds the release size")
            sha.update(chunk)
            out.write(chunk)
            percent = 100 * out.tell() // size
            if percent != shown:
                progress(percent)
                shown = percent
        if out.tell() != size or sha.hexdigest() != digest:
            raise ValueError("Linux download failed verification")
        out.flush()
        os.fsync(out.fileno())


def reconstruct(image, patch, candidate, tag, size, expected):
    """One immutable file. Copy matching ranges and literal chunks, never extract paths."""
    with patch.open("rb") as stream, image.open("rb") as base:
        meta = json.loads(stream.readline(4 << 20))
        if (meta["target"] != tag or meta["size"] != size or meta["sha256"] != expected or
                meta["base"] != hashlib.file_digest(base, "sha256").hexdigest()):
            raise ValueError("Wrong AppImage base or target")
        sha = hashlib.sha256()
        with candidate.open("xb") as out:
            for offset, length in meta["ranges"]:
                if (type(length) is not int or type(offset) is not int or offset < -1 or
                        not 0 < length <= 1 << 20 or out.tell() + length > size):
                    raise ValueError("Bad AppImage patch range")
                if offset != -1:
                    base.seek(offset)
                block = (stream if offset == -1 else base).read(length)
                if len(block) != length:
                    raise ValueError("Truncated AppImage patch")
                sha.update(block)
                out.write(block)
            if out.tell() != size or sha.hexdigest() != expected or stream.read(1):
                raise ValueError("Reconstructed AppImage failed verification")
            out.flush()
            os.fsync(out.fileno())


def install(image, update, progress=lambda percent: None, phase=lambda name, size=0: None):
    """Replace just this AppImage after verification, with atomic full-image fallback."""
    tag, url, size, digest, *delta = update
    print(f"Downloading Wondershot {tag} for Linux…", flush=True)
    original = image.lstat()
    if not stat.S_ISREG(original.st_mode):
        raise ValueError("Expected a regular AppImage")
    with tempfile.TemporaryDirectory(dir=image.parent, prefix=".wondershot-") as tmp:
        candidate = Path(tmp) / ASSET
        if delta:
            try:
                patch = Path(tmp) / "update"
                phase("download", delta[0][1])
                download(patch, delta[0], progress)
                phase("extract")
                start = time.perf_counter()
                reconstruct(image, patch, candidate, tag, size, digest)
                print(f"AppImage verification and assembly {time.perf_counter() - start:.3f}s", flush=True)
            except (ValueError, TypeError, OSError, KeyError, OverflowError, http.client.HTTPException):
                candidate.unlink(missing_ok=True)
        if not candidate.exists():
            phase("download", size)
            download(candidate, (url, size, digest), progress)
        phase("verify")
        start = time.perf_counter()
        with candidate.open("rb") as f:
            if f.read(11) != b"\x7fELF\x02\x01\x01\x00AI\x02":
                raise ValueError("Expected a 64-bit type 2 AppImage")
        candidate.chmod((original.st_mode & 0o755) | 0o700)
        if not os.path.samestat(original, image.stat()):
            raise ValueError("Another process updated the AppImage")
        phase("install")
        os.replace(candidate, image)
        print(f"AppImage replacement {time.perf_counter() - start:.3f}s", flush=True)
        start = time.perf_counter()

    with contextlib.suppress(OSError):
        prune_old_downloads(image.parent)
    # This updater uses a temporary directory, but users may share a folder
    # with the Windows Builder. Remove its old staging root only if empty.
    with contextlib.suppress(OSError):
        (image.parent / "WondershotBuilder-updates").rmdir()
    print(f"AppImage cleanup {time.perf_counter() - start:.3f}s", flush=True)


def find_update(have):
    """(this AppImage, the newer release) when the Builder can replace itself with one, else None. Downloads nothing."""
    path = os.environ.get("APPIMAGE")
    if not path or not builder.BUILDER_TAG.fullmatch(have) or os.environ.get("RECOMPLAUNCHER") == "1":
        return None
    image = Path(path)
    try:
        if image.is_symlink() or not image.is_file() or image.stat().st_uid != os.getuid():
            return None
        with image.open("rb") as f:
            if f.read(11) != b"\x7fELF\x02\x01\x01\x00AI\x02":
                return None
        url = f"https://api.github.com/repos/{builder.REPO}/releases?per_page=30"
        with urllib.request.urlopen(url, timeout=4) as response:
            update = latest(json.load(response), have)
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException) as exc:
        print(f"Update check unavailable ({exc}). Continuing with {have}.", file=sys.stderr)
        return None
    return (image, update) if update else None


def update_now(have):
    """--update: install the newest release and start it with the rest of the command line."""
    found = find_update(have)
    if not found:
        print(f"No Builder update to install. Continuing with {have}.", flush=True)
        return
    image, update = found
    try:
        install(image, update)
        restart(image)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f"Update failed ({exc}). Continuing with {have}.", file=sys.stderr)


def restart(image, ticket=None):
    env = dict(os.environ)
    if ticket:
        env["WONDER_UPDATE_TICKET"] = ticket
    if not os.path.ismount(APPDIR):
        env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
    for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "WONDERSHOT_TOOLS", "LONGSHOT_TOOLS"):
        env.pop(key, None)
    args = [arg for arg in sys.argv[1:] if arg != "--update"]
    os.execve(image, [str(image), *args], env)


def save_ticket(config, plan):
    import secrets
    token = secrets.token_hex(16)
    config.mkdir(mode=0o700, exist_ok=True, parents=True)
    path = config / (".resume-" + token)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as output:
        json.dump(dict(plan, created=time.time()), output)
    return token


def take_ticket(config):
    token = os.environ.pop("WONDER_UPDATE_TICKET", "")
    if not re.fullmatch("[0-9a-f]{32}", token) or os.getenv("RECOMPLAUNCHER") == "1":
        return None
    path = config / (".resume-" + token)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "r") as stream:
            info = os.fstat(stream.fileno())
            if (info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode)
                    or info.st_mode & 0o077 or info.st_size > 65536):
                return None
            path.unlink()  # Only the successful unlinker may consume the ticket.
            plan = json.load(stream)
            if isinstance(plan, dict) and 0 <= time.time() - plan.pop("created") < 7200:
                return plan
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return None


def game_running(folder):
    target = (folder / "wonder").resolve()
    for entry in Path("/proc").glob("[0-9]*/exe"):
        try:
            if entry.samefile(target):
                return True
        except OSError:
            pass
    return False


def relink(folder, game=None, check_only=False):
    """nx2/make_wonder.py --relink: a direct-read install named its .nup again (the one given, or the one inside the folder that
    is the very one it was built from), nothing built. (whether it worked, what it said)"""
    said = io.StringIO()
    failed = False
    try:
        with contextlib.redirect_stdout(said):
            builder.relink(str(folder), str(game) if game else None, check_only)
    except SystemExit:
        failed = True   # (fail(): its words are the @@error line)
    except OSError as exc:
        return False, str(exc)
    for line in reversed(said.getvalue().splitlines()):
        for tag in ("@@error ", "@@relink ok "):
            if line.startswith(tag):
                return not failed, line[len(tag):]
    return not failed, ""


def pending(folder, have):
    """The install's version file, when this Builder is newer than the install and can rebuild it; else None"""
    try:
        lines = (folder / "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    data = dict(line.split("=", 1) for line in lines if "=" in line)
    version, mode = data.get("version", ""), data.get("files", "")
    if not (builder.BUILDER_TAG.fullmatch(version) and builder.newer(have, version) and mode in ("copy", "link", "direct")):
        return None
    return data


def rebuild_args(folder, have, *, include_fsr4=False):
    data = pending(folder, have)
    if not data:
        return None
    mode = data["files"]
    game = Path(data.get("game", ""))
    if mode == "direct" and data.get("game") and not game.is_absolute():
        game = folder / game   # (a .nup inside the install folder is named from it, wherever the folder is now)
    if mode == "direct" and data.get("game") and not game.exists():
        # (the install lost its .nup: the one inside the folder that is the very one it was built from is taken, and no other)
        found, said = relink(folder)
        if found:
            return rebuild_args(folder, have, include_fsr4=include_fsr4)   # (its stamp names the .nup now)
        print(said, file=sys.stderr)
    if not game.is_absolute() or not game.exists():
        print("Original dump unavailable. Keeping the existing game build.", file=sys.stderr)
        return None
    return (game, mode, data.get("fsr4") == "1") if include_fsr4 else (game, mode)


def keep_choices(a, stamp):
    """A rebuild takes the NVIDIA choices the install was built with (its version file's dlss=, dlssd= and dlssg= lines)"""
    a.accept_nvidia_license |= stamp.get("dlss") == "1"
    a.ray_reconstruction |= stamp.get("dlssd") == "1"
    a.frame_generation |= stamp.get("dlssg") == "1"


def play(folder):
    if not recover(folder):
        raise SystemExit(1)
    if not all((folder / f).is_file() for f in ("wonder", "wonder_vk.so", "image.bin", "libSDL2-2.0.so.0")):
        raise SystemExit(f"No complete Wondershot build in {folder}. Run with --game first.")
    os.chdir(folder)
    for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS"):
        os.environ.pop(key, None)
    os.environ["LONGSHOT_NO_UPDATE_CHECK"] = "1"
    os.execv("./wonder", ["./wonder"])


def build_command(a, folder, game, mode):
    cmd = [sys.executable, "-I", "-B", "-u", str(ROOT / "nx2/make_wonder.py"), "--game", str(game),
           "--out", str(folder), "--jobs", str(a.jobs), "--game-files", mode]
    if a.enable_linux_fsr4:
        cmd.append("--enable-linux-fsr4")
    if a.accept_nvidia_license:
        cmd.append("--accept-nvidia-license")
        if a.ray_reconstruction:
            cmd.append("--ray-reconstruction")
        if a.frame_generation:
            cmd.append("--frame-generation")
    if a.work:
        cmd.extend(["--work", str(a.work.resolve())])
    return cmd


def desktop():
    return bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY") or os.getenv("QT_QPA_PLATFORM"))


def recover(folder):
    """An install an update was stopped in the middle of is put back before anything reads it. False when it could not be"""
    if not os.path.lexists(folder / ".wondershot-game.rollback"):
        return True
    try:
        builder.recover_install(str(folder), builder.GAME_OUTPUTS, "game")
    except SystemExit:
        return False   # (fail() has said why, as its @@error line)
    except OSError as exc:
        print(f"The game could not be restored after an interrupted update ({exc}).", file=sys.stderr)
        return False
    return True


def profile_id(value):
    if not re.fullmatch(r"default|[0-9a-f]{16}", value):
        raise argparse.ArgumentTypeError("Invalid Wondershot profile ID")
    return value


def main():
    ap = argparse.ArgumentParser(prog=ASSET, description=__doc__)
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--game", type=Path, help="Build from a .nup or extracted game directory")
    action.add_argument("--play", action="store_true", help="Play the game in --out")
    ap.add_argument("--out", type=Path, default=DEFAULT, help="Game folder (default ~/Games/Wondershot)")
    ap.add_argument("--profile", type=profile_id, help="Play as this Wondershot user ID")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--check", action="store_true", help="Check the dump without building")
    ap.add_argument("--update", action="store_true", help="Install a newer Builder release first, if there is one")
    ap.add_argument("--no-update", action="store_true", help="Skip the update check and automatic rebuild this time")
    ap.add_argument("--enable-linux-fsr4", action="store_true", help="Install the optional bundled Linux FSR 4 provider")
    ap.add_argument("--accept-nvidia-license", action="store_true", help="Accept the NVIDIA RTX SDK licence and enable DLSS")
    ap.add_argument("--ray-reconstruction", action="store_true",
                    help="With --accept-nvidia-license: install NVIDIA's DLSS Ray Reconstruction too (about 48 MB)")
    ap.add_argument("--frame-generation", action="store_true",
                    help="With --accept-nvidia-license: install NVIDIA's DLSS Frame Generation too")
    action.add_argument("--ray-reconstruction-only", action="store_true",
                        help="Add (with --ray-reconstruction) or remove Ray Reconstruction in --out; nothing is compiled")
    ap.add_argument("--game-files", choices=["copy", "link", "direct"], default="link",
                    help="link (default): read the dump where it is; copy: copy romfs and dlc into the game folder; "
                         "direct (.nup only): unpack nothing, the game reads its files from the .nup")
    ap.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--relink", action="store_true",
                    help="a direct-read install whose .nup moved: name it again, build nothing (--game: the .nup to use; "
                         "without it the only copy inside --out)")
    ap.add_argument("--check-relink", action="store_true", help="only say whether --relink would work")
    a = ap.parse_args()
    if a.profile:
        os.environ["WONDERSHOT_PROFILE"] = a.profile   # (inherited by the game, and by a restart after an update)
    folder = a.out.expanduser().resolve()
    if a.relink or a.check_relink:
        if a.relink and a.check_relink:
            ap.error("--relink and --check-relink are one or the other")
        worked, said = relink(folder, a.game.expanduser().resolve() if a.game else None, a.check_relink)
        print(said, file=sys.stdout if worked else sys.stderr)
        return 0 if worked else 1
    if a.ray_reconstruction_only:
        cmd = [sys.executable, "-I", "-B", "-u", str(ROOT / "nx2/make_wonder.py"), "--ray-reconstruction-only", "--out",
               str(folder)]
        if a.accept_nvidia_license:
            cmd.append("--accept-nvidia-license")
        if a.ray_reconstruction:
            cmd.append("--ray-reconstruction")
        return subprocess.call(cmd)
    if a.check and not a.game:
        ap.error("--check requires --game")
    have = builder.installed_version(str(ROOT))
    if a.update and (a.no_update or a.check):
        ap.error("--update cannot be combined with --no-update or --check")
    updates = (os.environ.get("RECOMPLAUNCHER") != "1" and not a.no_update and not a.check
               and builder.BUILDER_TAG.fullmatch(have))
    if not a.game and not a.play and desktop():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import wonder_gui
        return wonder_gui.run(sys.modules[__name__], a, have, updates)
    if os.getenv("WONDER_UPDATE_TICKET"):
        # A desktop resume must never fall through to the command-line play path.
        print("Reopen the Builder on the desktop to finish updating the game.", file=sys.stderr)
        return 1
    if not a.game and not a.check and not recover(folder):
        return 1
    # A front end shows nothing while --play updates: a progress window does, where there is a desktop for it
    if a.play and updates and desktop() and (a.update or pending(folder, have)):
        import importlib
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            ui = importlib.import_module("wonder_update_ui")
            if ui.available():
                return ui.run(sys.modules[__name__], a, folder, have, updates)
        except ImportError as exc:
            print(f"No progress window ({exc}).", file=sys.stderr)
    if a.update:
        update_now(have)
    resume = not a.game and (a.play or (folder / "wondershot_version.txt").is_file())
    if resume:
        rebuild = rebuild_args(folder, have, include_fsr4=True) if updates else None
        if not rebuild:
            play(folder)
        a.game, a.game_files, had_fsr4 = rebuild
        a.enable_linux_fsr4 |= had_fsr4
        keep_choices(a, pending(folder, have) or {})
        print(f"Rebuilding your game for {have}…", flush=True)
    if not a.game:
        ap.print_help()
        return 0
    game = a.game.expanduser().resolve()
    if a.jobs < 1:
        ap.error("--jobs must be positive")
    if not game.exists():
        ap.error("Game path does not exist")
    if not a.check:
        if (folder / "wonder.exe").exists():
            ap.error("Choose a separate output folder for the Linux build")
        direct = a.game_files == "direct"   # (its .nup may be inside the game folder: both can then be moved)
        if game == folder or (game.is_dir() and game in folder.parents) or (folder in game.parents and not direct):
            ap.error("Keep the dump and output in separate folders")
        if folder.exists() and any(folder.iterdir()) and not (folder / "wondershot_version.txt").is_file():
            if any(p.name not in ("build-workspace", "build.log") and not (direct and (p == game or p in game.parents))
                   for p in folder.iterdir()):
                ap.error("Choose an empty folder or an existing Wondershot build")
    cmd = build_command(a, folder, game, a.game_files)
    if a.check:
        checked = subprocess.run(cmd + ["--check"], stdout=subprocess.PIPE, text=True)
        print(checked.stdout, end="")
        return checked.returncode or int("@@check ok " not in checked.stdout)
    result = subprocess.call(cmd)
    if resume and not result:
        play(folder)
    return result


if __name__ == "__main__":
    sys.exit(main())
