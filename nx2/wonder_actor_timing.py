"""Apply actor timing fixes only to the supported Switch 2 Wonder build."""
from pathlib import Path
import whole_write
import wonder_shadow_ticks
import wonder_lockon_ticks
import wonder_balloon
import wonder_climb
import wonder_talk_ticks

BUILD_ID = "ec47e6f8846d2a7b6892e2682845c7255f7117ae"
ADDRESSES = set(wonder_shadow_ticks.ADDRESSES) | wonder_lockon_ticks.ADDRESSES
ADDRESSES.update(wonder_balloon.ADDRESSES)
ADDRESSES.update(wonder_climb.ADDRESSES)
ADDRESSES.update(wonder_talk_ticks.ADDRESSES)

PATCHES = (
    ("802ce620", wonder_climb.patch, wonder_climb.MARK),
    ("814bc290", wonder_balloon.patch, wonder_balloon.MARK),
    ("815dd710", wonder_lockon_ticks.patch, wonder_lockon_ticks.MARK),
    ("815ddea0", wonder_shadow_ticks.patch, "WONDER_SHADOW_TICK_CARRY"),
    ("8169ae30", wonder_talk_ticks.patch, wonder_talk_ticks.MARK),
)


def apply(gen):
    counts = [0] * len(PATCHES)
    for path in Path(gen).glob("code_*.c"):
        with path.open(encoding="utf-8", newline="") as f:
            text = f.read()
        out = text
        for n, (address, patch, marker) in enumerate(PATCHES):
            if "void f_" + address + "(Ctx *__restrict A64_NOESC c) {" in text:
                out = patch(out)
                counts[n] += out.count(marker)
        if out != text:
            whole_write.write_whole(str(path), out, newline="")
    if counts != [1] * len(PATCHES):
        raise RuntimeError(f"Wonder fractional actor timer patches incomplete: {counts}")
    print("Wonder fractional actor timing: Balloon Mario, Shadow Mario, lock-on recorder, climb cooldown, TalkWindow wait", flush=True)
