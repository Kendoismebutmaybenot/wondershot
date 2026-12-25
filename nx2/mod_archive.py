"""Validate a complete manifest before creating files. External readers only write to pipes."""
import contextlib
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
import zlib

MAX_FILE = 1 << 30
MAX_TOTAL = 4 << 30
MAX_COUNT = 50000
MAX_RATIO = 500
SMALL = 16 << 20   # (up to here a file or an archive may unpack to any multiple of its size)
PROGRAM = re.compile(r"subsdk.*|.*\.(?:exe|dll|so(?:\.\d+)*|nro|bat|ps1|sh|cmd|com|msi|scr|js|vbs|lnk|jar|py|elf|dylib|sys|asi|nso)", re.I)
NESTED = (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz", ".zst")
DEVICE = re.compile(r"con|prn|aux|nul|clock\$|conin\$|conout\$|(?:com|lpt)[0-9¹²³]", re.I)


class ModError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def check(ok, message="This archive contains unsafe paths or links."):
    if not ok:
        raise ModError("unsafe", message)


@contextlib.contextmanager
def file_lock(path, busy):
    # The file can survive a killed process. The kernel releases its lock immediately.
    key = hashlib.sha256(os.fsencode(os.path.normcase(path.resolve()))).hexdigest()
    with (Path(tempfile.gettempdir()) / ("wondershot-" + key + ".lock")).open("a+b") as f:
        # The Builder asks for several things at once: wait for the others' turn.
        end = time.monotonic() + float(os.environ.get("WONDERSHOT_LOCK_WAIT", 30))
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= end:
                    raise ModError("busy", busy) from exc
                time.sleep(0.05)
        yield


def parts(name):
    path = name.split("/")
    check(len(path) <= 40 and len(name) <= 1024)
    for p in path:
        check(p and not p.endswith((" ", ".")) and not DEVICE.fullmatch(p.split(".")[0].rstrip())
              and not re.search(r'[\x00-\x1f<>:"\\|?*]', p))
    return path


def regular(path):
    s = path.lstat()
    check(not getattr(s, "st_file_attributes", 0) & 0x400 and
          (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) and s.st_nlink == 1))
    return s


def folder(root, prefix=""):
    for p in root.iterdir():
        name = prefix + p.name
        parts(name)
        s = regular(p)
        directory = stat.S_ISDIR(s.st_mode)
        yield name, directory, 0 if directory else s.st_size, p
        if directory:
            yield from folder(p, name + "/")


def manifest(entries, packed=None):
    seen, declared, files = {}, set(), {}
    total = 0
    for name, directory, size, source in entries:
        path = parts(name)
        check(name not in declared and len(declared) < MAX_COUNT, "Duplicate entry or too many files.")
        declared.add(name)
        for n in range(1, len(path)+1):
            key = "/".join(path[:n])
            value = (key, directory or n < len(path))
            check(seen.setdefault(key.casefold(), value) == value, "Conflicting file names.")
        total += size
        check(0 <= size <= MAX_FILE and total <= MAX_TOTAL and (not directory or not size),
              "The unpacked mod is too large or has invalid file sizes.")
        if not directory:
            files[name] = size, source
    check(packed is None or total <= max(MAX_RATIO * packed, SMALL), "The archive compression ratio is too high.")
    return files


