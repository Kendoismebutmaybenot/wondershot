"""What a mod changed in a Switch 1 file, applied to the Switch 2 Edition's file, without the clean Switch 1 file.

A Reference says where the two clean games differ: for each such place in a document a hash of what the Switch 1 had there. No
game data is in it. So for every value of a mod it is known whether the mod changed it (it is neither the Switch 1's nor the new
game's) and whether the new game did. A value the mod left alone is the new game's, a value it changed is the mod's, and where both
changed the same one the mod's wins and the place is reported.

differences() makes the entries of a reference (scripts/wonder_mod_reference.py); merge() uses them.
"""

import difflib
from functools import lru_cache
from hashlib import blake2b
import struct

from mod_formats import FormatError, Hashed, frozen

GONE = object()
ABSENT = bytes(5)
# What names an element of a list. The first that every element has, once each, is used
NAMES = ("Hash", "__RowId", "BBKey", "ActorHash", "GroupHash", "Name", "Key", "Id", "ID")
MAGIC = b"WMREF\1\0\0"


def digest(data, size=5):
    return blake2b(data, digest_size=size).digest()


@lru_cache(65536)
def name_number(name):
    """The number the Switch 2 Edition writes for many names the Switch 1 game spells out: MurmurHash3 (x86, 32 bits, seed 0)"""
    data = name.encode("utf-8", "surrogateescape")
    h, whole = 0, len(data) & ~3

    def mix(k):
        k = k * 0xCC9E2D51 & 0xFFFFFFFF
        return (k << 15 | k >> 17) * 0x1B873593 & 0xFFFFFFFF

    for k, in struct.iter_unpack("<I", data[:whole]):
        h ^= mix(k)
        h = ((h << 13 | h >> 19) * 5 + 0xE6546B64) & 0xFFFFFFFF
    h ^= mix(int.from_bytes(data[whole:], "little"))
    h ^= len(data)
    h = (h ^ h >> 16) * 0x85EBCA6B & 0xFFFFFFFF
    h = (h ^ h >> 13) * 0xC2B2AE35 & 0xFFFFFFFF
    return h ^ h >> 16


def as_hashed(v):
    """The same values named by numbers"""
    return v if isinstance(v, Hashed) else Hashed((name_number(k), x) for k, x in v.items())


def alike(a, b):
    """Two sets of named values with the same kind of names"""
    return (as_hashed(a), as_hashed(b)) if isinstance(a, Hashed) != isinstance(b, Hashed) else (a, b)


def loose(v):
    """frozen() that does not tell signed 32-bit from unsigned numbers, since mod tools do not always keep them, nor a name
    from the number that stands for it"""
    if isinstance(v, str):
        return "i", name_number(v)
    if isinstance(v, dict):
        v = as_hashed(v)
        return "d", tuple((k, loose(v[k])) for k in sorted(v))
    if isinstance(v, list):
        return "l", tuple(map(loose, v))
    if isinstance(v, int) and not isinstance(v, bool):
        return "i", int(v) & 0xFFFFFFFFFFFFFFFF if abs(v) > 0xFFFFFFFF else int(v) & 0xFFFFFFFF
    return frozen(v)


class Keys:
    """The hash of every value asked for, once"""

    def __init__(self):
        self.memo = {}

    def __call__(self, v):
        if v is GONE:
            return ABSENT
        if not isinstance(v, (dict, list)):
            return digest(v if isinstance(v, bytes) else repr(loose(v)).encode("utf-8", "surrogateescape"))
        hit = self.memo.get(id(v))
        if hit is None:
            hit = self.memo[id(v)] = digest(repr(loose(v)).encode("utf-8", "surrogateescape")), v
        return hit[0]


def element_name(one):
    """The key that names the elements of a list, or None"""
    if one and all(isinstance(e, dict) for e in one):
        for n in NAMES:
            if all(n in e and isinstance(e[n], (int, str)) for e in one) and len({e[n] for e in one}) == len(one):
                return n
    return None


def naming(first, second):
    """The key that names the elements of both lists, chosen by the first unless that is empty"""
    name = element_name(first or second)
    return name if name and all(isinstance(e, dict) and isinstance(e.get(name), (int, str)) for e in second) and \
        len({e[name] for e in second}) == len(second) else None


