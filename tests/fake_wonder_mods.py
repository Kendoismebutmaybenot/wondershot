"""A stand-in for nx2/wonder_mods.py with made-up mods, for tests/builder_mods.py and for looking at the Builder's Mods page.

It answers the same command line with fixed data: no network, no game. A search for "offline" fails like a lost
connection, "nothing" finds nothing. The mod id picks how an install goes: 2 asks which variant, 4 ends
partial, 5 needs a rebuild, 6 is slow (to cancel), 7 fails the first time; others just install.
The installed list is kept in <cache>/state.json."""
import json
from pathlib import Path
import struct
import sys
import time
import zlib

SITE = "https://images.gamebanana.com/fake"
NAMES = ["Cloud Kingdom Hats", "Night Courses", "Retro Voices", "Castle Remix", "Code Tweaks", "Very Large Pack",
         "Flaky Download", "A Mod With A Rather Long Name That Has To Wrap And Then Be Trimmed", "No Picture Here",
         "Mature Example", "Sunny Palette", "Winter Worlds"]


def say(event, **fields):
    print(json.dumps({"event": event, **fields}), flush=True)


def fail(code, text):
    say("error", code=code, text=text, retry=True)
    sys.exit(1)


def card(number, installed):
    name = NAMES[(number - 1) % len(NAMES)] + ("" if number <= len(NAMES) else f" {number}")
    return {"id": number, "name": name, "author": f"author{number}", "category": "Characters" if number % 2 else "Levels",
            "likes": 900 - number * 7, "views": 4200 + number, "version": "1.2", "added": 1760000000,
            "updated": 1761000000, "thumb": f"{SITE}/{number}.png", "url": f"https://gamebanana.com/mods/{number}",
            "mature": number == 10, "installed": number in installed, "update": number == 11}


def mod(number, name, order, **more):
    entry = {"id": f"local/{name}", "folder": name, "name": name, "author": "someone", "version": "1.0",
             "url": f"https://gamebanana.com/mods/{number}", "gb_id": number, "gb_file": 1, "enabled": True,
             "order": order, "size": 5_300_000, "files": 42, "status": "ready", "origin": "switch1",
             "online": "cosmetic", "report": {"summary": "All 42 files are in place.", "converted": 30, "copied": 12,
             "skipped": 0, "items": [{"path": "Model/Sample.bfres.zs", "result": "converted", "note": ""}]},
             "update": None, "picture": None}
    entry.update(more)
    return entry


def report(skipped):
    return {"summary": f"{skipped} files could not be converted.", "converted": 8, "copied": 2, "skipped": skipped,
            "items": [{"path": f"Model/Part{i}.bfres.zs", "result": "unsupported", "note": "Model format not known"}
                      for i in range(skipped)]}


class State:
    def __init__(self, cache):
        self.path = cache / "state.json"
        if self.path.exists():
            self.mods = json.loads(self.path.read_text("utf-8"))
        else:
            self.mods = [mod(20, "Green Caps", 0), mod(21, "Night Sky", 1, online="gameplay", status="partial",
                                                       enabled=False, report=report(3)),
                         mod(22, "Old Jingles", 2, status="needs_build"), mod(11, "Sunny Palette", 3)]

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.mods), "utf-8")

    def list(self, updates=False):
        for order, entry in enumerate(self.mods):
            entry["order"] = order
            if updates and entry["gb_id"] == 11:
                entry["update"] = {"version": "1.3", "file": 2, "date": 1762000000}
        names = [entry["id"] for entry in self.mods if entry["enabled"]]
        pair = [name for name in ("local/Green Caps", "local/Sunny Palette") if name in names]
        conflicts = [] if len(pair) < 2 else [{"mods": pair, "winner": pair[1], "files": 2,
                                                "examples": ["Model/Player.bfres.zs", "UI/Tex/Icon.bntx.zs"]}]
        say("installed_list", mods=self.mods, conflicts=conflicts)


def png(path, seed, width=320, height=180):
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            checker = 40 if (x // 40 + y // 40) % 2 else 0
            rows += bytes(((seed * 53 + x) % 200 + checker, (seed * 97 + y) % 200 + checker, (seed * 31) % 200 + checker))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows)))
                     + chunk(b"IEND", b""))


