"""Local mod discovery and recoverable replacement. The game owns the mods.json format."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

import exefs_patches as host
from mod_archive import ModError, check, extract, file_lock, folder, manifest, parts, regular
from mod_gamebanana import stem

ROOTS = ("romfs", "exefs", "cheats")
LOOSE = {n.lower(): n for n in """
AI AIGameCommon Bake BancMapUnit CameraAnimation Component Effect ELink2 Env Event Font GameData Gyml
Layer Layout Lib Mals Model NetSequence Pack Phive RSDB Scene Sequence Shader SLink2 Sound Stage System UI Voice
""".split()}
# Where a file belongs that a download holds without its folder: the endings the game keeps in one place. (Not .pack: a new
# object also needs its rows in the game's lists.)
PLACES = (
    (re.compile(r"\.camera\.bfres(\.zs)?$", re.I), "CameraAnimation"),
    (re.compile(r"\.bfres(\.zs)?$", re.I), "Model"),
    (re.compile(r"\.bcett\.byml(\.zs)?$", re.I), "BancMapUnit"),
    (re.compile(r"\.blarc(\.zs)?$", re.I), "Layout"),
    (re.compile(r"\.esetb\.byml(\.zs)?$", re.I), "Effect"),
    (re.compile(r"\.Product\.\d+\.sarc(\.zs)?$", re.I), "Mals"),
)
SIZE_TABLE = re.compile(r"system/resource/resourcesizetable\.[^/]*\.rsizetable\.zs$", re.I)
META = "wondershot_mod.json"
BUSY = "The game or another mod manager is busy. Close it and try again."


def atomic(path, data, before=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if before:
            before()
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def lock(path):
    return file_lock(path, BUSY)


def idle(install):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        exe = install / "wonder.exe"
        if exe.exists():
            handle = kernel.CreateFileW(str(exe), 0x40000000, 7, None, 3, 0, None)
            if handle == wintypes.HANDLE(-1).value:
                if ctypes.get_last_error() in (5, 32, 33):
                    raise ModError("busy", BUSY)
            else:
                kernel.CloseHandle(wintypes.HANDLE(handle))
    else:
        for p in Path("/proc").glob("[0-9]*/exe"):
            with contextlib.suppress(OSError):
                if p.samefile(install / "wonder"):
                    raise ModError("busy", BUSY)


class Pairs(list):
    """Keep repeated unknown keys and cheat switches, as mods_list.c does."""

    def get(self, key, default=None):
        return next((v for k, v in self if k == key), default)

    def put(self, key, value):
        for i, (k, _) in enumerate(self):
            if key == k:
                self[i] = key, value
                return
        self.append((key, value))


class Number(str):
    pass


def encode(value):
    if isinstance(value, Number):
        return str(value)
    if isinstance(value, Pairs):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False)+":"+encode(v) for k, v in value) + "}"
    if isinstance(value, list):
        return "[" + ",".join(map(encode, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


def entry(mid, enabled=True):
    return Pairs([("id", mid), ("enabled", enabled)])


def read(path):
    if not os.path.lexists(path):
        return None
    regular(path)
    with path.open("rb") as f:
        return f.read(host.LIST_MAX)


def files_of(root):
    """{name: (size, path)} of a mod as the game loads it: the player's own folders may hold links, which only an archive may not"""
    out = {}
    for d, _, names in os.walk(root):
        for n in names:
            with contextlib.suppress(OSError):
                p = Path(d) / n
                out[p.relative_to(root).as_posix()] = p.stat().st_size, p
    return out


def discover(root, depth=0):
    if not root.is_dir():
        return
    children = [p for p in root.iterdir() if not p.name.startswith((".", "-", "_"))]
    if depth and any(p.name.lower() in ROOTS and p.is_dir() for p in children):
        yield root
    elif depth < 4:
        for p in children:
            if p.is_dir():
                yield from discover(p, depth + 1)


