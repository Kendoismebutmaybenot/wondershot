"""Makes a mod for the Switch 1 game fit the Switch 2 Edition (the mod manager's converter, nx2/mod_store.py calls convert()).

Nothing is applied blindly: each file is compared with the clean Switch 1 file (through the hashes in REFERENCE, no game data) and
with the player's own Switch 2 Edition, and only what the mod changed is carried over into the Switch 2 file. What cannot be carried
over is said, and the mod is then "partial" (installed switched off), or "failed" when nothing is left of it.

    romfs/<file>                 what is done
    textures (.bntx)             the same texels in the Switch 2's byte order (mod_textures.py)
    models (.bfres)              their textures, and models as nx2/mod_models.py can; a new one is made out of a model of the game's
    data (.byml, .bgyml), texts  the mod's changes merged into the new file (mod_merge.py)
    sound banks (.bars)          the sounds the mod changed, put into the new bank; single sounds (.bwav) are the same in both games
    AI, events (.ainb, .bfevfl)  the new version of the format (mod_graphs.py, mod_events.py), unless they need a step that is gone
    terrain (.bphsc)             another physics format: an empty one, and the game builds the ground out of the course
    archives (.sarc, .pack, .blarc) every file in them on its own
    *.Nin_NX_NVN.*, Product.1xx  under the name the Switch 2 Edition opens
    size tables                  made anew with what the converted files need (Sizes); host/mods.c merges those of all mods
    exefs, cheats                Switch 1 code never fits the Switch 2 program and is refused; patches made for it are kept
"""

import os
from pathlib import Path
import re
import shutil
import struct
import zlib

import game_names
import mod_formats as formats
from mod_formats import FormatError, Hashed, U32
import mod_merge
from mod_merge import GONE, Reference, digest
import mod_textures

REFERENCE = Path(__file__).resolve().parent.parent/"assets"/"wonder_mods"/"switch1_reference.wmref"
SWITCH2_BUILD = "ec47e6f8"
VERSION, PLATFORM = re.compile(r"\.Product\.1[012]\d(?=\.)"), re.compile(r"\.Nin_(NX_NVN|Ounce_NVN2)(?=\.)")
NUMBERED = re.compile(r"\.Product\.\d{3}(?=\.)")
SIZE_TABLE = re.compile(r"(^|/)System/Resource/ResourceSizeTable\.", re.I)
# Graphs and banks whose format changed between the consoles: the new game's own stay unless the mod changed them
PROGRAMS = {".ainb": "AI", ".asb": "animation graph", ".baev": "animation events", ".belnk": "effect links", ".bslnk": "sound links"}
# Files that change only how the game looks, by their first folder, as in host/mods.c (only_looks) ...
LOOKS = ("UI/", "Mals/", "Voice/", "Font/")
# ... and those that do when nothing but textures, materials and effects changed: named in this file of the converted mod
MAYBE_LOOKS, LOOKS_LIST = ("Layout/", "Model/", "Effect/", "Env/"), "wondershot_cosmetic.txt"
# The numbers the Switch 2 Edition's own files have (110, and 121 with add-on 1.2.1). The Switch 1 game's: 100, 101 and 120
SWITCH2_NUMBER = re.compile(r"\.Product\.(11\d|121)(?=\.)")
# What the game's size table gives a file over its own size, at most (measured over the whole table), for files it does not list
OVERHEAD = {"pack": 344, "byml": 264, "bwav": 264, "bars": 642, "bntx": 8272, "genvb": 8280, "bfevfl": 288, "bphsh": 368, "baev": 288,
            "ainb": 489, "blarc": 20860, "sarc": 4184, "bphsc": 4736, "bgyml": 69600}


SAVES = "changes what a save file keeps, which would no longer fit the Switch 2 Edition's saves"


class Unsupported(Exception):
    """A change that cannot be carried over, with the reason for the player"""


# What reading a file can end in that is not what it claims to be
DAMAGED = (Unsupported, FormatError, KeyError, TypeError, AttributeError, IndexError, ValueError, ArithmeticError, RecursionError, struct.error)


def reason(e):
    return str(e) if isinstance(e, (Unsupported, FormatError)) else f"unusual content that cannot be read ({type(e).__name__})"


def place(path):
    """A file's name without its console, game version and .zs: what a reference and both games' files are matched by"""
    path = PLATFORM.sub("", VERSION.sub(".Product", path))
    return path[:-3] if path.endswith(".zs") else path


class Game:
    """The player's Switch 2 Edition, extracted or read from the .nup"""

    def __init__(self, install):
        install = Path(install)
        self.index, self.folder, names = None, None, []
        index = install/"wondershot_romfs.idx"
        if index.is_file():
            from nup import IndexedRomfs
            self.index = IndexedRomfs(str(index))
            names = list(self.index.entries)
        else:
            self.folder = install/"romfs" if (install/"romfs").is_dir() else None
            if self.folder is None:
                raise Unsupported("The installed game's files were not found.")
            for top, _, files in os.walk(self.folder):
                rel = os.path.relpath(top, self.folder).replace(os.sep, "/")
                names += [f if rel == "." else f"{rel}/{f}" for f in files]
        self.places, self.lower, self.kept = {}, {}, {}
        for n in names:
            self.lower[n.lower()] = n
            self.places.setdefault(place(n).lower(), []).append(n)
        opens = game_names.Names(self.read)
        self.sizes = opens.sizes
        self.opens = {place(n).lower(): n for n in opens.opens.values() if n.lower() in self.lower}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.index:
            self.index.close()

    def target(self, path):
        """The file the Switch 2 Edition opens in this one's place, or None"""
        names, opened = self.places.get(place(path).lower(), ()), self.opens.get(place(path).lower())
        if opened:   # (the game's own word for it: several numbers can be there)
            return self.lower[opened.lower()]

        def order(n):
            return ".Nin_NX_NVN." in n, ".Product.110." not in n and ".Product." in n, n
        return min(names, key=order) if names else None

    def takes(self, path):
        """Whether the game has files of this kind in this folder: a mod may add one, but nothing the game knows nothing of"""
        if not self.kept:
            self.kept.update((self.sort(n), True) for n in self.lower)
        return self.sort(path.lower()) in self.kept

    @staticmethod
    def sort(path):
        folder, _, name = place(path).rpartition("/")
        return folder, name.rpartition(".")[2]

    def read(self, name):
        if self.index:
            return self.index.read(name)
        return (self.folder/name).read_bytes()

    def unpacked(self, name):
        return formats.unpack(self.read(name))


