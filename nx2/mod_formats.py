"""The game's container formats for the mod converter (nx2/mod_convert.py): zstd files, SARC archives, BYML documents, MSBT texts.

Everything is read with its bounds checked, since the files come from mods: a damaged one raises FormatError, never anything
else a caller has to know about. A document that is read and written again says the same (tests/test_wonder_mod_formats.py).
"""

import struct

import zstandard

ZSTD = b"\x28\xb5\x2f\xfd"
LIMIT = 512 << 20   # (the largest file of the game is 49 MB unpacked)
MAX_VALUES = 8 << 20   # of a data file, those of parts used in several places counted each time


class FormatError(ValueError):
    pass


def checked(read):
    """A reader whose out-of-bounds reads are a FormatError"""
    def run(data, *a, **kw):
        try:
            return read(data, *a, **kw)
        except FormatError:
            raise
        except (struct.error, IndexError, KeyError, UnicodeDecodeError, OverflowError, RecursionError, ValueError) as e:
            raise FormatError(f"damaged file ({type(e).__name__})") from e
    run.__doc__ = read.__doc__
    return run


def unpack(data, limit=LIMIT):
    """The content of a .zs file; data that is not one, as it is"""
    if data[:4] != ZSTD:
        return data
    try:
        size = zstandard.frame_content_size(data)
        if size > limit:
            raise FormatError("too large when unpacked")
        out = zstandard.ZstdDecompressor().stream_reader(data).read(limit + 1) if size < 0 else \
            zstandard.ZstdDecompressor().decompress(data, max_output_size=limit)
    except zstandard.ZstdError as e:
        raise FormatError("damaged compressed file") from e
    if len(out) > limit:
        raise FormatError("too large when unpacked")
    return out


def pack(data):
    return zstandard.ZstdCompressor(level=12, write_content_size=True, write_checksum=False).compress(data)


# ---- SARC

