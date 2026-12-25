"""7-Zip for the Builders' mod manager (nx2/mod_archive.py): its official release, checked, unpacked into <folder>/scripts/7zip
(a folder the updater of every released Builder knows: nx2/builder_manifest.py, owned).

    python -I scripts/seven_zip.py <folder> <windows|linux> [--cache <folder>]

Its license (LGPL, with the unRAR restriction) comes with it.
"""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

VERSION = "26.06"
URL = "https://github.com/ip7z/7zip/releases/download/" + VERSION + "/"
RELEASES = {
    "windows": ("7z2606-x64.exe", 1659704, "9b697f65ecc2d9b0152f5ee96d72dde522a7827690349d9307935dacf40f42ec", ("7z.exe", "7z.dll", "License.txt")),
    "linux": ("7z2606-linux-x64.tar.xz", 1575552, "2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e", ("7zz", "License.txt")),
}


def archive(system, cache):
    """The release's file in the cache folder, downloaded when it is not there"""
    name, size, digest, _ = RELEASES[system]
    path = Path(cache)/name
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL + name, timeout=60) as r:
            data = r.read(size + 1)
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        path.unlink()
        raise ValueError(f"checksum mismatch for {name}")
    return path


def files(system, cache):
    """{name: content} of what the Builder needs of it"""
    source, names = archive(system, cache), RELEASES[system][3]
    if system == "linux":
        with tarfile.open(source) as t:
            return {n: t.extractfile(n).read() for n in names}
    with tempfile.TemporaryDirectory() as tmp:   # (its installer is a 7z archive: Windows' own tar reads it, nothing in it runs)
        tar = shutil.which("bsdtar") or r"C:\Windows\System32\tar.exe"
        subprocess.run([tar, "-xf", str(source), "-C", tmp, *names], check=True)
        return {n: Path(tmp, n).read_bytes() for n in names}


def install(folder, system, cache):
    out = Path(folder)/"scripts"/"7zip"
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files(system, cache).items():
        (out/name).write_bytes(data)
        if system == "linux" and name == "7zz":
            (out/name).chmod(0o755)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("system", choices=RELEASES)
    ap.add_argument("--cache")
    a = ap.parse_args()
    print(install(a.folder, a.system, a.cache or Path(tempfile.gettempdir())/"wondershot-7zip"))
