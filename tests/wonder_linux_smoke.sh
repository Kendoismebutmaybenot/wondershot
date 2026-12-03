#!/bin/sh
# Exercise the extracted AppImage without game files, a display, or networking.
set -eu
root=$(readlink -f "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp" OOT_WORK="$tmp/work"
export LONGSHOT_TOOLS="$root/usr/share/longshot"
py="$root/usr/python/bin/python3.12"
app="$root/AppRun"
"$app" --help
"$py" -I "$LONGSHOT_TOOLS/builder/linux/linux_tools.py" env > "$tmp/env"
. "$tmp/env"
"$py" -I -B "$LONGSHOT_TOOLS/nx2/build.py" --standalone --jobs 1 --dry-run
mkdir -p "$OOT_WORK/sa/build" "$OOT_WORK/sa/image"
echo 'int main(void) { return 0; }' > "$tmp/test.c"
"$EMSDK/upstream/bin/clang" --sysroot="$LONGSHOT_SYSROOT" -fuse-ld=lld "$tmp/test.c" -o "$OOT_WORK/sa/build/longshot"
"$py" -I -B - "$tmp" <<'PY'
import ctypes, os, shutil, sys
from pathlib import Path

root = Path(os.environ["LONGSHOT_TOOLS"])
sys.path.insert(0, str(root / "nx2"))
import make_wonder as w
import zbic
import lz4.block, capstone, unicorn, zstandard, numpy
zbic.lib()
ctypes.CDLL(str(root / "third_party/a64-kit/lift/liba64emit.so"))
tmp = Path(sys.argv[1])
work = tmp / "work"
build = work / "sa/build"
shutil.copy2(os.environ["LONGSHOT_SDL2"], build)
(build / "longshot_vk.so").touch()
(work / "sa/image/image.bin").touch()
dump = tmp / "My Game"
romfs = dump / "romfs"
heap = romfs / "System/HeapSize"
heap.mkdir(parents=True)
(heap / w.HEAP_DEFS[0]).touch()
(dump / "exefs").mkdir()
(dump / "exefs/main").write_bytes(b"NSO0" + bytes(60) + bytes.fromhex(w.SUPPORTED_BUILD) + bytes(28))
out = tmp / "My Build"
w.ensure_tools(str(root))
w.assemble(str(out), str(work), str(root), None, str(romfs), str(dump / "exefs"))
assert (out / "romfs").resolve() == romfs
assert (out / "prompts/wonder_ext.ttf").stat().st_size > 0
assert (out / "user").is_dir()
assert w.junction(str(out / "romfs"), str(romfs))
assert (heap / w.HEAP_DEFS[0]).is_file()
PY
"$app" --check --game "$tmp/My Game"
if "$app" --check --game "$tmp"; then exit 1; fi
if "$app" --play --out "$tmp/empty"; then exit 1; fi
"$app" --play --out "$tmp/My Build"
echo "Wondershot Linux smoke test passed"
