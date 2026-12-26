"""Wonder's hot list (assets/profiles/wonder_hot_funcs.txt) from measured time:

    python -I scripts/wonder_hot_list.py --map <wonder.map> --gen <work>/sa/gen [--out <file>] <samples>...

<samples> are HOS_SAMPLE_ALL files (plain or packed) of the build <wonder.map> and <gen> are from, one a run: courses, maps,
whatever was played. A function's self time is the samples whose innermost frame is it, a piece of it (split_giants.py's
s_<addr>_<n>) or a runtime helper it called (a64_*, recomp_*): the time the compiler's level changes. Time in the host's
functions and waits is not the lifted code's. The list is the functions covering --share of that time, taken by samples per
byte of lifted C (compile time and memory follow the bytes), then their direct callees small enough to inline, up to --max-mb
of C in all. Guest addresses only; lifted C, maps and samples stay on the PC. The lift leaves the patched functions out of
the hot file itself (nx2/guest_locals.py keep_out_of_hot)."""
import argparse, collections, glob, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "nx2"))
import lifted_c  # noqa: E402
from profiling import samples, symbols  # noqa: E402

SHARE, CALLEE_KB, MAX_MB = 0.95, 3.0, 56.0
CALL = re.compile(r"\b(f_[0-9a-f]+)\(c\)")
PIECE = re.compile(r"s_([0-9a-f]+)_\d+$")
HELPERS = ("a64_", "recomp_")


def self_time(paths, game):
    """{function: samples} of the lifted functions' own time; game: (offsets, names) of the game's map"""
    found = collections.Counter()
    for path in paths:
        for _, thread, stack in samples.records(path):
            if thread.startswith("mkw_vk"):
                continue
            for i, frame in enumerate(stack.split(";")):
                mod, _, off = frame.rpartition("+")
                name = (symbols.nearest(game, off) or "") if mod.lower() == "wonder.exe" else ""
                piece = PIECE.match(name)
                name = "f_" + piece.group(1) if piece else name
                if name.startswith("f_"):
                    found[name] += 1
                    break
                if not name.startswith(HELPERS):   # (the leaf, or what a helper called: not the lifted code's time)
                    break
    return found


def read_gen(gen):
    """({function: bytes of its lifted C}, {function: the functions it calls directly})"""
    size, calls = {}, {}
    for path in glob.glob(os.path.join(glob.escape(gen), "code_*.c")):
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        heads = list(lifted_c.definitions(text))
        for i, m in enumerate(heads):
            body = text[m.start():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
            size[m.group(1)] = len(body)
            calls[m.group(1)] = [c for c in CALL.findall(body) if c != m.group(1)]
    return size, calls


def choose(time, size, calls, share=SHARE, callee_kb=CALLEE_KB, max_mb=MAX_MB):
    """The list, hottest per byte first, its callees after them"""
    total = sum(n for f, n in time.items() if f in size)
    room = max_mb * 1e6
    out, covered = [], 0
    for f in sorted((f for f in time if f in size), key=lambda f: (-time[f] / size[f], f)):
        if covered >= share * total:
            break
        if size[f] > room:
            continue
        out.append(f)
        covered += time[f]
        room -= size[f]
    have = set(out)
    small = collections.Counter()   # (callee: the listed time of its callers, to fill the room with the hottest ones)
    for f in out:
        for c in set(calls.get(f, ())):
            if c not in have and c in size and size[c] <= callee_kb * 1000:
                small[c] += time[f]
    for c in sorted(small, key=lambda c: (-small[c] / size[c], c)):
        if size[c] <= room:
            out.append(c)
            room -= size[c]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("samples", nargs="+")
    ap.add_argument("--map", required=True)
    ap.add_argument("--gen", required=True)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                                                  "assets", "profiles", "wonder_hot_funcs.txt"))
    ap.add_argument("--share", type=float, default=SHARE)
    ap.add_argument("--callee-kb", type=float, default=CALLEE_KB)
    ap.add_argument("--max-mb", type=float, default=MAX_MB)
    a = ap.parse_args(argv)
    time = self_time(a.samples, symbols.load_map(a.map, 0x140000000))
    size, calls = read_gen(a.gen)
    if not time or not size:
        sys.exit("wonder_hot_list: no lifted samples (the map of another build?) or no lifted C in --gen")
    out = choose(time, size, calls, a.share, a.callee_kb, a.max_mb)
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(n + "\n" for n in out))
    total = sum(time.values())
    print("%d samples of lifted self time in %d functions; %d listed (%d with samples), %.1f MB of lifted C, cover %.1f%%"
          % (total, len(time), len(out), sum(1 for f in out if f in time), sum(size[f] for f in out) / 1e6,
             100.0 * sum(time[f] for f in out) / total))


if __name__ == "__main__":
    main()