def kind(data):
    head = bytes(data[:8])
    for magic, name in ((b"SARC", "sarc"), (b"YB", "byml"), (b"BY", "byml-be"), (b"MsgStdBn", "msbt"), (b"BNTX", "bntx"), (b"FRES", "bfres"),
                        (b"BARS", "bars"), (b"BWAV", "sound"), (b"Phive\0", "phive"), (b"FLYT", "layout"), (b"FLAN", "layout"),
                        (b"AIB ", "graph"), (b"ASB ", "graph")):
        if head.startswith(magic):
            return name
    return "bfres" if bytes(data[4:14]) == b"    \0\0\x0a\0\xff\xfe" else None   # (the game does not mind the first bytes: some mods lack them)


def console(name, data):
    """The console a file was made for, "s1" or "s2", None when nothing in it says so. Its content counts more than its name"""
    what = kind(data)
    if what == "bntx":
        return mod_textures.platform(data)
    if what == "bfres":
        return "s2" if data[8:12] == b"\x02\x03\x0a\0" else "s1"
    if what == "phive" and data[6:7] == b"\2":
        return "s2" if data[7:8] == b"\2" else "s1"
    if what == "sarc":
        found = {console(n, d) for n, d in formats.sarc_read(data).items()}
        if found - {None}:
            return "s1" if "s1" in found else "s2"
    return "s1" if ".Nin_NX_NVN." in name or ".Product.10" in name else "s2" if ".Nin_Ounce_NVN2." in name or SWITCH2_NUMBER.search(name) else None