def variants(root):
    found = []

    def walk(path):
        dirs = sorted((p for p in path.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
        mapping = {}
        for d in dirs:
            key = d.name.lower()
            if key in ROOTS:
                mapping[d] = key
            elif key in LOOSE:
                mapping[d] = "romfs/" + LOOSE[key]
        if mapping:
            files = [(p, target + "/" + p.relative_to(d).as_posix()) for d, target in mapping.items()
                     for p in d.rglob("*") if p.is_file()]
            if files:
                found.append((path.relative_to(root).as_posix(), files))
        for d in dirs:
            if d not in mapping and d.name != "__MACOSX":
                walk(d)
    walk(root)
    return found or loose(root)


def loose(root):
    """A download with the bare files in it: each folder that holds some is a variant"""
    found = []
    for d in sorted((root, *(p for p in root.rglob("*") if p.is_dir() and "__MACOSX" not in p.parts))):
        files = [(p, f"romfs/{place}/{p.name}") for p in sorted(d.iterdir()) if p.is_file() and not p.name.startswith(".")
                 for place in [next((to for ending, to in PLACES if ending.search(p.name)), None)] if place]
        if files:
            found.append((d.relative_to(root).as_posix(), files))
    return found


def select(root, dest, variant, skipped):
    choices = variants(root)
    if not choices:
        raise ModError("unsupported", " ".join(
            ["This download has no mod files for the game in it.", *dict.fromkeys(i["note"] for i in skipped[:3])]))
    options = [dict(id=str(i), name=name if name != "." else "Base", files=len(files))
               for i, (name, files) in enumerate(choices, 1)]
    if len(options) > 1 and not variant:
        return dict(event="variants", options=options)
    ids = (variant or "1").split(",")
    if not set(ids) <= {o["id"] for o in options}:
        raise ModError("usage", "Choose one of the available variants.")
    for i in ids:
        for source, name in choices[int(i)-1][1]:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    manifest(folder(dest))
    return None


def fnv(names):
    """host/mods.c state_key: the mods in their order, with their switches"""
    h = 0xCBF29CE484222325
    for name, on in names:
        for b in (*name.encode(), 0x101 if on else 0x100):
            h = (h ^ b) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def prune(cache):
    """What stopped installs left in the cache, and downloads nobody needs any more"""
    for pattern, days in (("tmp*", 1), ("gamebanana/tmp*", 1), ("gamebanana/*.bin", 7)):
        for p in Path(cache).glob(pattern):
            with contextlib.suppress(OSError):
                if time.time() - p.lstat().st_mtime > days * 86400:
                    if p.is_dir() and not p.is_symlink():
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        p.unlink()


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


class Store:
    def __init__(self, install):
        self.install = Path(install).resolve()
        if not self.install.is_dir():
            raise ModError("notfound", "Choose an existing installation folder.")
        self.root = self.install / "mods"
        self.tx = self.root / ".wondershot-transaction"
        self.both = self.root / ".combined"
        self.created = self.root / ".wondershot-created-list"
        self.judged = self.root / ".wondershot-looks.json"
        self.state = Path(host.list_file(self.install))
        check(self.state.name == "mods.json", "The settings path does not point to mods.json.")

    @contextlib.contextmanager
    def session(self):
        with lock(self.install), lock(self.state):
            if os.path.lexists(self.root):
                regular(self.root)
            if os.path.lexists(self.tx):
                idle(self.install)
                self.recover()
            self.reload()
            yield self

    def reload(self):
        self.raw = read(self.state)
        try:
            if self.raw is None:
                self.data = Pairs()
                old = self.install / host.OLD_LIST_NAME
                if old.exists() and not os.environ.get("HOS_OPTIONS_FILE"):
                    self.data.put("mods", [entry(*pair) for pair in host.old_list(old.read_text("utf-8"))])
            else:
                host.parse_list(self.raw)
                self.data = json.loads(self.raw.decode("utf-8-sig"), object_pairs_hook=Pairs,
                                       parse_int=Number, parse_float=Number)
        except ValueError as exc:
            raise ModError("usage", "Check mods.json before changing mods. " + str(exc)) from exc
        self.entries = self.data.get("mods", [])
        self.paths = {"local/"+p.relative_to(self.root).as_posix(): p for p in discover(self.root)}
        self.by_id = {}
        for item in self.entries:
            self.by_id.setdefault(item.get("id"), item)
        for mid in sorted(self.paths, key=host.name_key):
            self.by_id.setdefault(mid, entry(mid))
        self.order = [mid for mid in self.by_id if mid in self.paths]

    def listing(self):
        mods, owners, done, judged = [], self.owners(), self.combined(), self.by_hand()
        for i, mid in enumerate(self.order):
            path = self.paths[mid]
            files = {k: v[0] for k, v in files_of(path).items() if k.split("/")[0].lower() in ROOTS}
            m = dict(name=path.name, author="", version="", url="", license="", gb_id=None, gb_file=None,
                     status="needs_build" if any(k.startswith("exefs/") for k in files) else "ready",
                     origin="unknown", online="gameplay", picture=None,
                     report=dict(summary="", converted=0, copied=len(files), skipped=0, items=[]))
            if (path / META).is_file():
                data = json.loads((path / META).read_bytes())
                m.update({k: data[k] for k in (*m, "gb_date", "file_date") if k in data})
            elif mid in judged:
                m["online"] = judged[mid]["online"]
            m.update(id=mid, folder=mid[6:], enabled=self.by_id[mid].get("enabled", True),
                     order=i, size=sum(files.values()), files=len(files), update=None)
            mods.append(m)
        groups = {}
        for name, own in owners.items():
            ids = tuple(mid for mid, _ in own)
            if name not in done or done[name]["clash"]:
                g = groups.setdefault(ids, dict(mods=list(ids), winner=ids[-1], files=0, examples=[]))
                g["files"] += 1
                if len(g["examples"]) < 5:
                    g["examples"].append(name)
        return dict(event="installed_list", mods=mods, conflicts=list(groups.values()))

    def owners(self):
        """{file: [(mod, path)]} of the files several of the mods that are on have"""
        out = {}
        for mid in self.order:
            romfs = next((p for p in self.paths[mid].iterdir() if p.name.lower() == "romfs"), None)
            if romfs and self.by_id[mid].get("enabled", True):
                for name, (_, path) in files_of(romfs).items():
                    if not SIZE_TABLE.search(name):
                        out.setdefault("romfs/" + name.casefold(), []).append((mid, path))
        return {name: own for name, own in out.items() if len(own) > 1}

    def key(self):
        return fnv((mid[6:], self.by_id[mid].get("enabled", True)) for mid in self.order)

    def combined(self):
        """{file: what combine() noted} of the files put together for the list as it is now"""
        try:
            data = json.loads((self.both / "info.json").read_bytes())
            return data["files"] if data["key"] == self.key() and (self.both / "key.txt").is_file() else {}
        except (OSError, ValueError, KeyError):
            return {}

    def combine(self):
        """Put together the files several mods change, in mods/.combined, for host/mods.c take_combined"""
        import game_names
        import mod_convert
        import mod_formats as formats

        owners, version = self.owners(), game_names.of(self.install).sizes   # (another version of the game: another name)

        def signature(own):
            return [[mid, p.stat().st_size, p.stat().st_mtime_ns] for mid, p in own]
        have = self.combined()
        try:
            info = json.loads((self.both / "info.json").read_bytes())
            before = info["files"] if info["game"] == version else None
        except (OSError, ValueError, KeyError, TypeError):
            before = None
        if (before is not None or not owners) and (owners or not self.both.exists()) and have.keys() == owners.keys() and all(have[n]["from"] == signature(own) for n, own in owners.items()):
            return
        try:
            idle(self.install)
        except ModError:
            return   # (the game runs: at the next look)
        before = before or {}
        (self.both / "key.txt").unlink(missing_ok=True)
        if not owners:
            shutil.rmtree(self.both, ignore_errors=True)
            return
        files, looks, rows = {}, [], {}
        try:
            game = mod_convert.Game(self.install)
        except mod_convert.Unsupported:
            return
        with game:
            for name, own in owners.items():
                last = next(p for p in self.paths[own[-1][0]].iterdir() if p.name.lower() == "romfs")
                rel, was = own[-1][1].relative_to(last).as_posix(), before.get(name)
                out = self.both / "romfs" / rel
                if not (was and was["from"] == signature(own) and was["name"] == rel and out.is_file()):
                    try:
                        body, clash, sizes = mod_convert.combine(game, [formats.unpack(p.read_bytes()) for _, p in own], rel)
                    except formats.FormatError:
                        continue
                    out.parent.mkdir(parents=True, exist_ok=True)
                    atomic(out, formats.pack(body) if rel.endswith(".zs") else body)
                    was = dict(name=rel, clash=clash, rows=sizes)
                was["from"] = signature(own)
                files[name] = was
                rows |= {int(k): v for k, v in was["rows"].items()}
                if all(rel in self.looks(mid) for mid, _ in own):
                    looks.append(rel)
        keep = {f["name"] for f in files.values()}
        for p in [p for p in (self.both / "romfs").rglob("*") if p.is_file()]:
            if p.relative_to(self.both / "romfs").as_posix() not in keep:
                p.unlink()
        self.both.mkdir(exist_ok=True)
        if rows:
            table = self.both / "romfs" / version
            table.parent.mkdir(parents=True, exist_ok=True)
            atomic(table, formats.pack(mod_convert.Sizes.table(rows)))
        atomic(self.both / mod_convert.LOOKS_LIST, "".join(n + "\n" for n in looks).encode())
        atomic(self.both / "info.json", json.dumps(dict(key=self.key(), game=version, files=files)).encode())
        atomic(self.both / "key.txt", self.key().encode())

    def renumber(self):
        """Make the installed mods' files for the version of the game there is now: a newer add-on opens some by other names"""
        import game_names
        import mod_convert
        names = game_names.of(self.install)
        for mid in self.order:
            path = self.paths[mid]
            if not (path / META).is_file():   # (not one the Builder installed)
                continue
            there = {p.relative_to(path / "romfs").as_posix() for p in (path / "romfs").rglob("*") if p.is_file()}
            if all(names.opens.get(game_names.plain(n), names.sizes if SIZE_TABLE.search(n) else n) == n for n in there):
                continue
            try:
                idle(self.install)
                mod_convert.renumber(path, self.install)
            except (OSError, ValueError, ModError, mod_convert.Unsupported):
                continue   # (the game runs, or cannot be read: at the next look)

    def relabel(self):
        """Look again at the mods installed when more of a model counted as gameplay"""
        import mod_convert
        for mid in self.order:
            path = self.paths[mid]
            try:
                data = json.loads((path / META).read_bytes())
                if data.get("looks_rules", 1) >= mod_convert.LOOKS_RULES:
                    continue
                idle(self.install)
                looks, online = mod_convert.relabel(path, self.install)
            except (OSError, ValueError, AttributeError, ModError, mod_convert.Unsupported):
                continue   # (not one the Builder installed, or the game runs or cannot be read: at the next look)
            if looks:
                atomic(path / mod_convert.LOOKS_LIST, "".join(n + "\n" for n in looks).encode())
            data.update(online=online, looks_rules=mod_convert.LOOKS_RULES)
            atomic(path / META, json.dumps(data, ensure_ascii=False).encode())
            (self.both / "key.txt").unlink(missing_ok=True)   # (its own list is made of theirs)

    def by_hand(self):
        """{mod: what judge() found} of the mods put into the folder by hand"""
        try:
            return {k: v for k, v in json.loads(self.judged.read_bytes()).items() if v["online"] in ("cosmetic", "gameplay") and v["of"]}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def judge(self):
        """Look at the mods put into the folder by hand, again when their files or the game's changed: do they only change looks?"""
        import game_names
        import mod_convert
        mods = [mid for mid in self.order if not (self.paths[mid] / META).is_file()]
        have = self.by_hand()
        if not mods and not have:
            return
        version = game_names.of(self.install).sizes if mods else ""
        of = {mid: digest(json.dumps([mod_convert.LOOKS_RULES, version, sorted((n, size, p.stat().st_mtime_ns) for n, (size, p) in files_of(self.paths[mid]).items())]).encode())
              for mid in mods}
        now = {mid: have[mid] for mid in mods if mid in have and have[mid]["of"] == of[mid]}
        todo = {self.paths[mid]: mid for mid in mods if mid not in now}
        with contextlib.suppress(OSError, ValueError, mod_convert.Unsupported):
            if todo:
                now |= {todo[path]: dict(online=online, of=of[todo[path]]) for path, online in mod_convert.by_hand(todo, self.install).items()}
        if now != have:
            atomic(self.judged, json.dumps(now, ensure_ascii=False).encode())

    def looks(self, mid):
        import mod_convert
        try:
            return (self.paths[mid] / mod_convert.LOOKS_LIST).read_text("utf-8").splitlines()
        except OSError:
            return ()

    def unchanged(self):
        idle(self.install)
        if Path(host.list_file(self.install)) != self.state or read(self.state) != self.raw:
            raise ModError("busy", "The mod list changed. Refresh and try again.")

    def serialize(self):
        self.data.put("mods", self.entries)
        raw = (encode(self.data)+"\n").encode()
        try:
            host.parse_list(raw)
        except ValueError as exc:
            raise ModError("usage", "Cannot save mods.json. " + str(exc)) from exc
        return raw

    def ordered(self):
        # Keep absent mods in their slots. Duplicate IDs follow their first entry.
        pending = iter(self.by_id[mid] for mid in self.order)
        updated, duplicates = [], []
        for e in self.entries:
            mid = e.get("id")
            if mid not in self.order:
                updated.append(e)
            elif self.by_id[mid] is e:
                updated.append(next(pending))
            else:
                duplicates.append(e)
        self.entries = updated + list(pending) + duplicates

    def change(self, op, mid, to=None, over=None):
        if mid not in self.paths or (op == "prefer" and (over not in self.paths or over == mid)):
            raise ModError("notfound", "Choose an installed mod.")
        if op == "remove":
            self.entries = [e for e in self.entries if e.get("id") != mid]
            self.publish(self.paths[mid], None)
        else:
            if op in ("enable", "disable"):
                self.by_id[mid].put("enabled", op == "enable")
            else:
                self.order.remove(mid)
                if op == "prefer":
                    to = self.order.index(over) + 1
                if not 0 <= to <= len(self.order):
                    raise ModError("usage", "Choose a position in the list.")
                self.order.insert(to, mid)
            self.ordered()
            atomic(self.state, self.serialize(), self.unchanged)
        self.reload()
        self.combine()
        return self.listing()

    def target(self, name):
        path = self.root
        for part in parts(name):
            check(not part.startswith((".", "_", "-")))
            path /= part
            if os.path.lexists(path):
                check(path.is_dir() and not path.is_symlink() and not os.path.isjunction(path),
                      "This mod's folder is a link. Change or remove it yourself.")
        return path

    def recover(self, rollback=False):
        regular(self.tx)
        journal = self.tx / "journal"
        old, new = self.tx / "old", self.tx / "new"
        if not os.path.lexists(journal):
            check(all(p.name in ("old", "new") or p.name.startswith("tmp") for p in self.tx.iterdir()),
                  "An unrelated folder occupies the staging area.")
        else:
            record = json.loads(read(journal))
            check(record["state"] == str(self.state))
            path = self.target(record["folder"])
            committed = not rollback and digest(read(self.state)) == record["after"] and not new.exists() and (
                path.exists() if record["install"] else old.exists())
            if not committed:
                if record["install"] and not new.exists() and path.exists() and (old.exists() or not record["replace"]):
                    path.rename(new)
                if old.exists():
                    regular(old)
                    old.rename(path)
            if committed and record.get("create_list"):
                atomic(self.created, b"1")
            if committed and record.get("remove_marker"):
                self.created.unlink(missing_ok=True)
            journal.unlink()
        shutil.rmtree(self.tx)
        with contextlib.suppress(OSError):
            self.root.rmdir()

    def publish(self, path, source):
        # Staging on the destination volume allows rename even with a cache on another drive.
        raw = self.serialize()
        self.unchanged()
        self.root.mkdir(exist_ok=True)
        regular(self.root)
        self.tx.mkdir()
        try:
            # Only remove a now-empty list we created beside the game. Never delete
            # a user's pre-existing settings or a list named by the launcher's note.
            own = self.state == self.install / "mods.json" and not (self.install / host.OLD_LIST_NAME).exists()
            create_list = own and self.raw is None and bool(source) and not os.path.lexists(self.created)
            clear = own and not source and raw == b'{"mods":[]}\n' and read(self.created) == b"1"
            new = self.tx / "new"
            if source:
                shutil.copytree(source, new)
            name = path.relative_to(self.root).as_posix()
            self.target(name)
            record = dict(folder=name, state=str(self.state), after=digest(None if clear else raw),
                          install=bool(source), replace=path.exists(), create_list=create_list,
                          remove_marker=clear or (not source and len(self.order) == 1 and read(self.created) == b"1"))
            atomic(self.tx / "journal", json.dumps(record).encode())
            self.unchanged()
            if path.exists():
                path.rename(self.tx / "old")
            if source:
                new.rename(path)
            if clear:
                self.unchanged()
                self.state.unlink()
            else:
                atomic(self.state, raw, self.unchanged)
        except BaseException:
            self.recover(rollback=True)
            raise
        self.recover()
        self.reload()

    def meta(self, mid):
        try:
            return json.loads((self.paths[mid] / META).read_bytes())
        except (OSError, ValueError, KeyError):
            return None

    def place(self, new, replace, current):
        """The id a mod gets: that of the installed one it takes the place of, else a free one"""
        gb = new.get("gb_id")
        have = {mid: m for mid in self.paths if "/" not in mid[6:] and (m := self.meta(mid)) and m.get("gb_id") == gb}
        if gb:
            for mid, m in have.items():   # (several files of a page can be parts that belong side by side)
                gone = m.get("gb_file") not in current and (len(current) == 1 or stem(m.get("gb_name", "")) == stem(new["gb_name"]))
                if mid == replace or (not replace and (m.get("gb_file") == new["gb_file"] or gone)):
                    return mid
            name = f"gb-{gb}"
        else:
            name = "Mod " + (re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", new["name"])[:80].strip(" ._-") or "Import")
        for n in range(1, 1000):
            mid = "local/" + (name if n == 1 else f"{name} ({n})")
            if mid in have and not gb and have[mid].get("source") == new.get("source"):
                return mid   # (the same file or folder again)
            if not os.path.lexists(self.root / mid[6:]):
                return mid
        raise ModError("busy", "Too many mods with this name.")

    def install_mod(self, src, cache, metadata, variant, progress, replace=None, current=()):
        import mod_convert

        idle(self.install)
        prune(cache)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            unpack, selected, dst = (Path(tmp)/d for d in ("unpack", "selected", "converted"))
            progress("unpack", None, "Reading mod files")
            skipped = extract(src, unpack)
            progress("check", None, "Checking mod folders")
            if result := select(unpack, selected, variant, skipped):
                return result
            progress("convert", None, "Checking compatibility")
            dst.mkdir()
            report = mod_convert.convert(selected, dst, self.install, progress)
            if report["status"] == "failed" or not any(
                    name.split("/")[0] in ROOTS for name in manifest(folder(dst))):
                raise ModError("unsupported", report["summary"])
            if skipped:   # (programs and archives inside the download: never unpacked or run)
                report["items"].extend(skipped)
                report["skipped"] += len(skipped)
                if any("exefs/" in i["path"].lower() for i in skipped):   # (code the mod needs)
                    report["status"] = "partial"
                    report["summary"] = "This mod has its own program code, which cannot be used. It may not work without it."
            metadata.update({k: report[k] for k in ("origin", "online", "status")}, report=report,
                            looks_rules=mod_convert.LOOKS_RULES)
            (dst / META).write_bytes(json.dumps(metadata, ensure_ascii=False).encode())
            mid = self.place(metadata, replace, current)
            path = self.target(mid[6:])
            if mid not in self.by_id:
                self.by_id[mid] = entry(mid)
                self.order.append(mid)
            elif mid not in self.order:
                self.order.append(mid)
            before = None
            with contextlib.suppress(OSError, ValueError):
                before = json.loads((path / META).read_bytes()).get("status")
            if report["status"] == "partial":
                self.by_id[mid].put("enabled", False)
            elif before == "partial":   # (it was off for that alone)
                self.by_id[mid].put("enabled", True)
            self.ordered()
            progress("install", None, "Saving mod")
            self.publish(path, dst)
            self.combine()
            return dict(event="installed", mod=next(m for m in self.listing()["mods"] if m["id"] == mid))