def numbered(one, name):
    """{name of an element: the element}. One whose name was there before, or that has none, gets a number with it"""
    out, seen = {}, {}
    for e in one:
        k = e.get(name)
        k = k if isinstance(k, (int, str)) else None
        n = seen[k] = seen.get(k, 0) + 1
        out[k if n == 1 and k is not None else (k, n)] = e
    return out


class Reference:
    """{hash of a place: hashes of what the Switch 1 versions have there} and {hash of a list's place: its elements' hashes}"""

    def __init__(self, values=None, lists=None):
        self.values, self.lists = values if values is not None else {}, lists if lists is not None else {}

    def at(self, where):
        """What the Switch 1 had there, None where it had the same as the new game"""
        return self.values.get(digest(where.encode("utf-8", "surrogateescape")))

    def sequences(self, where):
        return self.lists.get(digest(where.encode("utf-8", "surrogateescape")), ())

    def add(self, where, key):
        have = self.values.setdefault(digest(where.encode("utf-8", "surrogateescape")), ())
        if key not in have:
            self.values[digest(where.encode("utf-8", "surrogateescape"))] = (*have, key)

    def add_list(self, where, keys):
        at = digest(where.encode("utf-8", "surrogateescape"))
        have = self.lists.get(at, ())
        if keys not in have:
            self.lists[at] = (*have, keys)

    def save(self):
        pairs = sorted((k, v) for k, vs in self.values.items() for v in vs)
        out = [MAGIC, struct.pack("<II", len(pairs), sum(map(len, self.lists.values()))), *(k for k, _ in pairs), *(v for _, v in pairs)]
        for k in sorted(self.lists):
            for keys in self.lists[k]:
                out += [k, struct.pack("<H", len(keys)), *keys]
        return b"".join(out)

    @classmethod
    def load(cls, data):
        if data[:8] != MAGIC:
            raise FormatError("not a reference file")
        n, lists = struct.unpack_from("<II", data, 8)
        out, half, at = cls(), 16 + 5 * n, 16 + 10 * n
        for i in range(n):
            k, v = data[16 + 5 * i:21 + 5 * i], data[half + 5 * i:half + 5 + 5 * i]
            out.values[k] = (*out.values.get(k, ()), v)
        for _ in range(lists):
            k, (size,) = data[at:at + 5], struct.unpack_from("<H", data, at + 5)
            keys = tuple(data[at + 7 + 5 * i:at + 12 + 5 * i] for i in range(size))
            out.lists[k] = (*out.lists.get(k, ()), keys)
            at += 7 + 5 * size
        return out


def differences(ref, old, new, where, keys=None):
    """Add to ref the places where two clean documents differ"""
    keys = keys or Keys()
    if old is not GONE and new is not GONE and keys(old) == keys(new):
        return
    if isinstance(old, dict) and isinstance(new, dict):
        old, new = alike(old, new)
        for k in {**new, **old}:
            differences(ref, old.get(k, GONE), new.get(k, GONE), f"{where}/{k}", keys)
    elif isinstance(old, list) and isinstance(new, list):
        name = naming(new, old)
        if name:
            a, b = ({e[name]: e for e in one} for one in (old, new))
            for k in {**b, **a}:
                differences(ref, a.get(k, GONE), b.get(k, GONE), f"{where}[{k}]", keys)
            if [k for k in a if k in b] != [k for k in b if k in a]:
                ref.add_list(where, tuple(digest(str(k).encode()) for k in a))
            return
        ref.add_list(where, tuple(map(keys, old)))
        if len(old) == len(new):
            for i, (a, b) in enumerate(zip(old, new, strict=True)):
                differences(ref, a, b, f"{where}[{i}]", keys)
    else:
        ref.add(where, keys(old))


