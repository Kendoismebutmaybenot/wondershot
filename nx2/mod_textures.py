"""Switch 1 textures (BNTX, "NX  ") as the Switch 2's ("Ounc"): the same texels in the other console's byte order.

Both consoles store a surface in blocks of 64-byte x 8-row GOBs and differ in the order of the bytes inside one. Nothing is decoded
or compressed again.
"""

import struct

import numpy as np

from mod_formats import FormatError, checked

# format >> 8: (block width, block height, bytes a block)
FORMATS = {0x01: (1, 1, 2), 0x02: (1, 1, 1), 0x03: (1, 1, 2), 0x04: (1, 1, 2), 0x05: (1, 1, 2), 0x06: (1, 1, 2), 0x07: (1, 1, 2),
           0x08: (1, 1, 2), 0x09: (1, 1, 2), 0x0A: (1, 1, 2), 0x0B: (1, 1, 4), 0x0C: (1, 1, 4), 0x0E: (1, 1, 4),
           0x0F: (1, 1, 4), 0x14: (1, 1, 4), 0x15: (1, 1, 8), 0x1A: (4, 4, 8), 0x1B: (4, 4, 16), 0x1C: (4, 4, 16), 0x1D: (4, 4, 8),
           0x1E: (4, 4, 16), 0x1F: (4, 4, 16), 0x20: (4, 4, 16), 0x2D: (4, 4, 16), 0x2E: (5, 4, 16), 0x2F: (5, 5, 16),
           0x30: (6, 5, 16), 0x31: (6, 6, 16), 0x32: (8, 5, 16), 0x33: (8, 6, 16), 0x34: (8, 8, 16), 0x35: (10, 5, 16),
           0x36: (10, 6, 16), 0x37: (10, 8, 16), 0x38: (10, 10, 16), 0x39: (12, 10, 16), 0x3A: (12, 12, 16)}


def _orders():
    x, y = np.arange(64)[None, :], np.arange(8)[:, None]
    nx = (x & 15) | (y & 1) << 4 | (x >> 4 & 1) << 5 | (y >> 1 & 3) << 6 | (x >> 5 & 1) << 8
    ounce = (x & 15) | (y & 3) << 4 | (x >> 4 & 1) << 6 | (y >> 2 & 1) << 7 | (x >> 5 & 1) << 8
    return nx.ravel(), ounce.ravel()


NX, OUNCE = _orders()
FROM_NX = np.empty(512, np.int64)
FROM_NX[OUNCE] = NX   # (byte i of an Ounce GOB is byte FROM_NX[i] of the Switch 1's)


