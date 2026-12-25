"""Synthetic JSON line backend. No network or game data."""
import json
from pathlib import Path
import sys
import time


def emit(event, **data):
    print(json.dumps(dict(event=event, **data)), flush=True)


def arg(key, default=None):
    return sys.argv[sys.argv.index(key) + 1] if key in sys.argv else default


root = Path(arg("--install"))
cmd = sys.argv[1]
names = ["Moonlit Peaks", "Neon Tracks", "Sky Garden", "Retro Badges", "Crystal Caverns",
         "Aurora", "Lantern Festival", "Snow Day", "Ocean Breeze", "Starfall"]
mods = [dict(id=i, name=name, author="Example Studio", likes=130 - i, category="Visuals",
             version="1.2", added=1700000000, updated=1720000000, thumb=str(i),
             mature=i == 2, installed=i == 0, update=i == 1, url="https://gamebanana.com/mods/1")
        for i, name in enumerate(names)]
local = [dict(id=f"mod{i}", name=m["name"], enabled=True, order=i, author=m["author"],
              version="1.0", online="cosmetic", status="ready", gb_id=i + 1, url=m["url"],
              report=dict(summary="All files copied.", converted=0, copied=3, skipped=0, items=[]),
              update=dict(file=123, version="1.2") if i == 1 else None) for i, m in enumerate(mods[:3])]
with (root / "commands").open("a") as stream:
    print(*sys.argv[1:], file=stream)
if cmd == "categories":
    emit("categories", items=[dict(id=i, name=n, count=3) for i, n in enumerate(
        ["Characters", "Visuals", "Stages", "Sounds"], 1)])
elif cmd == "browse":
    if "--search=offline" in sys.argv:
        emit("error", code="network", retry=True, text="Offline")
        sys.exit(1)
    emit("list", mods=[] if "--search=empty" in sys.argv else mods, page=int(arg("--page")), pages=2, total=20)
elif cmd == "image":
    for url in sys.argv[2:sys.argv.index("--install")]:
        emit("image", url=url, path=str(root / (url + ".png")))
elif cmd == "info":
    emit("info", mod=dict(mods[int(arg("--id"))], downloads=134, description="A new color palette.",
                          license="Example terms", credits=[dict(group="Artwork", names=["Example Studio"])],
                          images=[dict(thumb=str(i), full=str(i)) for i in range(3)],
                          files=[dict(id=123, name="Example.zip", size=1048576, added=1700000000,
                                      downloads=134, clean=True, description="All colors")]))
elif cmd in ("install", "import"):
    emit("progress", stage="convert", fraction=.5, text="Checking files")
    if arg("--path", "").endswith("slow.zip"):
        time.sleep(15)
    if arg("--path", "").endswith(("ready.zip", "needs_build.zip")):
        emit("installed", mod=dict(local[0], status=Path(arg("--path")).stem))
    elif not arg("--variant"):
        emit("variants", options=[dict(id=n, name=n, files=2) for n in ("Blue", "Green")])
    else:
        emit("installed", mod=dict(local[0], enabled=False, status="partial", report=dict(
            summary="One file skipped.", converted=1, copied=0, skipped=1,
            items=[dict(result="skipped", path="example", note="Unsupported format")])))
else:
    emit("installed_list", mods=local, conflicts=[dict(mods=["mod0", "mod1"], winner="mod1",
                                                     files=1, examples=["Example/Shared"])])