def find_7zip():
    """The Builder's own 7-Zip (scripts/seven_zip.py), else an installed one or Windows' tar"""
    windows = os.name == "nt"
    found = [Path(__file__).resolve().parents[1] / "scripts/7zip" / ("7z.exe" if windows else "7zz")]
    if windows:
        found += [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "7-Zip/7z.exe",
                  Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/tar.exe"]
    for tool in found:
        if tool.is_file():
            return str(tool)
    for name in ("7zz", "7z", "7za", "bsdtar"):
        if tool := shutil.which(name):
            return tool
    raise ModError("unsupported", "Install 7-Zip to open this archive.")


@contextlib.contextmanager
def pipe(args):
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        timer = threading.Timer(300, proc.kill)
        timer.start()
        try:
            yield proc.stdout
            if proc.stdout.read(1) or proc.wait():
                raise ModError("archive", "The archive is damaged, encrypted or unsupported.")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def listing(args):
    with pipe(args) as output:
        data = output.read(32 << 20)
        check(len(data) < 32 << 20)
        return data.decode("utf-8").replace("\r\n", "\n").strip("\n")


def external(src, kind):
    tool = find_7zip()
    if "tar" in Path(tool).stem.lower():
        names = listing([tool, "-tf", str(src)]).split("\n")
        rows = listing([tool, "-tvf", str(src)]).split("\n")
        for name, row in zip(names, rows, strict=True):
            fields = row.split(None, 8)
            check(len(fields) == 9 and fields[0][0] in "-d" and row.endswith(" " + name))
            yield name.removesuffix("/"), row.startswith("d"), int(fields[4]), None
        return
    data = listing([tool, "l", "-slt", "-ba", "-sccUTF-8", "-t"+kind, "--", str(src)])
    for block in data.split("\n\n"):
        item = {}
        for line in block.split("\n"):
            key, sep, value = line.partition(" = ")
            check(sep and key not in item)
            item[key] = value
        attr = item.get("Attributes", "")
        check(not any(item.get(k) not in (None, "", "-") for k in
                      ("Symbolic Link", "Hard Link", "Alternate Stream", "Reparse Point", "Encrypted", "Copy Link")))
        check(not re.search(r"(?:^|\s)[lbcps][rwxStTs-]{9}", attr) and "L" not in attr)
        name = item["Path"].replace("\\", "/") if os.name == "nt" else item["Path"]
        yield name, attr.startswith("D") or item.get("Folder") == "+", int(item["Size"]), item.get("CRC")


def zip_entries(archive):
    for info in archive.infolist():
        typ = stat.S_IFMT(info.external_attr >> 16)
        name = info.orig_filename.replace("\\", "/")   # (Windows PowerShell writes these)
        directory = name.endswith("/")
        check(typ in (0, stat.S_IFDIR if directory else stat.S_IFREG) and not info.external_attr & 0x400
              and not info.flag_bits & 1 and (info.file_size <= SMALL or info.file_size <= MAX_RATIO * info.compress_size))
        yield name.removesuffix("/"), directory, info.file_size, info


def extract(src, dest):
    """dest must be new. Return report entries for intentionally omitted files."""
    src, dest = Path(src).absolute(), Path(dest)
    regular(src)
    try:
        with contextlib.ExitStack() as stack:
            stream = archive = None
            if src.is_dir():
                files = manifest(folder(src))
            elif zipfile.is_zipfile(src):
                archive = stack.enter_context(zipfile.ZipFile(src))
                files = manifest(zip_entries(archive), src.stat().st_size)
            else:
                with src.open("rb") as f:
                    sig = f.read(8)
                if sig == b"Rar!\x1a\x07\x01\x00":
                    kind = "rar5"
                elif sig.startswith(b"Rar!\x1a\x07"):
                    kind = "rar"
                elif sig.startswith(b"7z\xbc\xaf\x27\x1c"):
                    kind = "7z"
                else:
                    raise ModError("archive", "Choose a ZIP, RAR or 7z archive or a folder.")
                files = manifest(external(src, kind), src.stat().st_size)
                tool = find_7zip()
                if "tar" in Path(tool).stem.lower():
                    # RAR5 directory entries trip some libarchive versions. Select regular files only.
                    names = tempfile.NamedTemporaryFile(dir=dest.parent, delete=False)
                    stack.callback(Path(names.name).unlink, missing_ok=True)
                    with names:
                        names.write(b"".join(n.encode() + b"\0" for n in files))
                    args = [tool, "-xOf", str(src), "--null", "-T", names.name]
                else:
                    args = [tool, "x", "-so", "-y", "-t"+kind, "--", str(src)]
                process = stack.enter_context(contextlib.ExitStack())
                stream = process.enter_context(pipe(args))
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=dest.parent)))
            skipped, expected = [], {}
            for name, (size, source) in files.items():
                target = temp / name
                reason = ("Program or plugin" if PROGRAM.fullmatch(target.name) else
                          "Nested archive" if name.lower().endswith(NESTED) else "")
                if reason:
                    skipped.append(dict(path=name, result="unsupported", note=reason))
                    if not stream:
                        continue
                else:
                    expected[name] = size
                    target.parent.mkdir(parents=True, exist_ok=True)
                with contextlib.ExitStack() as entry:
                    if not stream and not archive:
                        regular(source)
                    reader = stream or entry.enter_context(archive.open(source) if archive else source.open("rb"))
                    writer = None if reason else entry.enter_context(target.open("xb"))
                    left, crc = size, 0
                    while left:
                        chunk = reader.read(min(left, 256 << 10))
                        check(chunk, "A file ended early.")
                        left -= len(chunk)
                        if writer:
                            writer.write(chunk)
                        if stream and source:
                            crc = zlib.crc32(chunk, crc)
                    check(not (stream and source) or crc == int(source, 16), "File checksum mismatch.")
                    check(stream or not reader.read(1), "A file changed while reading.")
            check({k: v[0] for k, v in manifest(folder(temp)).items()} == expected)
            # Finish the external reader before publishing the directory.
            if stream:
                process.close()
            temp.rename(dest)
            return skipped
    except (ValueError, KeyError, EOFError, zipfile.BadZipFile, zlib.error, NotImplementedError) as exc:
        raise ModError("archive", "The archive is damaged or unsupported.") from exc