class Sizes:
    """The rows of the game's resource size table that a mod's files need. A row too small and the game does not load the file"""

    def __init__(self, game):
        self.rows, self.out = {}, {}
        try:
            data = formats.unpack(game.read(game.sizes))
        except (OSError, KeyError, FormatError):
            return
        self.rows = self.rows_of(data)

    @staticmethod
    def rows_of(data):
        if data[:6] != b"RESTBL":
            return {}
        n, = struct.unpack_from("<I", data, 14)
        return dict(struct.iter_unpack("<II", data[22:22 + 8 * n]))

    def note(self, name, body, old):
        """A file the mod changes or adds (old None), by the name the table has it under"""
        now, key = -len(body) // 32 * -32, zlib.crc32(name.encode())
        row, ext = self.rows.get(key), name.rpartition(".")[2]
        if row is None and (old is not None or ext not in OVERHEAD and ext != "bfres"):
            return   # (the game measures it itself)
        row = row or 0
        if old is not None:
            row += max(0, now + len(old) // -32 * 32)
        if ext == "bfres" and len(body) != len(old or b""):
            row = max(row, now * 3 // 2 + 12192, now + 29024)
        row = max(row, now + OVERHEAD.get(ext, 0) if old is None else 0)
        if row > self.rows.get(key, 0):
            self.out[key] = max(row, self.out.get(key, 0))

    @staticmethod
    def table(rows):
        rows = sorted(rows.items())
        return b"RESTBL" + struct.pack("<IIII", 1, 160, len(rows), 0) + b"".join(struct.pack("<II", *r) for r in rows)


class Converter:
    def __init__(self, game, reference):
        self.game, self.ref, self.sizes = game, reference, Sizes(game)
        self.notes, self.s1, self.s2, self.old = [], 0, 0, False
        self.looks = True   # (nothing but the look changed in the file at hand)

    # ---- one file

    def file(self, mod, new, where):
        """(content, what was done: "same" | "copied" | "converted" | "merged") of a mod's unpacked file. new: the game's, or None"""
        if mod == new:
            return new, "same"
        old, what = self.ref.at(where), kind(mod)
        if old is not None and digest(mod) in old:
            self.s1 += 1
            return new, "same"
        if what == "phive" and no_shapes(mod) and mod[6:8] == b"\2\0" and new is not None:
            return self.no_terrain(where), "converted"
        if what == "sarc" and (new is None or kind(new) == "sarc"):
            return self.archive(mod, new, where)
        if what == "byml":
            return self.data(mod, new, where)
        if what == "msbt":
            return self.texts(mod, new, where)
        if what == "bntx":
            return self.texture(mod, new, where)
        if what == "bars" and new is not None:
            return self.sounds(mod, new, where)
        if what == "bfres":
            return self.model(mod, new, where)
        ext = os.path.splitext(where)[1]
        self.looks &= where.startswith(("Effect/", "Env/"))
        if what == "sound":
            return mod, "copied"   # (one format in both games)
        if ext in PROGRAMS or what in ("graph", "phive"):
            twin = self.twin(mod, where)
            if twin is not None:
                self.s1 += 1
                return (new, "same") if twin == new else (twin, "converted")
        if mod[:4] == b"AIB " and (new is None or new[:4] == mod[:4]):
            return self.graph(mod, new, where)
        if ext == ".bphsc" and mod[6:8] == b"\2\0":   # (the ground, baked for the Switch 1: the game makes it out of the course too)
            self.notes.append(f"{where}: the ground is built from the course")
            return self.no_terrain(where), "converted"
        if mod[:6] == b"BFEVFL":
            return self.events(mod, new, where)
        if new is None:
            if ext in PROGRAMS or what in ("graph", "phive"):
                raise Unsupported(f"{'physics' if what == 'phive' else PROGRAMS.get(ext, 'AI')} made for the Switch 1 game")
            return mod, "copied"
        if old is None:
            return mod, "copied"   # (both games have the same file here, so the format is the same)
        if what == "layout" and mod[8:12] == new[8:12]:
            self.notes.append(f"{where}: the mod's version replaces the Switch 2 Edition's")
            return mod, "copied"
        if what == "byml-be" and where.startswith("Bake/"):
            self.notes.append(f"{where}: the baked light stays the Switch 2 Edition's")
            return new, "same"
        if what == "byml-be":
            raise Unsupported(SAVES)
        raise Unsupported(f"changed {PROGRAMS.get(ext, ext.lstrip('.') or 'file')} in the Switch 1 format")

    def twin(self, data, where):
        """The Switch 2 Edition's version of a file that is the Switch 1 game's own from another place, as mods that make a new object
        out of one of the game's have it. None when the mod changed it"""
        archive, inside, name = where.rpartition("//")
        ends, key = (os.path.splitext(archive)[1] if inside else os.path.splitext(name)[1]) + ".", digest(data)
        for low, names in self.game.places.items():
            if not (low + ".").endswith(ends):
                continue
            at = place(names[0])
            if key not in (self.ref.at(f"{at}//{name}" if inside else at) or ()):
                continue
            found = self.game.unpacked(self.game.target(at))
            if inside:
                found = next((d for n, d in formats.sarc_read(found).items() if place(n) == name), None)
            if found is not None:
                return found
        return None

    def events(self, mod, new, where):
        import mod_events
        out = mod_events.to_switch2(mod)
        if out == mod:
            return mod, "copied"
        self.s1 += 1
        action = mod_events.strange(self.ref, mod)
        if action:
            if new is None:
                raise Unsupported(f"an event with {action}, which the Switch 2 Edition does not have")
            self.notes.append(f"{where}: the Switch 2 Edition's own event stays, as it no longer has {action}")
            return new, "same"
        if new is not None:
            self.notes.append(f"{where}: the mod's version replaces the Switch 2 Edition's")
        return out, "converted"

    def graph(self, mod, new, where):
        import mod_graphs
        out = mod_graphs.to_switch2(mod)
        if out == mod:
            return mod, "copied"
        self.s1 += 1
        step = mod_graphs.strange(self.ref, mod)
        if step:
            raise Unsupported(f"changed AI with the step {step}, which the Switch 2 Edition no longer has like this")
        if new is not None:
            self.notes.append(f"{where}: the mod's version replaces the Switch 2 Edition's")
        return out, "converted"

    def native(self, mod, new, where):
        """file() for a mod made for the Switch 2 Edition: it is right as it is, once it is known to be whole"""
        if mod == new:
            return new, "same"
        what = kind(mod)
        if what == "sarc":
            have = formats.sarc_read(new) if new is not None and kind(new) == "sarc" else {}
            for name, data in formats.sarc_read(mod).items():
                if data != have.get(name):
                    self.native(data, have.get(name), f"{where}//{place(name)}")
                    self.member(where, name, data, have.get(name))
            return mod, "copied"
        self.looks &= what in ("bntx", "layout") or where.startswith(("Effect/", "Env/")) or what == "bfres" and new is not None and \
            looks_same(mod, new)
        if what == "byml-be" and new is not None:
            raise Unsupported(SAVES)
        if what == "byml":
            formats.byml_read(mod)
        elif what == "msbt":
            formats.msbt_read(mod)
        elif what == "bars":
            formats.bars_read(mod)
        elif what == "bntx":
            mod_textures.fingerprints(mod)
        elif what == "bfres":
            import mod_models
            mod_models.Bfres(mod)
        return mod, "copied"

    def texture(self, mod, new, where):
        if mod_textures.platform(mod) == "s2":
            self.s2 += 1
        else:
            self.s1 += 1
        out = mod_textures.to_switch2(mod)
        if new is None or mod_textures.platform(new) != "s2":
            return (mod, "copied") if out == mod else (out, "converted")
        out, changed, gone = mod_textures.merge(out, new, where, self.ref, keep=False)
        self.gone += gone
        return (out, "converted") if changed else (new, "same")

    def model(self, mod, new, where):
        import mod_models
        if new is None:   # (a new object: made out of one of the game's, which has the materials for this console)
            for name in mod_models.origins(mod):
                source = self.game.target(f"Model/{name}.bfres")
                if source:
                    try:
                        out, notes, _ = mod_models.convert(mod, self.game.unpacked(source), place(source), self.ref)
                    except FormatError:
                        if name == mod_models.STAND_INS[-1]:
                            raise
                        continue
                    self.looks, self.s1 = False, self.s1 + 1
                    self.notes += [f"{where}: {n}" for n in notes]
                    return out, "converted"
        out, notes, looks = mod_models.convert(mod, new, where, self.ref)
        self.looks &= looks
        self.notes += [f"{where}: {n}" for n in notes]
        if out is mod:
            self.s2 += 1
            return mod, "copied"
        self.s1 += 1
        return out, "converted"

    def data(self, mod, new, where):
        self.looks &= where.startswith(("Effect/", "Env/"))
        version, m = formats.byml_read(mod)
        if new is None:
            return mod, "copied"
        version, n = formats.byml_read(new)
        view = VIEWS.get(where)
        if view:
            m, n = view.open(m), view.open(n)
        if not isinstance(m, (dict, list)) or type(m) is not type(n):
            raise Unsupported("data of another shape")
        out, conflicts, changes = mod_merge.merge(self.ref, m, n, where + ":")
        if not changes:
            return new, "same"
        shape = Shape(n)
        out = shape.fit(out, m)
        if view:
            out = view.close(out)
        elif "ActorToRailLinks" in out or "BgUnits" in out or "Actors" in out:
            count_links(out)
        if conflicts:
            self.notes.append(f"{where}: {len(conflicts)} of the mod's {changes} changes replace something the Switch 2 Edition changed too")
        return formats.byml_write(version, out), "merged"

    def texts(self, mod, new, where):
        _, _, m_labels, m_texts = formats.msbt_read(mod)
        if new is None:
            return mod, "copied"
        head, sections, labels, texts = formats.msbt_read(new)
        texts, lost, bad, done = list(texts), 0, 0, set()
        self.looks &= where.startswith("Mals/")
        for label, at in m_labels.items():
            text, old = m_texts[at], self.ref.at(f"{where}#{label}")
            if label not in labels:
                lost += not (old and digest(text) in old)
                continue
            i = labels[label]
            if text == texts[i] or (old and digest(text) in old):
                continue
            try:
                text = formats.msbt_tags(text, new_tags(texts[i]) if self.old else lambda group, kind: kind)
            except FormatError:
                bad += 1   # (broken in the mod itself: the game would read past it)
                continue
            texts[i] = text
            self.replaced += old is not None
            done.add(label)
        if lost:
            self.notes.append(f"{where}: {lost} text{'s' if lost != 1 else ''} the Switch 2 Edition does not have left out")
        if bad:
            self.notes.append(f"{where}: {bad} text{'s' if bad != 1 else ''} with broken control codes in the mod left as the game's")
        return (formats.msbt_write(head, sections, texts), "merged") if done else (new, "same")

    def sounds(self, mod, new, where):
        """A sound bank: both games have the same format, and the Switch 2 Edition's banks hold some sounds more"""
        self.looks = False
        broken = []
        mine, out = formats.bars_read(mod, broken), formats.bars_read(new)
        if broken:
            self.notes.append(f"{where}: {len(broken)} sound{'s' if len(broken) != 1 else ''} broken in the mod left as the game's")
        lost = changed = 0
        for name, sound in mine.items():
            key, old = sound_key(sound), self.ref.at(f"{where}%s/{name:08x}")
            if (old and key in old) or (name in out and sound_key(out[name]) == key):
                continue
            if name not in out and old:
                lost += 1
                continue
            self.replaced += old is not None
            out[name], changed = sound, changed + 1
        if lost:
            self.notes.append(f"{where}: {lost} sound{'s' if lost != 1 else ''} the Switch 2 Edition does not have left out")
        return (formats.bars_write(out), "merged") if changed else (new, "same")

    def archive(self, mod, new, where):
        members = formats.sarc_read(mod)
        if new is None:
            out, how = {}, set()
            for name, data in members.items():
                out[name], h = self.file(data, None, f"{where}//{place(name)}")
                self.member(where, name, out[name], None)
                how.add(h)
            return (formats.sarc_write(out, mod), "converted") if how - {"copied"} else (mod, "copied")
        have = formats.sarc_read(new)
        names = {place(n).lower(): n for n in have}
        out, failed, changed = dict(have), [], 0
        for name, data in members.items():
            inner = f"{where}//{place(name)}"
            target = names.get(place(name).lower())
            old = self.ref.at(inner)
            if target is None and old is not None:
                if digest(data) in old or kind(data) == "byml" and content(data) in old:
                    continue
                if name.endswith(".msbt"):
                    self.notes.append(f"{inner}: the Switch 2 Edition no longer has these texts")
                else:
                    failed.append(f"{name}: the Switch 2 Edition no longer has this file")
                continue
            try:
                body, how = self.file(data, have.get(target), inner)
            except DAMAGED as e:
                failed.append(f"{name}: {reason(e)}")
                continue
            if how != "same" and body != have.get(target):
                out[target or name] = body
                self.member(where, target or name, body, have.get(target))
                changed += 1
        if failed:
            self.failed += [f"{where}//{f}" for f in failed]
            if not changed:
                raise Unsupported(failed[0] if len(failed) == 1 else f"{len(failed)} changed files in it cannot be converted "
                                  f"({failed[0]}, ...)")
        return (formats.sarc_write(out, new), "merged") if changed else (new, "same")

    def no_terrain(self, where):
        """A course's collision file without shapes, as level editors make them: the game then builds the terrain out of the course.
        The Switch 2 Edition has some of its own, the same but for the name in them"""
        self.looks = False
        self.s1 += 1
        source = self.game.target(EMPTY_TERRAIN)
        data = bytearray(formats.unpack(self.game.read(source))) if source else b""
        own, name = EMPTY_TERRAIN.split("/")[-1].split(".")[0].encode() + b"\0", where.split("/")[-1].split(".")[0].encode()
        at = data.rfind(own)
        if at < 0 or not no_shapes(data) or len(name) > 60:
            raise Unsupported("course without collision: the Switch 2 Edition's own file for it was not found")
        data[at:at + 64] = name.ljust(64, b"\0")
        return bytes(data)

    def member(self, where, name, body, old):
        if where.startswith("Pack/"):   # (the size table lists what is in packs too)
            self.sizes.note(name, body, old)

    failed, replaced, gone = (), 0, 0


EMPTY_TERRAIN = "Phive/StaticCompoundBody/Course001_Course.Nin_NX_NVN.bphsc.zs"


def no_shapes(data):
    """Whether a course's collision file (bphsc) has no shapes: its first parts all end where they begin"""
    return len(data) > 0x40 and len(set(struct.unpack_from("<7I", data, 0x10))) == 1


# ---- documents that are not what they look like

class TagTable:
    """RSDB/Tag: which of TagList each path has. A row of bits per path, and for each tag how many paths have it up to every 32nd"""

    @staticmethod
    def open(doc):
        paths, tags = doc["PathList"], doc["TagList"]
        bits, n = int.from_bytes(doc["BitTable"], "little"), len(tags)
        out = {}
        for i in range(len(paths) // 3):
            row = bits >> i * n & (1 << n) - 1
            out["\0".join(paths[3 * i:3 * i + 3])] = {t: True for j, t in enumerate(tags) if row >> j & 1}
        return {"Paths": out, "Tags": {t: True for t in tags}}

    @staticmethod
    def close(view):
        paths = sorted(view["Paths"].items(), key=lambda p: p[0].replace("\0", ""))
        tags = sorted({*view["Tags"], *(t for _, own in paths for t in own)})
        at, n, step = {t: i for i, t in enumerate(tags)}, len(tags), (len(paths) + 31) // 32
        bits, ranks = bytearray((len(paths) * n + 7) // 8), [0] * (step * n)
        for i, (_, own) in enumerate(paths):
            for t in own:
                bit = i * n + at[t]
                bits[bit >> 3] |= 1 << (bit & 7)
                ranks[at[t] * step + i // 32] += 1
        for i in range(len(ranks)):
            if i % step:
                ranks[i] += ranks[i - 1]
        return {"BitTable": bytes(bits), "PathList": [s for p, _ in paths for s in p.split("\0")],
                "RankTable": struct.pack(f"<{len(ranks)}I", *ranks), "TagList": tags}


VIEWS = {"RSDB/Tag.Product.rstbl.byml": TagTable}


def count_links(course):
    """An actor's InLinks: how many links of each name lead to it"""
    found = {}
    for link in course.get("Links") or ():
        names = found.setdefault(link.get("Dst"), {})
        names[link.get("Name")] = names.get(link.get("Name"), 0) + 1
    for actor in course.get("Actors") or ():
        names = found.get(actor.get("Hash"))
        have = actor.get("InLinks")
        if names:
            kind = next((type(v) for v in (have or {}).values()), int)
            actor["InLinks"] = {k: kind(names[k]) for k in sorted(names)}
        elif have is not None:
            del actor["InLinks"]


def new_tags(theirs):
    """How a Switch 1 text's control codes are numbered in the Switch 2 Edition; theirs: its own text for the same label"""
    moved = {3: 59, 5: 56, 14: 15}   # (of group 10, and only in some texts: as in the game's own)
    own = {kind for group, kind in formats.msbt_tag_list(theirs) if group == 10}

    def number(group, kind):
        if group == 5 and kind:
            return kind + 1
        if group == 10 and kind in moved and moved[kind] in own and kind not in own:
            return moved[kind]
        return kind
    return number


class Shape:
    """How the new game writes a document's values, for those that came out of the mod"""

    def __init__(self, doc):
        self.kinds, self.numbered, self.muunt = {}, set(), {}
        self.seen = set()
        self.learn(doc)
        self.numbered = {k for k, v in self.kinds.items() if v == {U32}}

    def learn(self, v):
        if isinstance(v, (dict, list)):
            if id(v) in self.seen:
                return
            self.seen.add(id(v))
            if isinstance(v, dict):
                for k, x in v.items():
                    if not isinstance(x, (dict, list)) and x is not None:
                        self.kinds.setdefault(k, set()).add(type(x))
                    self.learn(x)
                if "MuuntKind" in v:
                    self.muunt[v["MuuntKind"]] = self.muunt.get(v["MuuntKind"], 0) + 1
            else:
                for x in v:
                    self.learn(x)

    def fit(self, v, source):
        """The document with the mod's names written as the numbers the new game uses, and new objects complete"""
        usual = max(self.muunt, key=self.muunt.get) if self.muunt else None

        def walk(v):
            if isinstance(v, dict):
                out = {k: U32(mod_merge.name_number(x)) if isinstance(x, str) and k in self.numbered else walk(x) for k, x in v.items()}
                if usual is not None and "Gyaml" in v and "Hash" in v and "MuuntKind" not in v:
                    out["MuuntKind"] = usual
                return Hashed(out) if isinstance(v, Hashed) else out
            return [walk(x) for x in v] if isinstance(v, list) else v
        return walk(v)


def sound_key(sound):
    about, wave, listed = sound
    return digest(about + wave.rstrip(b"\0") + bytes([listed]))   # (tools pad the end of a sound in other ways)


def content(data):
    """A document by what is in it: mod tools write the same one in other bytes"""
    return digest(formats.byml_write(7, formats.byml_read(data)[1]))


def compare(ref, old, new, where, added=False):
    """Add where two unpacked files of the same place differ; old or new may be None. added: also the texts and textures only new has"""
    if old == new:
        return
    if old is None:
        ref.add(where, mod_merge.ABSENT)
        return
    ref.add(where, mod_merge.digest(old))
    what = kind(old)
    if new is None and what == "byml":
        ref.add(where, content(old))
    if new is None or kind(new) != what:
        return
    if what == "sarc":
        a, b = ({place(n): d for n, d in formats.sarc_read(x).items()} for x in (old, new))
        for name in {**b, **a}:
            compare(ref, a.get(name), b.get(name), f"{where}//{name}", added)
    elif what == "byml":
        a, b = formats.byml_read(old)[1], formats.byml_read(new)[1]
        view = VIEWS.get(where)
        if view:
            a, b = view.open(a), view.open(b)
        mod_merge.differences(ref, a, b, where + ":")
    elif what == "msbt":
        (_, _, la, ta), (_, _, lb, tb) = formats.msbt_read(old), formats.msbt_read(new)
        for label, i in la.items():
            if label not in lb or ta[i] != tb[lb[label]]:
                ref.add(f"{where}#{label}", mod_merge.digest(ta[i]))
        for label in lb if added else ():
            if label not in la:
                ref.add(f"{where}#{label}", mod_merge.ABSENT)
    elif what == "bntx":
        mine, theirs = (mod_textures.fingerprints(mod_textures.to_switch2(x)) for x in (old, new))
        for name, key in mine.items():
            if theirs.get(name) != key:
                ref.add(f"{where}%t/{name}", key)
        for name in theirs if added else ():
            if name not in mine:
                ref.add(f"{where}%t/{name}", mod_merge.ABSENT)
    elif what == "bars":
        a, b = ({n: sound_key(s) for n, s in formats.bars_read(x).items()} for x in (old, new))
        for name in {**a, **b} if added else a:
            if a.get(name) != b.get(name):
                ref.add(f"{where}%s/{name:08x}", a.get(name, mod_merge.ABSENT))
    elif what == "bfres":
        import mod_models
        mod_models.reference(ref, old, new, where)


# ---- several mods

class Combiner(Converter):
    """The file of a mod over that of the ones before it. Its reference is where those changed the game's own"""

    fresh = False   # (inside an archive the game does not have, which an earlier mod added)
    clash = False   # (both changed the same thing, or a file that cannot be put together: the later mod's counts)

    def file(self, mod, new, where):
        old = self.ref.at(where)
        if new is None or mod == new or (old is None and not self.fresh):
            return mod, "same" if mod == new else "copied"
        notes, fresh = len(self.notes), self.fresh
        try:
            if fresh or mod_merge.ABSENT in old:   # (both added it)
                if kind(mod) != "sarc" or kind(new) != "sarc":
                    raise Unsupported("another new file")
                self.fresh = True
                return self.archive(mod, new, where)
            if kind(mod) == "bfres":
                raise Unsupported("a model")
            out = super().file(mod, new, where)
        except DAMAGED:
            self.clash = True
            return mod, "copied"
        finally:
            self.fresh = fresh
        self.clash |= len(self.notes) > notes
        return out

    def texture(self, mod, new, where):
        if mod_textures.platform(mod) != "s2" or mod_textures.platform(new) != "s2":
            raise Unsupported("textures for the Switch 1")
        theirs = mod_textures.fingerprints(new)
        for name, key in mod_textures.fingerprints(mod).items():
            before = self.ref.at(f"{where}%t/{name}")
            self.clash |= before is not None and key != theirs.get(name) and key not in before
        return super().texture(mod, new, where)

    def texts(self, mod, new, where):
        out = super().texts(mod, new, where)
        self.clash |= self.replaced > 0
        return out

    def sounds(self, mod, new, where):
        out = super().sounds(mod, new, where)
        self.clash |= self.replaced > 0
        return out


def combine(game, bodies, name):
    """(one file with the changes of all, whether some of them changed the same, its rows for the size table). bodies: the
    unpacked file of each mod, the last one's changes count most"""
    where, clean = place(name), game.target(name)
    clean = formats.unpack(game.read(clean)) if clean else None
    out, clash, c = bodies[0], False, None
    for body in bodies[1:]:
        ref = Reference()
        compare(ref, clean, out, where, added=True)
        c = Combiner(game, ref)
        out, _ = c.file(body, out, where)
        clash |= c.clash
    sizes = Sizes(game)
    sizes.note(name.removesuffix(".zs"), out, clean)
    if where.startswith("Pack/") and kind(out) == "sarc":
        have = formats.sarc_read(clean) if clean else {}
        for n, data in formats.sarc_read(out).items():
            if data != have.get(n):
                sizes.note(n, data, have.get(n))
    return out, clash, sizes.out


# ---- a whole mod

def patch_builds(folder):
    """The program builds an exefs folder's patches are for: [(file, build id in hex or None)]"""
    out = []
    for p in sorted(folder.rglob("*")):
        if not p.is_file():
            continue
        name, build = p.stem.lower(), None
        if p.suffix.lower() == ".pchtxt":
            m = re.search(r"@nsobid-([0-9A-Fa-f]{8,64})", p.read_text("utf-8", "replace"))
            build = m[1].lower() if m else None
        elif p.suffix.lower() == ".ips" and re.fullmatch(r"[0-9a-f]{8,64}", name):
            build = name
        out.append((p, build))
    return out


def other_number(rel, target):
    """Whether a mod's file is a Switch 2 one of another version of the game than the player's"""
    return bool(target and SWITCH2_NUMBER.search(rel)) and NUMBERED.search(rel)[0] != NUMBERED.search(target)[0]


def renumber(path, install):
    """Make an installed mod's files for the version of the game that the install is now. Whether anything was changed"""
    romfs, moved = path/"romfs", {}
    with Game(install) as game:
        found = []
        for p in sorted(p for p in romfs.rglob("*") if p.is_file() and VERSION.search(p.name)):
            rel = p.relative_to(romfs).as_posix()
            if not SIZE_TABLE.search(rel) and other_number(rel, target := game.target(rel)):
                found.append((p, rel, target))
        c = Converter(game, load_reference()) if found else None
        for p, rel, target in found:
            try:
                have = formats.unpack(game.read(target))
                body, how = c.file(formats.unpack(p.read_bytes()), have, place(target))
            except DAMAGED:
                continue   # (left as it is: the game does not open it)
            if how != "same":
                (romfs/target).write_bytes(formats.pack(body) if target.endswith(".zs") else body)
                c.sizes.note(target.removesuffix(".zs"), body, have)
            moved[p] = rel, target
        rows, tables = dict(c.sizes.out) if c else {}, []
        for p in (romfs/"System"/"Resource").glob("ResourceSizeTable.*.Nin_Ounce_NVN2.rsizetable.zs"):
            if p.name.lower() != game.sizes.rpartition("/")[2].lower():
                tables.append(p)
        if not moved and not tables:
            return False
        for p in (*tables, romfs/game.sizes):
            if p.is_file():
                for key, size in Sizes.rows_of(formats.unpack(p.read_bytes())).items():
                    rows[key] = max(size, rows.get(key, 0))
        if rows:
            (romfs/game.sizes).parent.mkdir(parents=True, exist_ok=True)
            (romfs/game.sizes).write_bytes(formats.pack(Sizes.table(rows)))
    for p in (*moved, *tables):   # (last: stopped half way, it is done again from the files as they were)
        p.unlink()
    names = {rel: target for rel, target in moved.values()}
    if (path/LOOKS_LIST).is_file():
        looks = (path/LOOKS_LIST).read_text("utf-8").splitlines()
        (path/LOOKS_LIST).write_text("".join(names.get(n, n) + "\n" for n in looks), "utf-8", newline="\n")
    return True


def load_reference():
    return Reference.load(formats.unpack(REFERENCE.read_bytes()))


def made_for(path):
    try:
        return console(path.name, formats.unpack(path.read_bytes()))
    except DAMAGED:
        return console(path.name, b"")


def looks_same(mod, new):
    """mod_models.only_looks, or False for a file it cannot read"""
    import mod_models
    try:
        return mod_models.only_looks(mod, new)
    except DAMAGED:
        return False


# Which rules a mod's list of looks was made with: a mod installed with older ones is looked at again (nx2/mod_store.py, relabel)
LOOKS_RULES = 2


def relabel(path, install):
    """Look again at an installed mod's models with the rules of now. (its list of looks, "cosmetic" or "gameplay")"""
    romfs, names = path/"romfs", []
    looks = set((path/LOOKS_LIST).read_text("utf-8").splitlines()) if (path/LOOKS_LIST).is_file() else set()
    with Game(install) as game:
        for p in sorted(p for p in romfs.rglob("*") if p.is_file()):
            name = p.relative_to(romfs).as_posix()
            if SIZE_TABLE.search(name):
                continue
            names.append(name)
            if name not in looks and name.startswith("Model/"):
                target = game.target(name)
                if target and looks_same(formats.unpack(p.read_bytes()), formats.unpack(game.read(target))):
                    looks.add(name)
    code = any(p.is_file() for d in ("exefs", "cheats") for p in (path/d).rglob("*"))
    return sorted(looks), "gameplay" if code or any(n not in looks and not n.startswith(LOOKS) for n in names) else "cosmetic"


def by_hand(paths, install):
    """{mod: "cosmetic" or "gameplay"} of mods put into the folder by hand, by the game's own rules (host/mod_looks.h)"""
    out = {}
    with Game(install) as game:
        c = Converter(game, None)
        for path in paths:
            out[path] = "cosmetic"
            for p in sorted(p for d in path.iterdir() if d.name.lower() in ("romfs", "exefs", "cheats") for p in d.rglob("*") if p.is_file()):
                top, _, name = p.relative_to(path).as_posix().partition("/")
                if top.lower() == "romfs" and (name.lower().startswith(tuple(n.lower() for n in LOOKS)) or SIZE_TABLE.search(name)):
                    continue
                if top.lower() != "romfs" or not looks_only(c, p, name):
                    out[path] = "gameplay"
                    break
    return out


def looks_only(c, path, name):
    """Whether a file made for the Switch 2 Edition changes only how the game looks, or nothing"""
    own = c.game.lower.get(name.lower())
    maybe = next((n for n in MAYBE_LOOKS if name.lower().startswith(n.lower())), None)
    if not maybe and not own:
        return False
    try:
        c.looks = True
        how = c.native(formats.unpack(path.read_bytes()), formats.unpack(c.game.read(own)) if own else None, place((maybe or "") + name[len(maybe or ""):]))[1]
    except (*DAMAGED, OSError):
        return False
    return how == "same" or bool(maybe and c.looks)


def convert(src, dst, install, progress=lambda *a: None, reference=None):
    """Convert the mod in src (romfs, exefs, cheats) into the empty folder dst. The report nx2/wonder_mods.py shows"""
    src, dst = Path(src), Path(dst)
    items, notes = [], []
    counts = dict(converted=0, copied=0, skipped=0)
    bad, lost, dropped, gameplay, written, code = 0, 0, 0, False, 0, 0

    def say(path, result, note=""):
        items.append(dict(path=path, result=result, note=note))

    romfs = src/"romfs"
    files = sorted(p for p in romfs.rglob("*") if p.is_file()) if romfs.is_dir() else []
    looks = []
    with Game(install) as game:
        c = Converter(game, reference or load_reference())
        best = {}
        for p in files:   # (one of several files for the same place: the newest game version, a packed one before a plain one)
            rel = p.relative_to(romfs).as_posix()
            at = place(rel).lower()
            version = VERSION.search(rel)
            rank = (".Nin_Ounce_NVN2." in rel, version is not None and (game.target(rel) or "").lower() == rel.lower(),
                    bool(SWITCH2_NUMBER.search(rel)), version[0] if version else "", rel.endswith(".zs"))
            if at not in best or rank > best[at][0]:
                best[at] = rank, rel
        chosen = {rel for _, rel in best.values()}
        made = {rel: made_for(romfs/rel) for rel in chosen if not SIZE_TABLE.search(rel)}
        for2 = "s2" in made.values() and "s1" not in made.values()   # (then the files that do not say so are too)
        for i, p in enumerate(files):
            rel = p.relative_to(romfs).as_posix()
            progress("convert", i / len(files), rel)
            if SIZE_TABLE.search(rel):
                say(rel, "skipped", "Made anew for the converted files")
                counts["skipped"] += 1
                continue
            if rel not in chosen:
                say(rel, "skipped", "Another file of this mod takes its place")
                counts["skipped"] += 1
                continue
            target = game.target(rel)
            if target is None and not game.takes(rel):
                say(rel, "skipped", "The game does not open this file")
                counts["skipped"] += 1
                continue
            c.notes, c.failed, c.looks, c.gone = [], [], True, 0
            c.old = not SWITCH2_NUMBER.search(rel) and ".Nin_Ounce_NVN2." not in rel
            c.s2 += made[rel] == "s2"
            c.s1 += made[rel] == "s1"
            try:
                raw = p.read_bytes()
                have = formats.unpack(game.read(target)) if target else None
                right = (for2 or made[rel] == "s2") and not other_number(rel, target)
                body, how = (c.native if right else c.file)(formats.unpack(raw), have, place(target or rel))
            except DAMAGED as e:
                say(rel, "unsupported", sentence(reason(e)))
                bad += 1
                continue
            if c.gone:
                c.notes.append(f"{c.gone} picture{'s' if c.gone != 1 else ''} left out: the Switch 2 Edition has another one there")
                lost += 1
            if how == "same" and c.gone:
                say(rel, "unsupported", sentence(c.notes[-1]))
                continue
            if how == "same" and c.notes:
                say(rel, "unsupported", sentence(c.notes[0]))
                dropped += 1
                continue
            if how == "same":
                say(rel, "skipped", "Nothing changed in it")
                counts["skipped"] += 1
                continue
            name = target or PLATFORM.sub(".Nin_Ounce_NVN2", rel)
            out = dst/"romfs"/name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(raw if how == "copied" and raw[:4] == formats.ZSTD and name.endswith(".zs") else
                            formats.pack(body) if name.endswith(".zs") else body)
            written += 1
            c.sizes.note(name.removesuffix(".zs"), body, have)
            if name.startswith(MAYBE_LOOKS) and c.looks:
                looks.append(name)
            else:
                gameplay |= not name.startswith(LOOKS)
            note = "; ".join([*c.failed, *c.notes][:4])
            if c.failed:
                bad += 1
                say(rel, "unsupported", sentence(f"Partly converted. {note}"))
            else:
                say(rel, how, note)
                counts["copied" if how == "copied" else "converted"] += 1
        if c.sizes.out:
            out = dst/"romfs"/game.sizes
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(formats.pack(Sizes.table(c.sizes.out)))
        if looks:
            (dst/LOOKS_LIST).write_text("\n".join(looks) + "\n", "utf-8", newline="\n")
        origin = "switch1" if c.s1 else "switch2" if c.s2 else "unknown"

    for p, build in patch_builds(src/"exefs") if (src/"exefs").is_dir() else []:
        rel = p.relative_to(src).as_posix()
        if build and build.startswith(SWITCH2_BUILD):
            out = dst/rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, out)
            say(rel, "copied", "Takes effect when the game is built again")
            counts["copied"] += 1
            written, code, gameplay = written + 1, code + 1, True
        elif p.suffix.lower() in (".pchtxt", ".ips") or p.name.lower() in ("main", "main.npdm", "sdk", "rtld") or \
                p.name.lower().startswith("subsdk"):
            say(rel, "unsupported", "Changes the Switch 1 program's code, which the Switch 2 Edition does not have. Its author would have to "
                                    "make it again for the Switch 2 Edition")
            origin = "switch1" if origin == "unknown" else origin
            bad += 1
        else:
            say(rel, "skipped", "Not used")
            counts["skipped"] += 1
    for p in sorted(q for q in (src/"cheats").rglob("*") if q.is_file()) if (src/"cheats").is_dir() else []:
        rel = p.relative_to(src).as_posix()
        if p.stem.lower().startswith(SWITCH2_BUILD):
            (dst/rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, dst/rel)
            say(rel, "copied")
            counts["copied"] += 1
            written, gameplay = written + 1, True
        else:
            say(rel, "unsupported", "Cheats for another version of the game")
            bad += 1
    progress("convert", 1, "")
    if not written:
        status = "failed"
        summary = "This mod only changes the Switch 1 program, which cannot be converted." if bad and all(
            i["path"].startswith(("exefs/", "cheats/")) for i in items if i["result"] == "unsupported") else \
            "This mod only changes pictures that are others in the Switch 2 Edition." if lost and not bad and not dropped else \
            "Nothing in this mod could be converted." if bad or dropped else "This mod changes nothing in the Switch 2 Edition."
    elif bad:
        status, summary = "partial", f"{bad} of {bad + written} files could not be converted completely. The mod may not work."
    elif code:
        status, summary = "needs_build", "Contains code patches: build the game again to use them."
    else:
        status = "ready"
        summary = f"{written} file{'s' if written != 1 else ''} " + (
            "converted for the Switch 2 Edition." if origin == "switch1" else "ready to use.") + (
            " Some of its pictures do not show: the Switch 2 Edition has others there." if lost else "")
    return dict(status=status, origin=origin, online="gameplay" if gameplay else "cosmetic", summary=summary, items=items + notes,
                **counts)


def sentence(e):
    text = str(e)
    return text[:1].upper() + text[1:]


__all__ = ["GONE", "combine", "compare", "convert", "place"]
