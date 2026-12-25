"""Makes assets/wonder_mods/switch1_reference.wmref, which nx2/mod_convert.py tells a Switch 1 mod's changes by.

    python -I scripts/wonder_mod_reference.py <Switch 2 install> <Switch 1 romfs> [<another version's romfs> ...] [--out <file>]

For a maintainer with their own copies (the install: Wondershot's folder, or one with the extracted romfs in it). The file holds only
short hashes: of the place in the game's files where the two games differ, and of what the Switch 1 game has there; and the names of
the AI steps and event actions that the Switch 2 Edition no longer has. Nothing of the game can be made out of it.

    python -I scripts/wonder_mod_reference.py --add <Switch 2 install> <another version's install>

adds where two versions of the Switch 2 Edition differ (without and with a newer add-on) to the file there is, both ways round: a mod
made for the one is then made for the other.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/"nx2"))
import mod_convert  # noqa: E402
import mod_events  # noqa: E402
import mod_formats as formats  # noqa: E402
import mod_graphs  # noqa: E402
import mod_merge  # noqa: E402

SKIP = ("Movie/", "System/Resource/ResourceSizeTable", "System/AddressTable")


game = None


def start(install):
    global game
    game = mod_convert.Game(install)


def asks(data):
    """What the AI graphs and event files in a file ask of the program: ({(step, shape)}, {action})"""
    steps, actions = set(), set()
    if data[:4] == b"SARC":
        for part in formats.sarc_read(data).values():
            more = asks(part)
            steps |= more[0]
            actions |= more[1]
    elif data[:4] == b"AIB ":
        steps, actions = set(mod_graphs.steps(data)), mod_events.actions(data)
    elif data[:6] == b"BFEVFL":
        actions = mod_events.actions(data)
    return steps, actions


def job(task):
    old, name = task
    ref, target = mod_merge.Reference(), game.target(name)
    data = formats.unpack(Path(old).read_bytes())
    mod_convert.compare(ref, data, game.unpacked(target) if target else None, mod_convert.place(target or name))
    return ref.values, ref.lists, asks(data)


def job_add(task):
    """Both ways round for a file of both versions (the same program runs both: no step or action of either is gone)"""
    first, second = task
    (one, a), (two, b) = ((g, g.unpacked(n)) for g, n in zip(both, (first, second), strict=True))
    ref, where = mod_merge.Reference(), mod_convert.place(first)
    if a != b:
        mod_convert.compare(ref, a, b, where)
        mod_convert.compare(ref, b, a, where)
    return ref.values, ref.lists


both = None


def start_add(*installs):
    global both
    both = [mod_convert.Game(i) for i in installs]


def put(ref, values, lists):
    for mine, theirs in ((ref.values, values), (ref.lists, lists)):
        for k, vs in theirs.items():
            mine[k] = tuple(dict.fromkeys((*mine.get(k, ()), *vs)))


def add(installs, out, jobs):
    start_add(*installs)
    first, second = ({mod_convert.place(n).lower(): n for n in g.lower.values() if g.target(n) == n and ".Nin_NX_NVN." not in n and
                      not n.startswith(SKIP)} for g in both)
    tasks = [(first[k], second[k]) for k in sorted(first.keys() & second.keys())]
    ref = mod_merge.Reference.load(formats.unpack(out.read_bytes()))
    before = len(ref.values), len(ref.lists)
    with ProcessPoolExecutor(jobs, initializer=start_add, initargs=installs) as pool:
        for values, lists in pool.map(job_add, tasks, chunksize=64):
            put(ref, values, lists)
    out.write_bytes(formats.pack(ref.save()))
    print(f"{len(tasks)} files, places {before[0]} -> {len(ref.values)}, lists {before[1]} -> {len(ref.lists)}, {out.stat().st_size} bytes")
    return 0


def job_new(name):
    return asks(game.unpacked(name))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("new")
    ap.add_argument("old", nargs="+")
    ap.add_argument("--out", default=str(mod_convert.REFERENCE))
    ap.add_argument("--jobs", type=int, default=min(6, os.cpu_count() or 1))
    ap.add_argument("--add", action="store_true", help="add to the file there is where two versions of the Switch 2 Edition differ")
    a = ap.parse_args()
    if a.add:
        if len(a.old) != 1:
            ap.error("--add takes two installs")
        return add((a.new, a.old[0]), Path(a.out), a.jobs)
    tasks = []
    for folder in map(Path, a.old):
        for top, _, files in os.walk(folder):
            for f in files:
                rel = Path(top, f).relative_to(folder).as_posix()
                if not rel.startswith(SKIP):
                    tasks.append((str(Path(top, f)), rel))
    start(a.new)
    news = [n for n in game.lower.values() if n.endswith((".pack.zs", ".ainb", ".bfevfl", ".ainb.zs", ".bfevfl.zs"))]
    ref, old, new = mod_merge.Reference(), (set(), set()), (set(), set())
    with ProcessPoolExecutor(a.jobs, initializer=start, initargs=(a.new,)) as pool:
        for values, lists, more in pool.map(job, tasks, chunksize=16):
            put(ref, values, lists)
            for mine, theirs in zip(old, more, strict=True):
                mine |= theirs
        for more in pool.map(job_new, news, chunksize=16):
            for mine, theirs in zip(new, more, strict=True):
                mine |= theirs
    mod_graphs.reference(ref, old[0], new[0])
    mod_events.reference(ref, old[1], new[1])
    data = ref.save()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(formats.pack(data))
    print(f"{len(tasks)} files, {len(ref.values)} places, {len(ref.lists)} lists, {out.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
