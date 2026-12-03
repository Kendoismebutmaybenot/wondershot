"""Pack Wondershot from audited source paths and Linux dependencies. See builder/linux/Wondershot.md."""
import argparse
import hashlib
import io
from pathlib import Path
import stat
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
T = "usr/share/longshot/"
RUNTIME = "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"
PYTHON = "ce4f6d0a6cfdb3bed6e44c2f9affd85943c76a42e25ad3a259002f31d6fb8a20"


def verify(path, digest):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Checksum mismatch for {path.name}")


def pack(tar, deps, version):
    def put(name, data, mode=0o644, link=None):
        item = tarfile.TarInfo(name)
        item.mode = mode
        if link:
            item.type = tarfile.SYMTYPE
            item.linkname = link
        else:
            item.size = len(data)
        tar.addfile(item, io.BytesIO(data))

    put("AppRun", (ROOT / "builder/linux/Wondershot.AppRun").read_bytes(), 0o755)
    put("wondershot.desktop", b"[Desktop Entry]\nType=Application\nName=Wondershot Builder\nExec=AppRun\nIcon=wondershot\nCategories=Game;\nTerminal=false\n")
    from PIL import Image
    icon = io.BytesIO()
    Image.open(ROOT / "builder/setup/wonder.ico").save(icon, format="PNG")
    put("wondershot.png", icon.getvalue())
    put(".DirIcon", b"", 0o777, "wondershot.png")
    put(T + "VERSION", (version + "\n").encode())
    put(T + "version.txt", (version + "\n").encode())
    paths = subprocess.check_output(["git", "ls-files", "-z", "--", "nx2", "gpu", "host", "third_party",
                                     "assets/profiles", "scripts", "tools.lock", "LICENSE", "README.md",
                                     "requirements.txt", "builder/linux/linux_tools.py"], cwd=ROOT).decode().split("\0")
    for p in sorted(set(paths) | {"builder/linux/wondershot.py"}):
        if not p or p.startswith(("third_party/wonder-online/", "third_party/sdl2/", "scripts/linux/wonder_appimage.py")):
            continue
        if p.endswith((".dll", ".exe", ".so", ".pyc")):
            continue
        if p.endswith((".sav", ".nup", ".spv", ".keys", ".log", "image.bin", "wonder_options.ini", "language.txt")):
            raise ValueError(p)
        put(T + p, (ROOT / p).read_bytes())
    lift = "third_party/a64-kit/lift/"
    stamp = hashlib.sha1(b"".join((ROOT / lift / p).read_bytes() for p in ("a64emit.cpp", "suyu/arm64_to_c.h")))
    put(T + lift + "liba64emit.so.sha1", stamp.hexdigest().encode())
    put(T + lift + "liba64emit.so", (deps / "liba64emit.so").read_bytes(), 0o755)
    put(T + "third_party/zbic/zbic.so", (deps / "zbic.so").read_bytes(), 0o755)
    with tarfile.open(deps / "python.tar.gz") as py:
        for member in py:
            if member.isdir() or any(x in member.name for x in ("/test/", "/__pycache__/", "/idlelib/", "/ensurepip/", "/site-packages/pip")):
                continue
            if member.isfile() or member.issym():
                put("usr/" + member.name, py.extractfile(member).read() if member.isfile() else b"",
                    member.mode, member.linkname if member.issym() else None)
    for wheel in sorted((deps / "pinned").glob("*.whl")):
        with zipfile.ZipFile(wheel) as z:
            for m in z.infolist():
                if not m.is_dir():
                    put("usr/python/lib/python3.12/site-packages/" + m.filename, z.read(m))
    for line in (ROOT / "tools.lock").read_text().splitlines():
        if not line.startswith("tool ") or " linux-x64 " not in line:
            continue
        _, name, _, _, digest, _, dest, prefix, *_ = line.split()
        archive = deps / (name + ".zip")
        verify(archive, digest)
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                if not m.is_dir() and m.filename.startswith(prefix + "/"):
                    mode = m.external_attr >> 16
                    data = z.read(m)
                    put(dest + m.filename[len(prefix):], data, mode & 0o777, data.decode() if stat.S_ISLNK(mode) else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("deps", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--version", default="dev")
    a = ap.parse_args()
    verify(a.deps / "runtime", RUNTIME)
    verify(a.deps / "python.tar.gz", PYTHON)
    with (a.deps / "payload.tar").open("w+b") as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.GNU_FORMAT) as tar:
            pack(tar, a.deps, a.version)
        stream.seek(0)
        subprocess.run(["mksquashfs", "-", "payload.squashfs", "-tar", "-noappend", "-all-root",
                        "-comp", "zstd", "-Xcompression-level", "6", "-processors", "4", "-no-progress"],
                       cwd=a.deps, stdin=stream, check=True)
    with a.output.open("wb") as f:
        for name in ("runtime", "payload.squashfs"):
            f.write((a.deps / name).read_bytes())
    a.output.chmod(0o755)


if __name__ == "__main__":
    main()
