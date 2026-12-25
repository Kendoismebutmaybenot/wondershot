"""Event flows (.bfevfl) of the Switch 1 game in the Switch 2 Edition's version of the format: 0.4 has 8 more bytes behind every
event, and one kind of player's place in a cutscene (ExceptionalBindType) more, before the others from the fourth on."""

import re
import struct

from mod_formats import FormatError, checked
from mod_merge import digest

EVENT, MORE = 0x28, 8


def u32(d, at):
    return struct.unpack_from("<I", d, at)[0]


def u64(d, at):
    return struct.unpack_from("<Q", d, at)[0]


def places(d, table):
    """The places of all pointers, by the file's own list of them"""
    if d[table:table + 4] != b"RELT" or u32(d, table + 8) != 1:
        raise FormatError("an event file without its pointer table")
    first, count = struct.unpack_from("<II", d, table + 0x20)
    out = []
    for i in range(first, first + count):
        at, bits = struct.unpack_from("<II", d, table + 0x28 + 8 * i)
        out += [at + 8 * k for k in range(32) if bits >> k & 1]
    return out


def text(d, at):
    return bytes(d[at + 2:at + 2 + struct.unpack_from("<H", d, at)[0]]).decode("utf-8", "replace")


def bind_types(d, pointers):
    """Where the file has a number of that kind"""
    known = set(pointers)
    for p in pointers:
        names = u64(d, p)
        if d[names:names + 4] != b"DIC ":
            continue
        for i in range(u32(d, names + 4)):   # (a set of values: its names, then where each value is)
            if p + 8 + 8 * i in known and text(d, u64(d, names + 0x20 + 16 * i)) == "ExceptionalBindType":
                yield u64(d, p + 8 + 8 * i) + 16


def pointer_table(at, size, pointers):
    rows, left = [], sorted(pointers)
    while left:
        start, bits, n = left[0], 0, 0
        while n < len(left) and left[n] - start < 256 and (left[n] - start) % 8 == 0:
            bits |= 1 << (left[n] - start) // 8
            n += 1
        rows.append(struct.pack("<II", start, bits))
        del left[:n]
    return struct.pack("<4sIIIQIIII", b"RELT", at, 1, 0, 0, 0, size, 0, len(rows)) + b"".join(rows)


@checked
def to_switch2(data):
    """The event file for the Switch 2 Edition. The same data when it is one already"""
    if data[:8] != b"BFEVFL\0\0" or data[8] or data[10] or data[9] not in (3, 4):
        raise FormatError("an event file of an unknown version")
    if data[9] == 4:
        return data
    table = u32(data, 0x18)
    pointers, cuts = places(data, table), []
    flows, lists = struct.unpack_from("<H", data, 0x20)[0], u64(data, 0x28)
    for i in range(flows):
        flow = u64(data, lists + 8 * i)
        if data[flow:flow + 4] != b"EVFL":
            raise FormatError("damaged event file")
        events, first = struct.unpack_from("<H", data, flow + 0x16)[0], u64(data, flow + 0x30)
        cuts += [first + EVENT * (k + 1) for k in range(events)]
    cuts.sort()

    def moved(at):
        from bisect import bisect_right
        return at + MORE * bisect_right(cuts, at)

    out, last = bytearray(), 0
    for c in cuts:
        out += data[last:c] + bytes(MORE)
        last = c
    out += data[last:table]
    out += bytes(-len(out) % 8)
    for p in pointers:
        struct.pack_into("<Q", out, moved(p), moved(u64(data, p)) if u64(data, p) else 0)
    for i in range(flows):
        flow = u64(data, lists + 8 * i)
        struct.pack_into("<I", out, moved(flow) + 4, moved(flow + u32(data, flow + 4)) - moved(flow))
    for p in set(bind_types(data, pointers)):
        kind, = struct.unpack_from("<i", data, p)
        struct.pack_into("<i", out, moved(p), kind + (kind >= 4))
    out[9] = 4
    end = pointer_table(len(out), moved(u32(data, table + 0x1C)), map(moved, pointers))
    struct.pack_into("<I", out, 0x10, moved(u32(data, 0x10)))
    struct.pack_into("<II", out, 0x18, len(out), len(out) + len(end))
    return bytes(out + end)


def actions(d):
    """The names in an event file of what the program is to do or say"""
    return set(re.findall(rb"\0(Event(?:Query)?_\w+)\0", d))


def reference(ref, old, new):
    """Add the names only the Switch 1's event files have: the Switch 2 Edition's program may not know them"""
    for name in set(old) - set(new):
        ref.add("Event%action/" + name.decode(), digest(b"gone"))


def strange(ref, data):
    """An action of a Switch 1 event file that the Switch 2 Edition does not have, or None"""
    return next((n.decode() for n in sorted(actions(data)) if ref.at("Event%action/" + n.decode())), None)