def name_hash(name, key=0x65):
    h = 0
    for c in name.encode():
        h = (h * key + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
    return h


@checked
def sarc_read(data):
    """{name: content} of a SARC, in the archive's order"""
    if data[:4] != b"SARC" or data[6:8] != b"\xff\xfe" or data[20:24] != b"SFAT":
        raise FormatError("not an archive of the game")
    start, = struct.unpack_from("<I", data, 12)
    count, key = struct.unpack_from("<HI", data, 26)
    names = 32 + 16 * count
    if data[names:names + 4] != b"SFNT":
        raise FormatError("not an archive of the game")
    out, total = {}, 0
    for i in range(count):
        _, attr, a, b = struct.unpack_from("<4I", data, 32 + 16 * i)
        total += b - a
        if not attr >> 24 or not a <= b <= len(data) - start or total > LIMIT:
            raise FormatError("damaged archive")
        at = names + 8 + (attr & 0xFFFFFF) * 4
        out[data[at:data.index(b"\0", at)].decode()] = data[start + a:start + b]
    return out


ALIGN = {"bntx": 0x1000, "bfres": 0x1000, "bfsha": 0x1000, "sharc": 0x1000, "bfarc": 0x2000, "bffnt": 0x1000, "blarc": 0x2000,
         "bphsh": 0x10, "bphhb": 0x10, "bphsc": 0x10, "bphnm": 0x10, "ainb": 8, "asb": 8, "bgyml": 8, "byml": 8, "msbt": 8, "msbp": 8,
         "bflyt": 8, "bflan": 8, "bflim": 0x80, "bars": 0x40, "belnk": 8, "bslnk": 8, "bfevfl": 8, "baev": 8}


def sarc_start(data):
    return struct.unpack_from("<I", data, 12)[0]


@checked
def sarc_aligns(data):
    """{extension: the largest power of two all its members start at}, for an archive written in this one's place"""
    start, = struct.unpack_from("<I", data, 12)
    count, = struct.unpack_from("<H", data, 26)
    out = {}
    for i in range(count):
        _, attr, a, b = struct.unpack_from("<4I", data, 32 + 16 * i)
        at = 32 + 16 * count + 8 + (attr & 0xFFFFFF) * 4
        ext = data[at:data.index(b"\0", at)].decode().rsplit(".", 1)[-1]
        off = start + a
        out[ext] = min(out.get(ext, 0x2000), off & -off if off else 0x2000)
    return out


def sarc_write(files, like=None):
    """A SARC of {name: content}. like: the archive it stands in for, whose alignment is kept"""
    aligns = sarc_aligns(like) if like else {}
    order = sorted(files, key=lambda n: (name_hash(n), n))
    strings, table, body = bytearray(), bytearray(), bytearray()
    seen, biggest = {}, 0x10
    for n in order:
        ext = n.rsplit(".", 1)[-1]
        align = max(ALIGN.get(ext, 8), min(aligns.get(ext, 8), 0x2000), 8)
        biggest = max(biggest, align)
        body += bytes(-len(body) % align)
        h = name_hash(n)
        seen[h] = seen.get(h, 0) + 1
        table += struct.pack("<4I", h, seen[h] << 24 | len(strings) // 4, len(body), len(body) + len(files[n]))
        body += files[n]
        strings += n.encode() + b"\0"
        strings += bytes(-len(strings) % 4)
    head = b"SFAT" + struct.pack("<HHI", 12, len(order), 0x65) + table + b"SFNT" + struct.pack("<HH", 8, 0) + strings
    start = 20 + len(head)
    start += -start % biggest
    return (b"SARC" + struct.pack("<HHIII", 20, 0xFEFF, start + len(body), start, 0x100) + head).ljust(start, b"\0") + body


# ---- BARS, a bank of sounds: for each the hash of its name, what describes it (AMTA) and the sound (BWAV). Some are also in a list

NO_SOUND = 0xFFFFFFFF


@checked
def bars_read(data, broken=None):
    """{hash of a sound's name: (its description, its sound with the padding behind it, whether it is in the bank's list)}. Given a
    list for them, sounds whose data is not where the bank says (some mod tools write such) go there instead of being an error"""
    if data[:4] != b"BARS" or data[8:12] != b"\xff\xfe\2\1":
        raise FormatError("not a sound bank of the game")
    count, = struct.unpack_from("<I", data, 12)
    names, end = struct.unpack_from(f"<{count}I", data, 16), 16 + 12 * count
    places = list(struct.iter_unpack("<II", data[16 + 4 * count:end]))
    listed, = struct.unpack_from("<I", data, end)
    listed = set(struct.unpack_from(f"<{listed}I", data, end + 4))
    starts = sorted({b for _, b in places if b != NO_SOUND})
    ends, out, total = dict(zip(starts, [*starts[1:], len(data)], strict=True)), {}, 0
    for name, (about, sound) in zip(names, places, strict=True):
        size, = struct.unpack_from("<I", data, about + 8)
        if broken is not None and sound != NO_SOUND and sound + 4 <= len(data) and data[sound:sound + 4] != b"BWAV":
            broken.append(name)
            continue
        if data[about:about + 4] != b"AMTA" or about + size > len(data) or (sound != NO_SOUND and data[sound:sound + 4] != b"BWAV"):
            raise FormatError("damaged sound bank")
        wave = b"" if sound == NO_SOUND else data[sound:ends[sound]]
        total += size + len(wave)
        if total > LIMIT:
            raise FormatError("damaged sound bank")
        out[name] = data[about:about + size], wave, name in listed
    return out


def bars_write(sounds):
    names = sorted(sounds)
    listed = [n for n in names if sounds[n][2]]
    places, waves = {}, {}
    out = bytearray(b"BARS" + bytes(4) + b"\xff\xfe\2\1" + struct.pack(f"<I{len(names)}I", len(names), *names)) + bytes(8 * len(names))
    out += struct.pack(f"<I{len(listed)}I", len(listed), *listed)
    for n in names:
        places[n] = len(out)
        out += sounds[n][0] + bytes(-len(sounds[n][0]) % 4)
    for n in names:
        wave = sounds[n][1]
        if wave and wave not in waves:
            out += bytes(-len(out) % 64)
            waves[wave] = len(out)
            out += wave
    struct.pack_into(f"<{2 * len(names)}I", out, 16 + 4 * len(names), *(x for n in names for x in (places[n], waves.get(sounds[n][1], NO_SOUND))))
    struct.pack_into("<I", out, 4, len(out))
    return bytes(out)


# ---- BYML. A document is dicts, lists, str, bytes, bool, None and numbers that keep their type: int is the signed 32-bit one

class U32(int):
    pass


class I64(int):
    pass


class U64(int):
    pass


class F32(float):
    pass


class F64(float):
    pass


class Hashed(dict):
    """Values named by the 32-bit hash of their name (node 0x20)"""


class Aligned(bytes):
    """Binary data with an alignment (node 0xA2)"""
    align = 1


NUMBERS = {0xD1: "<i", 0xD3: "<I"}
LONGS = {0xD4: ("<q", I64), 0xD5: ("<Q", U64), 0xD6: ("<d", F64)}


@checked
def byml_read(data):
    """(version, root) of a BYML document"""
    if data[:2] != b"YB":
        raise FormatError("not a data file of the game")
    version, keys_at, strings_at, root = struct.unpack_from("<HIII", data, 2)

    def u32(at):
        return struct.unpack_from("<I", data, at)[0]

    def u24(at):
        return int.from_bytes(data[at:at + 3], "little")

    def table(at):
        if not at:
            return []
        if data[at] != 0xC2:
            raise FormatError("damaged data file")
        out = []
        for i in range(u24(at + 1)):
            s = at + u32(at + 4 + 4 * i)
            out.append(data[s:data.index(b"\0", s)].decode("utf-8", "surrogateescape"))
        return out

    keys, strings = table(keys_at), table(strings_at)
    done, counts, counted = {}, {}, [0]

    def count(n):
        counted[0] += n
        if counted[0] > MAX_VALUES:
            raise FormatError("too many values in a data file")

    def value(kind, at):
        raw = u32(at)
        if kind == 0xA0:
            count(len(strings[raw]) // 32)
            return strings[raw]
        if kind in (0xC0, 0xC1, 0x20):
            return node(raw, kind)
        if kind == 0xD0:
            return raw != 0
        if kind == 0xD1:
            return struct.unpack_from("<i", data, at)[0]
        if kind == 0xD3:
            return U32(raw)
        if kind == 0xD2:
            return F32(struct.unpack_from("<f", data, at)[0])
        if kind in LONGS:
            fmt, cls = LONGS[kind]
            return cls(struct.unpack_from(fmt, data, raw)[0])
        if kind == 0xFF:
            return None
        if kind in (0xA1, 0xA2):
            size = u32(raw)
            start = raw + (4 if kind == 0xA1 else 8)
            if start + size > len(data):
                raise FormatError("damaged data file")
            count(size // 32)
            if kind == 0xA1:
                return data[start:start + size]
            blob = Aligned(data[start:start + size])
            blob.align = u32(raw + 4)
            return blob
        raise FormatError(f"unknown data type {kind:#x}")

    busy = set()

    def node(at, kind):
        if data[at] != kind:
            raise FormatError("damaged data file")
        if at in done:
            count(counts[at])
            return done[at]
        if at in busy:
            raise FormatError("data file refers to itself")
        busy.add(at)
        n, before = u24(at + 1), counted[0]
        count(n + 1)
        if kind == 0xC0:
            values = at + 4 + n + (-n % 4)
            out = [value(data[at + 4 + i], values + 4 * i) for i in range(n)]
        elif kind == 0x20:
            types = at + 4 + 8 * n
            out = Hashed((u32(at + 4 + 8 * i), value(data[types + i], at + 8 + 8 * i)) for i in range(n))
        else:
            out = {keys[u24(at + 4 + 8 * i)]: value(data[at + 7 + 8 * i], at + 8 + 8 * i) for i in range(n)}
        busy.discard(at)
        counts[at] = counted[0] - before
        done[at] = out   # (a node used twice is one object: write a changed copy, never change it in place)
        return out

    return version, node(root, data[root]) if root else None


def kind_of(v):
    if isinstance(v, bool):
        return 0xD0
    for cls, k in ((Hashed, 0x20), (dict, 0xC1), (list, 0xC0), (str, 0xA0), (Aligned, 0xA2), (bytes, 0xA1), (U32, 0xD3), (I64, 0xD4), (U64, 0xD5),
                   (F64, 0xD6), (float, 0xD2), (int, 0xD1)):
        if isinstance(v, cls):
            return k
    if v is None:
        return 0xFF
    raise FormatError(f"cannot write {type(v).__name__}")


def frozen(v, memo=None):
    """A hashable value that is equal only for the same content of the same types (0.0 and -0.0, 1 and 1.0 differ)"""
    memo = {} if memo is None else memo
    if id(v) in memo:
        return memo[id(v)][0]
    k = kind_of(v)
    if k in (0xC1, 0x20):
        out = (k, tuple((n, frozen(v[n], memo)) for n in sorted(v)))
    elif k == 0xC0:
        out = (k, tuple(frozen(x, memo) for x in v))
    elif k == 0xD2:
        out = (k, struct.pack("<f", v))
    elif k == 0xD6:
        out = (k, struct.pack("<d", v))
    else:
        out = (k, bytes(v) if k in (0xA1, 0xA2) else v)
    if k in (0xC0, 0xC1, 0x20):
        memo[id(v)] = out, v
    return out


def byml_write(version, root):
    keys, strings, seen = set(), set(), set()

    def collect(v):
        if isinstance(v, (dict, list)):
            if id(v) in seen:
                return
            seen.add(id(v))
        if isinstance(v, dict):
            if not isinstance(v, Hashed):
                keys.update(v)
            for x in v.values():
                collect(x)
        elif isinstance(v, list):
            for x in v:
                collect(x)
        elif isinstance(v, str):
            strings.add(v)

    collect(root)

    def raw(s):
        return s.encode("utf-8", "surrogateescape")

    key_list, string_list = sorted(keys, key=raw), sorted(strings, key=raw)
    key_at, string_at = {k: i for i, k in enumerate(key_list)}, {s: i for i, s in enumerate(string_list)}
    out = bytearray(b"YB" + struct.pack("<HIII", version, 0, 0, 0))

    def table(names):
        if not names:
            return 0
        at = len(out)
        offsets, blob = [], b""
        head = 4 + 4 * (len(names) + 1)
        parts = [raw(n) + b"\0" for n in names]
        size = 0
        for p in parts:
            offsets.append(head + size)
            size += len(p)
        blob = b"".join(parts)
        out.extend(b"\xc2" + len(names).to_bytes(3, "little") + struct.pack(f"<{len(names) + 1}I", *offsets, head + size) + blob)
        out.extend(bytes(-len(out) % 4))
        return at

    struct.pack_into("<I", out, 4, table(key_list))
    struct.pack_into("<I", out, 8, table(string_list))
    if root is None:
        return bytes(out)
    written, memo, numbers = {}, {}, {}

    def content(v):
        """What is equal only for the same content, small also for a value made of many: the lists and named values in it are numbered"""
        k = kind_of(v)
        if k not in (0xC0, 0xC1, 0x20):
            return frozen(v)
        if id(v) not in memo:
            own = tuple(map(content, v)) if k == 0xC0 else tuple((n, content(v[n])) for n in sorted(v))
            memo[id(v)] = (k, numbers.setdefault((k, own), len(numbers))), v
        return memo[id(v)][0]

    def slot(v):
        """The 4 bytes of a value held in its parent, or None for one written on its own"""
        k = kind_of(v)
        if k == 0xA0:
            return struct.pack("<I", string_at[v])
        if k == 0xD0:
            return struct.pack("<I", v)
        if k in NUMBERS:
            return struct.pack(NUMBERS[k], v)
        if k == 0xD2:
            return struct.pack("<f", v)
        return bytes(4) if k == 0xFF else None

    def alone(v):
        k = kind_of(v)
        key = content(v)
        if key in written:
            return written[key]
        if k in LONGS:
            out.extend(bytes(-len(out) % 8))
            at = len(out)
            out.extend(struct.pack(LONGS[k][0], v))
        elif k == 0xA1:
            at = len(out)
            out.extend(struct.pack("<I", len(v)) + v)
            out.extend(bytes(-len(out) % 4))
        elif k == 0xA2:
            out.extend(bytes(-(len(out) + 8) % max(v.align, 4)))
            at = len(out)
            out.extend(struct.pack("<II", len(v), v.align) + v)
            out.extend(bytes(-len(out) % 4))
        else:
            items = v if k == 0xC0 else [v[n] for n in (sorted(v, key=raw) if k == 0xC1 else sorted(v))]
            at = len(out)
            if k == 0xC1:
                out.extend(b"\xc1" + len(v).to_bytes(3, "little"))
                for n in sorted(v, key=raw):
                    out.extend(key_at[n].to_bytes(3, "little") + bytes([kind_of(v[n])]) + bytes(4))
                first, step = at + 8, 8
            elif k == 0x20:
                out.extend(b"\x20" + len(v).to_bytes(3, "little"))
                for n in sorted(v):
                    out.extend(struct.pack("<II", n, 0))
                out.extend(bytes(kind_of(x) for x in items))
                out.extend(bytes(-len(out) % 4))
                first, step = at + 8, 8
            else:
                out.extend(b"\xc0" + len(v).to_bytes(3, "little") + bytes(kind_of(x) for x in v))
                out.extend(bytes(-len(out) % 4))
                first, step = len(out), 4
                out.extend(bytes(4 * len(v)))
            for i, x in enumerate(items):
                s = slot(x)
                out[first + step * i:first + step * i + 4] = s if s is not None else struct.pack("<I", alone(x))
        written[key] = at
        return at

    if not isinstance(root, (dict, list)):
        raise FormatError("a data file holds a list or named values")
    struct.pack_into("<I", out, 12, alone(root))
    return bytes(out)


# ---- MSBT

@checked
def msbt_read(data):
    """{section: bytes} and {label: text index} and [text bytes] of an MSBT, with its header"""
    if data[:8] != b"MsgStdBn" or data[8:10] != b"\xff\xfe":
        raise FormatError("not a text file of the game")
    count, = struct.unpack_from("<H", data, 14)
    sections, at = {}, 32
    for _ in range(count):
        name, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if at + 16 + size > len(data):
            raise FormatError("damaged text file")
        sections[name.decode("latin-1")] = data[at + 16:at + 16 + size]
        at += 16 + size + (-size % 16)
    labels = {}
    lbl = sections.get("LBL1")
    if lbl is None or "TXT2" not in sections:
        raise FormatError("a text file without labels")
    for g in range(struct.unpack_from("<I", lbl)[0]):
        n, p = struct.unpack_from("<II", lbl, 4 + 8 * g)
        for _ in range(n):
            size = lbl[p]
            labels[lbl[p + 1:p + 1 + size].decode()] = struct.unpack_from("<I", lbl, p + 1 + size)[0]
            p += 5 + size
    txt = sections["TXT2"]
    n, = struct.unpack_from("<I", txt)
    offsets = [*struct.unpack_from(f"<{n}I", txt, 4), len(txt)]
    if any(a > b for a, b in zip(offsets, offsets[1:], strict=False)):
        raise FormatError("damaged text file")
    texts = [txt[a:b] for a, b in zip(offsets, offsets[1:], strict=False)]
    if any(i >= n for i in labels.values()):
        raise FormatError("damaged text file")
    return data[:32], sections, labels, texts


def msbt_write(head, sections, texts):
    """An MSBT with the same labels and other texts"""
    offsets, at = [], 4 + 4 * len(texts)
    for t in texts:
        offsets.append(at)
        at += len(t)
    sections = {**sections, "TXT2": struct.pack(f"<I{len(texts)}I", len(texts), *offsets) + b"".join(texts)}
    out = bytearray(head)
    for name, body in sections.items():
        out += name.encode("latin-1") + struct.pack("<I8x", len(body)) + body
        out += b"\xab" * (-len(out) % 16)
    struct.pack_into("<I", out, 18, len(out))
    return bytes(out)


def msbt_spots(text):
    """(place, group, kind) of a text's control codes"""
    at = 0
    while at + 1 < len(text):
        code, = struct.unpack_from("<H", text, at)
        if code not in (0xE, 0xF):
            at += 2
            continue
        size = 6 if code == 0xF else 8 + struct.unpack_from("<H", text, at + 6)[0] if at + 8 <= len(text) else len(text)
        # (Wonder's own codes carry at most 24 bytes. More is a code whose length a text tool dropped: the letters after it.)
        if at + size > len(text) or size % 2 or size > 40:
            raise FormatError("damaged text")
        yield (at, *struct.unpack_from("<HH", text, at + 2))
        at += size


def msbt_tag_list(text):
    return [(group, kind) for _, group, kind in msbt_spots(text)]


@checked
def msbt_tags(text, number):
    """A text with its control codes' kinds as number(group, kind) says"""
    out = bytearray(text)
    for at, group, kind in msbt_spots(text):
        struct.pack_into("<H", out, at + 4, number(group, kind))
    return bytes(out)