def options(args):
    found, rest = {}, []
    index = 0
    while index < len(args):
        word = args[index]
        if word.startswith("--") and "=" in word:
            key, value = word[2:].split("=", 1)
            found[key] = value
        elif word.startswith("--") and index + 1 < len(args):
            found[word[2:]] = args[index + 1]
            index += 1
        else:
            rest.append(word)
        index += 1
    return found, rest


def browse(state, chosen):
    search = chosen.get("search", "")
    if search == "offline":
        fail("network", "GameBanana did not answer. Check your connection and try again.")
    installed = {entry["gb_id"] for entry in state.mods}
    total = 0 if search == "nothing" else 30
    page = int(chosen.get("page", 1))
    numbers = range((page - 1) * 12 + 1, min(page * 12, total) + 1)
    say("list", page=page, pages=max(1, (total + 11) // 12), total=total, mods=[card(n, installed) for n in numbers])


def info(state, number):
    entry = card(number, {m["gb_id"] for m in state.mods})
    entry.update(description="A made-up mod for testing the page.\n\nIt changes nothing: it has no files.",
                 license="Free to use with credit.", downloads=1234,
                 credits=[{"group": "Made by", "names": [entry["author"], "a friend"]}],
                 images=[{"thumb": f"{SITE}/{number}-{i}.png", "full": f"{SITE}/{number}-{i}.png"} for i in range(3)],
                 files=[{"id": 1, "name": "mod_main.zip", "size": 5_300_000, "added": 1760000000, "downloads": 900,
                         "description": "The main file", "clean": True},
                        {"id": 2, "name": "mod_extra.7z", "size": 900_000, "added": 1760500000, "downloads": 40,
                         "description": "Extra colors", "clean": False}])
    say("info", mod=entry)


def install(state, cache, chosen):
    number = int(chosen.get("id", 40))
    for stage, fraction in (("download", .2), ("unpack", .45), ("check", .6), ("convert", .8)):
        say("progress", stage=stage, fraction=fraction, text=f"Working on the {stage} step")
        time.sleep(30 if number == 6 else .05)
    if number == 2 and "variant" not in chosen:
        say("variants", options=[{"id": "red", "name": "Red", "files": 4}, {"id": "blue", "name": "Blue", "files": 5}])
        return
    mark = cache / "failed-once"
    if number == 7 and not mark.exists():
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
        fail("network", "The download stopped half way.")
    name = card(number, set())["name"] if "id" in chosen else Path(chosen["path"]).stem
    entry = mod(number, name, len(state.mods), gb_id=number if "id" in chosen else None)
    if number == 4:
        entry.update(status="partial", enabled=False, report=report(3))
    if number == 5:
        entry.update(status="needs_build")
    state.mods = [m for m in state.mods if m["id"] != entry["id"]] + [entry]
    state.save()
    say("installed", mod=entry)


def main(argv):
    command, chosen_args = argv[0], argv[1:]
    chosen, rest = options(chosen_args)
    cache = Path(chosen["cache"])
    state = State(cache)
    if command == "categories":
        say("categories", items=[{"id": 1, "name": "Characters", "count": 15}, {"id": 2, "name": "Levels", "count": 15},
                                 {"id": 3, "name": "Sounds", "count": 0}])
    elif command == "browse":
        browse(state, chosen)
    elif command == "info":
        info(state, int(chosen["id"]))
    elif command == "image":
        (cache / "images").mkdir(parents=True, exist_ok=True)
        for url in rest:
            name = url.rsplit("/", 1)[-1]
            if name == "9.png":
                say("image", url=url, error="Not found")
                continue
            path = cache / "images" / name
            if not path.exists():
                png(path, sum(name.encode()))
            say("image", url=url, path=str(path))
    elif command in ("install", "import"):
        install(state, cache, chosen)
    elif command in ("list", "updates"):
        state.list(command == "updates")
    elif command in ("enable", "disable", "move", "remove", "prefer"):
        index = next(i for i, entry in enumerate(state.mods) if entry["id"] == chosen["mod"])
        if command == "remove":
            del state.mods[index]
        elif command == "move":
            state.mods.insert(int(chosen["to"]), state.mods.pop(index))
        elif command == "prefer":
            state.mods.append(state.mods.pop(index))
        else:
            state.mods[index]["enabled"] = command == "enable"
        state.save()
        state.list()
    else:
        fail("usage", "Unknown command.")


if __name__ == "__main__":
    main(sys.argv[1:])