class Merge:
    def __init__(self, ref):
        self.ref, self.key, self.conflicts, self.changes = ref, Keys(), [], 0

    def same(self, a, b):
        return a is b or (a is not GONE and b is not GONE and self.key(a) == self.key(b))

    def merge(self, mod, new, where):
        if self.same(mod, new):
            return new
        if isinstance(mod, dict) and isinstance(new, dict):
            mod, new = alike(mod, new)
            out = Hashed() if isinstance(new, Hashed) else {}
            for k in [*new, *(k for k in mod if k not in new)]:
                v = self.merge(mod.get(k, GONE), new.get(k, GONE), f"{where}/{k}")
                if v is not GONE:
                    out[k] = v
            return out
        if isinstance(mod, list) and isinstance(new, list):
            out = self.named(mod, new, where)
            return self.sequence(mod, new, where) if out is None else out
        old = self.ref.at(where)
        if old is not None and self.key(mod) in old:
            return new
        self.changes += 1
        if old is not None and (mod is not GONE or new is not GONE):
            self.conflicts.append(where)
        return mod

    def named(self, mod, new, where):
        name = element_name(new or mod)
        if not name or not all(isinstance(e, dict) for e in mod):
            return None
        if naming(new, mod) is None:   # (elements without a name or with the same one in the mod only: the two clean lists had names)
            bases, names = self.ref.sequences(where), {digest(str(e[name]).encode()) for e in new}
            if bases and not any(names.intersection(b) for b in bases):
                return None
        m, n = numbered(mod, name), numbered(new, name)
        out = {}
        for k in n:
            v = self.merge(m.get(k, GONE), n[k], f"{where}[{k}]")
            if v is not GONE:
                out[k] = v
        order, last = list(out), None
        for k in m:   # (what the mod added goes behind the element it follows there)
            if k not in n:
                v = self.merge(m[k], GONE, f"{where}[{k}]")
                if v is GONE:
                    continue
                out[k] = v
                order.insert(order.index(last) + 1 if last is not None else 0, k)
            if k in out:
                last = k
        if not self.ref.sequences(where) and set(order) == set(m):
            order = list(m)   # (the mod's own order, where the new game has not changed it)
        return [out[k] for k in order]

    def sequence(self, mod, new, where):
        """Lists without names: by place while all have the same length, else diff3 on their elements"""
        mine, theirs = list(map(self.key, mod)), list(map(self.key, new))
        bases = self.ref.sequences(where) or (tuple(theirs),)
        if tuple(mine) in bases:
            return new
        base = max(bases, key=lambda b: difflib.SequenceMatcher(None, b, mine, autojunk=False).ratio()) if len(bases) > 1 else bases[0]
        if len(base) == len(mod) == len(new):
            return [self.merge(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(mod, new, strict=True))]
        self.changes += 1
        out, at = [], 0
        for start, end, a, b in regions(base, mine, theirs):
            out += new_piece(new, theirs, base, at, start)
            left, right = mod[a[0]:a[1]] if a else None, new[b[0]:b[1]] if b else None
            if left is None:
                out += right
            elif right is None or mine[a[0]:a[1]] == theirs[b[0]:b[1]]:
                out += left
            elif start == end:   # (both added here)
                have = {self.key(e) for e in right}
                out += [*right, *(e for e in left if self.key(e) not in have)]
            else:
                self.conflicts.append(f"{where}[{start}]")
                out += left
            at = end
        return out + new_piece(new, theirs, base, at, len(base))


def new_piece(new, theirs, base, start, end):
    """The elements base[start:end], which both lists still have, from the new one"""
    if start == end:
        return []
    where = {k: i for i, k in enumerate(theirs)}
    return [new[where[k]] for k in base[start:end]]


def regions(base, mine, theirs):
    """The stretches of base that a side changed: (start, end, (from, to) in mine or None, the same in theirs)"""
    sides = [[o for o in difflib.SequenceMatcher(None, base, side, autojunk=False).get_opcodes() if o[0] != "equal"]
             for side in (mine, theirs)]
    out = []
    while any(sides):
        start = min(s[0][1] for s in sides if s)
        end, used = start, ([], [])
        grown = True
        while grown:
            grown = False
            for s, u in zip(sides, used, strict=True):
                if s and s[0][1] <= end and (s[0][1] < end or s[0][1] == start):
                    u.append(s.pop(0))
                    end, grown = max(end, u[-1][2]), True
        out.append((start, end, *((u[0][3] - (u[0][1] - start), u[-1][4] + end - u[-1][2]) if u else None for u in used)))
    return out


def merge(ref, mod, new, where):
    """(document, places where both changed the same value, number of the mod's changes)"""
    m = Merge(ref)
    out = m.merge(mod, new, where)
    return out, m.conflicts, m.changes
