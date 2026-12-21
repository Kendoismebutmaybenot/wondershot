"""Verify and install Wondershot's opt-in Linux FSR 4 provider from the Builder package."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

LIBRARY = "amd_fidelityfx_upscaler_vk.so"
NOTICES = "LICENSES-Wondershot-FSR4-Linux.txt"
MANIFEST = "manifest.json"
RECEIPT = ".wondershot-fsr4-linux.json"
FILES = (NOTICES, LIBRARY)  # Install the executable library last.
MAX_FILE_BYTES = 128 * 1024 * 1024
PROVIDER_COMMIT = "b0125ea9798633750f83ebabbc00279bcb49d8dd"


def checksum(path):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_FILE_BYTES:
        raise ValueError(f"Missing or invalid Linux FSR 4 file: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("Missing Linux FSR 4 package manifest.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or set(data) != set(FILES) or any(
            not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value) for value in data.values()):
        raise ValueError("Invalid Linux FSR 4 package manifest.")
    return data


def validate_library(path):
    with path.open("rb") as stream:
        header = stream.read(64)
    if (len(header) != 64 or header[:7] != b"\x7fELF\x02\x01\x01"
            or header[16:20] != b"\x03\x00\x3e\x00"):
        raise ValueError("Linux FSR 4 requires an ELF x86-64 shared library.")


class Provider:
    def __init__(self, folder):
        self.hashes = manifest(Path(folder, MANIFEST))

    def matches(self, folder, hashes):
        try:
            return all(checksum(Path(folder, name)) == hashes[name] for name in FILES)
        except (OSError, ValueError):
            return False

    def complete(self, folder):
        return self.matches(folder, self.hashes)

    def check_source(self, folder):
        if not self.complete(folder):
            raise ValueError("The Builder's Linux FSR 4 provider failed verification.")
        validate_library(Path(folder, LIBRARY))

    def check_destination(self, folder):
        paths = [Path(folder, name) for name in FILES]
        if not any(p.exists() or p.is_symlink() for p in paths) or self.complete(folder):
            return
        try:
            old = manifest(Path(folder, RECEIPT))
        except (OSError, ValueError):
            old = {}
        if old and all((not path.exists() and not path.is_symlink())
                       or (not path.is_symlink() and checksum(path) == old[path.name]) for path in paths):
            return
        raise ValueError("An unrecognised Linux FSR 4 library or notice already exists. Move it aside to continue.")

    def install(self, folder, out, say=print):
        out = Path(out)
        if self.complete(out):
            return
        self.check_source(folder)
        self.check_destination(out)
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".wondershot-fsr4-", dir=out) as tmp:
            stage = Path(tmp)
            for name in FILES:
                shutil.copyfile(Path(folder, name), stage / name)
            if not self.complete(stage):
                raise ValueError("Staging altered the Linux FSR 4 provider.")
            (stage / RECEIPT).write_text(json.dumps(self.hashes), encoding="utf-8")
            # All files are verified before any destination changes. Take a local
            # backup so ordinary errors during the three renames are reversible.
            replaced = []
            try:
                for name in (*FILES, RECEIPT):
                    target = out / name
                    backup = stage / (name + ".old")
                    if target.is_symlink():
                        # Never follow an existing symlink into unrelated data.
                        if name != RECEIPT:
                            raise ValueError(f"Not replacing a symbolic link: {name}")
                        backup.symlink_to(target.readlink())
                    elif target.exists():
                        shutil.copyfile(target, backup)
                    (stage / name).replace(target)
                    replaced.append((target, backup))
            except (OSError, ValueError):
                for target, backup in reversed(replaced):
                    if backup.exists() or backup.is_symlink():
                        backup.replace(target)
                    else:
                        target.unlink(missing_ok=True)
                raise
        say("Installed the verified Linux Vulkan FSR 4 provider.")
