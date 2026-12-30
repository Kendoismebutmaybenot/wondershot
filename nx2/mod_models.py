"""Switch 1 models and animations (BFRES 0.10) for the Switch 2 Edition (2.3.10), for nx2/mod_convert.py.

The records of both versions are the same, but the Switch 2 Edition's materials have other shader options and parameters, its shaders
exist only for those, and its textures are in another byte order. So a file is put together from two: the mod's, and the Switch 2
Edition's of the same name.

    only textures changed      the Switch 2 file with the mod's textures
    the model changed          the mod's file (skeleton, shapes, vertices, textures) with the Switch 2 file's materials, and in them the
                               textures, samplers and values the mod changed
    animations                 the Switch 2 file's, but those the mod changed

The part that comes from the second file is put behind the first one with its pointers moved, and the relocation table that names
every pointer is written anew. What the mod changed is known from the hashes reference() makes of the clean Switch 1 file.
"""

import struct

from mod_formats import FormatError, checked
from mod_merge import ABSENT, digest
import mod_textures

SWITCH1, SWITCH2 = b"\0\0\x0a\0", b"\x02\x03\x0a\0"
MODEL, MATERIAL, BONE = 0x78, 0xB0, 0x58
# kind: (place of the table, of its names, of its count, bytes a record)
ANIMATIONS = {"FSKA": (0x58, 0x60, 0xE2, 0x50), "FMAA": (0x68, 0x70, 0xE4, 0x70), "FBVS": (0x78, 0x80, 0xE6, 0x60)}


def u16(d, at):
    return struct.unpack_from("<H", d, at)[0]


def u32(d, at):
    return struct.unpack_from("<I", d, at)[0]


def u64(d, at):
    return struct.unpack_from("<Q", d, at)[0]


def put(d, at, v):
    struct.pack_into("<Q", d, at, v)


