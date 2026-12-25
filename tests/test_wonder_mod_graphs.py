"""AI graphs and event files of Switch 1 mods (nx2/mod_graphs.py, nx2/mod_events.py), on files made here: no game data.

python -I -B tests/test_wonder_mod_graphs.py
"""
from pathlib import Path
import random
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import mod_events as events  # noqa: E402
import mod_graphs as graphs  # noqa: E402
from mod_formats import FormatError  # noqa: E402
import mod_merge as merge  # noqa: E402

NUMBER, FLAG, TYPES = 0, 1, 6
NONE = struct.pack("<HHI", 0xFFFF, 0, 0x80000000)   # (an input that no other step gives)


def graph(steps, version=graphs.OLD):
    """A graph of (name, {setting: (type, value)}, {input: yes or no}) steps"""
    texts = bytearray(b"\0")

    def text(name):
        texts.extend(name.encode() + b"\0")
        return len(texts) - len(name) - 1
    settings, inputs, bodies = [[], []], [], []
    for _, fixed, flags in steps:
        body = [0] * (24 * TYPES // 4)
        for kind in (NUMBER, FLAG):
            mine = [(n, v) for n, (k, v) in fixed.items() if k == kind]
            body[2 * kind:2 * kind + 2] = len(settings[kind]), len(mine)
            settings[kind] += [struct.pack("<IIi", text(n), 0, v) for n, v in mine]
        at = (8 * TYPES + 16 * FLAG) // 4
        body[at:at + 2] = len(inputs), len(flags)
        inputs += [struct.pack("<I", text(n)) + NONE + struct.pack("<I", v) for n, v in flags.items()]
        bodies.append(struct.pack(f"<{len(body)}I", *body) + bytes(2 * graphs.PLUGS))
    rows = 6 if version == graphs.OLD else 7
    values = graphs.HEAD + graphs.NODE * len(steps)
    fixed_at = values + graphs.ROW * rows
    numbers = fixed_at + 4 * TYPES
    flags_at = numbers + 12 * len(settings[NUMBER])
    plugs = flags_at + 12 * len(settings[FLAG])
    first = plugs + 8 * TYPES
    body_at = first + 16 * len(inputs)
    end = body_at + sum(map(len, bodies))
    out = bytearray(struct.pack("<4sI", b"AIB ", version).ljust(graphs.HEAD, b"\0"))
    struct.pack_into("<I", out, 0x10, len(steps))
    for at, v in ((0x20, values), (0x24, end), (0x2C, fixed_at), (0x34, plugs)):
        struct.pack_into("<I", out, at, v)
    for i, (name, _, _) in enumerate(steps):
        node = bytearray(graphs.NODE)
        struct.pack_into("<I", node, 8, text(name))
        struct.pack_into("<I", node, 0x14, body_at + sum(map(len, bodies[:i])))
        out += node
    out += b"".join(struct.pack("<4H", 0, 0, 8 * (i >= rows - 4), 0) for i in range(rows))
    out += struct.pack("<6I", numbers, flags_at, *[plugs] * 4) + b"".join(settings[NUMBER] + settings[FLAG])
    ends = [body_at] * (2 * TYPES)
    ends[:2 * FLAG + 1] = [first] * (2 * FLAG + 1)
    return bytes(out + struct.pack("<12I", *ends) + b"".join(inputs) + b"".join(bodies) + texts)


def read(d):
    """The steps graph() was given"""
    count, texts, out = graphs.u32(d, 0x10), graphs.u32(d, 0x24), []
    for i in range(count):
        node = graphs.HEAD + graphs.NODE * i
        body, fixed, flags = graphs.u32(d, node + 0x14), {}, {}
        for kind in (NUMBER, FLAG):
            first, n = struct.unpack_from("<2I", d, body + 8 * kind)
            for p in range(first, first + n):
                name, _, v = struct.unpack_from("<IIi", d, graphs.u32(d, graphs.u32(d, 0x2C) + 4 * kind) + 12 * p)
                fixed[graphs.text(d, texts + name)] = kind, v
        first, n = struct.unpack_from("<2I", d, body + 8 * TYPES + 16 * FLAG)
        for p in range(first, first + n):
            at = graphs.u32(d, graphs.u32(d, 0x34) + 8 * FLAG) + 16 * p
            flags[graphs.text(d, texts + graphs.u32(d, at))] = graphs.u32(d, at + 12)
        out.append((graphs.text(d, texts + graphs.u32(d, node + 8)), fixed, flags))
    return out


class Graphs(unittest.TestCase):
    def test_version(self):
        steps = [("Wait", {"Frame": (NUMBER, 30), "IsUpdate": (FLAG, 1)}, {"IsOn": 1}), ("Jump", {}, {}), ("Wait", {"Frame": (NUMBER, 2)}, {})]
        old = graph(steps)
        self.assertEqual(read(old), steps)
        new = graphs.to_switch2(old)
        self.assertEqual((graphs.u32(new, 4), read(new)), (graphs.NEW, steps))
        self.assertEqual(new, graphs.to_switch2(new))
        self.assertEqual(len(new), len(old) + graphs.ROW)
        with self.assertRaises(FormatError):
            graphs.to_switch2(old[:4] + b"\1\0\0\0" + old[8:])

    def test_added(self):
        """A step gets what the Switch 2 Edition's asks for, in the order of the names, and its neighbours keep theirs"""
        new = read(graphs.to_switch2(graph([
            ("ShapeCast", {"IsUpdate": (FLAG, 1)}, {"A": 1}), ("GetLocalPlayerNum", {"IsOriginalPlayer": (FLAG, 0)}, {}),
            ("RequestAddScore", {}, {"IsSpecifyScore": 1}), ("GetCarryActor", {}, {"B": 0}), ("Wait", {"IsUpdate": (FLAG, 1)}, {"C": 1}),
            ("PlayerCommonJump.module", {"IsOnGroundSuccess": (FLAG, 1)}, {})])))
        self.assertEqual(new, [
            ("ShapeCast", {"IsIgnoreReverseNormal": (FLAG, 0), "IsUpdate": (FLAG, 1)}, {"A": 1}),
            ("GetLocalPlayerNum", {"IsIncludeAssistTico": (FLAG, 1), "IsOriginalPlayer": (FLAG, 0)}, {}),
            ("RequestAddScore", {}, {"IsNeedRewardCoin": 1, "IsSpecifyScore": 1}), ("GetCarryActor", {"IsUpdate": (FLAG, 0)}, {"B": 0}),
            ("Wait", {"IsUpdate": (FLAG, 1)}, {"C": 1}),
            ("PlayerCommonJump.module", {"IsNoChangeDir": (FLAG, 0), "IsOnGroundSuccess": (FLAG, 1), "OffPlayAS": (FLAG, 0)}, {})])
        self.assertEqual([list(f) for _, f, _ in new][0], ["IsIgnoreReverseNormal", "IsUpdate"])

    def test_added_once(self):
        steps = [("ShapeCast", {"IsIgnoreReverseNormal": (FLAG, 1), "IsUpdate": (FLAG, 1)}, {}), ("RequestAddScore", {}, {"IsNeedRewardCoin": 0})]
        self.assertEqual(read(graphs.to_switch2(graph(steps))), steps)

    def test_moved_numbers(self):
        steps = [("ASTriggerEventQuery", {"TrigEventID": (NUMBER, 10)}, {}), ("Wait", {"TrigEventID": (NUMBER, 10)}, {}),
                 ("RequestOverlayMessage", {"MessageType": (NUMBER, 11)}, {}), ("RequestOverlayMessage", {"MessageType": (NUMBER, 3)}, {}),
                 ("ChangeMainRigidBodyCollisionQuality", {"Quality": (NUMBER, 1)}, {})]
        self.assertEqual([next(iter(f.values()))[1] for _, f, _ in read(graphs.to_switch2(graph(steps)))], [11, 10, 13, 3, 1])

    def test_strange(self):
        """A step the Switch 2 Edition has not like that is found, one that only got what we add is not"""
        ref = merge.Reference()
        old = graph([("Gone", {}, {}), ("Wait", {"Frame": (NUMBER, 1)}, {}), ("ShapeCast", {"IsUpdate": (FLAG, 1)}, {})])
        new = graph([("Wait", {"Frame": (NUMBER, 1)}, {}), ("ShapeCast", {"IsIgnoreReverseNormal": (FLAG, 0), "IsUpdate": (FLAG, 1)}, {})], graphs.NEW)
        graphs.reference(ref, graphs.steps(old), graphs.steps(new))
        self.assertEqual(graphs.strange(ref, old), "Gone")
        self.assertIsNone(graphs.strange(ref, graph([("ShapeCast", {"IsUpdate": (FLAG, 1)}, {}), ("Wait", {"Frame": (NUMBER, 9)}, {})])))

    def test_damage(self):
        good, rnd = graph([("ShapeCast", {"IsUpdate": (FLAG, 1)}, {"A": 1}), ("Wait", {"Frame": (NUMBER, 1)}, {})]), random.Random(2)
        for _ in range(400):
            bad = bytearray(good[:rnd.randrange(8, len(good) + 1)])
            for _ in range(3):
                bad[rnd.randrange(8, max(9, len(bad))) % len(bad)] = rnd.randrange(256)
            try:
                graphs.to_switch2(bytes(bad))
            except FormatError:
                pass


def flow(kinds, name=b"Event_Walk"):
    """An event file of one flow, whose events each hold a pointer to their own row of a list, and a set with ExceptionalBindType"""
    d = bytearray(0x400)
    d[:12] = b"BFEVFL\0\0\0\3\0\0"
    struct.pack_into("<HHIQ", d, 0x20, 1, 0, 0, 0x40)
    struct.pack_into("<Q", d, 0x40, 0x48)
    d[0x48:0x4C] = b"EVFL"
    struct.pack_into("<I", d, 0x4C, 0x300 - 0x48)
    struct.pack_into("<H", d, 0x48 + 0x16, len(kinds))
    struct.pack_into("<Q", d, 0x48 + 0x30, 0x100)
    pointers, values = [0x28, 0x40, 0x78], 0x100 + events.EVENT * len(kinds)
    for i in range(len(kinds)):
        struct.pack_into("<Q", d, 0x100 + events.EVENT * i, values + 32 * i)
        pointers.append(0x100 + events.EVENT * i)
    for i, k in enumerate(kinds):
        struct.pack_into("<i", d, values + 32 * i + 16, k)
    sets = values + 32 * len(kinds)
    names = sets + 8 + 8 * len(kinds)
    struct.pack_into("<Q", d, sets, names)
    pointers.append(sets)
    d[names:names + 4] = b"DIC "
    struct.pack_into("<I", d, names + 4, len(kinds))
    label = names + 0x20 + 16 * len(kinds)
    for i in range(len(kinds)):
        struct.pack_into("<Q", d, sets + 8 + 8 * i, values + 32 * i)
        struct.pack_into("<Q", d, names + 0x20 + 16 * i, label)
        pointers += [sets + 8 + 8 * i, names + 0x20 + 16 * i]
    word = b"ExceptionalBindType"
    d[label:label + 2 + len(word)] = struct.pack("<H", len(word)) + word
    d[0x300:0x302 + len(name)] = struct.pack("<H", len(name)) + name
    table = 0x340
    del d[table:]
    end = events.pointer_table(table, table, pointers)
    struct.pack_into("<II", d, 0x18, table, table + len(end))
    return bytes(d + end)


class Events(unittest.TestCase):
    def test_version(self):
        old = flow([0, 3, 4, 7])
        new = events.to_switch2(old)
        self.assertEqual((new[9], len(events.places(new, events.u32(new, 0x18)))), (4, len(events.places(old, events.u32(old, 0x18)))))
        self.assertEqual(events.u32(new, 0x1C), len(new))
        kinds = [struct.unpack_from("<i", new, events.u64(new, 0x100 + (events.EVENT + events.MORE) * i) + 16)[0] for i in range(4)]
        self.assertEqual(kinds, [0, 3, 5, 8])   # (one more kind stands before the fifth)
        self.assertEqual(events.to_switch2(new), new)
        with self.assertRaises(FormatError):
            events.to_switch2(old[:9] + b"\x09" + old[10:])

    def test_strange(self):
        ref = merge.Reference()
        events.reference(ref, {b"Event_Walk", b"Event_Fly"}, {b"Event_Fly"})
        self.assertEqual(events.strange(ref, flow([0])), "Event_Walk")
        self.assertIsNone(events.strange(ref, flow([0], b"Event_Fly")))

    def test_damage(self):
        good, rnd = flow([1, 5]), random.Random(3)
        for _ in range(400):
            bad = bytearray(good[:rnd.randrange(12, len(good) + 1)])
            for _ in range(3):
                bad[rnd.randrange(12, max(13, len(bad))) % len(bad)] = rnd.randrange(256)
            try:
                events.to_switch2(bytes(bad))
            except FormatError:
                pass


if __name__ == "__main__":
    unittest.main()
