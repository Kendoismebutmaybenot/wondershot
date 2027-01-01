"""Wondershot: a game folder from the player's own copy of Super Mario Bros. Wonder - Nintendo Switch 2 Edition. What the builder app
(builder/WondershotBuilder) runs:

    python -I nx2/make_wonder.py --check --game <.nup or folder>
    python -I nx2/make_wonder.py --game <.nup or folder> --out <folder> [--work <folder>] [--tools <folder>] [--jobs <n>]
                                 [--game-files link|copy|direct] [--accept-nvidia-license [--ray-reconstruction] [--frame-generation]] [--accept-intel-license (Windows)]
                                 [--accept-amd-license [--fsr-frame-generation] (Windows) | --enable-linux-fsr4 (Linux)]
    ... --ray-reconstruction-only --out <folder> [--accept-nvidia-license --ray-reconstruction]   (add or remove it; no compile)
    python -I nx2/make_wonder.py --check-update                      (is there a newer Wondershot release on GitHub?)
    python -I nx2/make_wonder.py --update-builder <tag>              (install and report the new Builder app's path)
    ... --update-to <tag> --update-url <url>                         (with a build: the release's sources are installed, then a new
                                 Python runs their own make_wonder.py for the build, with the same arguments and no update ones)
    python -I nx2/make_wonder.py --hdr-only --out <folder>            (only the HDR shaders, for a folder built already)
    python -I nx2/make_wonder.py --relink --out <folder> [--game <.nup>]  (a direct-read folder whose .nup moved: the .nup it was
                                 built from, given or found inside the folder, is named again; nothing is built or unpacked)
    python -I nx2/make_wonder.py --check-relink --out <folder> [--game <.nup>]   (the same, only said: @@relink ok|bad <text>)

--game is the game's .nup, or a folder holding its exefs/ and romfs/ (and dlc/romfs, with the Rosalina and Bellabel Park
content, when the player has it). The folder is read in place; nothing of it is copied into the repository, and no game data ever
comes with the tools. The folder made holds wonder.exe and all it needs: started with a double click.

The steps are the ones the author ran by hand: the build tools (tools.lock: the compiler, the libraries), the game's files, the
translation of its code (nx2/lift.py), the compile (nx2/build.py), and the game folder put together. Lines the app reads, each on its
own line of stdout:

    @@stage <id> <text>      a step begins: tools, dump, lift, compile, files (copy mode), layer (an add-on put over
                             the romfs), assemble, hdr, finish
    @@progress <0..1>        how far the whole build is
    @@files <done> <total>   completed compilation jobs, including cache hits
    @@eta <seconds>          the compile's time left
    @@check <ok|bad> <text>  (--check) the answer
    @@relink ok <text>       (--relink, --check-relink) the answer; a refusal is an @@error line
    @@update <available|current|dev|unknown> <tag> <url>   (--check-update) the answer
    @@builder-update <tag>  (--check-update) a newer Builder app is available
    @@builder-ready <exe>   (--update-builder) the new Builder app
    @@done <folder>          finished
    @@error <text>           stopped
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = [sys.executable, "-I", "-u", "-X", "utf8"]
LINUX = sys.platform == "linux"
EXE, VK = ("longshot", "longshot_vk.so") if LINUX else ("wonder.exe", "wonder_vk.dll")
# (the build the patches were made from: the Switch 2 Edition's main module. The hooks are keyed to its addresses)
SUPPORTED_BUILD = "ec47e6f8"

# the share of the whole build each step is, for the bar
SPAN = {"keep": (0.00, 0.03), "update": (0.00, 0.03), "tools": (0.03, 0.07), "dump": (0.07, 0.13), "lift": (0.13, 0.30), "compile": (0.30, 0.90),
        "files": (0.90, 0.92), "layer": (0.92, 0.94), "assemble": (0.94, 0.955), "hdr": (0.955, 0.97),
        "shader-census": (0.97, 0.98), "shaders": (0.98, 0.995)}
LIFT_STEPS = 7   # (nx2/lift.py's "lift: <step> in <s>" lines)
prepare_title = None


def say(*words):
    print(" ".join(str(w) for w in words), flush=True)


def fail(text):
    say("@@error", text)
    sys.exit(1)


def stage(name, text):
    global prepare_title
    if prepare_title is not None:
        prepare_title = text
    say("@@stage", name, text)
    progress(name, 0.0)


def progress(name, fraction):
    lo, hi = SPAN.get(name, (1.0, 1.0))
    value = "%.4f" % (lo + (hi - lo) * max(0.0, min(1.0, fraction)))
    if prepare_title is not None:
        say("progress", value, prepare_title)
    else:
        say("@@progress", value)


def run(cmd, env=None, on_line=None, cwd=ROOT):
    """A child process whose lines come to on_line (and to the log); raises SystemExit with its tail when it fails"""
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    tail = []
    reason = ''
    for line in p.stdout:
        line = line.rstrip("\r\n")
        if line.startswith("@@"):
            if line.startswith("@@error "):
                reason = line[len("@@error "):].strip() or reason
            if on_line:
                on_line(line)
            continue
        say(line)
        tail = (tail + [line])[-12:]
        if on_line:
            on_line(line)
    p.stdout.close()
    if p.wait() != 0:
        if reason:
            fail(reason)
        fail("%s stopped (exit code %d). The last lines:\n%s" % (os.path.basename(next((c for c in cmd if c.endswith(".py")), cmd[0])),
                                                                 p.returncode, "\n".join(tail)))


# ---- the game ----
def read_head(path, n=0x60):
    with open(path, "rb") as f:
        return f.read(n)


def module_id(main):
    head = read_head(main)
    if head[:4] != b"NSO0":
        return None
    return head[0x40:0x60].hex()


def dump_folders(game):
    """(exefs, romfs, dlc romfs or None) of a folder dump; None for each that is not there"""
    exefs, romfs = os.path.join(game, "exefs"), os.path.join(game, "romfs")
    dlc = os.path.join(game, "dlc", "romfs")
    return (exefs if os.path.isdir(exefs) else None, romfs if os.path.isdir(romfs) else None, dlc if os.path.isdir(dlc) else None)


HEAP_DEFS = ("Product.Nin_Ounce_NVN2.HeapDef.byml.zs", "Default.Nin_Ounce_NVN2.HeapDef.byml.zs")


def has_heap_def(romfs):
    """The game needs its Switch 2 heap sizes to finish starting."""
    heap_dir = os.path.join(romfs, "System", "HeapSize")
    return any(os.path.isfile(lp(os.path.join(heap_dir, name))) for name in HEAP_DEFS)


UPGRADE_VERSION = "System/AocUpgradeVersion.txt"


def upgrade_number(text):
    """AocUpgradeVersion.txt's number (1 in the Switch 2 Edition's own romfs, 3 in the add-on of game version 1.2.1), or None"""
    text = bytes(text or b"").strip()
    return int(text) if text.isdigit() and len(text) < 9 else None


def upgrade_version(romfs):
    try:
        with open(lp(os.path.join(romfs, *UPGRADE_VERSION.split("/"))), "rb") as f:
            return upgrade_number(f.read(64))
    except OSError:
        return None


def addon_is_newer(have, addon):
    """An add-on newer than the Switch 2 files the romfs has already. Its files go over the romfs's too: they are the ones made
    for this version of the game, and some are in no other place (Thai's texts and font)"""
    return have is not None and addon is not None and addon > have


def needs_layering(romfs, dlc):
    """A dump unpacked title by title: romfs is the Switch 1 game's, and the Switch 2 Edition's own files (its heap definition,
    the Nin_Ounce_NVN2 assets, newer copies of many others) are in the add-on 010015100B515001, which says so with
    System/AocUpgradeVersion.txt. A .nup's romfs has an add-on's files over the game's already, which a newer add-on goes over
    in turn (addon_is_newer). For both the build puts it over them in the game folder (layer_romfs). The player's dump is never
    written."""
    if not dlc or not has_heap_def(dlc) or not os.path.isfile(lp(os.path.join(dlc, *UPGRADE_VERSION.split("/")))):
        return False
    return not has_heap_def(romfs) or addon_is_newer(upgrade_version(romfs), upgrade_version(dlc))


def has_heap_names(names):
    return any("System/HeapSize/" + name in names for name in HEAP_DEFS)


def names_need_layering(romfs, dlc, versions=(None, None)):
    """needs_layering, for the file names of a .nup's titles and the numbers in their AocUpgradeVersion.txt"""
    if not dlc or not has_heap_names(dlc) or UPGRADE_VERSION not in dlc:
        return False
    return not has_heap_names(romfs) or addon_is_newer(*versions)


def romfs_boot_error(romfs, dlc=None):
    if has_heap_def(romfs) or needs_layering(romfs, dlc):
        return None
    return HEAP_ERROR


HEAP_ERROR = ("This RomFS is missing the Switch 2 heap definition (System/HeapSize/%s or %s). "
            "Wondershot cannot start without it. Select a complete Switch 2 Edition dump or its .nup." % HEAP_DEFS)


def nup_tools():
    sys.path.insert(0, HERE)
    import nup
    return nup


def nup_build_id(n, title):
    """The build id of the title's executable, read from the .nup without extracting it; None when it is not a module"""
    for name, record in n.walk(title["exefs"]):
        if name == "main":
            head = n.head(record, 0x60, name)
            return head[0x40:0x60].hex() if len(head) == 0x60 and head[:4] == b"NSO0" else None
    return None


def check(game, work, tools):
    """@@check ok|bad: is this the game, and a version the tools can read"""
    if os.path.isdir(game):
        exefs, romfs, dlc = dump_folders(game)
        if not exefs or not romfs:
            say("@@check", "bad", "This folder has no exefs and romfs folders. Choose the one with the game's files in it, or its .nup file.")
            return
        main = os.path.join(exefs, "main")
        if not os.path.exists(main):
            say("@@check", "bad", "There is no exefs\\main in this folder: it isn't a game dump.")
            return
        bid = module_id(main)
        if bid is None:
            say("@@check", "bad", "exefs\\main isn't a game executable the tools can read (it may be compressed: use the game's .nup instead).")
            return
        if not bid.startswith(SUPPORTED_BUILD):
            say("@@check", "bad", "This is build %s. Wondershot is made for build %s of the Switch 2 Edition." % (bid[:8], SUPPORTED_BUILD))
            return
        error = romfs_boot_error(romfs, dlc)
        if error:
            say("@@check", "bad", error)
            return
        extra = " With the Rosalina and Bellabel Park content." if dlc else " Without the Rosalina and Bellabel Park content (no dlc\\romfs)."
        if needs_layering(romfs, dlc):
            extra += " The Switch 2 Edition's newest files are in the add-on: the build puts them over the romfs in the game folder."
        say("@@check", "ok", "Super Mario Bros. Wonder – Nintendo Switch 2 Edition, build %s.%s" % (bid[:8], extra))
        return
    if not os.path.isfile(game) or not game.lower().endswith(".nup"):
        say("@@check", "bad", "Choose a folder with your game's exefs and romfs, or the game's .nup file.")
        return
    _nup = nup_tools()
    try:
        n = _nup.Nup(game)
    except (OSError, ValueError, SystemExit, IndexError) as error:
        say("@@check", "bad", "This .nup could not be read (%s)." % (str(error) or type(error).__name__))
        return
    try:
        ids = ["%016x" % t["id"] for t in n.titles]
        # (the Switch 2 Edition's program is 040015100b514001. A package with only 010015100b514000 is the Switch 1 game, which
        # circulates under the Switch 2 Edition's name)
        found = _nup.wonder_titles(n)   # (the title the build compiles and reads: the same choice)
        switch1 = any(i[:13] == "010015100b514" and i[13:] == "000" for i in ids)
        bid = nup_build_id(n, found[0]) if found else None
    except (OSError, ValueError, SystemExit, IndexError) as error:
        say("@@check", "bad", "This .nup could not be read (%s)." % (str(error) or type(error).__name__))
        return
    finally:
        n.f.close()
    if not found and switch1:
        say("@@check", "bad", "This .nup is the Nintendo Switch 1 version of Super Mario Bros. Wonder (title 010015100B514000), "
            "whatever its file name says. Wondershot is made from the Nintendo Switch 2 Edition, whose own package has the title "
            "040015100B514001. A Switch 1 package cannot be used.")
        return
    if not found:
        say("@@check", "bad", "This .nup isn't Super Mario Bros. Wonder – Nintendo Switch 2 Edition (it holds %s)." % ", ".join(ids))
    elif bid is None:
        say("@@check", "bad", "The .nup's exefs/main isn't a game executable the tools can read.")
    elif not bid.startswith(SUPPORTED_BUILD):
        say("@@check", "bad", "This is build %s. Wondershot is made for build %s of the Switch 2 Edition." % (bid[:8], SUPPORTED_BUILD))
    else:
        extra = (" Reading from the .nup includes the Rosalina and Bellabel Park content; Copy and Link extract the game only."
                 if found[1] else "")
        say("@@check", "ok", "Super Mario Bros. Wonder – Nintendo Switch 2 Edition (.nup), build %s.%s" % (bid[:8], extra))


# ---- releases of the port (github.com/Kendoismebutmaybenot/wondershot) ----
REPO = "Kendoismebutmaybenot/wondershot"
# what a release replaces under the tools folder: the sources the build reads. third_party merges (its prebuilt files from tools.lock
# live in the same folders); the rest is swapped whole, the old one put back when the new one cannot be copied
UPDATE_DIRS = ("gpu", "host", "nx2", "scripts", "third_party", "assets/profiles", "assets/pipeline_states", "builder/setup")
UPDATE_FILES = ("tools.lock", "requirements.txt", "LICENSE", "README.md")
UPDATE_HOSTS = ("api.github.com", "github.com", "codeload.github.com")
UPDATE_MAX = 600 << 20   # cap on a source archive
BUILDER_MAX = 1900 << 20   # cap on a Builder package (it carries every build tool; a GitHub release file is at most 2 GiB)
BUILDER_TAG = re.compile(r"v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.?\d+)?")


def read_version(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.readline().strip() or "dev"
    except OSError:
        return "dev"


def installed_version(tools):
    return read_version(os.path.join(tools, "version.txt"))


PRE_STAGES = ("alpha", "beta", "rc")   # (a pre-release's kinds, in order: v1.0.0-alpha2 < -beta1 < -rc1 < v1.0.0)


def version_key(tag):
    """(numbers, final, stage, its number) of v1.2.3, v1.2.3-alpha2 or 1.2.3-rc1: pre-releases come before their release, in
    PRE_STAGES order, then by their number"""
    m = re.match(r"v?(\d+(?:\.\d+)*)(.*)$", tag.strip())
    if not m:
        return None
    numbers = tuple(int(n) for n in m.group(1).split("."))
    pre = m.group(2).lstrip("-+.").strip().lower()
    if not pre:
        return (numbers, 1, 0, 0)
    pm = re.match(r"([a-z]*)\.?(\d*)", pre)
    stage = PRE_STAGES.index(pm.group(1)) if pm.group(1) in PRE_STAGES else 0
    return (numbers, 0, stage, int(pm.group(2) or 0))


def newer(tag, have):
    a, b = version_key(tag), version_key(have)
    if a is None:
        return False
    return b is None or a > b


def github_json(url):
    import json
    req = urllib.request.Request(url, headers={"User-Agent": "WondershotBuilder", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def builder_release(app):
    if not os.path.isfile(os.path.join(app, "WondershotBuilder.exe")):
        return "dev"
    return read_version(os.path.join(app, "builder_version.txt"))


def builder_asset(release, name=None):
    tag = release.get("tag_name", "")
    if release.get("draft") or not isinstance(tag, str) or not BUILDER_TAG.fullmatch(tag):
        return None
    if name is None:
        # The full Windows package gained a platform name in v0.5.3. Older releases
        # only had the generic ZIP. Explicit delta lookups must never fall back.
        for filename in ("WondershotBuilder-Windows-x64-%s.zip", "WondershotBuilder-%s.zip"):
            asset = builder_asset(release, filename % tag)
            if asset is not None:
                return asset
        return None
    url = "https://github.com/%s/releases/download/%s/%s" % (REPO, tag, name)
    for asset in release.get("assets", []):
        digest, size = asset.get("digest") or "", asset.get("size")
        if (asset.get("name") == name and asset.get("state") == "uploaded" and asset.get("browser_download_url") == url
                and isinstance(digest, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
                and type(size) is int and 0 < size <= BUILDER_MAX):
            return url, digest[7:], size
    return None


def check_update(tools):
    """@@update available <tag> <sources url> | current <tag> | dev | unknown <why>: a newer release of the port than this one?"""
    have = installed_version(tools)
    app_version = builder_release(os.path.dirname(tools))
    if have == app_version == "dev":
        say("@@update", "dev")
        return
    try:
        # (every release, pre-releases too: GitHub's /releases/latest leaves those out, and the alphas are pre-releases)
        releases = github_json("https://api.github.com/repos/%s/releases?per_page=30" % REPO)
    except urllib.error.HTTPError as error:
        if error.code == 404:   # (no such repository yet)
            say("@@update", "current", have)
        else:
            say("@@update", "unknown", "GitHub said %d" % error.code)
        return
    except (OSError, ValueError) as error:
        say("@@update", "unknown", str(error).replace("\n", " "))
        return
    tag, url, app_tag = "", "", ""
    for release in releases if isinstance(releases, list) else []:
        t, u = str(release.get("tag_name", "")), str(release.get("zipball_url", ""))
        if release.get("draft") or not t or version_key(t) is None:
            continue
        if u and (not tag or newer(t, tag)):
            tag, url = t, u
        if app_version != "dev" and newer(t, app_tag or app_version) and builder_asset(release):
            app_tag = t
    if app_tag:
        say("@@builder-update", app_tag)
    if have == "dev":
        say("@@update", "dev")
    elif tag and url and newer(tag, have):
        say("@@update", "available", tag, url)
    else:
        say("@@update", "current", have)


def _reserved_builder_name(name):
    """Reject names Windows cannot safely create, including on Python before 3.13."""
    import ntpath

    isreserved = getattr(ntpath, "isreserved", None)
    if isreserved is not None:
        return isreserved(name)
    if name.endswith((" ", ".")) or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name):
        return True
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}:
        return True
    return len(stem) == 4 and stem[:3] in {"COM", "LPT"} and stem[3] in "123456789\u00b9\u00b2\u00b3"


def extract_builder(archive, dest):
    """Unpack the package's single top folder into an empty staging directory."""
    import stat

    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        if not entries or sum(e.file_size for e in entries) > 3 * BUILDER_MAX:
            raise ValueError("The Builder ZIP is empty or expands beyond the update size limit.")
        root = entries[0].filename.split("/")[0]
        last = -1
        for index, entry in enumerate(entries):
            percent = index * 100 // len(entries)
            if percent != last:
                say("@@builder-progress", "Unpacking", str(percent) + "%")
                last = percent
            parts = entry.filename.rstrip("/").split("/")
            if (parts[0] != root or any(not p or p in (".", "..") or "\\" in p or _reserved_builder_name(p) for p in parts)
                    or stat.S_ISLNK(entry.external_attr >> 16) or (len(parts) == 1 and not entry.is_dir())):
                raise ValueError("The Builder ZIP has an invalid file path.")
            target = os.path.join(dest, *parts[1:])
            if entry.is_dir():
                os.makedirs(target, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with package.open(entry) as source, open(target, "xb") as output:
                    shutil.copyfileobj(source, output)


def install_builder(tools, tag):
    app = os.path.dirname(tools)
    have = builder_release(app)
    if have == "dev" or not BUILDER_TAG.fullmatch(tag) or not newer(tag, have):
        raise ValueError("This is not a newer packaged Wondershot Builder release.")
    release = github_json("https://api.github.com/repos/%s/releases/tags/%s" % (REPO, tag))
    asset = builder_asset(release) if release.get("tag_name") == tag else None
    if asset is None:
        raise ValueError("GitHub has no verified Builder ZIP for %s." % tag)
    if os.path.isfile(os.path.join(app, "builder-manifest.json")):
        sys.path.insert(0, HERE)
        import builder_manifest as manifest
        delta = builder_asset(release, manifest.asset_name(have, tag))
        if delta:
            try:
                return _stage_builder(app, tag, delta, have)
            except (ValueError, OSError, zipfile.BadZipFile, EOFError, RuntimeError) as error:
                say("@@builder-progress", "Using full Builder ZIP:", str(error).splitlines()[0])
    return _stage_builder(app, tag, asset)


def _stage_builder(app, tag, asset, base=None):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from urllib.parse import urlparse

    url, expected_hash, size = asset
    root = os.path.dirname(app)
    if os.path.basename(root) != "WondershotBuilder-updates":
        root = os.path.join(root, "WondershotBuilder-updates")
    # A finishing Builder can remove the empty staging root between mkdir and mkdtemp.
    # Once our download directory exists, its non-recursive cleanup cannot remove it.
    for attempt in range(3):
        os.makedirs(root, exist_ok=True)
        # (the staging folder itself must not be a link or junction; comparing against its resolved parent lets
        # 8.3 short names and other spellings of the path above it through)
        parent = os.path.realpath(os.path.dirname(os.path.abspath(root)))
        if os.path.normcase(os.path.realpath(root)) != os.path.normcase(os.path.join(parent, os.path.basename(root))):
            raise ValueError("The Builder staging folder is redirected.")
        try:
            download = TemporaryDirectory(prefix="download-", dir=root)
            break
        except FileNotFoundError:
            if attempt == 2:
                raise
    with download as temp:
        say("@@builder-staging", os.path.basename(temp))
        archive = os.path.join(temp, "builder.zip")
        req = urllib.request.Request(url, headers={"User-Agent": "WondershotBuilder"})
        say("@@phase download")
        digest, got = hashlib.sha256(), 0
        with urllib.request.urlopen(req, timeout=60) as response, open(archive, "wb") as output:
            address = urlparse(response.geturl())
            if address.scheme != "https" or address.hostname not in ("github.com", "release-assets.githubusercontent.com",
                                                                       "objects.githubusercontent.com"):
                raise ValueError("The Builder ZIP download left GitHub.")
            last = -1
            while chunk := response.read(1 << 20):
                got += len(chunk)
                if got > size:
                    raise ValueError("The Builder ZIP is larger than GitHub reported.")
                digest.update(chunk)
                output.write(chunk)
                say("@@bytes", got, size)
                percent = got * 100 // size
                if percent != last:
                    say("@@builder-progress", "Downloading", str(percent) + "%")
                    last = percent
        say("@@phase verify")
        if got != size or digest.hexdigest() != expected_hash:
            raise ValueError("The Builder ZIP did not match GitHub's SHA-256 and size.")
        staged = os.path.join(temp, "unpacked")
        start = time.perf_counter()
        say("@@phase extract")
        extract_builder(archive, staged)
        say("@@builder-timing unpack %.3fs" % (time.perf_counter() - start))
        needed = ["WondershotBuilder.dll", "WondershotBuilder.runtimeconfig.json", "tools/nx2/make_wonder.py"]
        if base:
            import builder_manifest
            start = time.perf_counter()
            say("@@builder-progress", "Verifying installed files…")
            builder_manifest.prepare_patch(Path(staged), Path(app), base, tag)
            say("@@builder-timing base %.3fs" % (time.perf_counter() - start))
        else:
            needed.append("tools/python/python.exe")
            if os.path.exists(os.path.join(staged, "builder-base.json")):
                raise ValueError("Expected the full Builder package.")
        if (builder_release(staged) != tag or installed_version(os.path.join(staged, "tools")) != tag
                or not all(os.path.isfile(os.path.join(staged, p)) for p in needed)):
            raise ValueError("The ZIP does not contain a complete Builder for %s." % tag)
        dest = os.path.join(root, "%s-%s" % (tag, os.path.basename(temp).removeprefix("download-")))
        os.rename(staged, dest)
    say("@@builder-ready", os.path.join(dest, "WondershotBuilder.exe"))


SOURCE_OUTPUTS = UPDATE_DIRS + UPDATE_FILES + ("version.txt",)
# Only Builder-owned outputs. Never roll back saves, profiles, options, mods or shared caches.
GAME_OUTPUTS = (
    "wonder.exe", "wonder_vk.dll", "wonder", "wonder_vk.so", "image.bin", "wondershot.bmp",
    "SDL2.dll", "SDL3.dll", "libSDL2-2.0.so.0", "renhdrum.dll", "renhdrum.so", "ngx",
    "wondershot_romfs.idx", "wondershot_dlc.idx", "romfs", "dlc", ".wondershot-assets-v1.json",
    "prompts", "wide_ui", "quit_ui", "title_ui", "thai", "shader_overrides/hdr",
    "amd_fidelityfx_upscaler_vk.so", "LICENSES-Wondershot-FSR4-Linux.txt",
    "amd_fidelityfx_upscaler_vk.dll", "amd_fidelityfx_upscaler_dx12.dll", "libxess.dll",
    "wondershot_pipeline_states_shipped.bin", "wondershot_version.txt",
)


@contextmanager
def install_lock(folder, kind):
    # A second Builder must never mistake a live transaction for an interrupted one.
    with open(os.path.join(folder, ".wondershot-" + kind + ".lock"), "a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if os.name == "nt" or isinstance(error, BlockingIOError):   # (some network shares have no locks at all)
                fail("Another Builder is installing this update. Try again when it finishes.")
        yield


def snapshot_file(src, dst):
    # apply_assets and layer_romfs replace files instead of writing through links.
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def restore_outputs(folder, names, backup):
    if not os.path.isfile(os.path.join(backup, "owned")):
        fail("Unrecognized update backup. No files were changed.")
    if not os.path.isfile(os.path.join(backup, "ready")):
        return
    for name in names:
        old, dest = os.path.join(backup, name), os.path.join(folder, name)
        if "/" in name and (is_link(os.path.dirname(old)) or is_link(os.path.dirname(dest))):
            fail("An update destination is redirected: " + name)
        missing = old + ".absent"
        if not os.path.lexists(old) and not os.path.isfile(missing):
            continue  # Already put back before a second interruption.
        if os.path.isfile(old) and not is_link(old) and not is_link(dest):
            os.replace(old, dest)
            continue
        if os.path.lexists(dest):
            if os.path.isjunction(dest):
                os.rmdir(dest)
            elif os.path.islink(dest) or not os.path.isdir(dest):
                os.unlink(dest)
            else:
                shutil.rmtree(dest)
        if os.path.lexists(old):
            os.replace(old, dest)
        else:
            os.unlink(missing)
    os.unlink(os.path.join(backup, "ready"))


def recover_install(folder, names, kind):
    backup = os.path.join(folder, ".wondershot-" + kind + ".rollback")
    if not os.path.lexists(backup):
        return
    with install_lock(folder, kind):
        if is_link(backup):
            fail("The update backup folder is redirected.")
        restore_outputs(folder, names, backup)
        if os.path.isdir(backup) and os.path.isfile(os.path.join(backup, "owned")):
            shutil.rmtree(backup)


@contextmanager
def install_transaction(folder, names, kind, enabled=True):
    if not enabled:
        yield
        return
    backup = os.path.join(folder, ".wondershot-" + kind + ".rollback")
    with install_lock(folder, kind):
        os.mkdir(backup)
        try:
            open(os.path.join(backup, "owned"), "xb").close()
            for name in names:
                src, dst = os.path.join(folder, name), os.path.join(backup, name)
                if "/" in name and is_link(os.path.dirname(src)):
                    fail("An update destination is redirected: " + name)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if not os.path.lexists(src):
                    open(dst + ".absent", "xb").close()
                elif is_link(src):
                    if name not in ("romfs", "dlc") or not junction(dst, os.path.realpath(src)):
                        fail("Cannot safely update a redirected file: " + name)
                elif os.path.isdir(src):
                    copy = snapshot_file if name in ("romfs", "dlc") else shutil.copy2
                    shutil.copytree(src, dst, symlinks=True, copy_function=copy)
                else:
                    shutil.copy2(src, dst)
            say("@@phase install")
            ready = os.path.join(backup, "ready")
            open(ready, "xb").close()
            try:
                yield
                os.unlink(ready)
            except BaseException:
                restore_outputs(folder, names, backup)
                say("@@phase restored")
                raise
        finally:
            if not os.path.exists(os.path.join(backup, "ready")):
                shutil.rmtree(backup, ignore_errors=True)



def apply_update(tools, tag, url):
    """The release's sources over the tools folder's (the compiler and libraries stay), then its tag as the version"""
    from urllib.parse import urlparse
    host = urlparse(url)
    if host.scheme != "https" or host.hostname not in UPDATE_HOSTS or REPO.lower() not in url.lower():
        fail("The update's address is not a Wondershot release on GitHub.")
    stage("update", "Downloading Wondershot %s" % tag)
    with tempfile.TemporaryDirectory(dir=tools, prefix=".update-") as tmp:
        _install_sources(tools, tag, url, tmp)


def _install_sources(tools, tag, url, tmp):
    say("@@phase download")
    archive = os.path.join(tmp, "release.zip")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "WondershotBuilder"})
        got = 0
        with urllib.request.urlopen(req, timeout=60) as r, open(archive, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                got += len(chunk)
                if got > UPDATE_MAX:
                    fail("The download is larger than a Wondershot release can be.")
                f.write(chunk)
                if total:
                    progress("update", 0.8 * got / total)
                say("@@bytes", got, total)
    except OSError as error:
        fail("Wondershot %s could not be downloaded (%s). Check the internet connection and try again." % (tag, error))
    say("@@phase verify")
    if total and got != total:
        fail("The release download was incomplete.")
    new = os.path.join(tmp, "new")
    with zipfile.ZipFile(archive) as z:
        say("@@phase extract")
        names = z.namelist()
        top = names[0].split("/")[0] + "/" if names else ""
        for name in names:
            rel = name[len(top):] if name.startswith(top) else ""
            parts = rel.split("/")
            if not rel or rel.endswith("/") or "\\" in rel or any(p in ("", ".", "..") for p in parts) or os.path.isabs(rel) or ":" in rel:
                continue   # (nothing outside the folder it unpacks into)
            if not (any(rel == d or rel.startswith(d + "/") for d in UPDATE_DIRS) or rel in UPDATE_FILES):
                continue
            target = os.path.join(new, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    progress("update", 0.9)
    if not os.path.isfile(os.path.join(new, "nx2", "make_wonder.py")):
        shutil.rmtree(tmp, ignore_errors=True)
        fail("That release has no nx2/make_wonder.py: it is not a release this builder can build.")
    with install_transaction(tools, SOURCE_OUTPUTS, "sources"):
        for rel in UPDATE_DIRS:
            src, dst = os.path.join(new, rel), os.path.join(tools, rel)
            if not os.path.isdir(src):
                continue
            if rel == "nx2" and os.path.isdir(dst):
                # Keep the recovery entry point runnable throughout the swap.
                for entry in os.listdir(dst):
                    if entry == "make_wonder.py":
                        continue
                    path = os.path.join(dst, entry)
                    if os.path.islink(path) or not os.path.isdir(path):
                        os.unlink(path)
                    else:
                        shutil.rmtree(path)
                os.replace(os.path.join(src, "make_wonder.py"), os.path.join(dst, "make_wonder.py"))
            elif rel != "third_party" and os.path.isdir(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, dirs_exist_ok=True)
        for name in UPDATE_FILES:
            if os.path.isfile(os.path.join(new, name)):
                shutil.copyfile(os.path.join(new, name), os.path.join(tools, name))
        with open(os.path.join(tools, "version.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(tag + "\n")
    progress("update", 1.0)
    say("Wondershot %s's sources are in place" % tag)


# ---- the build tools (tools.lock) ----
def lock_tools(system="windows-x64"):
    """[(name, sha256, size, dest folder name, prefix, [urls])] of tools.lock for this system"""
    out = []
    with open(os.path.join(ROOT, "tools.lock"), encoding="utf-8") as f:
        for line in f:
            w = line.split()
            if len(w) >= 9 and w[0] == "tool" and w[3] == system:
                dest = w[6].replace("\\", "/").split("/tools/", 1)[-1] if "/tools/" in w[6] else w[6]
                out.append((w[1], w[4], int(w[5]), dest, w[7], w[8:]))
    return out


def download(urls, sha, size, target, progress_cb):
    last = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WondershotBuilder"})
            h, got = hashlib.sha256(), 0
            with urllib.request.urlopen(req, timeout=60) as r, open(target, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    progress_cb(got / size if size else 0)
            if h.hexdigest() == sha and got == size:
                return
            last = "the file from %s was not the one expected" % url.split("/")[2]
        except OSError as error:
            last = "%s: %s" % (url.split("/")[2], error)
    raise OSError("A build tool could not be downloaded (%s). Check the internet connection and try again." % last)


# (a file each tool has once it is there: third_party's folder is also the sources' own, so the folder alone says nothing)
MARKERS = {"llvm-mingw": os.path.join("bin", "clang.exe"), "cpm": "", "third_party": os.path.join("sdl2", "SDL3.dll")}


# SHA-256 values derived from the pinned llvm-mingw archive in tools.lock.
# Keep this manifest in sync when changing that archive, including its archive hash.
LLVM_ARCHIVE_SHA256 = "552191b5754c49a5a20723276a6fc56541ea1922c4c50b7b669022333fc1b40f"
LLVM_ESSENTIALS = {
    'bin/clang.exe': 'd05fee2c3f79b15d998d3c3413c76aabd416ec789edff89c8f698a8be44a3970',
    'bin/clang++.exe': 'd05fee2c3f79b15d998d3c3413c76aabd416ec789edff89c8f698a8be44a3970',
    'bin/clang-23.exe': '77aab5c58e0e9b240d9a81a2e31a1f6d026eefc55a54d68bc39d6d9532672c05',
    'bin/ld.lld.exe': '6bfddbca74e3ce9b12fc8e631a0454620b283a53a4d75b1be34580cacec46204',
    'bin/llvm-ar.exe': '611554b9fd2042f2698b841bacddd597a2fcac43f173ee06a00b3ebd26afdded',
    'bin/llvm-ranlib.exe': '611554b9fd2042f2698b841bacddd597a2fcac43f173ee06a00b3ebd26afdded',
    'bin/llvm-nm.exe': '55b1910d5b1e2e95cec6d39835c21adc7b744686addbe7b849e43d6dd3ce46e2',
    'bin/llvm-objcopy.exe': 'f2e33cf583d9129b8a672c971b8cafb55a6d2243617c64ad67cd22b9356708d9',
    'bin/llvm-rc.exe': '431ff88b3a2e252199f015908c7fda81112740ae3018125882c80d3ad49d29de',
    'bin/llvm-cxxfilt.exe': 'b0f303426b6d4918ede31aa20e433c97cc8abb04b961715d86a7e828d6f5e5a5',
    'bin/libLLVM-23.dll': 'd11892bede4cbc0f78e8277b4d9f89930f1cd726f0c2b2ffa009003b446ea05d',
    'bin/libclang-cpp.dll': '4dc97058739797618bcde7f1d9da18690c2ffb668390f5856c3166bc67b83f72',
    'bin/libc++.dll': 'a0f7544c848fd671657423163220de50c2cd3ade55344a30846679759a795d0e',
    'bin/libwinpthread-1.dll': '81d1bd9bffa48b5647d2bc47febecfdc18a4788da78c2047e3b581865cb87172',
    'bin/libunwind.dll': '609c7eec28fb7e53c49b6d9affd5c0332c2997824a1eb8ba064dbaf2013140c4',
}


def llvm_problem(folder):
    """First missing, unreadable or corrupted essential compiler tool, or None."""
    for relative, expected in LLVM_ESSENTIALS.items():
        try:
            with open(os.path.join(folder, *relative.split("/")), "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    return relative
        except OSError:
            return relative
    return None


def ensure_tools(tools):
    """Find packaged Linux tools or prepare the Windows Builder's tool cache."""
    if LINUX:
        sys.path.insert(0, os.path.join(ROOT, "builder", "linux"))
        import linux_tools
        found, error = linux_tools.ensure(True, linux_tools.text_say())
        if error:
            fail(error)
        os.environ.update(linux_tools.environment(found))
        return
    os.makedirs(tools, exist_ok=True)
    needed = [t for t in lock_tools() if t[0] != "python" and t[3] in MARKERS]
    for name, sha, _, dest, _, _ in needed:
        if dest == "llvm-mingw" and sha != LLVM_ARCHIVE_SHA256:
            fail("The compiler integrity manifest does not match tools.lock. Update the Builder.")
    todo = []
    for t in needed:
        folder = os.path.join(tools, t[3])
        bad = llvm_problem(folder) if t[3] == "llvm-mingw" else None
        if bad or not os.path.exists(os.path.join(folder, MARKERS[t[3]])):
            if bad and os.path.isdir(folder):
                say("Repairing the compiler: %s is missing or damaged" % bad)
            todo.append(t)
    total = sum(t[2] for t in todo) or 1
    done = 0
    for name, sha, size, dest, prefix, urls in todo:
        say("fetching %s %s (%d MB)" % (name, dest, size // 1000000))
        zpath = os.path.join(tools, dest + ".download.zip")
        base = done
        try:
            download(urls, sha, size, zpath, lambda f: progress("tools", (base + f * size) / total))
        except OSError as error:
            fail(str(error))
        part = os.path.join(tools, dest + ".part")
        shutil.rmtree(part, ignore_errors=True)
        with zipfile.ZipFile(zpath) as z:
            z.extractall(part)
        src = part if prefix == "-" else os.path.join(part, prefix)
        if dest == "llvm-mingw":
            bad = llvm_problem(src)
            if bad:
                fail("The downloaded compiler is incomplete or damaged (%s)." % bad)
            target, previous = os.path.join(tools, dest), os.path.join(tools, dest + ".previous")
            if os.path.exists(previous):
                fail("Cannot replace the compiler while %s exists." % previous)
            had = os.path.exists(target)
            if had:
                os.rename(target, previous)
            try:
                os.rename(src, target)
            except OSError:
                if had:
                    os.rename(previous, target)
                raise
            if had:
                shutil.rmtree(previous)
        elif dest == "third_party":   # (beside the sources of the same folder: merged, nothing of them replaced)
            shutil.copytree(src, os.path.join(tools, dest), dirs_exist_ok=True)
        else:
            shutil.rmtree(os.path.join(tools, dest), ignore_errors=True)
            shutil.move(src, os.path.join(tools, dest))
        shutil.rmtree(part, ignore_errors=True)
        os.remove(zpath)
        done += size
        progress("tools", done / total)
    for need, marker in MARKERS.items():
        if not os.path.exists(os.path.join(tools, need, marker)):
            fail("The build tool %s is missing from %s." % (need, tools))


# ---- the build ----
def tool_env(tools, work, exefs, romfs):
    env = dict(os.environ)
    if LINUX:
        env.update(OOT_EXEFS=exefs, OOT_ROMFS=romfs, OOT_WORK=work)
        env.pop("RX_TARGET", None)
        return env
    env.update({
        "LONGSHOT_MINGW": os.path.join(tools, "llvm-mingw"),
        "RX_CPM": os.path.join(tools, "cpm"),
        "OOT_EXEFS": exefs,
        "OOT_ROMFS": romfs,
        "OOT_WORK": work,
        "RX_GUI_EXE": "1",   # (no console window: host/hos_console.c attaches to a terminal that started the game, or shows its own on request)
    })
    if os.path.isdir(os.path.join(tools, "wgpu-native")):
        env["WGPU_NATIVE"] = os.path.join(tools, "wgpu-native")
    ngx = os.path.join(tools, "ngx")
    if os.path.isdir(ngx):
        env["LONGSHOT_NGX_SDK"] = ngx
    env.pop("EMSDK", None)   # (Windows takes the compiler from llvm-mingw: nothing of an emsdk)
    return env


# (Wonder's own hot list, made by scripts/wonder_hot_list.py: never assets/profiles/hot_funcs.txt, another game's)
HOT_LIST = os.path.join("assets", "profiles", "wonder_hot_funcs.txt")


def hot_list(environ, root=ROOT):
    """The list the lift is given (A64_HOT_FUNCS): "" for none with LONGSHOT_HOT_LIST=0, the file an explicit A64_HOT_FUNCS
    names, else the committed list where the tree has one. Read where it is: a changed one changes the lifted C, so the
    compile builds what changed"""
    if environ.get("LONGSHOT_HOT_LIST", "").strip() == "0":
        return ""
    if "A64_HOT_FUNCS" in environ:
        return environ["A64_HOT_FUNCS"]
    path = os.path.join(root, HOT_LIST)
    return path if os.path.isfile(path) else ""


def nup_addon_title(game):
    """The --title that picks the add-on 010015100B515001 the builder uses (the newest), or None when the .nup has none"""
    n = nup_tools()
    package = n.Nup(game)
    try:
        found = n.wonder_titles(package)
        addon = found[1] if found else None
        if addon is None:
            return None
        same_id = [t for t in package.titles if t["id"] == addon["id"]]
        return "%016x" % addon["id"] if len(same_id) == 1 else str(addon["index"])
    finally:
        package.f.close()


def extract_nup(game, dump):
    """The Switch 2 Edition's program of a .nup into dump (exefs, romfs), as nx2/nup.py --extract does it, and the add-on's
    romfs into dump/dlc when the package has the add-on: a .nup that keeps the titles apart has the Switch 2 Edition's own
    files (its heap definition, the Nin_Ounce_NVN2 assets) only in the add-on, which the build then puts over the romfs
    (needs_layering), as for a dump unpacked title by title. A direct-read build takes the add-on the same way."""
    phase = "keep" if prepare_title is not None else "dump"
    stage(phase, "Reading your game's files")

    def on_line(line):
        m = re.search(r"(\d+(?:\.\d+)?)%", line)
        if m:
            progress(phase, float(m.group(1)) / 100)

    nup_py = os.path.join(HERE, "nup.py")
    run(PY + [nup_py, game, "--extract", dump, "--title", "wonder"], on_line=on_line)
    addon = nup_addon_title(game)
    if addon is not None:
        say("Reading the add-on's files (Meetup in Bellabel Park, with the Switch 2 Edition's own files)")
        run(PY + [nup_py, game, "--extract", os.path.join(dump, "dlc"), "--title", addon, "--only", "romfs"], on_line=on_line)


GAME_PATH = [""]   # (the --game the build was started with: written into the folder's wondershot_version.txt)


def nup_dump(game, work):
    """Publish a new extraction only after it succeeds. Keep legacy dumps for games linked to them."""
    info = os.stat(game)
    addon = nup_addon_title(game)
    key = repr((os.path.normcase(os.path.realpath(game)), info.st_size, info.st_mtime_ns))
    if addon is not None:
        # Older link/copy builds extracted only the program. Use a separate cache
        # for complete packages without moving dumps that installed games may link to.
        key += ":program-and-addon-v1"
    dump = os.path.join(work, "dump-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24])
    if os.path.isdir(dump):
        say("Using completed NUP extraction:", dump)
        return dump
    legacy = os.path.join(work, "dump")
    exefs, romfs, dlc = dump_folders(legacy)
    if addon is None and exefs and romfs and os.path.isfile(os.path.join(exefs, "main")) and not romfs_boot_error(romfs, dlc):
        return legacy
    if os.path.isdir(legacy):
        say("Legacy NUP extraction kept at %s; extracting again." % legacy)
    os.makedirs(work, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nup-", dir=work) as staging:
        extracted = os.path.join(staging, "dump")
        os.mkdir(extracted)
        extract_nup(game, extracted)
        exefs, romfs, dlc = dump_folders(extracted)
        if not exefs or not romfs:
            fail("The .nup held no exefs and romfs: is it the game's base package?")
        error = romfs_boot_error(romfs, dlc)
        if error:
            fail(error)
        try:
            os.rename(extracted, dump)
        except FileExistsError:
            if not os.path.isdir(dump):
                raise
    return dump


# ---- direct reads: the game reads romfs and the add-on from the .nup, through an index in its folder (host/romfs.h) ----
REPLACED_FOLDERS = ("romfs", "dlc", "wide_ui", "quit_ui", "title_ui", "thai", "cache", "cache.hdr-aside", "shader_overrides", "build-workspace")


def within(path, folder):
    path, folder = (os.path.normcase(os.path.realpath(p)) for p in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


class DirectSource:
    """What a direct-read build takes from the .nup: held open from the first look to the index's writing"""

    def __init__(self, game, out):
        if os.path.isdir(game) or not game.lower().endswith(".nup"):
            fail("Reading from the .nup needs the game's .nup file, not an extracted folder.")
        for name in REPLACED_FOLDERS:
            if within(game, os.path.join(out, name)):
                fail("The build replaces what is in %s: move the .nup out of that folder." % os.path.join(out, name))
        self.nup_module = nup_tools()
        self.game = game
        self.nup = self.nup_module.Nup(game)
        found = self.nup_module.wonder_titles(self.nup)
        if not found:
            fail("This .nup has no Super Mario Bros. Wonder – Nintendo Switch 2 Edition title.")
        self.title, addon = found
        stage("dump", "Listing your game's files")
        self.romfs = self.nup_module.index_entries(self.nup, self.title)
        self.dlc = self.nup_module.index_entries(self.nup, addon) if addon else None
        versions = [upgrade_number(self.nup.read(files[UPGRADE_VERSION], 64)) if UPGRADE_VERSION in files else None
                    for files in (dict(self.nup.walk(t["romfs"])) if t else {} for t in (self.title, addon))]
        if names_need_layering(self.romfs, self.dlc, versions):
            self.romfs = {**self.romfs, **self.dlc}
        elif not has_heap_names(self.romfs):
            fail(HEAP_ERROR)

    def exefs(self, work):
        """The title's executables, extracted into the workspace: the only files of the .nup the build needs on disk"""
        info = os.stat(self.game)
        key = repr((os.path.normcase(os.path.realpath(self.game)), info.st_size, info.st_mtime_ns))
        kept = os.path.join(work, "exefs-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24])
        if os.path.isfile(os.path.join(kept, "exefs", "main")):
            return os.path.join(kept, "exefs")
        os.makedirs(work, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="nup-", dir=work) as staging:
            extracted = os.path.join(staging, "dump")
            os.mkdir(extracted)
            run(PY + [os.path.join(HERE, "nup.py"), self.game, "--extract", extracted, "--title", "wonder", "--only", "exefs"])
            if not os.path.isfile(os.path.join(extracted, "exefs", "main")):
                fail("The .nup held no game executable: is it the game's base package?")
            os.rename(extracted, kept)
        return os.path.join(kept, "exefs")

    def write(self, out):
        module = self.nup_module
        module.write_index(self.nup, self.romfs, self.game, os.path.join(out, module.ROMFS_INDEX))
        if self.dlc:
            module.write_index(self.nup, self.dlc, self.game, os.path.join(out, module.DLC_INDEX))
        else:
            remove_file(os.path.join(out, module.DLC_INDEX))
        say("%d game files and %d add-on files are read from %s" % (len(self.romfs), len(self.dlc or ()), self.game))

    def stored_path(self, out):
        return self.nup_module.index_nup_path(self.game, out)


def remove_file(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


class CompileProgress:
    """Read one stream per build. Only timed builds emit @@plan and @@file."""
    def __init__(self):
        self.total = self.done = 0
        self.timed = False

    def __call__(self, line):
        if line.startswith("@@eta "):
            say(line)
            return
        if line.startswith("@@plan "):
            # The first number excludes cache hits. Use all jobs, including cached files.
            self.total = int(line.split()[2])
            self.timed = True
            return
        if self.timed:
            if not line.startswith("@@file ") or line.endswith(" failed"):
                return
        else:
            plan = re.match(r"^(\d+) files, \d+ jobs,", line)
            if plan:
                self.total = int(plan[1])
                return
            # build.py prints a separate success line for a job retried alone.
            if not re.match(r"^  .+?\s+\d+ MB\s+\d+s\s+\(\d+s(?:, alone)?\)$", line):
                return
        if self.done < self.total:
            self.done += 1
            say("@@files", self.done, self.total)
            progress("compile", self.done / self.total)


def dlss_cache(commit, platform):
    base = (os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")) if LINUX else os.environ["LOCALAPPDATA"]
    return os.path.abspath(os.path.join(base, "WondershotBuilder", "ngx", commit, platform))


def provision_dlss(tools):
    """Called only after the Builder has recorded consent for this licence revision."""
    sys.path.insert(0, os.path.join(tools, "scripts"))
    import fetch
    sdk = fetch.DLSS
    if fetch.DLSS_COMMIT != "9981c6350dc58c0ce21f024fd65e31e851c31689":
        fail("The NVIDIA licence revision changed. Update the Builder before enabling DLSS.")
    platform = "linux" if LINUX else "windows"
    folder = dlss_cache(fetch.DLSS_COMMIT, platform)
    # Include Super Resolution only. The shared fetcher's default also downloads Frame Generation.
    runtime, digest = sdk.platforms[platform]["runtime"]
    files = sdk.files(platform, runtime=False) + [(runtime, digest, sdk.destination(runtime))]
    stage("tools", "Checking NVIDIA DLSS files")
    try:
        sdk.download(files, folder, say=say)
    except (OSError, ValueError) as exc:
        fail("Could not prepare NVIDIA DLSS. Retry online or uncheck DLSS for an offline build. %s" % exc)
    return folder


def ray_reconstruction_name():
    return "libnvidia-ngx-dlssd.so.310.9.16" if LINUX else "nvngx_dlssd.dll"


def provision_ray_reconstruction(tools):
    """DLSS Ray Reconstruction's runtime (about 48 MB) and NVIDIA's licence, from NVIDIA's repository into DLSS's cache, only
    when the player asked for it beside DLSS. Returns its path, or "" when it could not be had: the game is built without."""
    sys.path.insert(0, os.path.join(tools, "scripts"))
    import fetch
    platform = "linux" if LINUX else "windows"
    sdk = dlss_cache(fetch.DLSS_COMMIT, platform)
    path, digest = fetch.DLSS.platforms[platform]["dlssd"]
    files = [(p, d, rel) for p, d, rel in fetch.DLSS.files(platform, runtime=False) if p == "LICENSE.txt"]
    stage("tools", "Checking NVIDIA DLSS Ray Reconstruction")
    try:
        fetch.DLSS.download(files + [(path, digest, fetch.DLSS.destination(path))], sdk, say=say)
    except (OSError, ValueError) as exc:
        say("DLSS Ray Reconstruction was not installed: it could not be downloaded (%s). Everything else is as chosen; "
            "try again when you are online." % exc)
        return ""
    return fetch.DLSS.runtime(sdk, platform, "dlssd")


def place_ray_reconstruction(out, runtime):
    """The game folder's Ray Reconstruction runtime made to match the choice: None (not chosen) removes it, "" (chosen,
    not downloaded) leaves what is there, a path is copied to where the game looks, beside DLSS's."""
    folder = os.path.join(out, "ngx")
    target = os.path.join(folder, ray_reconstruction_name())
    if runtime is None:
        remove_file(target)
    elif runtime:
        os.makedirs(folder, exist_ok=True)
        licence = os.path.join(os.path.dirname(os.path.dirname(runtime)), "LICENSE.txt")
        shutil.copy2(licence, folder)
        shutil.copy2(runtime, target + ".part")
        os.replace(target + ".part", target)


def stamp_option(out, option, installed):
    """One of wondershot_version.txt's option lines (dlssd=1, dlssg=1, fsrfg=1) added or taken out, after the line of what
    it belongs to; the other lines as they were"""
    path = os.path.join(out, "wondershot_version.txt")
    with open(path, encoding="utf-8", newline="") as f:
        lines = [line for line in f.read().splitlines() if line != option]
    if installed:
        owner = "fsr4=1" if option == "fsrfg=1" else "dlss=1"
        lines.insert(lines.index(owner) + 1 if owner in lines else len(lines), option)
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(path + ".part", path)


def set_ray_reconstruction(tools, out, want):
    """Ray Reconstruction added to or taken out of a game built with DLSS: only its runtime and the stamp's line, nothing
    is compiled. False when it was wanted and could not be downloaded or placed (nothing then changed)."""
    runtime = None
    if want:
        runtime = provision_ray_reconstruction(tools)
        if not runtime:
            return False
    try:
        place_ray_reconstruction(out, runtime)
        stamp_option(out, "dlssd=1", want)
    except OSError as exc:
        say("DLSS Ray Reconstruction could not be changed (%s). Close the game and try again." % exc)
        return False
    return True


# ---- frame generation: NVIDIA's (DLSS), AMD's machine-learning one. The game's own FSR 3.1 one needs no file ----

def fetch_module(tools):
    sys.path.insert(0, os.path.join(tools, "scripts"))
    import fetch
    return fetch


def dlssg_name():
    return "libnvidia-ngx-dlssg.so.310.9.16"   # (Linux; Windows takes its copy from Streamline's release)


def provision_frame_generation(tools):
    """DLSS Frame Generation's files and NVIDIA's licences into the Builder's cache, only when the player asked for it beside
    DLSS: on Windows NVIDIA's Streamline (its headers for the build, its libraries for the game, about 12 MB), on Linux the
    runtime from the DLSS repository. Returns the cache's folder, or "" when they could not be had: the game is built without."""
    fetch = fetch_module(tools)
    stage("tools", "Checking NVIDIA DLSS Frame Generation")
    try:
        if not LINUX:
            folder = dlss_cache("streamline-" + fetch.STREAMLINE_TAG, "windows")
            fetch.STREAMLINE.fetch(folder, say=say)
            return folder
        folder = dlss_cache(fetch.DLSS_COMMIT, "linux")
        path, digest = fetch.DLSS.platforms["linux"]["framegen"]
        files = [(p, d, rel) for p, d, rel in fetch.DLSS.files("linux", runtime=False) if p == "LICENSE.txt"]
        fetch.DLSS.download(files + [(path, digest, fetch.DLSS.destination(path))], folder, say=say)
        return folder
    except (OSError, ValueError) as exc:
        say("DLSS Frame Generation was not installed: it could not be downloaded (%s). Everything else is as chosen; "
            "try again when you are online." % exc)
        return ""


def frame_generation_installed(tools, out):
    """Whether the game folder holds DLSS Frame Generation's runtime, each file the pinned one"""
    fetch = fetch_module(tools)
    if not LINUX:
        return fetch.STREAMLINE.installed(out)
    path = os.path.join(out, "ngx", dlssg_name())
    return os.path.isfile(path) and fetch.sha256(path) == fetch.DLSS.platforms["linux"]["framegen"][1]


def place_frame_generation(tools, out, cache):
    """The game folder's DLSS Frame Generation runtime made to match the choice: None (not chosen) removes it, "" (chosen,
    not downloaded) leaves what is there, the cache's folder is copied from."""
    if cache == "":
        return
    folder = os.path.join(out, "ngx")
    target = os.path.join(folder, dlssg_name() if LINUX else "streamline")
    if cache is None and not os.path.exists(target):
        return
    fetch = fetch_module(tools)
    if LINUX:
        if cache is None:
            remove_file(target)
            return
        os.makedirs(folder, exist_ok=True)
        shutil.copy2(os.path.join(cache, "LICENSE.txt"), folder)
        fetch.copy_if_changed(os.path.join(cache, "runtime", dlssg_name()), target)
    elif cache is None:
        for _, name in fetch.STREAMLINE.runtime_files():
            remove_file(os.path.join(target, name))
        try:
            os.rmdir(target)   # (stays when the player put something else there)
        except OSError:
            pass
    else:
        fetch.STREAMLINE.install(cache, out)


def provision_fsr_frame_generation(tools):
    """AMD's frame generation DLL (about 37 MB) and licence into the Builder's cache, only when asked beside FSR 4. Returns the
    cache's folder, or "" when it could not be had: the game is built without (its own FSR 3.1 frame generation remains)."""
    fetch = fetch_module(tools)
    folder = os.path.join(os.path.abspath(os.environ["LOCALAPPDATA"]), "WondershotBuilder", "ffx-fg", fetch.FSR_COMMIT)
    stage("tools", "Checking AMD FSR Frame Generation")
    try:
        fetch.FSR_FG.fetch(folder, say=say)
    except (OSError, ValueError) as exc:
        say("AMD FSR Frame Generation was not installed: it could not be downloaded (%s). Everything else is as chosen; "
            "try again when you are online." % exc)
        return ""
    return folder


def fsr_frame_generation_installed(tools, out):
    return fetch_module(tools).FSR_FG.complete(os.path.join(out, "ngx", "fsr"))


def place_fsr_frame_generation(tools, out, cache):
    """As place_frame_generation, for AMD's DLL in ngx/fsr"""
    if cache == "":
        return
    folder = os.path.join(out, "ngx", "fsr")
    if cache is None and not os.path.isdir(folder):
        return
    fetch = fetch_module(tools)
    if cache is None:
        for _, _, name in fetch.FSR_FG.files:
            remove_file(os.path.join(folder, name))
        try:
            os.rmdir(folder)
        except OSError:
            pass
        return
    os.makedirs(folder, exist_ok=True)
    for _, digest, name in fetch.FSR_FG.files:
        fetch.copy_if_changed(os.path.join(cache, name), os.path.join(folder, name), digest)


def set_option(tools, out, option, want):
    """A file-only option of a built game added or taken out, with its stamp line (dlssg=1 on Linux, fsrfg=1; on Windows
    dlssg=1 is only ever taken out this way, adding it compiles). False when nothing was changed."""
    provision, place = ((provision_frame_generation, place_frame_generation) if option == "dlssg=1"
                        else (provision_fsr_frame_generation, place_fsr_frame_generation))
    cache = None
    if want:
        cache = provision(tools)
        if not cache:
            return False
    try:
        place(tools, out, cache)
        stamp_option(out, option, want)
    except OSError as exc:
        say("Frame generation's files could not be changed (%s). Close the game and try again." % exc)
        return False
    return True


# Bind the opt-in saved by this Builder / shown by Easy Setup to AMD's exact licence revision.
FSR4_LICENSE_COMMIT = "7539ae8b6568ad29ed78a753404351daf3b5cca7"


XESS_LICENSE_COMMIT = "de0fb9c1c510661c571164e1418ceca8101dab69"


def xess_sdk(tools):
    if LINUX:
        fail("This Intel XeSS runtime is for Windows, not native Linux.")
    sys.path.insert(0, os.path.join(tools, "scripts"))
    import fetch
    if fetch.XESS.commit != XESS_LICENSE_COMMIT:
        fail("The Intel licence revision changed. Update the Builder before enabling XeSS.")
    return fetch.XESS


def provision_xess(tools, out):
    """Download the player's pinned Intel SR library and both notices, only after opt-in."""
    sdk = xess_sdk(tools)
    cache = os.path.join(os.environ["LOCALAPPDATA"], "WondershotBuilder", "xess", sdk.commit)
    stage("tools", "Checking Intel XeSS Super Resolution files")
    try:
        if sdk.others(out):
            fail("A different libxess.dll is already installed. It was not replaced. "
                 "Move it aside or choose another output folder before installing this version.")
        sdk.fetch(cache, say=say)
    except (OSError, ValueError) as exc:
        fail("Could not prepare Intel XeSS. Retry online or uncheck XeSS for an offline build. %s" % exc)
    return sdk, cache


def install_xess(runtime, out):
    sdk, cache = runtime
    try:
        sdk.install(cache, out, say=say)
        if not sdk.complete(out):
            fail("The Intel XeSS runtime and notices could not be verified. No successful build was recorded.")
    except (OSError, ValueError) as exc:
        fail("Could not install Intel XeSS beside the game executable: %s" % exc)


def fsr4_sdk(tools):
    sys.path.insert(0, os.path.join(tools, "scripts"))
    import fetch
    if fetch.FSR.commit != FSR4_LICENSE_COMMIT:
        fail("The AMD licence revision changed. Update the Builder before enabling FSR 4.")
    return fetch.FSR


def fsr4_installed(tools, out):
    # Only used for an opted-in Easy Setup. A missing file must not count as a completed install.
    if LINUX:
        from pathlib import Path
        try:
            sdk, _ = linux_fsr4_sdk(tools)
            return sdk.complete(Path(out))
        except (OSError, ValueError):
            return False
    return fsr4_sdk(tools).complete(out)


def linux_fsr4_sdk(tools):
    from pathlib import Path
    sys.path.insert(0, os.path.join(tools, "scripts"))
    from wonder_linux_fsr4 import Provider
    folder = Path(tools, "fsr4-linux")
    return Provider(folder), folder


def provision_fsr4(tools, out):
    """Only an opted-in build gets the verified runtime; no frame generation."""
    if LINUX:
        from pathlib import Path
        stage("tools", "Checking the Linux Vulkan FSR 4 provider")
        try:
            sdk, folder = linux_fsr4_sdk(tools)
            sdk.check_source(folder)
            sdk.check_destination(Path(out))
            return sdk, folder
        except (OSError, ValueError) as exc:
            fail("Could not prepare Linux FSR 4. Update the Builder or uncheck FSR 4 to build with FSR 3.1. %s" % exc)
    sdk = fsr4_sdk(tools)
    folder = os.path.join(os.environ["LOCALAPPDATA"], "WondershotBuilder", "ffx", sdk.commit)
    stage("tools", "Checking AMD FSR 4 files")
    try:
        others = sdk.others(out)
        if others:
            fail("The game folder contains a different AMD FSR runtime (%s). It was not changed. "
                 "Move it aside or choose another output folder." % ", ".join(others))
        # The shipped headers are MIT; AMD's optional signed binaries are fetched only with explicit consent.
        sdk.fetch(folder, say=say)
    except (OSError, ValueError) as exc:
        fail("Could not prepare AMD FSR 4. Retry online or uncheck FSR 4 for an offline build. %s" % exc)
    return sdk, folder


def install_fsr4(runtime, out):
    sdk, folder = runtime
    try:
        sdk.install(folder, out, say=say)
        if not sdk.complete(out):
            fail("The AMD FSR 4 runtime could not be verified. No successful build was recorded.")
    except (OSError, ValueError) as exc:
        fail("Could not install AMD FSR 4 beside the game executable: %s" % exc)


def build(game, out, work, tools, jobs, files="link", dlss=False, fsr4=False, xess=False, *, private_copy=False,
          ray_reconstruction=False, frame_generation=False, fsr_frame_generation=False):
    t0 = time.time()
    GAME_PATH[0] = game
    stage("tools", "Getting the build tools")
    ensure_tools(tools)
    intel_runtime = provision_xess(tools, out) if xess else None
    runtime = provision_fsr4(tools, out) if fsr4 else None
    sdk = provision_dlss(tools) if dlss else None
    rr = provision_ray_reconstruction(tools) if sdk and ray_reconstruction else None
    fg = provision_frame_generation(tools) if sdk and frame_generation else None
    fsr_fg = provision_fsr_frame_generation(tools) if fsr4 and fsr_frame_generation and not LINUX else None
    progress("tools", 1.0)

    direct = None
    if files == "direct":
        direct = DirectSource(game, out)
        exefs, romfs, dlc = direct.exefs(work), os.path.join(out, "romfs"), None
    elif os.path.isdir(game):
        if not private_copy and (within(game, out) or within(out, game)):
            fail("Keep the original extracted game folder and installation in separate folders.")
        # The player may explicitly select an ordinary source-folder
        # symlink/junction. Resolve that selected root for read-only access,
        # but never follow redirection inside its asset tree.
        exefs, romfs, dlc = dump_folders(game if private_copy else os.path.realpath(game))
        if not exefs or not romfs:
            fail("The folder %s has no exefs and romfs folders." % game)
        stage("dump", "Reading your game's files")
    else:
        dump = nup_dump(game, work)
        private_copy = within(work, out) and unredirected(work) and within(dump, work) and unredirected(dump)
        exefs, romfs, dlc = dump_folders(dump if private_copy else os.path.realpath(dump))
        if not exefs or not romfs:
            fail("The .nup held no exefs and romfs: is it the game's base package?")
    # A private backing is managed, not a second writable copy. Validate it
    # before using game code or linking any files, including later updates
    # for which Easy Setup no longer has the selected original folder.
    source_hashes = private_asset_hashes(exefs, romfs, dlc) if private_copy and files == "copy" else {}
    if source_hashes:
        validate_private_assets(game if os.path.isdir(game) else dump, source_hashes,
                                archive=None if os.path.isdir(game) else game)
    check_modules(exefs)
    bid = module_id(os.path.join(exefs, "main")) or ""
    if not bid.startswith(SUPPORTED_BUILD):
        fail("This is build %s of the game. Wondershot is made for build %s." % (bid[:8], SUPPORTED_BUILD))
    error = None if direct else romfs_boot_error(romfs, dlc)   # (direct: checked on the .nup's file names)
    if error:
        fail(error)
    layered = not direct and needs_layering(romfs, dlc)
    if layered:
        say("the add-on has the Switch 2 Edition's files, %s: they go over it"
            % ("newer than the romfs's" if has_heap_def(romfs) else "and the romfs has no Switch 2 heap definition"))
    progress("dump", 1.0)
    pairs = [(src, os.path.join(out, name)) for name, src in (("romfs", romfs), ("dlc", dlc))
             if src and not direct and not (layered and name == "romfs")]
    # Only Builder-owned extractions/private Easy Setup sources may share disk blocks.
    # A user's external extracted folder must still get a genuinely independent copy.
    share_private = (files == "copy" and private_copy and not direct
                     and all(within(src, work) and unredirected(src)
                             and hard_links_available(out, src) for src in (romfs, dlc) if src))
    if files == "copy":
        assets = {}
        for src, dst in pairs:
            assets.update(copy_sources(src, dst))
        if layered:
            assets.update({os.path.join(lp(os.path.join(out, "romfs")), rel): src
                           for rel, src in layer_plan(romfs, dlc).items()})
        copy_assets = plan_assets(out, assets, [os.path.join(out, n) for n in ("romfs", "dlc")],
                                  share_private, source_hashes)
        check_asset_space(out, copy_assets)
    elif layered:
        check_space(out, [], layer_space(os.path.join(out, "romfs"), romfs, dlc, files))

    env = tool_env(tools, work, exefs, romfs)
    # Ignore ambient developer flags. The optional provider is selected by the user.
    env["LONGSHOT_FSR"] = "1" if fsr4 else "0"
    if sdk:
        env["LONGSHOT_NGX_SDK"] = sdk
    env.pop("LONGSHOT_STREAMLINE", None)
    if fg and not LINUX:
        env["LONGSHOT_STREAMLINE"] = fg
    env["A64_HOT_FUNCS"] = hot_list(os.environ)
    env["A64_HOT_CHUNK"] = "1"   # (the listed functions in code_hot.c, which split_hot.py cuts into the pieces built at -O2)
    print("the hot list: %s" % (env["A64_HOT_FUNCS"] or "none"), flush=True)
    os.makedirs(work, exist_ok=True)

    # the translation of the game's code
    stage("lift", "Translating the game's code")
    steps = [0]

    def lift_line(line):
        if re.match(r"lift: .+ in [\d.]+s \(", line):
            steps[0] += 1
            progress("lift", steps[0] / LIFT_STEPS)

    run(PY + [os.path.join(HERE, "lift.py"), "--exefs", exefs, "--work", work, "--standalone", "--write"], env=env, on_line=lift_line)
    if os.path.isfile(os.path.join(work, "sa", "gen", "code_hot.c")):
        run(PY + [os.path.join(HERE, "split_hot.py"), os.path.join(work, "sa", "gen")], env=env)
    progress("lift", 1.0)

    # the compile
    stage("compile", "Compiling the game for your PC")
    run(PY + [os.path.join(HERE, "build.py"), "--standalone", "--jobs", str(jobs)], env=env, on_line=CompileProgress())
    progress("compile", 1.0)

    # the folder
    with install_transaction(out, GAME_OUTPUTS, "game", enabled=playable(out)):
        stage("assemble", "Putting your game folder together")
        if files == "copy":
            stage("files", "Placing your game's files into the folder")
            apply_assets(copy_assets)
        if layered and files != "copy":
            stage("layer", "Putting the Switch 2 Edition's files over your romfs")
            layer_romfs(os.path.join(out, "romfs"), romfs, dlc, link=files != "copy", share_private=share_private)
        assemble(out, work, tools, dlc, romfs, exefs, files, layered, direct, sdk, rr, fg, fsr_fg)
        if direct:
            direct.nup.f.close()  # The remaining steps open the finished indexes themselves.
        if LINUX and runtime:
            install_fsr4(runtime, out)
        make_wide_ui(out)
        fit_mods(out, work)
        make_hdr(out, tools)
        make_shaders(out)
        if not LINUX and runtime:
            install_fsr4(runtime, out)
        if intel_runtime:
            install_xess(intel_runtime, out)
        write_stamp(out, tools, files, layered, direct, sdk, fsr4, xess,
                    rr is not None and os.path.isfile(os.path.join(out, "ngx", ray_reconstruction_name())),
                    bool(fg) and frame_generation_installed(tools, out),
                    bool(fsr_fg) and fsr_frame_generation_installed(tools, out))
    if prepare_title is None:
        stage("finish", "All set")
        say("@@progress", "1")
    say("built in %.0f minutes" % ((time.time() - t0) / 60))
    say("@@done", out)


def check_modules(exefs):
    """Every module of the exefs is one the tools can read, said here and not as a Python error from the translator"""
    for name in os.listdir(exefs):
        if name == "main.npdm" or name.endswith((".part", ".plain")):
            continue
        head = read_head(os.path.join(exefs, name), 16)
        if head[:4] != b"NSO0":
            fail("The file %s in this dump is not a game module (it starts %s). Try the game's .nup, or another dump of the game." %
                 (name, head.hex()))


def link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def lp(path):
    """A path Windows takes beyond 260 characters (the game's romfs has long ones)"""
    path = os.path.abspath(path)
    if LINUX:
        return path
    return path if path.startswith("\\\\?\\") or len(path) < 240 else "\\\\?\\" + path


def is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def copy_plan(src, dst, include_current=False):
    """[(source file, its copy, size)] still to copy from src into dst: a file there of the same size and not older is kept, so
    a build again copies what changed (and a stopped copy goes on where it was)"""
    todo = []
    linked = is_link(dst)   # (a junction of an earlier build reads the dump itself: nothing is there yet, all is to be copied)
    for base, _, names in os.walk(lp(src)):
        rel = os.path.relpath(base, lp(src))
        for n in names:
            f = os.path.join(base, n)
            t = os.path.join(lp(dst), n if rel == "." else os.path.join(rel, n))
            try:
                st = os.stat(f)
                if not include_current and not linked and os.path.isfile(t) and os.stat(t).st_size == st.st_size and os.stat(t).st_mtime >= st.st_mtime - 2:
                    continue
                todo.append((f, t, st.st_size))
            except OSError:
                todo.append((f, t, 0))
    return todo


def existing_parent(path):
    """path, or the nearest folder above it that is there"""
    path = os.path.abspath(path)
    while path and not os.path.exists(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def free_bytes(path):
    """The free space of the drive path is (or would be) on"""
    return shutil.disk_usage(existing_parent(path)).free


def layer_plan(base, addon):
    """{place in the romfs: source file} of base with the add-on over it: where both have a file, the add-on's copy is the one"""
    plan = {}
    for root in (base, addon):
        top = lp(root)
        for path in files_under(top):
            plan[os.path.relpath(path, top)] = path
    return plan


def can_hard_link(dst, *sources):
    try:
        dev = os.stat(existing_parent(dst)).st_dev
        return all(os.stat(src).st_dev == dev for src in sources)
    except OSError:
        return False


def unredirected(path):
    """Refuse sharing through a symlink/junction, including one in a parent directory."""
    def normalized(p):
        p = os.path.normcase(os.path.abspath(p))
        return p.removeprefix("\\\\?\\") if not LINUX else p
    return normalized(path) == normalized(os.path.realpath(path)) and not is_link(path)


def hard_links_available(out, source):
    """Probe only disposable files, never a real game asset or its attributes."""
    if not can_hard_link(out, source) or not unredirected(source) or not unredirected(existing_parent(out)):
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="wondershot-link-", dir=lp(source)) as src, \
                tempfile.TemporaryDirectory(prefix="wondershot-link-", dir=lp(existing_parent(out))) as dst:
            probe = os.path.join(src, "probe")
            with open(probe, "wb") as f:
                f.write(b"link")
            os.link(probe, os.path.join(dst, "probe"))
        return True
    except OSError:
        return False


ASSET_MANIFEST = ".wondershot-assets-v1.json"
SOURCE_MANIFEST = ".wondershot-source-v1.json"


def guard_path(path, *, directory=False):
    """Reject redirection, including every parent and Windows reparse points."""
    p = lp(path)
    if not unredirected(p):
        fail("A game asset path is redirected: %s. Move the link/junction out of the game folder and retry." % p)
    if os.path.lexists(p):
        info = os.lstat(p)
        flags = getattr(info, "st_file_attributes", 0)
        if (flags & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
            fail("Unexpected game asset path: %s. Move it out of the game folder and retry." % p)


def digest_file(path):
    guard_path(path)
    hasher = hashlib.sha256()
    with open(lp(path), "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def files_under(root):
    """Enumerate files without ever walking any symlink or junction."""
    guard_path(root, directory=True)
    for folder, dirs, names in os.walk(lp(root)):
        for name in dirs:
            guard_path(os.path.join(folder, name), directory=True)
        for name in names:
            path = os.path.join(folder, name)
            guard_path(path)
            yield path


def asset_key(path):
    return os.path.normcase(lp(path).removeprefix("\\\\?\\"))


def asset_rel(path, root):
    return os.path.relpath(asset_key(path), asset_key(root)).replace(os.sep, "/")


def copy_sources(src, dst):
    return {os.path.join(lp(dst), os.path.relpath(f, lp(src))): f for f in files_under(src)}


def private_asset_hashes(exefs, romfs, dlc):
    return {asset_key(f): digest_file(f) for root in (exefs, romfs, dlc) if root for f in files_under(root)}


def read_asset_manifest(path):
    if not os.path.lexists(lp(path)):
        return None
    guard_path(path)
    try:
        with open(lp(path), encoding="utf-8") as f:
            value = json.load(f)
        if not isinstance(value, dict):
            raise ValueError("expected an object")
        return value
    except (OSError, ValueError) as exc:
        fail("Could not verify managed game assets (%s): %s. Keep the existing files and select a clean build folder." %
             (path, exc))


def write_asset_manifest(path, value):
    guard_path(path)
    os.makedirs(os.path.dirname(lp(path)), exist_ok=True)
    fd, pending = tempfile.mkstemp(prefix=".wondershot-assets-", suffix=".tmp", dir=os.path.dirname(lp(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, sort_keys=True, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(pending, lp(path))
    finally:
        if os.path.lexists(pending):
            os.unlink(pending)


def verify_nup_assets(archive, root, digests):
    """Certify a legacy extraction against the original, without a second extraction."""
    n = nup_tools()
    package = n.Nup(archive)
    try:
        title, addon = n.wonder_titles(package)
        descriptions = {id(rec): detail[0] for rec, detail in zip(package.files, package.file_details)}
        expected = {}
        # Executables may have been unpacked from ZBIC by nup.py; their
        # bytes need not match the raw archive, and are never hard-linked.
        for selected, part, folder in ((title, "romfs", "romfs"), (addon, "romfs", "dlc/romfs")):
            if not selected:
                continue
            for rel, rec in package.walk(selected[part]):
                h = descriptions[id(rec)]
                if h == bytes(32):
                    sink = n.VerifySink()
                    package.copy_to(rec, sink, rel)
                    h = sink.hash.digest()
                expected[asset_rel(os.path.join(root, folder, rel), root)] = h.hex()
        if expected != {k: v for k, v in digests.items() if not k.startswith("exefs/")}:
            fail("The cached extraction no longer matches your .nup. Use Read from the .nup or choose a new "
                 "build workspace to extract it again. Existing files were left untouched.")
    finally:
        package.f.close()


def validate_private_assets(root, hashes, *, archive=None):
    current = {asset_rel(k, root): v for k, v in hashes.items()}
    manifest = os.path.join(root, SOURCE_MANIFEST)
    previous = read_asset_manifest(manifest)
    # The first migration from an unverified NUP dump has a trusted original
    # available. Certify its actual bytes before making the first hard link.
    if archive:
        verify_nup_assets(archive, root, current)
    if previous is not None and previous != current:
        fail("The managed game assets in %s have changed. Select your original game folder in Easy Setup, "
             "use Read from the .nup, or choose a fresh build workspace. Your existing files were preserved." % root)
    if previous != current:
        write_asset_manifest(manifest, current)


def atomic_hardlink(src, dst, staging=None):
    """Publish a link atomically, never write through any existing hard link."""
    fd, pending = tempfile.mkstemp(prefix=".wondershot-link-", suffix=".part", dir=staging or os.path.dirname(dst))
    os.close(fd)
    try:
        os.unlink(pending)
        os.link(src, pending)
        os.replace(pending, dst)
        return True
    except OSError:
        return False
    finally:
        if os.path.lexists(pending):
            os.unlink(pending)


def copy_conflict(path):
    fail("Game asset differs from the selected game and the last verified copy: %s. It was preserved. "
         "Move the modified asset to a backup or choose a new install folder, then retry. Use the mod manager "
         "for modified assets." % path)


def asset_signature(path):
    try:
        info = os.stat(path)
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    except FileNotFoundError:
        return None


def plan_assets(out, assets, roots, share_private=False, source_hashes=None):
    """Plan all changes before touching anything. Never guess equality from timestamps."""
    guard_path(out, directory=True)
    manifest_path = os.path.join(out, ASSET_MANIFEST)
    old = read_asset_manifest(manifest_path) or {}
    prior = old.get("current", {})
    pending = old.get("pending", {})
    if not isinstance(prior, dict) or not isinstance(pending, dict):
        fail("Invalid managed game asset manifest. Choose a clean build folder.")
    prior = dict(prior)
    roots = [lp(r) for r in roots]
    root_keys = [asset_rel(r, out) for r in roots]
    def managed(k):
        return any(k == r or k.startswith(r + "/") for r in root_keys)
    wanted = {k: v for k, v in prior.items() if not managed(k)}
    jobs, remove, detach = [], [], []
    supplied = dict(source_hashes or {})
    known = set()
    signatures = {}
    # An earlier explicit Link build can have a root junction. Replace the
    # directory link itself only; do not follow it or its children.
    for root in roots:
        if os.path.lexists(root) and is_link(root):
            guard_path(os.path.dirname(root), directory=True)
            detach.append(root)
        else:
            guard_path(root, directory=True)
    for dst, src in assets.items():
        dst, src = lp(dst), lp(src)
        k = asset_rel(dst, out)
        if not managed(k) or k in known:
            fail("Conflicting game asset paths: %s" % dst)
        known.add(k)
        st = os.stat(src)
        signatures[src] = asset_signature(src)
        h = supplied.get(asset_key(src))
        if h is None:
            h = supplied[asset_key(src)] = digest_file(src)
        wanted[k] = h
        if share_private and not LINUX and getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY:
            # The read-only attribute is shared by every NTFS hard link;
            # failed replacement cleanup must never clear it on the source.
            share = False
        else:
            share = share_private
        linked = False
        if not any(asset_key(dst).startswith(asset_key(root) + os.sep) for root in detach):
            guard_path(dst)
            signatures[dst] = asset_signature(dst)
            if os.path.exists(dst):
                ts = os.stat(dst)
                same = os.path.samestat(st, ts)
                existing = h if same else digest_file(dst)
                if existing != h and existing not in (prior.get(k), pending.get(k)):
                    copy_conflict(dst)
                # Journal the actual verified generation currently present,
                # including a previously interrupted pending generation.
                prior[k] = existing
                linked = same and share
                if linked or (existing == h and not share and ts.st_nlink == 1):
                    continue
        jobs.append((src, dst, st.st_size, h, share))
    for root in roots:
        if root in detach:
            continue
        for dst in files_under(root):
            k = asset_rel(dst, out)
            if k in known:
                continue
            # Only remove verified assets left by a previous generation.
            # Do not delete arbitrarily named .part files, user mods, or
            # unknown legacy files from an existing real folder.
            existing = digest_file(dst)
            signatures[dst] = asset_signature(dst)
            if existing not in (prior.get(k), pending.get(k)):
                copy_conflict(dst)
            prior[k] = existing
            remove.append(dst)
    return dict(out=out, path=manifest_path, prior=prior, wanted=wanted, jobs=jobs, remove=remove,
                detach=detach, signatures=signatures)


def check_asset_space(out, plan):
    # A successful link writes no file contents; an individual copy fallback
    # checks space immediately before creating the temporary replacement.
    size = sum(n for _, _, n, _, link in plan["jobs"] if not link)
    if size:
        free = free_bytes(out)
        if size + (1 << 30) > free:
            fail("Copying your game's files into %s needs about %.1f GB, and %.1f GB are free on that drive. "
                 "Choose a folder on a drive with room, or keep the files where they are." % (out, size / 1e9, free / 1e9))
    say("copying the game's files will take about %.1f GB" % (size / 1e9))


def apply_assets(plan, phase="files"):
    """Publish planned assets atomically per file and journal interrupted generations."""
    path = plan["path"]
    for file, signature in plan["signatures"].items():
        guard_path(file)
        if asset_signature(file) != signature:
            fail("Game asset changed while building: %s. Retry after closing the game or any editing tools." % file)
    # Staging is outside ROMFS and DLC, so process termination cannot leave
    # an unknown file inside either managed asset tree. Names are unique;
    # only files from the staging area are considered for cleanup.
    staging = os.path.join(lp(plan["out"]), ".wondershot-asset-staging")
    guard_path(staging, directory=True)
    os.makedirs(staging, exist_ok=True)
    for name in os.listdir(staging):
        if re.fullmatch(r"\.wondershot-(?:link|copy)-[a-z0-9_]+\.part", name):
            leftover = os.path.join(staging, name)
            guard_path(leftover)
            os.unlink(leftover)
    write_asset_manifest(path, {"current": plan["prior"], "pending": plan["wanted"]})
    for root in plan["detach"]:
        (os.unlink if LINUX or os.path.islink(root) else os.rmdir)(root)
    total = sum(n for _, _, n, _, _ in plan["jobs"]) or 1
    done = last = linked = 0
    for src, dst, size, expected, share in plan["jobs"]:
        guard_path(src)
        guard_path(dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # A normal build or update does not write through an installed hard
        # link. The fallback creates a uniquely named file and replaces it.
        if share and atomic_hardlink(src, dst, staging):
            linked += 1
        else:
            if free_bytes(dst) < size + (1 << 30):
                fail("Not enough free space to copy a game file when hard links are unavailable.")
            fd, pending = tempfile.mkstemp(prefix=".wondershot-copy-", suffix=".part", dir=staging)
            os.close(fd)
            try:
                shutil.copyfile(src, pending)
                if digest_file(pending) != expected:
                    fail("Game source changed during the copy: %s. Retry the build." % src)
                os.replace(pending, dst)
                try:
                    shutil.copystat(src, dst)
                except OSError:
                    pass
            finally:
                if os.path.lexists(pending):
                    os.unlink(pending)
        done += size
        if done - last >= (64 << 20) or done == total:
            last = done
            progress(phase, done / total)
    for dst in plan["remove"]:
        guard_path(dst)
        os.unlink(dst)
    write_asset_manifest(path, {"current": plan["wanted"]})
    if not os.listdir(staging):
        os.rmdir(staging)
    say("game files: %d shared with the private dump (no extra disk allocation)" % linked)
    progress(phase, 1.0)


def layer_space(dst, base, addon, files):
    """Bytes layer_romfs may write: none when it hard-links (link mode, the dump on the game folder's drive)"""
    if files != "copy" and can_hard_link(dst, base, addon):
        return 0
    total = 0
    for src in layer_plan(base, addon).values():
        try:
            total += os.stat(src).st_size
        except OSError:
            pass
    return total


def layer_romfs(dst, base, addon, link=True, share_private=False):
    """The game folder's romfs as a real folder: base (the Switch 1 game's romfs) with the add-on's files over it, as a .nup's
    romfs is. link: each file a hard link to the dump's own (no space, read in place), copied when it cannot be (another drive);
    otherwise copied. A file already there and the same is kept, so a build again only does what changed; files an earlier
    build left that are no longer in it go. Nothing of the dump is written: a link is only removed, never written through."""
    if not link or share_private:
        out = os.path.dirname(dst)
        assets = {os.path.join(lp(dst), rel): src for rel, src in layer_plan(base, addon).items()}
        planned = plan_assets(out, assets, [dst], share_private)
        check_asset_space(out, planned)
        apply_assets(planned, "layer")
        return
    if os.path.lexists(dst) and is_link(dst):
        (os.unlink if LINUX else os.rmdir)(dst)
    plan = layer_plan(base, addon)
    top = lp(dst)
    os.makedirs(top, exist_ok=True)
    for folder, _, names in os.walk(top):
        rel = os.path.relpath(folder, top)
        for n in names:
            if (n if rel == "." else os.path.join(rel, n)) not in plan:
                os.remove(os.path.join(folder, n))
    stats = {rel: os.stat(src) for rel, src in plan.items()}
    total = sum(st.st_size for st in stats.values()) or 1
    done = last = linked = copied = 0
    for rel, src in plan.items():
        t = os.path.join(top, rel)
        st = stats[rel]
        try:
            ts = os.stat(t)
        except OSError:
            ts = None
        current = ts is not None and (os.path.samestat(st, ts) or
                                      (ts.st_size == st.st_size and ts.st_mtime >= st.st_mtime - 2))
        if not current:
            os.makedirs(os.path.dirname(t), exist_ok=True)
            if ts is not None:
                os.remove(t)
            try:
                os.link(src, t)
                linked += 1
            except OSError:
                shutil.copyfile(src, t + ".part")
                os.replace(t + ".part", t)
                try:
                    shutil.copystat(src, t)
                except OSError:
                    pass
                copied += 1
        done += st.st_size
        if done - last >= (256 << 20) or done == total:
            last = done
            progress("layer", done / total)
    say("romfs: %d files, the add-on's over the game's (%d linked, %d copied, the rest kept)" % (len(plan), linked, copied))
    progress("layer", 1.0)


def check_space(out, pairs, extra=0):
    """Stops before the long steps when copying the game's files would not fit: [(source, its place in the folder)], and extra
    bytes more (the romfs layer_romfs makes)"""
    need = extra + sum(size for src, dst in pairs for _, _, size in copy_plan(src, dst))
    free = free_bytes(out)
    if need + (1 << 30) > free:
        fail("Copying your game's files into %s needs about %.1f GB, and %.1f GB are free on that drive. Choose a folder on "
             "a drive with room, or keep the files where they are." % (out, need / 1e9, free / 1e9))
    say("copying the game's files will take about %.1f GB" % (need / 1e9))


def copy_game_files(out, pairs, phase="files", share_private=False):
    """Keep independent copies (or consolidate verified Builder-owned assets)."""
    assets = {}
    for src, dst in pairs:
        assets.update(copy_sources(src, dst))
    plan = plan_assets(out, assets, [dst for _, dst in pairs], share_private)
    check_asset_space(out, plan)
    apply_assets(plan, phase)


def junction(link, target):
    """A directory junction (no administrator needed): the game folder reads the player's dump where it is"""
    if LINUX:
        if os.path.islink(link):
            os.unlink(link)
        elif os.path.lexists(link):
            return False
        os.symlink(target, link, target_is_directory=True)
        return True
    if os.path.lexists(link):
        if os.path.islink(link) or os.path.isjunction(link):
            os.rmdir(link)   # (a junction of an earlier build: only the link goes, never what it points at)
        else:
            return False
    import _winapi

    try:
        _winapi.CreateJunction(os.path.abspath(target), os.path.abspath(link))
    except OSError:
        return False
    return True


def copy_renhdrum(out, tools, build_dir):
    """Bundle the platform's rumble library. If absent, the game keeps its plain rumble fallback."""
    name = "renhdrum.so" if LINUX else "renhdrum.dll"
    for folder in dict.fromkeys((os.path.join(tools, "third_party", "renhdrum"),
                                 os.path.join(ROOT, "third_party", "renhdrum"), build_dir)):
        source = os.path.join(folder, name)
        dest = os.path.join(out, name)
        if os.path.isfile(source):
            if not os.path.isfile(dest) or not os.path.samefile(source, dest):
                shutil.copy2(source, dest)
            return True
    return False


def assemble(out, work, tools, dlc, romfs, exefs, files="link", layered=False, direct=None, builder_sdk=None,
             ray_reconstruction=None, frame_generation=None, fsr_frame_generation=None):
    os.makedirs(out, exist_ok=True)
    build_dir = os.path.join(work, "sa", "build")
    image = os.path.join(work, "sa", "image", "image.bin")
    for name, src in ((EXE, os.path.join(build_dir, EXE)), (VK, os.path.join(build_dir, VK)), ("image.bin", image)):
        if not os.path.isfile(src):
            fail("The build did not make %s." % name)
        # The Linux loader maps wonder_vk.dll to wonder_vk.so beside the executable.
        dest = {EXE: "wonder", VK: "wonder_vk.so"}.get(name, name) if LINUX else name
        shutil.copy2(src, os.path.join(out, dest))
    if LINUX:
        shutil.copy2(os.path.join(build_dir, "libSDL2-2.0.so.0"), out)
        icon = os.path.join(ROOT, "builder", "setup", "wonder.bmp")
        if os.path.isfile(icon):
            shutil.copy2(icon, os.path.join(out, "wondershot.bmp"))
    third = os.path.join(tools, "third_party")
    for sub, names in (("sdl2", ("SDL2.dll", "SDL3.dll")),):
        for n in names:
            p = os.path.join(third, sub, n)
            if os.path.isfile(p):
                shutil.copy2(p, os.path.join(out, n))
    # Only an explicitly provisioned NGX SDK supplies the Super Resolution runtime.
    sdk = os.path.join(tools, "ngx")
    if LINUX or not os.path.isdir(sdk):
        sdk = os.environ.get("LONGSHOT_NGX_SDK", "")
    sdk = builder_sdk or sdk
    name = "libnvidia-ngx-dlss.so.310.9.16" if LINUX else "nvngx_dlss.dll"
    runtime = os.path.join(sdk, "runtime", name)
    if sdk and os.path.isfile(runtime) and os.path.isfile(os.path.join(sdk, "LICENSE.txt")):
        folder = os.path.join(out, "ngx")
        os.makedirs(folder, exist_ok=True)
        for path in (runtime, os.path.join(sdk, "LICENSE.txt")):
            shutil.copy2(path, folder)
    place_ray_reconstruction(out, ray_reconstruction)
    place_frame_generation(tools, out, frame_generation)
    place_fsr_frame_generation(tools, out, fsr_frame_generation)
    # Prefer the Builder's matching library over a stale copy in the compilation workspace.
    copy_renhdrum(out, tools, build_dir)
    # the game's files: read where they are (a junction), or already copied into the folder (files == "copy")
    stamp = os.path.join(out, "wondershot_version.txt")
    copied_before = layered_before = False
    try:
        with open(stamp, encoding="utf-8") as f:
            words = f.read().split()
            copied_before, layered_before = "files=copy" in words, "romfs=layered" in words
    except OSError:
        pass
    for index in ("wondershot_romfs.idx", "wondershot_dlc.idx"):   # (the game reads an index before a folder)
        if not direct:
            remove_file(os.path.join(out, index))
    if direct:
        for name in ("romfs", "dlc"):
            folder = os.path.join(out, name)
            if os.path.lexists(folder) and is_link(folder):
                (os.unlink if LINUX else os.rmdir)(folder)   # (only the link goes, never what it points at)
            elif os.path.isdir(folder) and (copied_before or (layered_before and name == "romfs")):
                say("the copy of the game's %s is removed: the game reads your .nup now" % name)
                shutil.rmtree(lp(folder))
            elif os.path.isdir(folder):
                say("%s is not used any more (the game reads your .nup); it was left as it is" % folder)
        direct.write(out)
    for name, target in (("romfs", romfs), ("dlc", dlc)):
        if direct or files == "copy" or (layered and name == "romfs"):   # (the layered romfs is a real folder made by layer_romfs)
            continue
        link = os.path.join(out, name)
        ours = copied_before or (layered_before and name == "romfs")
        if ours and os.path.isdir(link) and not is_link(link):   # (our own copy of an earlier build: now to be linked)
            say("the copy of the game's %s is removed: the folder reads your dump in place now" % name)
            shutil.rmtree(lp(link))
        if target is None:
            continue
        if not junction(link, target):
            fail("%s could not be linked to %s. Is %s already something else?" % (link, target, link))
    # the button icons' font, drawn here (nx2/wonder_prompt_font.py) from Windows' own Segoe UI for the letters
    prompts = os.path.join(out, "prompts")
    os.makedirs(prompts, exist_ok=True)
    font = ["--base", os.path.join(ROOT, "third_party", "fonts", "libertinus", "LibertinusSans-Bold.ttf")] if LINUX else []
    r = subprocess.run(PY + [os.path.join(HERE, "wonder_prompt_font.py"), "--out", os.path.join(prompts, "wonder_ext.ttf")] + font,
                       capture_output=True, text=True, cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        say("the button icons' font could not be made (%s): the game shows ? for its buttons" % (r.stderr.strip().splitlines() or ["?"])[-1])
    for folder in ("cache", "logs", "user", "shader_overrides"):
        os.makedirs(os.path.join(out, folder), exist_ok=True)


def write_stamp(out, tools, files, layered, direct, builder_sdk, fsr4=False, xess=False, ray_reconstruction=False,
                frame_generation=False, fsr_frame_generation=False):
    """What the builder app reads to say this folder is Wondershot, which release built it, and which game to build again from.
    Written last, once the whole build went through: a build that stops keeps the release it had (and is offered again)."""
    # One local release identity for the native title and the installed-build marker.
    # Both standalone Builder and RecompLauncher Easy Setup finish here.
    release = installed_version(tools)
    sys.path.insert(0, HERE)
    import wonder_title_version
    count = wonder_title_version.generate(out, release)
    if count:
        say("Title version: %s (%d native message archives)" % (release, count))
    path = os.path.join(out, "wondershot_version.txt")
    with open(path + ".part", "w", encoding="utf-8") as f:
        f.write("version=%s\nbuilt=%s\ngame=%s\nfiles=%s\n" % (release, time.strftime("%Y-%m-%d %H:%M"),
                                                                 direct.stored_path(out) if direct else GAME_PATH[0], files))
        if builder_sdk:
            f.write("dlss=1\n")
        if ray_reconstruction:
            f.write("dlssd=1\n")
        if frame_generation:
            f.write("dlssg=1\n")
        if fsr4:
            f.write("fsr4=1\n")
        if fsr_frame_generation:
            f.write("fsrfg=1\n")
        if xess:
            f.write("xess=1\n")
        if layered:
            f.write("romfs=layered\n")
    os.replace(path + ".part", path)


# ---- HDR: the game's tone mapper and final copy, edited on the player's PC (scripts/renodx_wonder_sw2.py) ----
# The two fragment programs the HDR replaces. Their SPIR-V is the game's own (translated by the renderer), so it is made here,
# from the player's game: the folder's wonder.exe runs once with RX_VK_DUMP_FRAG (vk_shader.cpp frag_override) until the
# title has drawn both, the script edits them into shader_overrides/hdr/, and the dumps are deleted. Nothing of it is shipped.
HDR_PROGRAMS = ("9c39b1dd1e1bad88", "b7914ae65792d0c8")   # (the tone mapper, the final copy: both drawn on the title)
HDR_WAIT = 240   # (seconds the game may take to draw both: the first start translates every shader it meets)
# The shader tools the edit needs, instead of the Vulkan SDK: glslang's own Windows release, and SPIRV-Cross (no Windows
# release of its own) compiled here from its sources with llvm-mingw. (name, sha256, size, urls), each checked as tools.lock's
GLSLANG = ("glslang 16.6.0", "82bf434e69b9bb4829de7e2b4bc2c5e7a7861e53d66cf75e5cc70f5f694a8d9b", 13734779,
           ["https://github.com/KhronosGroup/glslang/releases/download/16.6.0/glslang-16.6.0-windows-x86_64-release.zip"])
SPIRV_CROSS = ("SPIRV-Cross vulkan-sdk-1.4.341.0", "da2a75f72140caf4cccd6370cb6b25d09004f8cd2e6cda1abdfc4b2011f387a0", 4363752,
               ["https://github.com/KhronosGroup/SPIRV-Cross/archive/refs/tags/vulkan-sdk-1.4.341.0.zip"])
SPIRV_CROSS_SOURCES = ("main", "spirv_cfg", "spirv_cpp", "spirv_cross", "spirv_cross_parsed_ir", "spirv_cross_util", "spirv_glsl",
                       "spirv_hlsl", "spirv_msl", "spirv_parser", "spirv_reflect")


class HdrSkipped(Exception):
    pass


def ensure_shader_tools(tools):
    """Use the packaged Linux tools or prepare the Windows shader tool cache."""
    d = os.path.join(tools, "shader-tools")
    if LINUX:
        for name in ("glslang", "spirv-cross"):
            if not os.access(os.path.join(d, name), os.X_OK):
                raise HdrSkipped("missing Linux shader tool " + name)
        progress("hdr", 0.25)
        return d
    os.makedirs(d, exist_ok=True)
    glslang, cross = os.path.join(d, "glslang.exe"), os.path.join(d, "spirv-cross.exe")
    if not os.path.isfile(glslang):
        say("fetching %s" % GLSLANG[0])
        z = os.path.join(d, "glslang.download.zip")
        download(GLSLANG[3], GLSLANG[1], GLSLANG[2], z, lambda f: progress("hdr", 0.15 * f))
        with zipfile.ZipFile(z) as zz, open(glslang + ".part", "wb") as f:
            f.write(zz.read("bin/glslang.exe"))
        os.replace(glslang + ".part", glslang)
        os.remove(z)
    if not os.path.isfile(cross):
        say("fetching and compiling %s" % SPIRV_CROSS[0])
        z = os.path.join(d, "spirv-cross.download.zip")
        download(SPIRV_CROSS[3], SPIRV_CROSS[1], SPIRV_CROSS[2], z, lambda f: progress("hdr", 0.15 + 0.05 * f))
        sources = [name + ".cpp" for name in SPIRV_CROSS_SOURCES]
        licenses = ("LICENSE", "LICENSES")
        with tempfile.TemporaryDirectory(prefix="sc-", dir=d) as src:
            # Only extract the CLI sources and their headers. The archive's
            # versioned folder and nested test fixtures can exceed MAX_PATH.
            with zipfile.ZipFile(z) as archive:
                for member in archive.infolist():
                    parts = member.filename.split("/")
                    if len(parts) != 2 or member.is_dir():
                        continue
                    name = parts[1]
                    if name not in sources and name not in licenses and not name.endswith((".h", ".hpp")):
                        continue
                    with archive.open(member) as packed, open(lp(os.path.join(src, name)), "wb") as unpacked:
                        shutil.copyfileobj(packed, unpacked)
            os.remove(z)
            cxx = os.path.abspath(os.path.join(tools, "llvm-mingw", "bin", "clang++.exe"))
            r = subprocess.run([cxx, "-std=c++17", "-O1", "-static", "-o", "spirv-cross.exe"] + sources,
                               cwd=src, capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0:
                raise HdrSkipped("SPIRV-Cross did not compile: %s" % (r.stderr.strip().splitlines() or ["?"])[-1])
            for lic in licenses:
                p = os.path.join(src, lic)
                if os.path.isfile(lp(p)):
                    shutil.copyfile(lp(p), lp(os.path.join(d, "SPIRV-Cross-" + lic + ".txt")))
            os.replace(lp(os.path.join(src, "spirv-cross.exe")), lp(cross))
    progress("hdr", 0.25)
    return d


def recover_legacy_hdr_cache(out):
    """Old Windows Builders parked the player's cache here during capture. Never merge or discard competing caches."""
    cache, aside = (lp(os.path.join(out, name)) for name in ("cache", "cache.hdr-aside"))
    if not os.path.lexists(aside):
        return
    try:
        if not os.path.isdir(aside) or not unredirected(aside):
            say("HDR: cache.hdr-aside is not a local cache directory; left untouched.")
            return
        if os.path.lexists(cache):
            if not os.path.isdir(cache) or not unredirected(cache) or os.listdir(cache):
                say("HDR: keeping the active cache and the older cache.hdr-aside separately.")
                return
            os.rmdir(cache)   # only an empty directory (assemble creates it even before the first run)
        os.rename(aside, cache)   # same filesystem; no copying individual caches away from their indexes
        say("HDR: restored the cache left by an earlier Builder.")
    except OSError as err:
        # A locked directory need not prevent fresh translations in the capture. The backup remains available.
        say("HDR: could not restore the old cache; leaving it in place:", err)


def dump_hdr_programs(out, dumps):
    """Capture the two fragment programs from one local run of the installed game."""
    for p in dumps.values():
        if os.path.exists(p):
            os.remove(p)
    if not LINUX and prepare_title is None:
        recover_legacy_hdr_cache(out)
    env = dict(os.environ)
    env["RX_VK_DUMP_FRAG"] = ",".join(HDR_PROGRAMS)
    env["HOS_WONDER_HDR_BUILD"] = "1"
    # This short title capture must not try to prepare the entire shader seed, particularly on a rebuild.
    env["RX_VK_PRECOMPILE"] = "0"
    # A cached program skips translation and therefore the fragment dump. Disable disk shader lookups in
    # this child only, rather than moving the player's caches (which cannot be restored after a forced exit).
    env.update(RX_VK_NO_PROGRAM_CACHE="1", RX_VK_PCACHE_LOAD="0")
    if prepare_title is not None:
        env["RECOMPLAUNCHER"] = "1"
        env["HOS_HEADLESS"] = "1"
    if LINUX or prepare_title is not None:
        env["LONGSHOT_NO_UPDATE_CHECK"] = "1"
        for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS"):
            env.pop(key, None)
    log = os.path.join(out, "logs", "hdr_dump.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "w", encoding="utf-8", errors="replace") as lf:
        p = subprocess.Popen([os.path.join(out, "wonder" if LINUX else EXE)], cwd=out, env=env, stdout=lf, stderr=subprocess.STDOUT)
        t0 = time.time()
        try:
            while True:
                got = [path for path in dumps.values() if os.path.isfile(path)]
                progress("hdr", 0.25 + 0.6 * min(1.0, (len(got) + (time.time() - t0) / HDR_WAIT) / (len(HDR_PROGRAMS) + 1)))
                if len(got) == len(HDR_PROGRAMS):
                    time.sleep(1)   # (the second file's last words written)
                    break
                if p.poll() is not None:
                    raise HdrSkipped("the game closed before it drew its title (exit code %s, see logs/hdr_dump.log)" % p.returncode)
                if time.time() - t0 > HDR_WAIT:
                    raise HdrSkipped("the game did not draw its title within %d s (see logs/hdr_dump.log)" % HDR_WAIT)
                time.sleep(0.5)
        finally:
            if p.poll() is None:   # (this run only: its own process tree, by its id)
                if LINUX:
                    p.terminate()
                    try:
                        p.wait(5)
                    except subprocess.TimeoutExpired:
                        p.kill()
                else:
                    try:
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    # Process-tree enumeration can stall even after the capture process exits.
                    if p.poll() is None:
                        p.kill()
                p.wait(30)


def make_wide_ui(out):
    """wide_ui/ for 21:9, 32:9, 4:3 and 16:10 screens, from the folder's own layouts; a failure leaves the 16:9 UI in the
    middle. Then quit_ui/ and title_ui/, the pause menus' Achievements and Quit Game buttons and the title screen's PC settings button over those
    and the 16:9 ones; a failure leaves the menus the game's. And thai/, Thai for a copy whose add-on content has none"""
    for script, folder, what in (("wonder_wide_ui.py", "wide_ui", "The wide/tall UI"),
                                 ("wonder_quit_button.py", "quit_ui", "The pause menus' Achievements and Quit Game buttons"),
                                 ("wonder_title_button.py", "title_ui", "The title screen's PC settings button"),
                                 ("wonder_thai.py", "thai", "Thai from the game's own texts")):
        r = subprocess.run(PY + [os.path.join(HERE, script), "--game", out], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in r.stdout.splitlines():
            say(line)
        if r.returncode != 0:
            shutil.rmtree(os.path.join(out, folder), ignore_errors=True)
            say("%s was not made: %s" % (what, ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1]))


def fit_mods(out, work):
    """The mods the Builder installed, made for the version of the game the folder has now (nx2/mod_store.py renumber): a newer
    add-on opens some files by other names. A failure is told and tried again when the Mods page is opened"""
    if not os.path.isdir(os.path.join(out, "mods")):
        return
    r = subprocess.run(PY + [os.path.join(HERE, "wonder_mods.py"), "--install", out, "--cache", os.path.join(work, "mods"), "list"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        say("mods: not looked at: %s" % ((r.stdout or r.stderr).strip().splitlines() or ["?"])[-1][:300])


def make_hdr(out, tools):
    """shader_overrides/hdr/ for the folder; a failure leaves the game as it is (HDR off works, HDR on is the game's own SDR)"""
    stage("hdr", "Making the HDR shaders" if prepare_title is not None
          else "Making the HDR shaders (the game opens for a moment)")
    dumps = {}
    try:
        shader_tools = ensure_shader_tools(tools)
        dumps = {k: os.path.join(out, k + ".frag.spv") for k in HDR_PROGRAMS}
        dump_hdr_programs(out, dumps)
        env = dict(os.environ)
        env["RENODX_TOOLS"] = shader_tools
        # A failed second conversion must not leave a newly encoded scene with an old decoder.
        with tempfile.TemporaryDirectory(prefix=".hdr-", dir=out) as staging:
            r = subprocess.run(PY + [os.path.join(ROOT, "scripts", "renodx_wonder_sw2.py"), "--dump", dumps[HDR_PROGRAMS[0]],
                                     "--copy-dump", dumps[HDR_PROGRAMS[1]], "--game", staging],
                               cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0:
                raise HdrSkipped("the HDR edit stopped: %s" % ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1])
            dest = os.path.join(out, "shader_overrides", "hdr")
            os.makedirs(dest, exist_ok=True)
            for k in HDR_PROGRAMS:
                name = k + ".frag.spv"
                os.replace(os.path.join(staging, "shader_overrides", "hdr", name), os.path.join(dest, name))
        say("HDR shaders made: shader_overrides/hdr")
    except (HdrSkipped, OSError, zipfile.BadZipFile, subprocess.TimeoutExpired) as why:
        say("@@warn", "The game build is complete. The HDR shaders could not be made (%s). Press Build again to retry." % why)
    finally:
        for p in dumps.values():   # (the game's own code: not left lying in the folder)
            if os.path.exists(p):
                os.remove(p)
    progress("hdr", 1.0)


PIPELINES_BUILT = os.path.join("cache", "wondershot_pipelines.bin.built")   # (gpu/vk/vk_draw.cpp precompile_built_path)
SEED = "wondershot_shaders.bin"            # (beside the game: gpu/vk/vk_shader.cpp seed_path)
LEGACY_SEED = "longshot_shaders.bin"       # (what builds up to v0.1.1-alpha.99 wrote: read by the game only while SEED is missing)
PREPARED = os.path.join("cache", "wondershot_prepared.bin")   # (gpu/vk/vk_draw.cpp prepared_path)
# A seed of no programs: the game reads it as no seed (vk_shader.cpp seed_open), as it reads a missing one
EMPTY_SEED = b"HKSEED01" + bytes(8)


def stage_pipeline_list(out):
    """Wonder's own pipeline state list (assets/pipeline_states/wondershot/, nx2/pipeline_states.py wonder) written beside the
    game as wondershot_pipeline_states_shipped.bin, for the shader preparation that follows to translate and note. Hashes and
    draw state only, no game code. A new or changed list also drops the marker that every noted pipeline is in the pipeline
    cache, so no start takes the old marker as covering it. The list missing or unreadable: a line, and the folder as it was
    (the game prepares and plays without it). Returns its record count, or None"""
    sys.path.insert(0, HERE)
    import pipeline_states
    try:
        recs, changed = pipeline_states.wonder_stage(out, ROOT)
    except (SystemExit, OSError) as why:
        say("Wonder's pipeline list was left out (%s); shaders are prepared without it." % why)
        return None
    if changed:
        try:
            os.remove(os.path.join(out, PIPELINES_BUILT))
        except FileNotFoundError:
            pass
    say("Wonder's pipeline list: %d pipelines%s" % (len(recs), " (new for this folder)" if changed else ""))
    return len(recs)


def pipeline_list_imported(out):
    """Whether the game's shader preparation took in the staged list as it is now: gpu/vk/vk_draw.cpp writes
    cache/wondershot_pipeline_states_shipped.imported (the list's size and FNV-1a hash) once it noted the list's pipelines"""
    try:
        with open(os.path.join(out, "wondershot_pipeline_states_shipped.bin"), "rb") as f:
            data = f.read()
        with open(os.path.join(out, "cache", "wondershot_pipeline_states_shipped.imported"), "rb") as f:
            stamp = f.read()
    except OSError:
        return False
    h = 0xCBF29CE484222325
    for b in data:
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return stamp == len(data).to_bytes(8, "little") + h.to_bytes(8, "little")


def no_legacy_seed(out):
    """After a census that failed: an older build's seed (LEGACY_SEED, which the game reads while SEED is missing) is not left to
    stand for this dump. It is not removed (the files an older Wondershot wrote stay as they were): an empty SEED stands before
    it, which the game reads as no seed. Without an older seed nothing is written"""
    if os.path.isfile(os.path.join(out, LEGACY_SEED)) and not os.path.exists(os.path.join(out, SEED)):
        try:
            with open(os.path.join(out, SEED + ".part"), "wb") as f:
                f.write(EMPTY_SEED)
            os.replace(os.path.join(out, SEED + ".part"), os.path.join(out, SEED))
        except OSError as error:
            say("The seed an older build left could not be set aside:", error)


def make_shaders(out):
    """Generate a local seed from the installed dump, then prepare it on this PC without opening the game."""
    from pathlib import Path

    sys.path.insert(0, HERE)  # The packaged builders invoke this script with Python -I.
    import make_game

    seed = Path(out, SEED)
    exe = Path(out, "wonder" if LINUX else EXE)

    def invoke(cmd, phase, env=None):
        done = False

        def show(line):
            nonlocal done
            done |= line == "@@done shaders"
            if line.startswith("@@progress "):
                try:
                    progress(phase, float(line.split()[1]))
                except (IndexError, ValueError):
                    pass
                return None
            return line[2:] if line.startswith("@@") else line

        code = make_game.run(cmd, cwd=out, check=False, show=show, base=make_game.game_env(),
                             env=env, silence=make_game.PREPARE_SILENCE)
        return code, done

    stage("shader-census", "Reading the game's shader programs")
    try:
        # Keep a partial seed away from the renderer; a scan of a new dump must not leave an old seed
        # active on failure. The file contains shader code from the player's dump, never a release asset.
        seed.unlink(missing_ok=True)
        with tempfile.TemporaryDirectory(prefix=".shader-census-", dir=out) as work:
            pending = Path(work, seed.name)
            code, _ = invoke([*PY, os.path.join(HERE, "shader_census.py"), "--wonder-game", out,
                           "--out", str(pending)], "shader-census")
            if code != 0 or not pending.is_file():
                say("Shader precompile skipped: could not read the game's shader programs.")
                no_legacy_seed(out)
                return False
            pending.replace(seed)
        listed = stage_pipeline_list(out)
        stage("shaders", "Preparing shaders for this GPU")
        code, done = invoke([str(exe), "--prepare-shaders", "--compile-shaders", "most"],
                            "shaders", {"LONGSHOT_NO_UPDATE_CHECK": "1"})
        # The renderer can exit successfully after work that doesn't touch the seed. Its prepared
        # stamp must belong to this invocation (it is also renewed when this seed was already prepared).
        stamp = Path(out, PREPARED)
        if (code != 0 or not done or not stamp.is_file() or
                stamp.stat().st_mtime_ns < seed.stat().st_mtime_ns):
            say("Shader precompile did not finish on this GPU; the game can still compile shaders when it runs.")
            return False
        if listed and not pipeline_list_imported(out):
            say("Wonder's pipeline list was not taken in by the preparation; the game's first start takes it in.")
        progress("shaders", 1.0)
        return True
    except OSError as error:
        say("Shader precompile skipped:", error)
        return False


def default_tools():
    """The tools beside this script's package, or the builder's own folder in the player's profile"""
    own = os.path.join(ROOT, "python")
    if os.path.isdir(own):
        return ROOT
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "WondershotBuilder", "tools")


def playable(out):
    names = ("wonder", "wonder_vk.so", "libSDL2-2.0.so.0") if LINUX else (EXE, VK)
    return ((os.path.isdir(os.path.join(out, "romfs")) or os.path.isfile(os.path.join(out, "wondershot_romfs.idx")))
            and all(os.path.isfile(os.path.join(out, n)) for n in (*names, "image.bin")))


def stamp_game_line(out, stored):
    """wondershot_version.txt's game= line made to say stored (the .nup as the indexes now name it); the other lines as they were"""
    path = os.path.join(out, "wondershot_version.txt")
    try:
        with open(path, encoding="utf-8", newline="") as f:
            lines = f.read().splitlines()
    except OSError:
        return
    if "game=" + stored in lines:
        return
    lines = ["game=" + stored if line.startswith("game=") else line for line in lines]
    part = path + ".part"
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(part, path)


def relink(out, game=None, check_only=False):
    """A direct-read folder's indexes made to name its .nup again, after the folder or the .nup moved. The .nup is the one given
    (--game) or the only file inside the folder that is the .nup the indexes were made from (the same size and the same TOC
    hash, which holds every file's SHA-256: a name alone proves nothing). Nothing is built, extracted or copied."""
    nup = nup_tools()
    out = os.path.abspath(out)
    names = [n for n in (nup.ROMFS_INDEX, nup.DLC_INDEX) if os.path.isfile(os.path.join(out, n))]
    if nup.ROMFS_INDEX not in names:
        fail("%s does not read its game files from a .nup (it has no %s), so there is nothing to link." % (out, nup.ROMFS_INDEX))
    try:
        heads = [nup.read_index_head(os.path.join(out, n)) for n in names]
    except nup.BadIndex as error:
        fail("%s. Build the game again in the Wondershot Builder." % error)
    stored, size, toc = heads[0]
    if any(h[1:] != (size, toc) for h in heads):
        fail("The game files indexes in %s were not made from one .nup. Build the game again in the Wondershot Builder." % out)
    here = nup.index_nup_file(os.path.join(out, names[0]), stored)
    if game:
        game = os.path.abspath(game)
        if not os.path.isfile(game):
            fail("%s is not a file." % game)
        if not nup.nup_matches(game, size, toc):
            fail("%s is not the .nup this game folder was built from (another size or other contents). To build from it, "
                 "use Rebuild." % game)
    else:
        if all(h[0] == stored for h in heads) and nup.nup_matches(here, size, toc):
            if not check_only:
                stamp_game_line(out, stored)   # (the game itself names a .nup it found again, in the indexes: the stamp follows)
            say("@@relink ok %s is linked already: %s" % (out, here))
            return here
        found, complete = nup.find_nups(out, size, toc)
        if not complete:
            fail("There are too many files in %s to look through for your .nup. Choose the .nup yourself." % out)
        if not found:
            fail("The .nup this game was built from is not inside %s, and was not at %s. Choose it, and Wondershot will "
                 "link to it without building again." % (out, here))
        if len(found) > 1:
            fail("More than one copy of the .nup this game was built from is inside %s, so none is picked for you. Choose the one "
                 "to use.\nThe copies:\n%s" % (out, "\n".join(found)))
        game = found[0]
    if check_only:
        say("@@relink ok %s is the .nup this game folder was built from" % game)
        return
    now = nup.index_nup_path(game, out)
    for name, head in zip(names, heads):
        if head[0] != now:
            nup.relink_index(os.path.join(out, name), game)
    stamp_game_line(out, now)
    say("@@relink ok the game now reads its files from %s" % game)
    return game


def launcher_archive(out, game, *, play=False):
    """Resolve both indexes before skipping a build or starting the game."""
    try:
        return relink(out, game)
    except SystemExit:
        if play:
            # Play displays exit_codes from recomplauncher.json. Only prepare
            # understands the wrong-input protocol that reopens the picker.
            sys.exit(42)
        say("wrong-input game Locate the original .nup in Easy Setup to relink this installation.")
        raise


def prepare(game, out, work, tools, jobs, dlss=False, fsr4=False, xess=False, ray_reconstruction=False,
            frame_generation=False, fsr_frame_generation=False):
    """Rebuild from the indexed archive, or the private copy of a folder or legacy dump."""
    from pathlib import Path

    dedicated = unredirected(work) and (within(work, out) or
                (os.path.basename(out) == "Wondershot" and
                 asset_key(work) == asset_key(os.path.join(os.path.dirname(out), "cache", "build"))))
    work = os.path.realpath(work)
    marker = Path(out, "launcher-build-complete")
    source_file = Path(work, "launcher-dump.txt")
    version = installed_version(tools)
    old = read_version(source_file)
    saved = Path(work, old) if re.fullmatch(r"(?:dump-[0-9a-f]{24}|dump|launcher-source(?:-[0-9a-f]{16})?)", old) else None
    previous_source = saved
    if game:
        game = os.path.abspath(game)
        src = os.path.normcase(os.path.realpath(game))
        for folder in (out, work):
            dest = os.path.normcase(os.path.realpath(folder))
            if src == dest or src.startswith(dest + os.sep) or dest.startswith(src + os.sep):
                fail("Keep the dump, output and build cache in separate folders.")
    indexed = Path(out, "wondershot_romfs.idx").is_file() and not (game and os.path.isdir(game))
    if indexed:
        game = launcher_archive(out, game)
    if (indexed or not game) and marker.is_file() and playable(out) and read_version(marker) == version:
        # The launcher supplies the selected options even when reusing the same source.
        # A same-version build can still need a different renderer.
        try:
            stamp = Path(out, "wondershot_version.txt").read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            stamp = []
        if (("dlss=1" in stamp) == dlss and ("fsr4=1" in stamp) == fsr4
                and ("xess=1" in stamp) == xess and (not xess or xess_sdk(tools).complete(out))
                and (not fsr4 or fsr4_installed(tools, out))):
            # (Ray Reconstruction is only its runtime: added or taken out without building again)
            want = dlss and ray_reconstruction
            if (("dlssd=1" in stamp) != want
                    or want and not os.path.isfile(os.path.join(out, "ngx", ray_reconstruction_name()))):
                set_ray_reconstruction(tools, out, want)
            # (AMD's frame generation is one DLL; DLSS's is files too, except that a Windows game without it has to be
            # compiled with Streamline, so it goes on to the build below once the files are had)
            want = fsr4 and fsr_frame_generation and not LINUX
            if ("fsrfg=1" in stamp) != want or want and not fsr_frame_generation_installed(tools, out):
                set_option(tools, out, "fsrfg=1", want)
            want = dlss and frame_generation
            compile_it = want and not LINUX and "dlssg=1" not in stamp and bool(provision_frame_generation(tools))
            if not compile_it:
                if ("dlssg=1" in stamp) != want:
                    if LINUX or not want:
                        set_option(tools, out, "dlssg=1", want)
                elif want and not frame_generation_installed(tools, out):
                    set_option(tools, out, "dlssg=1", True)
                say("progress 1 Already built")
                return
    marker.unlink(missing_ok=True)
    files = "copy"
    if game:
        if os.path.isdir(game):
            exefs, romfs, dlc = dump_folders(os.path.realpath(game))
            if not exefs or not romfs:
                fail("Choose the folder containing exefs and romfs.")
            # Reuse an unchanged private folder when the launcher supplies
            # the original again. A replacement is staged independently so
            # cancellation never destroys the previous source generation.
            os.makedirs(work, exist_ok=True)
            paths = ((exefs, "exefs"), (romfs, "romfs"), (dlc, "dlc/romfs"))
            reuse = False
            if previous_source and previous_source.is_dir() and unredirected(previous_source):
                original = {name + "/" + asset_rel(f, src): digest_file(f)
                            for src, name in paths if src for f in files_under(src)}
                prior_hashes = private_asset_hashes(*dump_folders(str(previous_source)))
                orig = {asset_rel(k, previous_source): v for k, v in prior_hashes.items()}
                reuse = original == orig
                if reuse:
                    saved = previous_source
                    source_provenance = read_asset_manifest(saved / SOURCE_MANIFEST)
                    # A changed source may legitimately match the original
                    # supplied now: start a new generation, don't bless it in place.
                    reuse = source_provenance is None or source_provenance == orig
            if not reuse:
                saved = Path(work, "launcher-source")
                if saved.exists():
                    saved = Path(work, "launcher-source-" + os.urandom(8).hex())
                stage("keep", "Keeping a local copy for future updates")
                with tempfile.TemporaryDirectory(prefix="launcher-source-", dir=work) as temporary:
                    candidate = Path(temporary, "source")
                    pairs = [(p, str(candidate / name)) for p, name in paths if p]
                    copy_game_files(candidate, pairs, phase="keep")
                    ex, ro, dl = dump_folders(str(candidate))
                    hashes = private_asset_hashes(ex, ro, dl)
                    validate_private_assets(str(candidate), hashes)
                    os.rename(candidate, saved)
                pending_source = source_file.with_suffix(".part")
                pending_source.write_text(saved.name + "\n", encoding="utf-8")
                pending_source.replace(source_file)
        else:
            if not os.path.isfile(game):
                fail("Choose the original .nup in Easy Setup.")
            files = "direct"
            saved = Path(game)
    elif saved is None or not saved.is_dir():
        fail("The cached game files are missing. Pick your original dump again.")
    build(str(saved), out, work, tools, jobs, files=files, dlss=dlss, fsr4=fsr4, xess=xess,
          private_copy=files == "copy" and within(saved, work) and unredirected(saved)
          and dedicated, ray_reconstruction=ray_reconstruction, frame_generation=frame_generation,
          fsr_frame_generation=fsr_frame_generation)
    for path, value in ((source_file, "direct" if files == "direct" else saved.name), (marker, version)):
        pending = path.with_suffix(".part")
        pending.write_text(value + "\n", encoding="utf-8")
        pending.replace(path)
    if dedicated and files == "copy":
        # Superseded generations may also remain from a cancelled compile.
        # Only remove completed Builder-created Easy Setup sources in this
        # dedicated workspace after the new build/selection has succeeded.
        # Unknown legacy sources or incomplete extraction folders are left
        # alone; never delete the player's selected original folder.
        for prior in Path(work).iterdir():
            if (prior == saved or not re.fullmatch(r"launcher-source(?:-[0-9a-f]{16})?", prior.name)
                    or not prior.is_dir() or not unredirected(prior) or not within(prior, work)
                    or not (prior / SOURCE_MANIFEST).is_file()):
                continue
            try:
                # Do not traverse any redirected descendant of a source.
                # The source manifest proves only Builder-owned managed files.
                hashed = private_asset_hashes(*dump_folders(str(prior)))
                expected = read_asset_manifest(prior / SOURCE_MANIFEST)
                if expected != {asset_rel(k, prior): v for k, v in hashed.items()}:
                    say("Keeping modified superseded private source: %s" % prior)
                    continue
                # A verified generation can contain extra Builder bookkeeping,
                # but no unexpected root-level data.
                if set(os.listdir(prior)) - {"romfs", "dlc", "exefs", SOURCE_MANIFEST, ASSET_MANIFEST}:
                    say("Keeping superseded private source with unexpected files: %s" % prior)
                    continue
                shutil.rmtree(lp(prior))
            except (OSError, SystemExit) as exc:
                say("Could not remove superseded private source: %s (%s)" % (prior, exc))
    stage("finish", "All set")


def keep_alpha62_marker(out, portable):
    """v0.1.1-alpha.62's Builder passes --portable or --no-portable and offers a rebuild unless this file agrees. The game
    reads neither: every install keeps its shaders in its own folder."""
    marker = os.path.join(out, "wondershot_portable.txt")
    if portable:
        with open(marker, "w", encoding="utf-8", newline="\n") as f:
            f.write("For the v0.1.1-alpha.62 Builder app. The game does not read this file.\n")
    elif portable is not None and os.path.isfile(marker):
        os.remove(marker)


def main():
    global prepare_title
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game")
    ap.add_argument("--out")
    ap.add_argument("--work", help="build workspace (defaults to build-workspace inside --out)")
    ap.add_argument("--tools")
    ap.add_argument("--jobs", type=int, default=0)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true", help="Build with RecompLauncher progress")
    mode.add_argument("--play", action="store_true", help="Run the built game in --out")
    mode.add_argument("--recover-install", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--profile", help="Use this Wondershot user ID with --play")
    mode.add_argument("--shaders-only", action="store_true", help="Prepare shaders for an already built game in --out")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--relink", action="store_true", help="a direct-read folder whose .nup moved: name it again, build nothing")
    ap.add_argument("--check-relink", action="store_true", help="only say whether --relink would work")
    ap.add_argument("--check-update", action="store_true")
    ap.add_argument("--update-builder")
    ap.add_argument("--game-files", choices=("link", "copy", "direct"), default="link",
                    help="link: the game folder reads the dump where it is; copy: romfs and dlc are copied into the folder; "
                         "direct (.nup only): the game reads its files from the .nup, nothing is unpacked")
    ap.add_argument("--portable", action=argparse.BooleanOptionalAction, help=argparse.SUPPRESS)
    ap.add_argument("--hdr-only", action="store_true", help="only make shader_overrides/hdr for the --out folder (built already)")
    ap.add_argument("--accept-nvidia-license", action="store_true", help="Accept the NVIDIA RTX SDK licence and enable DLSS")
    ap.add_argument("--ray-reconstruction", action="store_true",
                    help="With --accept-nvidia-license: install NVIDIA's DLSS Ray Reconstruction too (about 48 MB)")
    ap.add_argument("--frame-generation", action="store_true",
                    help="With --accept-nvidia-license: build in NVIDIA's DLSS Frame Generation and install its runtime "
                         "(Streamline on Windows, about 12 MB)")
    ap.add_argument("--fsr-frame-generation", action="store_true",
                    help="With --accept-amd-license (Windows): install AMD's machine-learning frame generation DLL too "
                         "(about 37 MB; Radeon RX 9000 on Windows 11. Other GPUs have FSR 3.1's without it)")
    mode.add_argument("--ray-reconstruction-only", action="store_true",
                      help="Add (with --ray-reconstruction) or remove Ray Reconstruction in a game built with DLSS; "
                           "nothing is compiled")
    ap.add_argument("--accept-intel-license", action="store_true",
                    help="Accept the pinned Intel XeSS SDK licence and install XeSS Super Resolution for Windows")
    ap.add_argument("--accept-amd-license", action="store_true",
                    help="Accept the pinned AMD FSR SDK licence and enable the Windows FSR 4 upscaler (FSR 3.1 is built in)")
    ap.add_argument("--enable-linux-fsr4", action="store_true", help="Install the optional bundled Linux FSR 4 provider")
    ap.add_argument("--update-to")
    ap.add_argument("--update-url")
    a = ap.parse_args()
    if a.profile is not None:
        if not a.play:
            ap.error("--profile requires --play")
        if not re.fullmatch(r"default|[0-9a-f]{16}", a.profile):
            ap.error("Invalid Wondershot profile ID")
    if a.accept_intel_license and LINUX:
        fail("--accept-intel-license installs Intel's Windows runtime, not a native Linux provider.")
    if a.accept_amd_license and LINUX:
        fail("--accept-amd-license is for the Windows FSR 4 runtime. FSR 3.1 is already included on Linux.")
    prepare_title = "Starting the build" if a.prepare else None
    tools = a.tools or os.environ.get("WONDERSHOT_TOOLS") or default_tools()
    recover_install(tools, SOURCE_OUTPUTS, "sources")
    if a.out:
        recover_install(os.path.abspath(a.out), GAME_OUTPUTS, "game")
    if a.recover_install:
        if not a.out:
            ap.error("--recover-install requires --out")
        return 0
    work = a.work or (os.path.join(a.out, "build-workspace") if a.out else None)
    if a.shaders_only:
        if not a.out or not playable(a.out):
            fail("--shaders-only needs --out: a folder Wondershot was built into.")
        return 0 if make_shaders(os.path.abspath(a.out)) else 1
    if a.play:
        if not a.out:
            fail("--play requires --out.")
        out = os.path.abspath(a.out)
        exe = os.path.join(out, "wonder" if LINUX else EXE)
        if not playable(out):
            fail("No complete Wondershot build in %s. Run setup first." % out)
        if os.path.isfile(os.path.join(out, "wondershot_romfs.idx")):
            launcher_archive(out, None, play=True)
        env = dict(os.environ, LONGSHOT_NO_UPDATE_CHECK="1", RECOMPLAUNCHER="1")
        if a.profile is not None:
            # The game resolves the ID against the same users as its own selector.
            env["WONDERSHOT_PROFILE"] = a.profile
        for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "LONGSHOT_TOOLS", "WONDERSHOT_TOOLS"):
            env.pop(key, None)
        if LINUX:
            os.chdir(out)
            os.execve(exe, [exe], env)
        return subprocess.call([exe], cwd=out, env=env)
    if a.enable_linux_fsr4 and not LINUX:
        fail("--enable-linux-fsr4 is for the Linux Builder.")
    fsr4 = a.accept_amd_license or a.enable_linux_fsr4
    rr = a.ray_reconstruction and a.accept_nvidia_license
    fg = a.frame_generation and a.accept_nvidia_license
    fsr_fg = a.fsr_frame_generation and a.accept_amd_license and not LINUX
    if a.ray_reconstruction_only:
        if not a.out or not playable(a.out):
            fail("--ray-reconstruction-only needs --out: a folder Wondershot was built into.")
        out = os.path.abspath(a.out)
        try:
            with open(os.path.join(out, "wondershot_version.txt"), encoding="utf-8") as f:
                built_dlss = "dlss=1" in f.read().splitlines()
        except (OSError, UnicodeError):
            built_dlss = False
        if rr and not built_dlss:
            fail("This game was built without DLSS. Build it again with DLSS to add Ray Reconstruction.")
        if not set_ray_reconstruction(os.path.abspath(tools), out, rr):
            fail("DLSS Ray Reconstruction was not changed. The log above says why.")
        say("@@done", out)
        return 0
    if a.prepare:
        if not a.out:
            fail("--prepare requires --out.")
        prepare(a.game, os.path.abspath(a.out), os.path.abspath(work), os.path.abspath(tools),
                a.jobs or min(4, os.cpu_count() or 1), dlss=a.accept_nvidia_license, fsr4=fsr4, xess=a.accept_intel_license,
                ray_reconstruction=rr, frame_generation=fg, fsr_frame_generation=fsr_fg)
        return 0
    if os.environ.get("RECOMPLAUNCHER") == "1" and (a.check_update or a.update_builder or a.update_to):
        fail("RecompLauncher manages updates for this installation.")
    if a.check_update:
        check_update(tools)
        return 0
    if a.update_builder:
        try:
            install_builder(os.path.abspath(tools), a.update_builder)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            fail("The Builder update could not be installed: %s" % error)
        return 0
    if a.relink or a.check_relink:
        if not a.out:
            fail("--relink needs --out: the game folder.")
        relink(a.out, a.game, check_only=a.check_relink)
        return 0
    if a.hdr_only:
        if not a.out or not os.path.isfile(os.path.join(a.out, "wonder" if LINUX else EXE)):
            fail("--hdr-only needs --out: a folder Wondershot was built into.")
        make_hdr(os.path.abspath(a.out), os.path.abspath(tools))
        return 0
    if not a.game:
        fail("--game is missing.")
    game = os.path.abspath(a.game)
    if a.check:
        check(game, work, tools)
        return 0
    if not a.out:
        fail("--out is missing.")
    jobs = a.jobs or max(1, (os.cpu_count() or 4) - 1)
    out, work, tools = os.path.abspath(a.out), os.path.abspath(work), os.path.abspath(tools)
    if a.update_to and a.update_url and os.environ.get(HANDOFF_ENV):
        say("(the update was installed by the process that started this one: it is not downloaded again)")
    elif a.update_to and a.update_url:
        if installed_version(tools) == a.update_to and os.path.isfile(os.path.join(tools, "nx2", "make_wonder.py")):
            # (a rebuild that stopped after the sources went in: they are not downloaded again)
            say("Wondershot %s's sources are in place already" % a.update_to)
        else:
            apply_update(tools, a.update_to, a.update_url)
        build_args = ["--game", game, "--out", out, "--work", work, "--tools", tools, "--jobs", str(jobs), "--game-files", a.game_files]
        if a.accept_intel_license:
            build_args.append("--accept-intel-license")
        if a.accept_nvidia_license:
            build_args.append("--accept-nvidia-license")
        if rr:
            build_args.append("--ray-reconstruction")
        if fg:
            build_args.append("--frame-generation")
        if fsr_fg:
            build_args.append("--fsr-frame-generation")
        if fsr4:
            build_args.append("--enable-linux-fsr4" if LINUX else "--accept-amd-license")
        if a.portable is not None:
            build_args.append("--portable" if a.portable else "--no-portable")
        return hand_off(tools, a.update_to, build_args)
    build(game, out, work, tools, jobs, a.game_files, a.accept_nvidia_license, fsr4, a.accept_intel_license,
          ray_reconstruction=rr, frame_generation=fg, fsr_frame_generation=fsr_fg)
    keep_alpha62_marker(out, a.portable)
    return 0


HANDOFF_ENV = "WONDERSHOT_UPDATED_TO"   # (set for the build an update hands over to: the release it installed)


def hand_off(tools, tag, build_args):
    """The build, by the make_wonder.py the update just put in place, in a Python of its own: this process loaded the old
    sources' modules (nup_dump and the rest) before they were replaced, so it builds nothing itself. The new process writes to
    the same output (the app's progress, log and Cancel see it as this build), and its exit code is this one's."""
    script = os.path.join(tools, "nx2", "make_wonder.py")
    if not os.path.isfile(script):
        fail("Wondershot %s's sources are incomplete (no nx2/make_wonder.py). Update again." % tag)
    say("building with Wondershot %s's own build script" % tag)
    sys.stdout.flush()
    sys.stderr.flush()
    env = dict(os.environ)
    env[HANDOFF_ENV] = tag
    try:
        p = subprocess.Popen(PY + [script] + build_args, cwd=tools, env=env, stdin=subprocess.DEVNULL, stdout=sys.stdout,
                             stderr=sys.stderr, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        fail("Wondershot %s's build could not be started (%s). Build again: the update is installed already." % (tag, error))
    try:
        return p.wait()
    except KeyboardInterrupt:
        p.kill()
        raise


def guarded():
    """main(), with a crash said as an @@error: its traceback is in the log, and the app shows its last lines, not a bare exit code"""
    try:
        return main()
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException as error:   # noqa: BLE001 (anything: the player gets the words, the log gets the traceback)
        import traceback
        text = traceback.format_exc()
        print(text, file=sys.stderr, flush=True)
        hint = " The PC ran out of memory: close other programs and build again." if isinstance(error, MemoryError) else ""
        say("@@error", "The build hit an unexpected problem: %s: %s.%s The last lines of the log:\n%s"
            % (type(error).__name__, error, hint, "\n".join(text.strip().splitlines()[-8:])))
        return 1


if __name__ == "__main__":
    sys.exit(guarded())