class Bfres:
    """A BFRES file read with its relocation table"""

    def __init__(self, data):
        if data[4:8] != b"    " or data[12:14] != b"\xff\xfe" or len(data) < 0x100:
            raise FormatError("not a model file")
        self.d, self.version = data, bytes(data[8:12])
        self.end = u32(data, 0x18)
        if data[self.end:self.end + 4] != b"_RLT":
            raise FormatError("a model file without its pointer table")
        n = u32(data, self.end + 8)
        if not 0 < n <= 16:
            raise FormatError("damaged model file")
        self.sections, entries = [], self.end + 16 + 24 * n
        self.pointers = {}   # place of a pointer: the section it points into
        for s in range(n):
            _, at, size, first, count = struct.unpack_from("<QIIII", data, self.end + 16 + 24 * s)
            self.sections.append((at, size))
            for i in range(first, first + count):
                at, repeat, run, skip = struct.unpack_from("<IHBB", data, entries + 8 * i)
                for r in range(repeat):
                    for k in range(run):
                        p = at + 8 * (r * (run + skip) + k)
                        if p + 8 > self.end:
                            raise FormatError("damaged model file")
                        self.pointers[p] = s
        self.head = self.sections[0][1]   # (everything but vertices and textures: where all pointers are)
        self.starts = None

    def text(self, at):
        return self.d[at + 2:at + 2 + u16(self.d, at)].decode("utf-8", "replace") if at else None

    def names(self, at):
        """The names of a dictionary, in order"""
        return [self.text(u64(self.d, at + 0x20 + 16 * i)) for i in range(u32(self.d, at + 4))] if at else []

    def external(self):
        """[(name, place of its entry, start, size)] of the files in it"""
        table, names = u64(self.d, 0xB8), self.names(u64(self.d, 0xC0))
        out = [(n, table + 16 * i, *struct.unpack_from("<QQ", self.d, table + 16 * i)) for i, n in enumerate(names)]
        if any(a + s > len(self.d) for _, _, a, s in out):
            raise FormatError("damaged model file")
        return out

    def textures(self):
        """(place of the entry, start, size) of the BNTX"""
        return next(((e, a, s) for n, e, a, s in self.external() if self.d[a:a + 4] == b"BNTX"), None)

    def models(self):
        table = u64(self.d, 0x28)
        out = {n: table + MODEL * i for i, n in enumerate(self.names(u64(self.d, 0x30)))}
        if any(self.d[at:at + 4] != b"FMDL" for at in out.values()):
            raise FormatError("damaged model file")
        return out

    def bones(self, model):
        """{bone: (its parent's name, scale, turn and place)}"""
        d, out, names = self.d, {}, []
        at = u64(d, model + 0x18)
        count, first = struct.unpack_from("<H", d, at + 0x38)[0], u64(d, at + 0x10)
        for i in range(count):
            p = first + 0x58 * i
            names.append(self.text(u64(d, p)))
            parent, = struct.unpack_from("<h", d, p + 0x22)
            out[names[-1]] = names[parent] if 0 <= parent < i else "", struct.unpack_from("<10f", d, p + 0x30)
        return out

    def materials(self, model):
        table = u64(self.d, model + 0x38)
        out = {n: table + MATERIAL * i for i, n in enumerate(self.names(u64(self.d, model + 0x40)))}
        if any(self.d[at:at + 4] != b"FMAT" for at in out.values()):
            raise FormatError("damaged model file")
        return out

    def animations(self, kind):
        table, names, _, size = ANIMATIONS[kind]
        out = {n: u64(self.d, table) + size * i for i, n in enumerate(self.names(u64(self.d, names)))}
        if any(self.d[at:at + 4] != kind.encode() for at in out.values()):
            raise FormatError("damaged model file")
        return out

    # ---- hashes that do not depend on where things are in the file

    def content(self, at, size, memo, skip=()):
        """The hash of the record at a place and of everything it points to"""
        if self.starts is None:
            self.starts = sorted({u64(self.d, p) for p, s in self.pointers.items() if s == 0} | {self.head})
            self.next = dict(zip(self.starts, self.starts[1:], strict=False))
            self.by_place = sorted(self.pointers)
        from bisect import bisect_left
        key = at, size
        if key in memo:
            return memo[key]
        memo[key] = b"loop"
        end = at + size if size else self.next.get(at, at)
        raw, parts = bytearray(self.d[at:end]), []
        for i in range(bisect_left(self.by_place, at), len(self.by_place)):
            p = self.by_place[i]
            if p >= end:
                break
            to = u64(self.d, p)
            raw[p - at:p - at + 8] = bytes(8)
            if to and self.pointers[p] == 0 and p - at not in skip:
                parts.append(self.content(to, 0, memo))
        memo[key] = digest(bytes(raw).rstrip(b"\0") + b"".join(parts), 8)
        return memo[key]

    def model_hash(self):
        """Of the skeletons, shapes and vertices of all models (not their materials)"""
        memo, out = {}, []
        for name, at in self.models().items():
            out.append(name.encode() + self.content(at, MODEL, memo, (0x38, 0x40, 0x48, 0x60)))
        out += [bytes(self.d[a:a + s]) for a, s in self.sections[1:3]]
        return digest(b"".join(out))