class Texture:
    """One BRTI of a BNTX"""

    def __init__(self, data, at):
        self.at = at
        w = struct.unpack_from("<24I", data, at)
        self.dim, self.mips, self.format = w[4] >> 8 & 0xFF, w[5] >> 16, w[7]
        self.linear = w[4] >> 16
        self.width, self.height, self.depth, self.layers, self.log2 = w[9:14]
        self.size, self.align = w[20], w[21]
        name, = struct.unpack_from("<Q", data, at + 0x60)
        n, = struct.unpack_from("<H", data, name)
        self.name = data[name + 2:name + 2 + n].decode("utf-8", "replace")
        self.table, = struct.unpack_from("<Q", data, at + 0x70)
        if not 0 < self.mips <= 16 or not 0 < self.layers <= 4096 or self.log2 > 5 or not 0 < self.width <= 16384 or \
                not 0 < self.height <= 16384:
            raise FormatError("damaged texture")
        self.offsets = struct.unpack_from(f"<{self.mips}Q", data, self.table)
        self.start = self.offsets[0]
        if self.start + self.size > len(data) or any(not self.start <= o < self.start + self.size for o in self.offsets):
            raise FormatError("damaged texture")

    def levels(self, log2=None):
        """[(offset in a layer, GOBs across, GOB rows, GOBs a block is high)], bytes a layer"""
        log2 = self.log2 if log2 is None else log2
        bw, bh, size = FORMATS[self.format >> 8]
        out, at = [], 0
        for m in range(self.mips):
            wide, high = -(-max(1, self.width >> m) // bw), -(-max(1, self.height >> m) // bh)
            block = 1 << log2
            while block > 1 and high <= block * 4:
                block //= 2
            across, rows = -(-wide * size // 64), -(-high // 8)
            down = -(-rows // block) * block
            out.append((at, across, down, block))
            at += across * down * 512
        top = 512 << log2
        return out, (at if self.layers == 1 else -(-at // top) * top)


@checked
def textures(data):
    """The textures of a BNTX"""
    if data[:4] != b"BNTX" or len(data) < 0x40:
        raise FormatError("not a texture file")
    count, = struct.unpack_from("<I", data, 0x24)
    table, = struct.unpack_from("<Q", data, 0x28)
    if count > 65536:
        raise FormatError("damaged texture file")
    out = []
    for i in range(count):
        at, = struct.unpack_from("<Q", data, table + 8 * i)
        if data[at:at + 4] != b"BRTI":
            raise FormatError("damaged texture file")
        out.append(Texture(data, at))
    return out


def platform(data):
    return {b"NX  ": "s1", b"Ounc": "s2"}.get(bytes(data[0x20:0x24]))


def new_log2(t):
    """How the Switch 2 Edition stores a texture with mipmaps: in blocks one GOB high where that is smaller, else as before"""
    return 0 if t.mips > 1 and t.levels(0)[1] < t.levels()[1] else t.log2


def texels(data, t, log2, order):
    """A texture's bytes with its blocks 1 << log2 GOBs high and its GOBs in another order; and each level's offset"""
    old, old_layer = t.levels()
    new, new_layer = t.levels(log2)
    if [o for o, *_ in old] != [o - t.start for o in t.offsets] or old_layer * t.layers > t.size:
        raise FormatError(f"texture {t.name}: unknown layout")
    raw = np.frombuffer(data, np.uint8, t.size, t.start)
    out = np.zeros(new_layer * t.layers, np.uint8)
    for layer in range(t.layers):
        for (a, across, down, block), (b, _, down2, block2) in zip(old, new, strict=True):
            at = layer * old_layer + a
            gobs = raw[at:at + across * down * 512].reshape(down // block, across, block, 512)[..., order]
            gobs = gobs.transpose(0, 2, 1, 3).reshape(down, across, 512)[:down2]
            if down2 > down:
                gobs = np.concatenate([gobs, np.zeros((down2 - down, across, 512), np.uint8)])
            at = layer * new_layer + b
            out[at:at + across * down2 * 512] = gobs.reshape(down2 // block2, block2, across, 512).transpose(0, 2, 1, 3).ravel()
    return out.tobytes(), [o for o, *_ in new]


@checked
def to_switch2(data):
    """A Switch 1 BNTX as a Switch 2 one of the same size: every texture stays where it was, so what holds the file still fits"""
    if platform(data) == "s2":
        return bytes(data)
    if platform(data) != "s1":
        raise FormatError("a texture file for another console")
    out = bytearray(data)
    for t in textures(data):
        if t.format >> 8 not in FORMATS or t.depth != 1 or t.linear:
            raise FormatError(f"texture {t.name}: unsupported format {t.format:#x}")
        log2 = new_log2(t)
        body, offsets = texels(data, t, log2, FROM_NX)
        if len(body) > t.size:
            raise FormatError(f"texture {t.name}: unknown layout")
        out[t.start:t.start + t.size] = body.ljust(t.size, b"\0")
        struct.pack_into(f"<{t.mips}Q", out, t.table, *(t.start + o for o in offsets))
        out[t.at + 0x10] |= 1
        struct.pack_into("<I", out, t.at + 0x34, log2)
        struct.pack_into("<I", out, t.at + 0x38, 0x100C9)
        struct.pack_into("<I", out, t.at + 0x50, len(body))
    out[8] = 1
    out[0x20:0x24] = b"Ounc"
    return bytes(out)


# ---- a texture file made of parts

def dictionary(names):
    """The name tree of a file (nn::util::ResDic): [(bit, left, right)] of the root and each name"""
    keys = [0, *(int.from_bytes(n.encode(), "big") for n in names)]
    bit, parent, child = [-1], [0], [[0, 0]]

    def side(key, at):
        return key >> bit[at] & 1 if bit[at] >= 0 else 0

    def differs(a, b):
        x = a ^ b
        return (x & -x).bit_length() - 1

    for i in range(1, len(keys)):
        key, at = keys[i], child[0][0]
        last = 0 if not at else at
        while at:   # (the name that shares the most with this one)
            last = at
            at = child[at][side(key, at)]
            if bit[at] <= bit[last]:
                break
        near = last if child[0][0] else 0
        where = differs(keys[near], key)
        if where < 0:
            raise FormatError("two textures of one name")
        while where < bit[parent[near]]:
            near = parent[near]
        bit.append(where)
        child.append([0, 0])
        if where < bit[near]:
            up = parent[near]
            parent.append(up)
            child[i][(key >> where & 1) ^ 1], child[i][key >> where & 1] = near, i
            child[up][side(key, up)] = i
            parent[near] = i
        elif where > bit[near]:
            parent.append(near)
            child[i][key >> where & 1] = i
            child[i][(key >> where & 1) ^ 1] = near if (keys[near] >> where & 1) == (key >> where & 1) ^ 1 else 0
            child[near][side(key, near)] = i
        else:
            old = child[near][key >> where & 1]
            new = differs(keys[old], key) if old else (key & -key).bit_length() - 1
            bit[i] = new
            parent.append(near)
            child[i][key >> new & 1], child[i][(key >> new & 1) ^ 1] = i, old
            child[near][key >> where & 1] = i
    return [(b & 0xFFFFFFFF, *c) for b, c in zip(bit, child, strict=True)]


def pointer_table(at, sections, pointers):
    """A file's relocation table for the place at: sections [(start, size)], pointers {place: the section it points into}"""
    runs = [[] for _ in sections]
    for p in sorted(pointers):
        run = runs[pointers[p]]
        if run and run[-1][0] + 8 * run[-1][1] == p and run[-1][1] < 255:
            run[-1][1] += 1
        else:
            run.append([p, 1])
    out, first = bytearray(b"_RLT" + struct.pack("<III", at, len(runs), 0)), 0
    for (start, size), run in zip(sections, runs, strict=True):
        out += struct.pack("<QIIII", 0, start, size, first, len(run))
        first += len(run)
    return bytes(out + b"".join(struct.pack("<IHBB", p, 1, n, 0) for run in runs for p, n in run))


def build(parts, like):
    """A Switch 2 texture file of [(Switch 2 file, Texture in it)]. like: a file whose name and header it takes"""
    name_at = struct.unpack_from("<I", like, 0x10)[0] - 2
    own = like[name_at + 2:name_at + 2 + struct.unpack_from("<H", like, name_at)[0]].decode()
    names = [t.name for _, t in parts]
    out = bytearray(like[:0x20] + b"Ounc" + struct.pack("<IQQQQ", len(parts), 0x198, 0, 0, 0x58)).ljust(0x198 + 8 * len(parts), b"\0")
    near, far = [0x28, 0x38, 0x40, *(0x198 + 8 * i for i in range(len(parts)))], [0x30]   # (pointers: into the records, into the texels)

    def put(at, value):
        struct.pack_into("<Q", out, at, value)

    first, strings = len(out), {}
    out += b"_STR" + bytes(12) + struct.pack("<I", len(names) + (own not in names))
    for s in dict.fromkeys(("", own, *names)):
        raw = s.encode()
        strings[s] = len(out)
        out += struct.pack("<H", len(raw)) + raw + b"\0"
        out += bytes(len(out) & 1)
    out += bytes(-len(out) % 8)
    put(0x38, len(out))
    out += b"_DIC" + struct.pack("<I", len(names))
    for (bit, left, right), s in zip(dictionary(names), ("", *names), strict=True):
        near.append(len(out) + 8)
        out += struct.pack("<IHHQ", bit, left, right, strings[s])
    struct.pack_into("<II", out, first + 4, len(out) - first, len(out) - first)
    records = []
    for i, (data, t) in enumerate(parts):
        at, size = len(out), 0x2A0 + 8 * t.mips
        records.append(at)
        put(0x198 + 8 * i, at)
        out += data[t.at:t.at + 0xA0] + bytes(size - 0xA0)
        struct.pack_into("<II", out, at + 4, size, size)
        struct.pack_into("<QQQQQQQQ", out, at + 0x60, strings[t.name], 0x20, at + 0x2A0, 0, at + 0xA0, at + 0x1A0, 0, 0)
        near += [at + 0x60, at + 0x68, at + 0x70, at + 0x80, at + 0x88]
        far += [at + 0x2A0 + 8 * m for m in range(t.mips)]
    end = len(out)
    out += bytes((-end - 16) % 0x1000)
    texels_at = len(out)
    struct.pack_into("<II", out, records[-1] + 4, *(texels_at - records[-1],) * 2)
    put(0x30, texels_at)
    out += b"BRTD" + bytes(12)
    for at, (data, t) in zip(records, parts, strict=True):
        out += bytes(-len(out) % 0x200)
        for m, o in enumerate(t.offsets):
            put(at + 0x2A0 + 8 * m, len(out) + o - t.start)
        out += data[t.start:t.start + t.size]
    out += bytes(-len(out) % 0x1000)
    size = len(out) - texels_at
    struct.pack_into("<Q", out, texels_at + 8, size)
    table = pointer_table(len(out), [(0, end), (texels_at, size)], {**dict.fromkeys(near, 0), **dict.fromkeys(far, 1)})
    struct.pack_into("<IHHII", out, 0x10, strings[own] + 2, 0, first, len(out), len(out) + len(table))
    return bytes(out + table)


def fingerprints(data):
    """{name: hash of a texture's size, format, channels and texels} of a Switch 2 file"""
    from mod_merge import digest
    return {t.name: digest(struct.pack("<6I", t.width, t.height, t.format, t.mips, t.layers, struct.unpack_from("<I", data, t.at + 0x58)[0])
                           + data[t.start:t.start + t.size]) for t in textures(data)}


@checked
def merge(mod, new, where, ref, keep=True):
    """(the new game's texture file with the textures the mod changed or added, how many those are, how many it left out). mod: the
    mod's file, converted. keep: also add those the Switch 1 game had and the new one has not, which nothing there shows"""
    mine, theirs, have = fingerprints(mod), fingerprints(new), {t.name: t for t in textures(new)}
    own = {n for n, h in mine.items() if theirs.get(n) != h and h not in (ref.at(f"{where}%t/{n}") or ())}
    gone = {n for n in own if n not in theirs and ref.at(f"{where}%t/{n}")} if not keep else set()
    own -= gone
    if not own:
        return new, 0, len(gone)
    parts = {n: (new, t) for n, t in have.items()}
    parts.update((t.name, (mod, t)) for t in textures(mod) if t.name in own)
    return build(list(parts.values()), new), len(own), len(gone)
