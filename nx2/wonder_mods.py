"""JSON-lines interface shared by the Windows and Linux Builders."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import errno
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mod_archive import ModError  # noqa: E402
from mod_gamebanana import Client, SORTS, update_for  # noqa: E402
from mod_store import Store, digest  # noqa: E402


def emit(**data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


def progress(stage, fraction, text):
    emit(event="progress", stage=stage, fraction=fraction, text=text)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ModError("usage", message)


def arguments(argv):
    common = Parser(add_help=False, allow_abbrev=False)
    common.add_argument("--install", type=Path, required=True)
    common.add_argument("--cache", type=Path, required=True)
    args, rest = common.parse_known_args(argv)
    commands = Parser(add_help=False)
    sub = commands.add_subparsers(dest="cmd", required=True)
    for name in ("categories", "list", "updates"):
        sub.add_parser(name, add_help=False)
    sub.add_parser("image", add_help=False).add_argument("urls", nargs="+")
    browse = sub.add_parser("browse", add_help=False)
    browse.add_argument("--page", type=int, default=1)
    browse.add_argument("--sort", choices=SORTS, default="downloads")
    browse.add_argument("--category", type=int)
    browse.add_argument("--search", default="")
    for name in ("info", "install", "import"):
        p = sub.add_parser(name, add_help=False)
        if name != "import":
            p.add_argument("--id", required=True, type=int)
        else:
            p.add_argument("--path", required=True, type=Path)
        if name == "install":
            p.add_argument("--file", type=int)
            p.add_argument("--replace")
        if name != "info":
            p.add_argument("--variant")
    for name in ("enable", "disable", "move", "prefer", "remove"):
        p = sub.add_parser(name, add_help=False)
        p.add_argument("--mod", required=True)
        if name == "move":
            p.add_argument("--to", required=True, type=int)
        if name == "prefer":
            p.add_argument("--over", required=True)
    return commands.parse_args(rest, namespace=args)


def run(a):
    a.cache.mkdir(parents=True, exist_ok=True)
    cmd = a.cmd
    client = Client(a.cache)
    if cmd == "categories":
        return dict(event="categories", items=client.categories())
    if cmd == "image":
        def image(url):
            try:
                return dict(url=url, path=str(client.fetch(url, "image")))
            except (OSError, ModError, ValueError) as exc:
                return dict(url=url, error=str(exc))
        with ThreadPoolExecutor(6) as pool:
            for done in as_completed([pool.submit(image, url) for url in a.urls]):
                emit(event="image", **done.result())
        return
    store = Store(a.install)
    if cmd in ("browse", "info", "updates", "list"):
        with store.session():
            if cmd == "list":
                store.renumber()
                store.relabel()
                store.judge()
                store.combine()
            result = store.listing()
        mods = result["mods"]
        client = Client(a.cache, mods)
        if cmd == "browse":
            if a.page < 1:
                raise ModError("usage", "Page numbers start at 1.")
            return dict(event="list", **client.browse(a.page, a.sort, a.category, a.search))
        if cmd == "info":
            return dict(event="info", mod=client.info(a.id))
        if cmd == "updates":
            for mod in mods:
                if mod["gb_id"]:
                    try:
                        mod["update"] = update_for(mod, client.info(mod["gb_id"]))
                    except ModError as exc:
                        if exc.code == "network":
                            raise
                        # (withdrawn from GameBanana: the others still have updates)
        return result
    if cmd in ("install", "import"):
        if cmd == "install":
            progress("download", None, "Finding download")
            src, meta, current = client.download(a.id, a.file, progress)
        else:
            src = a.path.resolve(strict=False)
            if a.path.is_symlink() or getattr(a.path, "is_junction", lambda: False)():
                raise ModError("unsafe", "Choose the original folder or archive.")
            if not src.exists():
                raise ModError("notfound", "The mod file or folder was not found.")
            meta, current = dict(name=src.name if src.is_dir() else src.stem, source=digest(os.fsencode(src))[:16]), ()
        with store.session():
            return store.install_mod(src, a.cache, meta, a.variant, progress, getattr(a, "replace", None), current)
    with store.session():
        return store.change(cmd, a.mod, getattr(a, "to", None), getattr(a, "over", None))


def main(argv):
    try:
        result = run(arguments(argv))
        if result:
            emit(**result)
        return 0
    except ModError as exc:
        code, message = exc.code, str(exc)
    except OSError as exc:
        code = "space" if exc.errno == errno.ENOSPC else "busy" if isinstance(exc, PermissionError) else "internal"
        message = exc.strerror or "Could not access the mod files."
    except Exception as exc:
        code, message = "internal", "Could not process the mod data (" + type(exc).__name__ + ")."
    emit(event="error", code=code, text=message, retry=code in ("busy", "network", "space"))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