class Material:
    """A material's values by name"""

    def __init__(self, f, at):
        self.f, self.at, d = f, at, f.d
        self.info = u64(d, at + 0x10)
        shared = self.shared = u64(d, self.info)
        self.shader = f.text(u64(d, shared)), f.text(u64(d, shared + 8))
        self.samplers = f.names(u64(d, at + 0x38))
        n = d[at + 0xA3]
        if len(self.samplers) != d[at + 0xA2]:
            raise FormatError("damaged material")
        self.texture_names = u64(d, at + 0x20)
        self.textures = [f.text(u64(d, self.texture_names + 8 * i)) for i in range(n)]
        self.states = u64(d, at + 0x30)
        renders, params, _ = struct.unpack_from("<HHH", d, shared + 0x48)
        size = u16(d, shared + 0x4C)
        definitions, data, counts, places = u64(d, shared + 0x10), *struct.unpack_from("<QQQ", d, at + 0x40)
        self.renders = {}
        for i in range(renders):
            name, what = f.text(u64(d, definitions + 16 * i)), d[definitions + 16 * i + 8]
            count, place = u16(d, counts + 2 * i), data + u16(d, places + 2 * i)
            self.renders[name] = (what, count, place)
        definitions, self.data = u64(d, shared + 0x20), u64(d, at + 0x58)
        found = sorted((u16(d, definitions + 24 * i + 0x10), u16(d, definitions + 24 * i + 0x12), u64(d, definitions + 24 * i + 8))
                       for i in range(params))
        ends = [*(p[0] for p in found[1:]), size]
        self.params = {f.text(n): (kind, self.data + at, end - at) for (at, kind, n), end in zip(found, ends, strict=True)}

    def options(self):
        d, info = self.f.d, self.info
        names, flags = self.f.names(u64(d, self.shared + 0x40)), u16(d, info + 0x46)
        words, strings = u64(d, info + 0x28), u64(d, info + 0x30)
        return {n: bool(d[words + i // 8] >> i % 8 & 1) if i < flags else self.f.text(u64(d, strings + 8 * (i - flags)))
                for i, n in enumerate(names)}

    def values(self):
        """{what: bytes} that can be compared between files"""
        d, out = self.f.d, {}
        for n, (kind, at, size) in self.params.items():
            out["p/" + n] = struct.pack("<H", kind) + d[at:at + size]
        for n, (what, count, at) in self.renders.items():
            out["r/" + n] = bytes([what]) + (b"\0".join((self.f.text(u64(d, at + 8 * i)) or "").encode() for i in range(count))
                                             if what == 2 else bytes(d[at:at + 4 * count]))
        for i, n in enumerate(self.samplers):
            out["s/" + n] = bytes(d[self.states + 0x20 * i:self.states + 0x20 * i + 0x20])
            out["t/" + n] = (self.textures[i] or "").encode() if i < len(self.textures) else b""
        for n, v in self.options().items():
            out["o/" + n] = repr(v).encode()
        return out


@checked
def reference(ref, old, new, where):
    """The places where the clean Switch 1 file's parts differ from the Switch 2's"""
    a, b = Bfres(old), Bfres(new)
    ref.add(where + "%model", a.model_hash())
    x, y = a.textures(), b.textures()
    if x:
        mine = mod_textures.fingerprints(mod_textures.to_switch2(old[x[1]:x[1] + x[2]]))
        theirs = mod_textures.fingerprints(new[y[1]:y[1] + y[2]]) if y else {}
        for n, h in mine.items():
            if theirs.get(n) != h:
                ref.add(f"{where}%t/{n}", h)
    for kind in ANIMATIONS:
        ma, mb, mine, theirs = {}, {}, a.animations(kind), b.animations(kind)
        size = ANIMATIONS[kind][3]
        for n in {**theirs, **mine}:
            h = digest(a.content(mine[n], size, ma)) if n in mine else ABSENT
            if n not in theirs or h != digest(b.content(theirs[n], size, mb)):
                ref.add(f"{where}%{kind}/{n}", h)
    models = b.models()
    for name, at in a.models().items():
        other = b.materials(models[name]) if name in models else {}
        for n, m in a.materials(at).items():
            mine = Material(a, m).values()
            theirs = Material(b, other[n]).values() if n in other else {}
            for k in {**theirs, **mine}:
                if mine.get(k) != theirs.get(k):
                    ref.add(f"{where}%m/{name}/{n}/{k}", digest(mine[k]) if k in mine else ABSENT)


class Builder:
    """A file made of base with the head of another behind it"""

    def __init__(self, base):
        self.base, self.d = base, bytearray(base.d[:base.end])
        self.pointers, self.sections = dict(base.pointers), list(base.sections)

    def align(self, n):
        self.d += bytes(-len(self.d) % n)

    def graft(self, other):
        """Append another file's head. Where it begins"""
        self.align(0x1000)
        at = len(self.d)
        self.d += other.d[:other.head]
        for p, s in other.pointers.items():
            if p + 8 > other.head:
                continue
            to = u64(other.d, p)
            if s or to >= other.head:   # (into its vertices or textures, which stay behind)
                put(self.d, at + p, 0)
            else:
                put(self.d, at + p, to + at if to else 0)
                self.pointers[at + p] = 0
        return at

    def copy(self, to, size, other, at, shift):
        """A record of another file, whose head was grafted at shift (0: of the base itself), over one of this"""
        self.d[to:to + size] = other.d[at:at + size]
        for p in range(to, to + size, 8):
            self.pointers.pop(p, None)
            s = other.pointers.get(at + p - to)
            if s is None:
                continue
            v = u64(other.d, at + p - to)
            if s and shift:
                put(self.d, p, 0)
                continue
            put(self.d, p, v + shift if v else 0)
            self.pointers[p] = s

    def replace_textures(self, bntx):
        """The BNTX, which is the last thing of the base"""
        entry, at, size = self.base.textures()
        s = next(i for i, (a, n) in enumerate(self.sections) if a <= at < a + n)
        if len(bntx) <= size:
            self.d[at:at + size] = bntx.ljust(size, b"\0")
            return
        if at + size + 0x1000 < len(self.d):
            raise FormatError("unknown model file layout")
        del self.d[at:]
        self.d += bntx
        struct.pack_into("<Q", self.d, entry + 8, len(bntx))
        self.sections[s] = self.sections[s][0], at + len(bntx) - self.sections[s][0]

    def finish(self):
        self.align(0x1000)
        d, at = self.d, len(self.d)
        d += mod_textures.pointer_table(at, self.sections, self.pointers)
        d[:4], d[8:12] = b"FRES", SWITCH2
        struct.pack_into("<II", d, 0x18, at, len(d))
        return bytes(d)


def changed(ref, where, mine, theirs):
    """Whether a value (its hash) is the mod's own: neither the Switch 2's nor the clean Switch 1's"""
    return mine != theirs and mine not in (ref.at(where) or ())


# Of all the game's models, the one whose materials are most like those of the objects mods add
STAND_INS = ("ObjectBlockTsuruSea",)


def origins(mod):
    """The names a new Switch 1 model may have had in the game: its file's own, then its models'. Then what serves for any"""
    m = Bfres(mod)
    if m.version != SWITCH1 or not m.models():
        return []
    names = m.text(u64(m.d, 0x20)), *m.models(), *("Object" + n for n in m.models()), *STAND_INS
    return list(dict.fromkeys(n for n in names if n and "/" not in n))


@checked
def convert(mod, new, where, ref):
    """(the file for the Switch 2 Edition, notes for the player, whether only its look changed). mod itself when it already is one, new
    when nothing changed"""
    m = Bfres(mod)
    if m.version == SWITCH2:
        return mod, [], new is not None and only_looks(mod, new)
    if m.version != SWITCH1:
        raise FormatError("a model of an unknown version")
    notes = []
    if new is None:
        if m.models():
            raise FormatError("a new model: the Switch 2 Edition has no materials to take for it")
        b = Builder(m)
        if m.textures():
            b.replace_textures(mod_textures.to_switch2(mod[m.textures()[1]:sum(m.textures()[1:])]))
        return b.finish(), notes, not any(m.animations(k) for k in ANIMATIONS)
    n = Bfres(new)
    theirs, mine, bntx, own = n.textures(), m.textures(), None, 0
    if theirs:
        bntx = new[theirs[1]:theirs[1] + theirs[2]]
        if mine:
            bntx, own, _ = mod_textures.merge(mod_textures.to_switch2(mod[mine[1]:mine[1] + mine[2]]), bntx, where, ref)
    elif mine:
        raise FormatError("textures in a file that has none in the Switch 2 Edition")
    model = bool(m.models()) and m.model_hash() not in (ref.at(where + "%model") or ())
    materials = material_changes(m, n, where, ref)
    animations = {}
    for kind in ANIMATIONS:
        a, b, ma, mb = m.animations(kind), n.animations(kind), {}, {}
        size = ANIMATIONS[kind][3]
        for name, at in a.items():
            other = digest(n.content(b[name], size, mb)) if name in b else None
            if changed(ref, f"{where}%{kind}/{name}", digest(m.content(at, size, ma)), other):
                if name in b:
                    animations[kind, name] = at
                else:
                    notes.append(f"the added animation {name} is left out")
    if not (model or materials or own or animations):
        return new, notes, True
    if (model or materials) and m.models():
        out = with_model(m, n, bntx, materials, animations, where, notes)
    else:
        b = Builder(n)
        if own:
            b.replace_textures(bntx)
        if animations:
            shift = b.graft(m)
            for (kind, name), at in animations.items():
                b.copy(n.animations(kind)[name], ANIMATIONS[kind][3], m, at, shift)
        out = b.finish()
    return out, notes, only_looks(out, new)


# Where an animation says how many frames it has. Movement (FSKA) is compared whole
FRAMES = {"FMAA": 0x58, "FBVS": 0x50}


def only_looks(mod, new):
    """Whether a Switch 2 model file moves like the game's: the same bones and movements. Shapes, textures, materials, their
    animations and which parts show (FBVS) are looks, as long as no animation lasts longer or shorter"""
    m, n = Bfres(mod), Bfres(new)
    if any(u64(f.d, p) > len(f.d) for f in (m, n) for p, s in f.pointers.items() if s == 0) or not same_bones(m, n):
        return False
    for kind, (_, _, _, size) in ANIMATIONS.items():
        a, b, ma, mb = m.animations(kind), n.animations(kind), {}, {}
        if a.keys() != b.keys():
            return False
        for name, at in a.items():
            if kind in FRAMES:
                if u32(m.d, at + FRAMES[kind]) != u32(n.d, b[name] + FRAMES[kind]):
                    return False
            elif digest(m.content(at, size, ma)) != digest(n.content(b[name], size, mb)):
                return False
    return True


def same_bones(m, n):
    """Whether the mod's models have the game's bones in their places: then they only look different"""
    for name, at in m.models().items():
        if name not in n.models():
            return False
        mine, theirs = m.bones(at), n.bones(n.models()[name])
        for bone, (parent, place) in mine.items():
            other = theirs.get(bone)
            if other is None or other[0] != parent or any(abs(a - b) > 0.002 for a, b in zip(place, other[1], strict=True)):
                return False
    return True


def material_changes(m, n, where, ref):
    """{(model, material): {what: value}} the mod changed. Materials the Switch 2 file does not have are None"""
    out, models = {}, n.models()
    for name, at in m.models().items():
        other = n.materials(models[name]) if name in models else {}
        for mat, place in m.materials(at).items():
            if mat not in other:
                out[name, mat] = None
                continue
            mine, theirs = Material(m, place).values(), Material(n, other[mat]).values()
            found = {k: v for k, v in mine.items() if v != theirs.get(k) and changed(ref, f"{where}%m/{name}/{mat}/{k}", digest(v), None)}
            if found:
                out[name, mat] = found
    return out


def with_model(m, n, bntx, materials, animations, where, notes):
    """The mod's file with the Switch 2 file's materials and animations"""
    b = Builder(m)
    if bntx is not None and m.textures():
        b.replace_textures(bntx)
    elif bntx is not None:
        raise FormatError("a model without its textures")
    shift = b.graft(n)
    models, used = n.models(), set()
    texture_names = {t.name for t in mod_textures.textures(bntx)} if bntx is not None else set()
    fallback = [(name, mat, at) for name, model in models.items() for mat, at in n.materials(model).items()]
    for name, at in m.models().items():
        other = n.materials(models[name]) if name in models else {}
        taken = {}
        for mat, place in m.materials(at).items():
            mine = Material(m, place)
            if mat in other:
                source = other[mat]
            else:
                source = closest(mine, n, fallback)
                notes.append(f"the added material {mat} looks like {n.text(u64(n.d, source + 8))}")
            home = shift
            if source in used:
                home = b.graft(n)   # (a material's working memory is its own: a second user gets a copy)
            used.add(source)
            taken[mat] = apply(b, mine, Material(n, source), home, materials.get((name, mat), {}), texture_names, notes, mat)
        source = models.get(name) or next(iter(models.values()))
        b.d[at + 0x48:at + 0x50] = bytes(8)
        b.pointers.pop(at + 0x48, None)
        table = u64(n.d, source + 0x48)
        if table:   # (the shared shader descriptions of its materials)
            put(b.d, at + 0x48, table + shift)
            b.pointers[at + 0x48] = 0
        b.d[at + 0x6E:at + 0x70] = n.d[source + 0x6E:source + 0x70]
    for kind, (table, names, count, size) in ANIMATIONS.items():
        for name, at in n.animations(kind).items():
            if (kind, name) in animations:
                b.copy(at + shift, size, m, animations[kind, name], 0)
        for p in (table, names):
            v = u64(n.d, p)
            put(b.d, p, v + shift if v else 0)
            if v:
                b.pointers[p] = 0
        b.d[count:count + 2] = n.d[count:count + 2]
    return b.finish()


def closest(mine, n, materials):
    """The Switch 2 material whose shader options are most like those of a material it does not have. One that needs more textures
    than the mod's has (it then keeps its own for them) only where there is no other"""
    options, best = mine.options(), None
    for _, _, at in materials:
        o = Material(n, at)
        if o.shader != mine.shader:
            continue
        theirs, more = o.options(), len(set(o.samplers) - set(mine.samplers))
        score = -more, sum(options.get(k) == v for k, v in theirs.items()) + 8 * len(o.samplers)
        if best is None or score > best[0]:
            best = score, at
    if best is None:
        raise FormatError(f"the Switch 2 Edition has no material like {mine.f.text(u64(mine.f.d, mine.at + 8))}")
    return best[1]


def apply(b, mine, theirs, shift, changes, texture_names, notes, name):
    """Write the Switch 2 material over the mod's record, with the mod's textures and changed values"""
    f, g = mine.f, theirs.f
    b.copy(mine.at, MATERIAL, g, theirs.at, shift)
    put(b.d, mine.at + 8, u64(f.d, mine.at + 8))
    b.d[mine.at + 0xA0:mine.at + 0xA2] = f.d[mine.at + 0xA0:mine.at + 0xA2]
    order = {s: i for i, s in enumerate(mine.samplers)}
    for i, s in enumerate(theirs.samplers):
        if s in order and order[s] < len(mine.textures):
            put(b.d, shift + theirs.texture_names + 8 * i, u64(f.d, mine.texture_names + 8 * order[s]))
        elif texture_names and theirs.textures[i] not in texture_names:
            raise FormatError(f"the material {name} needs the texture {theirs.textures[i]}")
    values, lost = theirs.values(), []
    for k, v in (mine.values() if changes is None else changes).items():
        if values.get(k) == v or k[0] == "t":
            continue
        what, key = k.split("/", 1)
        if what == "p" and key in theirs.params:
            kind, at, size = theirs.params[key]
            if v[:2] == struct.pack("<H", kind) and len(v) - 2 == size:
                b.d[shift + at:shift + at + size] = v[2:]
                continue
        elif what == "s" and key in theirs.samplers:
            at = shift + theirs.states + 0x20 * theirs.samplers.index(key)
            b.d[at:at + 0x20] = v
            continue
        elif what == "r" and key in theirs.renders and theirs.renders[key][:2] == mine.renders[key][:2]:
            kind, count, at = theirs.renders[key]
            source = mine.renders[key][2]
            if kind == 2:
                for i in range(count):
                    put(b.d, shift + at + 8 * i, u64(f.d, source + 8 * i))
            else:
                b.d[shift + at:shift + at + 4 * count] = f.d[source:source + 4 * count]
            continue
        lost.append(key)
    if lost and changes is not None:
        notes.append(f"material {name}: {', '.join(lost[:3])}{' and more' if len(lost) > 3 else ''} kept as in the Switch 2 Edition")
