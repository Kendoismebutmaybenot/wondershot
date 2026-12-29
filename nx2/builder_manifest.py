"""Windows Builder package ownership and exact-base updates (standard library only)."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import zipfile

MANIFEST = "builder-manifest.json"
BASE = "builder-base.json"
BOOT = {"tools/nx2/" + name for name in ("builder_manifest.py", "builder_update.py", "make_wonder.py")}
STAMPS = {"builder_version.txt", "tools/version.txt"}
RUNTIME = ("tools/python/", "tools/llvm-mingw/", "tools/cpm/", "tools/online-tools/",
           "tools/shader-tools/", "tools/third_party/", "tools/tools.lock", "tools/requirements.txt")


def asset_name(old, new):
    return f"BuilderPatch-{old}-to-{new}.wsdelta"


def fingerprint(file):
    with open(file, "rb") as stream:
        return [os.fstat(stream.fileno()).st_size, hashlib.file_digest(stream, "sha256").hexdigest()]


def owned(name):
    if name.startswith("tools/"):
        return name.split("/")[1].lower() in {
            "python", "llvm-mingw", "cpm", "online-tools", "shader-tools", "third_party",
            "gpu", "host", "nx2", "scripts", "assets", "builder", "tools.lock", "requirements.txt",
            "version.txt", "license", "readme.md"}
    return name in ("createdump.exe", "builder_version.txt", "recomplauncher.json", "WondershotBuilder.exe",
                    "WondershotBuilder.deps.json", "WondershotBuilder.runtimeconfig.json") or (
        "/" not in name and name.lower().endswith((".dll", ".dat", ".json.br")))


def validate(data):
    files = data["files"]
    if data["format"] != 1 or not isinstance(files, dict) or not STAMPS <= files.keys():
        raise ValueError("Incomplete Builder manifest.")
    seen = set()
    for name, item in files.items():
        if (not owned(name) or name.casefold() in seen or any(
                not part or part in (".", "..") or part.endswith((" ", ".")) or re.search(r'[\\:<>"|?*\x00-\x1f]', part)
                for part in name.split("/")) or not isinstance(item, list) or len(item) != 2
                or type(item[0]) is not int or item[0] < 0 or not re.fullmatch("[0-9a-f]{64}", item[1])):
            raise ValueError("Invalid Builder manifest entry: " + name)
        seen.add(name.casefold())
    return files


def load(path, version):
    try:
        data = json.loads(path.read_bytes())
        if data["version"] != version:
            raise ValueError("Wrong Builder manifest version.")
        return validate(data)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Invalid Builder manifest.") from error


def generate(folder, tag):
    folder = Path(folder)
    files = {p.relative_to(folder).as_posix(): fingerprint(p)
             for p in folder.rglob("*") if p.is_file() and p != folder / MANIFEST}
    data = {"format": 1, "version": tag, "files": files}
    validate(data)
    # (one of the two left at the release before: the Builder offered no update for a game folder, and the game it built said the
    # old version. v0.6.2 went out like that, issue 86)
    for stamp in sorted(STAMPS):
        said = (folder / stamp).read_text(encoding="utf-8").strip()
        if said != tag:
            raise ValueError(f"{stamp} says {said}, not {tag}.")
    (folder / MANIFEST).write_bytes(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())


def compatible(old, new):
    def toolchain(files):
        return {k: v for k, v in files.items() if k.startswith(RUNTIME)}
    return toolchain(old) == toolchain(new)


def changed(old, new):
    return {name for name, value in new.items() if value != old.get(name)}


def make_delta(base, folder, output):
    """Both inputs are release folders. The base manifest travels inside the verified archive."""
    base, folder = Path(base), Path(folder)
    first, last = ((d / "builder_version.txt").read_text().strip() for d in (base, folder))
    old, new = load(base / MANIFEST, first), load(folder / MANIFEST, last)
    if not compatible(old, new):
        return None
    path = Path(output) / asset_name(first, last)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(base / MANIFEST, "Patch/" + BASE)
        z.write(folder / MANIFEST, "Patch/" + MANIFEST)
        for name in sorted(changed(old, new) | BOOT):
            if fingerprint(folder / name) != new[name]:
                raise ValueError("Release changed after packaging.")
            z.write(folder / name, "Patch/" + name)
    return path


def safe(root, name, checked):
    """Reject redirections even when they point back inside the installation."""
    path = root / name
    for item in (path, *path.parents):
        if item == root or item in checked:
            break
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Redirected Builder path: " + name)
        if item != path:
            checked.add(item)
    return path


def patch_files(source, target, old_tag, tag):
    old = load(source / BASE, old_tag)
    new = load(source / MANIFEST, tag)
    installed = safe(target, MANIFEST, set())
    if installed.read_bytes() != (source / BASE).read_bytes() or not compatible(old, new):
        raise ValueError("Incompatible Builder base or toolchain.")
    return old, new


def prepare_patch(source, target, old_tag, tag):
    """Check the actual base before committing to restart. Copy only the progress window runtime."""
    old, new = patch_files(source, target, old_tag, tag)
    expected = changed(old, new) | BOOT
    actual = {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()}
    if actual != expected | {MANIFEST, BASE}:
        raise ValueError("Incorrect Builder patch contents.")
    checked = set()
    for name, value in old.items():
        if fingerprint(safe(target, name, checked)) != value:
            raise ValueError("Builder base changed: " + name)
    for name in expected:
        if fingerprint(source / name) != new[name]:
            raise ValueError("Incorrect Builder patch file: " + name)
    for name in new.keys() - old.keys():
        if safe(target, name, checked).exists():
            raise ValueError("Unowned destination: " + name)
    for name in new.keys() - expected:
        if not name.startswith("tools/"):
            dest = source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target / name, dest)
