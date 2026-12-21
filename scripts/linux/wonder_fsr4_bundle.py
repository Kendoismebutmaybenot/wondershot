"""Create the optional Linux FSR 4 pack input and matching upstream source archive.

Run only on an audited build of the pinned fsr4-vk source; validates structure, not publisher identity.
"""
import argparse
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wonder_linux_fsr4 import FILES, LIBRARY, MANIFEST, NOTICES, PROVIDER_COMMIT, Provider, checksum, validate_library

SDK = "https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/releases/tag/v2.3.0"
SDK_DLL_SHA256 = "d0dcccc74a43c44ba435b7a369b456e0970d8a4464e4bd683119b374f2c9fb46"


def prepare(upstream, amd_input, library, output, source_archive):
    if checksum(amd_input) != SDK_DLL_SHA256:
        raise ValueError("The AMD input is not the exact MIT-listed SDK v2.3.0 upscaler DLL.")
    def git(*args):
        return subprocess.check_output(["git", "-C", str(upstream), *args])

    if git("rev-parse", "HEAD").decode().strip() != PROVIDER_COMMIT:
        raise ValueError("The provider checkout is not the pinned fsr4-vk revision.")
    if git("status", "--porcelain", "--untracked-files=no").strip() or any(
            row[:1] != b" " for row in git("submodule", "status", "--recursive").splitlines()):
        raise ValueError("The provider checkout or submodules are not at their clean pinned revisions.")
    validate_library(library)
    symbols = subprocess.check_output(["nm", "-D", "--defined-only", str(library)], text=True)
    exported = {row.split()[-1] for row in symbols.splitlines() if row.split()}
    if not {"ffxCreateContext", "ffxDestroyContext", "ffxQuery", "ffxDispatch"} <= exported:
        raise ValueError("The provider does not export the required FidelityFX API.")
    versions = subprocess.check_output(["readelf", "--version-info", str(library)], text=True)
    glibc = [tuple(map(int, text.split("."))) for text in re.findall(r"\bGLIBC_(\d+\.\d+(?:\.\d+)?)", versions)]
    if not glibc or max(glibc) > (2, 35) or "GLIBC_PRIVATE" in versions or "GLIBCXX_" in versions:
        raise ValueError("Build with the Wondershot Linux sysroot (glibc 2.35) and static libstdc++/libgcc.")
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(library, output / LIBRARY)
    notices = [
        "Wondershot's optional community Vulkan FSR 4 provider",
        f"Source: https://github.com/Astyyyyy/fsr4-vk/tree/{PROVIDER_COMMIT}",
        f"Official SDK used for the public build inputs: {SDK}",
        f"Required input DLL SHA256: {SDK_DLL_SHA256}",
    ]
    for name in ["LICENSE", "THIRD_PARTY_NOTICES.md",
                 *[str(p.relative_to(upstream)) for p in sorted((upstream / "LICENSES").glob("*")) if p.is_file()]]:
        notices.append(f"\n---- {name} ----\n" + (upstream / name).read_text(encoding="utf-8"))
    (output / NOTICES).write_text("\n".join(notices) + "\n", encoding="utf-8")
    (output / MANIFEST).write_text(json.dumps({name: checksum(output / name) for name in FILES}) + "\n", encoding="utf-8")
    Provider(output).check_source(output)
    with tarfile.open(source_archive, "x:gz") as archive:
        for filename in git("ls-files", "-z", "--recurse-submodules").decode().split("\0"):
            if filename and not (upstream / filename).is_dir():
                archive.add(upstream / filename, arcname="fsr4-vk/" + filename, recursive=False)
        # The SDK's MIT exception covers this exact DLL. Include it only in
        # corresponding source, not in the Linux Builder or the game folder.
        archive.add(amd_input, arcname="fsr4-vk/amd-sdk-input/amd_fidelityfx_upscaler_dx12.dll", recursive=False)
        instructions = (f"Provider: {PROVIDER_COMMIT}\n"
                        f"AMD SDK v2.3.0 input SHA-256: {SDK_DLL_SHA256}\n\n"
                        "From the fsr4-vk directory, with the prerequisites in README.md:\n"
                        "  python3 tools/setup.py --dll amd-sdk-input/amd_fidelityfx_upscaler_dx12.dll\n"
                        "  bash tools/build/linux.sh\n")
        instructions += "\nPinned submodules:\n" + git("submodule", "status", "--recursive").decode()
        data = instructions.encode()
        item = tarfile.TarInfo("fsr4-vk/REBUILD-WONDERSHOT.txt")
        item.size = len(data)
        archive.addfile(item, io.BytesIO(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("upstream", "amd_input", "library", "output", "source_archive"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    prepare(args.upstream, args.amd_input, args.library, args.output, args.source_archive)


if __name__ == "__main__":
    main()
