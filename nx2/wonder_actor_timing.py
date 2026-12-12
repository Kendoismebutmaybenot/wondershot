"""Apply actor timing fixes only to the supported Switch 2 Wonder build."""
from pathlib import Path
import whole_write
import wonder_shadow_ticks
import wonder_lockon_ticks
import wonder_balloon

BUILD_ID = "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
ADDRESSES = set(wonder_shadow_ticks.ADDRESSES) | {0x815dd6d0, 0x815dd710, 0x815dd790, 0x815dd8c0}
ADDRESSES.update(wonder_balloon.ADDRESSES)

PATCHES = (
    ("814bc290", wonder_balloon.patch, wonder_balloon.MARK),
    ("815dd710", wonder_lockon_ticks.patch, "wondershot: lock-on sample clock"),
    ("815ddea0", wonder_shadow_ticks.patch, "WONDER_SHADOW_TICK_CARRY"),
)


def apply(gen):
    counts = [0] * len(PATCHES)
    for path in Path(gen).glob("code_*.c"):
        with path.open(encoding="utf-8", newline="") as f:
            text = f.read()
        out = text
        for n, (address, patch, marker) in enumerate(PATCHES):
            if "void f_" + address + "(" in text:
                out = patch(out)
                counts[n] += out.count(marker)
        if out != text:
            whole_write.write_whole(str(path), out, newline="")
    if counts != [1] * len(PATCHES):
        raise RuntimeError(f"Wonder fractional actor timer patches incomplete: {counts}")
    print("Wonder fractional actor timing: Balloon Mario, Shadow Mario, lock-on recording/ring", flush=True)
