"""Makes assets/wonder_mods/switch1_reference.wmref, which nx2/mod_convert.py tells a Switch 1 mod's changes by.

    python -I scripts/wonder_mod_reference.py <Switch 2 romfs> <Switch 1 romfs> [<another version's romfs> ...] [--out <file>]

For a maintainer with their own extracted copies. The file holds only short hashes: of the place in the game's files where the two
games differ, and of what the Switch 1 game has there. Nothing of the game can be made out of it.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/"nx2"))
import mod_convert  # noqa: E402
import mod_formats as formats  # noqa: E402
import mod_merge  # noqa: E402

SKIP = ("Movie/", "System/Resource/ResourceSizeTable", "System/AddressTable")


def job(task):
    old, new, rel, name = task
    ref = mod_merge.Reference()
    read = [formats.unpack(Path(p).read_bytes()) if p else None for p in (old, new)]
    mod_convert.compare(ref, *read, mod_convert.place(name or rel))
    return ref.values, ref.lists


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("new")
    ap.add_argument("old", nargs="+")
    ap.add_argument("--out", default=str(mod_convert.REFERENCE))
    ap.add_argument("--jobs", type=int, default=min(6, os.cpu_count() or 1))
    a = ap.parse_args()
    game = mod_convert.Game(Path(a.new).parent)
    tasks = []
    for folder in map(Path, a.old):
        for top, _, files in os.walk(folder):
            for f in files:
                p = Path(top, f)
                rel = p.relative_to(folder).as_posix()
                if not rel.startswith(SKIP):
                    target = game.target(rel)
                    tasks.append((str(p), str(Path(a.new, target)) if target else None, rel, target))
    ref = mod_merge.Reference()
    with ProcessPoolExecutor(a.jobs) as pool:
        for values, lists in pool.map(job, tasks, chunksize=16):
            for k, vs in values.items():
                ref.values[k] = tuple(dict.fromkeys((*ref.values.get(k, ()), *vs)))
            for k, vs in lists.items():
                ref.lists[k] = tuple(dict.fromkeys((*ref.lists.get(k, ()), *vs)))
    data = ref.save()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(formats.pack(data))
    print(f"{len(tasks)} files, {len(ref.values)} places, {len(ref.lists)} lists, {out.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
