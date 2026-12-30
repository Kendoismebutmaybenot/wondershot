"""Wondershot's achievements, from host/wonder_achievement_list.h: the RecompLauncher events list
(assets/achievements/achievements.json) and gpu/vk/achievement_icons.h, the icons of
assets/achievements/icons/*.svg (drawings kept by the icon designer) as 192x192 straight-alpha RGBA,
delta + run-length compressed, with a small decoder for the renderer.

    python -I scripts/achievements.py                 write the JSON and the icon header
    python -I scripts/achievements.py --check         fail with a clear message if anything is missing or out of date
    python -I scripts/achievements.py --sheet out.png contact sheet of every icon at 96 and 48 px on light and dark
    --icons DIR                                       read the SVGs from DIR (default assets/achievements/icons)

The JSON needs no Pillow or browser. Rendering the SVG icons to the header needs Pillow and a local Chromium browser
(msedge/chrome on Windows, chromium/google-chrome on Linux, or ACHIEVEMENTS_BROWSER); --check only compares the SHA-256 of
the LF-normalised SVGs recorded in the header, so checking and building the game need no browser.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIST_HEADER = os.path.join(ROOT, "host", "wonder_achievement_list.h")
JSON_OUT = os.path.join(ROOT, "assets", "achievements", "achievements.json")
ICON_DIR = os.path.join(ROOT, "assets", "achievements", "icons")
HEADER_OUT = os.path.join(ROOT, "gpu", "vk", "achievement_icons.h")

GAME = "wondershot"
CONSOLE = "switch"
VERSIONS = ">=0.6.8"
ICON_URL = "/media/ach/%s/%%s.svg" % GAME

POINTS = (5, 10, 25, 50)
SCREEN = ("summary", "notify", "button")   # (the achievements screen's own two rows, the course menu's button)
TYPES = ("PROGRESSION", "WIN", "NONE")
ICON_SIZE = 192
RENDER_SCALE = 2          # render at 384x384, then downsample to 192x192


class ListError(ValueError):
    pass


class IconError(RuntimeError):
    pass


class BrowserError(RuntimeError):
    pass


# --------------------------------------------------------------------------------------------------------------------------
# The list header

def _lex_header(text):
    """Tokens of the C header: strings unescaped, identifiers, integers, and '(' ')' ','. Comments and preprocessor
    lines are skipped (a '#' at the start of a line skips that line)."""
    toks = []
    i, n = 0, len(text)
    line_start = True
    while i < n:
        c = text[i]
        if c == "\n":
            line_start = True
            i += 1
            continue
        if c in " \t\r\f\v":
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end < 0:
                raise ListError("unterminated /* comment in %s" % LIST_HEADER)
            i = end + 2
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            end = text.find("\n", i + 2)
            i = n if end < 0 else end
            continue
        if line_start and c == "#":
            while i < n:
                if text[i] == "\n" and (i == 0 or text[i - 1] != "\\"):
                    break
                i += 1
            continue
        line_start = False
        if c == '"':
            i += 1
            out = []
            while i < n and text[i] != '"':
                ch = text[i]
                if ch == "\\":
                    i += 1
                    if i >= n:
                        raise ListError("unterminated escape in string in %s" % LIST_HEADER)
                    esc = text[i]
                    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'", "?": "?", "a": "\a",
                              "b": "\b", "f": "\f", "v": "\v"}
                    if esc in simple:
                        out.append(simple[esc])
                        i += 1
                    elif esc == "x":
                        j = i + 1
                        while j < n and j < i + 3 and text[j] in "0123456789abcdefABCDEF":
                            j += 1
                        if j == i + 1:
                            raise ListError("bad \\x escape in %s" % LIST_HEADER)
                        out.append(chr(int(text[i + 1:j], 16)))
                        i = j
                    elif esc in "01234567":
                        j = i
                        while j < n and j < i + 3 and text[j] in "01234567":
                            j += 1
                        out.append(chr(int(text[i:j], 8)))
                        i = j
                    else:
                        out.append(esc)
                        i += 1
                elif ch == "\n":
                    raise ListError("newline inside string in %s" % LIST_HEADER)
                else:
                    out.append(ch)
                    i += 1
            if i >= n:
                raise ListError("unterminated string in %s" % LIST_HEADER)
            i += 1
            toks.append(("string", "".join(out)))
            continue
        if c.isalpha() or c == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            toks.append(("ident", text[i:j]))
            i = j
            continue
        if c.isdigit() or (c == "-" and i + 1 < n and text[i + 1].isdigit()):
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            raw = text[i:j]
            try:
                val = int(raw, 0)
            except ValueError:
                raise ListError("bad number %r in %s" % (raw, LIST_HEADER)) from None
            toks.append(("number", val))
            i = j
            continue
        if c in "(),":
            toks.append(("punct", c))
            i += 1
            continue
        # (anything else is ignored, so stray semicolons around the calls do no harm)
        i += 1
    return toks


def parse_list(text):
    """(categories, achievements) from the header text. Each category is a dict (id, title, icon); each achievement has
    id, event, title, description, category, points, type, bonus, secret, target and icon."""
    toks = _lex_header(text)
    categories, achievements = [], []
    i, n = 0, len(toks)

    def expect(kind, value=None):
        nonlocal i
        if i >= n:
            raise ListError("unexpected end of %s" % LIST_HEADER)
        tok = toks[i]
        if tok[0] != kind or (value is not None and tok[1] != value):
            raise ListError("expected %s %r, found %r in %s" % (kind, value, tok, LIST_HEADER))
        i += 1
        return tok[1]

    def parse_args():
        nonlocal i
        expect("punct", "(")
        args = []
        cur = []
        depth = 0
        while i < n:
            kind, val = toks[i]
            i += 1
            if kind == "punct" and val == "(":
                depth += 1
                cur.append((kind, val))
            elif kind == "punct" and val == ")":
                if depth == 0:
                    if cur or args:
                        if len(cur) != 1:
                            raise ListError("bad argument near %r in %s" % (cur, LIST_HEADER))
                        args.append(cur[0])
                    return args
                depth -= 1
                cur.append((kind, val))
            elif kind == "punct" and val == "," and depth == 0:
                if len(cur) != 1:
                    raise ListError("bad argument near %r in %s" % (cur, LIST_HEADER))
                args.append(cur[0])
                cur = []
            else:
                cur.append((kind, val))
        raise ListError("unterminated call in %s" % LIST_HEADER)

    def want_string(tok, what):
        if tok[0] != "string":
            raise ListError("%s should be a string, found %r in %s" % (what, tok, LIST_HEADER))
        return tok[1]

    def want_ident(tok, what):
        if tok[0] != "ident":
            raise ListError("%s should be an identifier, found %r in %s" % (what, tok, LIST_HEADER))
        return tok[1]

    def want_int(tok, what):
        if tok[0] != "number" or not isinstance(tok[1], int):
            raise ListError("%s should be an integer, found %r in %s" % (what, tok, LIST_HEADER))
        return tok[1]

    while i < n:
        kind, val = toks[i]
        if kind == "ident" and val in ("ACH", "ACH_CAT"):
            i += 1
            args = parse_args()
            if val == "ACH_CAT":
                if len(args) != 3:
                    raise ListError("ACH_CAT takes 3 arguments, got %d in %s" % (len(args), LIST_HEADER))
                categories.append({
                    "id": want_ident(args[0], "category id"),
                    "title": want_string(args[1], "category title"),
                    "icon": want_string(args[2], "category icon"),
                })
            else:
                if len(args) != 11:
                    raise ListError("ACH takes 11 arguments, got %d in %s" % (len(args), LIST_HEADER))
                ach = {
                    "id": want_int(args[0], "achievement id"),
                    "event": want_string(args[1], "event"),
                    "title": want_string(args[2], "title"),
                    "description": want_string(args[3], "description"),
                    "category": want_ident(args[4], "category"),
                    "points": want_int(args[5], "points"),
                    "type": want_ident(args[6], "type"),
                    "bonus": want_int(args[7], "bonus"),
                    "secret": want_int(args[8], "secret"),
                    "target": want_int(args[9], "target"),
                    "icon": want_string(args[10], "icon"),
                }
                if ach["points"] not in POINTS:
                    raise ListError("achievement %d: points %r not in %r" % (ach["id"], ach["points"], POINTS))
                if ach["type"] not in TYPES:
                    raise ListError("achievement %d: type %r not in %r" % (ach["id"], ach["type"], TYPES))
                if ach["bonus"] not in (0, 1) or ach["secret"] not in (0, 1):
                    raise ListError("achievement %d: bonus and secret are 0 or 1" % ach["id"])
                if ach["target"] < 1:
                    raise ListError("achievement %d: target must be at least 1" % ach["id"])
                achievements.append(ach)
        else:
            i += 1
    cat_ids = [c["id"] for c in categories]
    if len(cat_ids) != len(set(cat_ids)):
        raise ListError("a category id is listed twice in %s" % LIST_HEADER)
    known = set(cat_ids)
    ids, events = set(), set()
    for a in achievements:
        if a["category"] not in known:
            raise ListError("achievement %d uses unknown category %s" % (a["id"], a["category"]))
        if a["id"] in ids:
            raise ListError("achievement id %d is listed twice" % a["id"])
        if a["event"] in events:
            raise ListError("event %r is listed twice" % a["event"])
        ids.add(a["id"])
        events.add(a["event"])
    if not achievements:
        raise ListError("no ACH(...) entries found in %s" % LIST_HEADER)
    return categories, achievements


def load_list(path=None):
    path = path or LIST_HEADER
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as exc:
        raise ListError("cannot read %s: %s" % (path, exc)) from None
    try:
        return parse_list(text)
    except ListError as exc:
        if path != LIST_HEADER:
            raise ListError(str(exc).replace(LIST_HEADER, path)) from None
        raise


def icon_names(categories, achievements):
    """(slots, unique): the icon name of every slot in the header's order (achievements, categories, locked_5..50,
    secret_5..50, then SCREEN's) and the unique names in first-appearance order."""
    slots = ([a["icon"] for a in achievements] + [c["icon"] for c in categories] +
             ["locked_%d" % p for p in POINTS] + ["secret_%d" % p for p in POINTS] + list(SCREEN))
    unique = []
    for name in slots:
        if name not in unique:
            unique.append(name)
    if len(set(unique)) != len(unique):
        raise ListError("internal: duplicate icon names")
    return slots, unique


# --------------------------------------------------------------------------------------------------------------------------
# JSON list (RecompLauncher events list, format 1)

def build_json(categories, achievements):
    lines = [
        "{",
        '  "format": 1,',
        '  "game": %s,' % json.dumps(GAME),
        '  "source": "events",',
        '  "console": %s,' % json.dumps(CONSOLE),
        '  "versions": %s,' % json.dumps(VERSIONS),
        '  "achievements": [',
    ]
    for i, a in enumerate(achievements):
        item = {"id": a["id"], "title": a["title"], "description": a["description"], "points": a["points"]}
        if a["type"] == "PROGRESSION":
            item["type"] = "progression"
        elif a["type"] == "WIN":
            item["type"] = "win"
        item["event"] = a["event"]
        if a["bonus"]:
            item["bonus"] = True
        item["icon"] = ICON_URL % a["icon"]
        comma = "," if i + 1 < len(achievements) else ""
        lines.append("    " + json.dumps(item, ensure_ascii=False) + comma)
    lines += ["  ]", "}", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------------------------------------
# SVG files and their digests

def normalise_svg(data):
    """LF line endings, as the hash and the browser read it."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def scan_icon_folder(icons_dir, unique):
    """(missing, unused): expected icon names without an SVG in icons_dir, and SVG files in icons_dir that no slot uses."""
    if not os.path.isdir(icons_dir):
        return list(unique), []
    files = sorted(f for f in os.listdir(icons_dir)
                   if f.lower().endswith(".svg") and os.path.isfile(os.path.join(icons_dir, f)))
    expected = {name + ".svg" for name in unique}
    present = set(files)
    missing = [name for name in unique if name + ".svg" not in present]
    unused = [f for f in files if f not in expected]
    return missing, unused


def read_svgs(icons_dir, unique):
    """{name: LF-normalised bytes}. Clear IconError listing missing and unused SVG files."""
    if not os.path.isdir(icons_dir):
        raise IconError("icon folder does not exist: %s" % icons_dir)
    missing, unused = scan_icon_folder(icons_dir, unique)
    problems = []
    if missing:
        problems.append("missing icon SVG(s): " + ", ".join(os.path.join(icons_dir, n + ".svg") for n in missing))
    if unused:
        problems.append("unused SVG(s) in %s (no slot in the list uses them): %s" % (
            icons_dir, ", ".join(os.path.join(icons_dir, f) for f in unused)))
    if problems:
        raise IconError("; ".join(problems))
    svgs = {}
    for name in unique:
        path = os.path.join(icons_dir, name + ".svg")
        with open(path, "rb") as f:
            svgs[name] = normalise_svg(f.read())
    return svgs


def svg_sha256(svgs, unique):
    """SHA-256 of the icon SVGs: for each unique icon in order, name, NUL, LF-normalised SVG bytes, NUL."""
    h = hashlib.sha256()
    for name in unique:
        h.update(name.encode("utf-8"))
        h.update(b"\0")
        h.update(svgs[name])
        h.update(b"\0")
    return h.hexdigest()


def slots_sha256(slots, unique):
    """SHA-256 of the slot-to-unique-icon mapping (achievements, categories, locked, secret)."""
    payload = json.dumps({"slots": slots, "unique": unique}, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


# --------------------------------------------------------------------------------------------------------------------------
# Pillow (also finding the user site, which python -I hides)

_PIL_CACHE = "unset"


def load_pil():
    global _PIL_CACHE
    if _PIL_CACHE != "unset":
        return _PIL_CACHE
    try:
        from PIL import Image, ImageDraw, ImageFont
        _PIL_CACHE = (Image, ImageDraw, ImageFont)
        return _PIL_CACHE
    except ImportError:
        pass
    try:
        import site
        p = site.getusersitepackages()
        if p and os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)
        from PIL import Image, ImageDraw, ImageFont
        _PIL_CACHE = (Image, ImageDraw, ImageFont)
        return _PIL_CACHE
    except Exception:
        _PIL_CACHE = None
        return None


# --------------------------------------------------------------------------------------------------------------------------
# Headless Chromium rendering

def find_browser():
    """Path to a local Chromium browser (msedge/chrome on Windows, chromium/google-chrome on Linux)."""
    explicit = os.environ.get("ACHIEVEMENTS_BROWSER") or os.environ.get("CHROME_PATH")
    if explicit:
        if os.path.isfile(explicit) or shutil.which(explicit):
            return explicit if os.path.isfile(explicit) else shutil.which(explicit)
        raise BrowserError("ACHIEVEMENTS_BROWSER/CHROME_PATH is not an executable: %s" % explicit)
    names = ["msedge", "msedge.exe", "chrome", "chrome.exe", "chromium", "chromium-browser", "google-chrome",
             "google-chrome-stable", "microsoft-edge"]
    if os.name == "nt":
        names = ["msedge.exe", "msedge", "chrome.exe", "chrome", "chromium.exe", "chromium"]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        roots = []
        for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432", "LOCALAPPDATA"):
            v = os.environ.get(var)
            if v:
                roots.append(v)
        rel = [
            ("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe"),
            ("Chromium", "Application", "chrome.exe"),
        ]
        for root in roots:
            for parts in rel:
                p = os.path.join(root, *parts)
                if os.path.isfile(p):
                    return p
    else:
        for p in ("/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
                  "/usr/bin/google-chrome-stable", "/snap/bin/chromium",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if os.path.isfile(p):
                return p
    raise BrowserError("no Chromium browser found to render the icons (install msedge/chrome/chromium or set "
                       "ACHIEVEMENTS_BROWSER)")


def _render_page(svgs, unique, scale=RENDER_SCALE, size=ICON_SIZE, browser=None):
    """Renders every SVG in a grid at scale*size and returns the 4x image tiles downsampled to size with BOX
    (pixel art: no ringing) on premultiplied alpha. Returns {name: RGBA bytes} (straight alpha)."""
    pil = load_pil()
    if pil is None:
        raise IconError("Pillow is needed to render the achievement icons")
    Image, _, _ = pil
    browser = browser or find_browser()
    tile = size * scale
    cols = min(len(unique), 6)
    rows = (len(unique) + cols - 1) // cols
    width, height = cols * tile, rows * tile
    html = ['<!doctype html><html><head><meta charset="utf-8"><style>',
            "html,body{margin:0;padding:0;background:transparent;overflow:hidden}",
            "#grid{display:grid;grid-template-columns:repeat(%d,%dpx);width:%dpx;height:%dpx}" % (cols, tile, width, height),
            ".t{width:%dpx;height:%dpx;overflow:hidden}" % (tile, tile),
            ".t img{display:block;width:%dpx;height:%dpx}" % (tile, tile),
            "</style></head><body><div id=\"grid\">"]
    for name in unique:
        b64 = base64.b64encode(svgs[name]).decode("ascii")
        html.append('<div class="t"><img alt="" src="data:image/svg+xml;base64,%s"></div>' % b64)
    html.append("</div></body></html>")
    with tempfile.TemporaryDirectory(prefix="wondershot-ach-") as tmp:
        page = os.path.join(tmp, "sheet.html")
        shot = os.path.join(tmp, "sheet.png")
        profile = os.path.join(tmp, "profile")
        with open(page, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(html))
        args = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-translate",
            "--mute-audio",
            "--allow-file-access-from-files",
            "--force-device-scale-factor=1",
            "--default-background-color=00000000",
            "--window-size=%d,%d" % (width, height),
            "--user-data-dir=" + profile,
            "--virtual-time-budget=3000",
            "--screenshot=" + shot,
            Path(page).resolve().as_uri(),
        ]
        try:
            proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except OSError as exc:
            raise BrowserError("could not start %s: %s" % (browser, exc)) from None
        except subprocess.TimeoutExpired:
            raise BrowserError("%s timed out while rendering the icons" % browser) from None
        if not os.path.isfile(shot):
            tail = (proc.stderr or proc.stdout or b"")[-600:].decode("utf-8", "replace")
            raise BrowserError("%s wrote no screenshot (exit %d)\n%s" % (browser, proc.returncode, tail))
        with Image.open(shot) as raw:
            raw.load()
            img = raw.convert("RGBA")
            if img.size != (width, height):
                raise BrowserError("browser screenshot is %dx%d, expected %dx%d" % (img.width, img.height, width, height))
            if img.getextrema()[3][0] == 255:
                # no transparent pixel at all: the browser ignored --default-background-color
                raise BrowserError("browser screenshot has no transparent pixels (expected transparent background)")
            out = {}
            for i, name in enumerate(unique):
                gx, gy = i % cols, i // cols
                tile_img = img.crop((gx * tile, gy * tile, (gx + 1) * tile, (gy + 1) * tile))
                # premultiplied alpha downsample: no dark fringe at the transparent edges
                small = tile_img.convert("RGBa").resize((size, size), Image.Resampling.BOX).convert("RGBA")
                out[name] = small.tobytes()
            return out


def render_icons(icons_dir, unique, browser=None):
    svgs = read_svgs(icons_dir, unique)
    return _render_page(svgs, unique, RENDER_SCALE, ICON_SIZE, browser)


# --------------------------------------------------------------------------------------------------------------------------
# Header data: palette (up to 256 straight-alpha RGBA colours) + one index per pixel

def runs(indices, size):
    """Row by row: the number of runs and the runs (length - 1, index), or just 0 for a row like the one above it."""
    out, above = bytearray(), None
    for y in range(size):
        row = indices[y * size:(y + 1) * size]
        if row == above:
            out.append(0)
            continue
        packed, x = bytearray(), 0
        while x < size:
            n = 1
            while x + n < size and row[x + n] == row[x]:
                n += 1
            packed += bytes((n - 1, row[x]))
            x += n
        out += bytes((len(packed) // 2,)) + packed
        above = row
    return bytes(out)


def encode_icon(rgba, size=ICON_SIZE):
    """Quantise to at most 256 colours (keeping gradients smooth) and return the bytes stored in the header: the
    palette count minus one, the RGBA palette, then the size*size palette indices, row-major, as runs()."""
    pil = load_pil()
    if pil is None:
        raise IconError("Pillow is needed to encode the achievement icons")
    Image = pil[0]
    colours = sorted({rgba[i:i + 4] if rgba[i + 3] else bytes(4) for i in range(0, len(rgba), 4)})
    if len(colours) <= 256:   # (a one-colour icon: kept exactly)
        at = {c: i for i, c in enumerate(colours)}
        return (bytes([len(colours) - 1]) + b"".join(colours) +
                runs(bytes(at[rgba[i:i + 4] if rgba[i + 3] else bytes(4)] for i in range(0, len(rgba), 4)), size))
    img = Image.frombytes("RGBA", (size, size), rgba)
    q = img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    indices = q.tobytes()
    count = max(indices) + 1
    raw_pal = q.getpalette("RGBA")
    if raw_pal is None or len(raw_pal) < count * 4:
        raise IconError("internal: quantised palette is smaller than its indices")
    pal = list(raw_pal[:count * 4])
    for i in range(count):
        if pal[i * 4 + 3] == 0:
            pal[i * 4] = pal[i * 4 + 1] = pal[i * 4 + 2] = 0
    if count > 256:
        raise IconError("internal: more than 256 colours after quantising")
    return bytes([count - 1]) + bytes(pal) + runs(indices, size)


def decode_icon(data, size=ICON_SIZE):
    count = data[0] + 1
    pal = data[1:1 + count * 4]
    packed = data[1 + count * 4:]
    idx, i, row = bytearray(), 0, b""
    while i < len(packed):
        n = packed[i]
        if n:
            row = b"".join(bytes([packed[k + 1]]) * (packed[k] + 1) for k in range(i + 1, i + 1 + 2 * n, 2))
        idx += row
        i += 1 + 2 * n
    if len(idx) != size * size:
        raise IconError("internal: index data has %d bytes, expected %d" % (len(idx), size * size))
    out = bytearray(size * size * 4)
    for i, ci in enumerate(idx):
        if ci >= count:
            raise IconError("internal: palette index out of range")
        out[i * 4:i * 4 + 4] = pal[ci * 4:ci * 4 + 4]
    return bytes(out)


# --------------------------------------------------------------------------------------------------------------------------
# The header

def build_header_text(categories, achievements, svgs, datas):
    slots, unique = icon_names(categories, achievements)
    if sorted(datas) != sorted(unique):
        raise IconError("header data does not cover every icon")
    svg_hash = svg_sha256(svgs, unique)
    slot_hash = slots_sha256(slots, unique)
    k_category = len(achievements)
    k_locked = k_category + len(categories)
    k_secret = k_locked + len(POINTS)
    k_screen = k_secret + len(POINTS)
    lines = [
        "// (generated by scripts/achievements.py from host/wonder_achievement_list.h and assets/achievements/icons/*.svg:",
        "//  %d original icons at %dx%d straight-alpha RGBA, 256-colour palette + runs of its indices. Do not edit.)" % (
            len(unique), ICON_SIZE, ICON_SIZE),
        "#pragma once",
        "#include <cstdint>",
        "namespace ach_icon {",
        "constexpr uint32_t kSize = %d;" % ICON_SIZE,
        "constexpr int kCount = %d;" % len(slots),
        "constexpr int kUnique = %d;" % len(unique),
        "constexpr int kCategory = %d;   // first category icon (categories in list order)" % k_category,
        "constexpr int kLocked = %d;     // locked_5, locked_10, locked_25, locked_50" % k_locked,
        "constexpr int kSecret = %d;     // secret_5, secret_10, secret_25, secret_50" % k_secret,
        "constexpr int kSummary = %d;    // the overview's heading" % k_screen,
        "constexpr int kNotify = %d;     // the notifications' switch" % (k_screen + 1),
        "constexpr int kButton = %d;     // the course pause menu's button: a white glyph, tinted by the game" % (k_screen + 2),
        "// The SVG files this header was made from (LF-normalised, one hash over: for each unique icon in order,",
        "// name, NUL, SVG bytes, NUL) and the slot-to-icon mapping (see scripts/achievements.py).",
        'constexpr char kSvgSha256[] = "%s";' % svg_hash,
        'constexpr char kSlotsSha256[] = "%s";' % slot_hash,
        "// slot order: achievements in list order (0..%d), categories in list order (%d..%d)," % (
            k_category - 1, k_category, k_locked - 1),
        "// locked_5..locked_50 (%d..%d), secret_5..secret_50 (%d..%d), summary (%d), notify (%d), button (%d)" % (
            k_locked, k_secret - 1, k_secret, k_screen - 1, k_screen, k_screen + 1, k_screen + 2),
        "// unique icons: " + ", ".join("%d %s" % (i, n) for i, n in enumerate(unique)),
        "// Difficulty tier 0..3 for points 5, 10, 25 or 50: kLocked + tier_index(points), kSecret + tier_index(points).",
        "inline int tier_index(int points) {",
        "    if (points == 5) return 0;",
        "    if (points == 10) return 1;",
        "    if (points == 25) return 2;",
        "    if (points == 50) return 3;",
        "    return 0;",
        "}",
        "constexpr uint8_t kIndex[kCount] = {",
    ]
    uid = {name: i for i, name in enumerate(unique)}
    idx = [uid[n] for n in slots]
    for i in range(0, len(idx), 24):
        lines.append("    " + ",".join(str(v) for v in idx[i:i + 24]) + ",")
    lines.append("};")
    for i, name in enumerate(unique):
        data = datas[name]
        lines.append("static const uint8_t kData%d[] = {  // %s" % (i, name))
        for j in range(0, len(data), 24):
            lines.append("    " + ",".join(str(v) for v in data[j:j + 24]) + ",")
        lines.append("};")
    lines.append("static const uint8_t* const kData[kUnique] = {" + ",".join("kData%d" % i for i in range(len(unique))) + "};")
    lines += [
        "// Writes kSize*kSize straight-alpha RGBA (row-major, top row first) for one slot.",
        "inline void decode(int which, uint8_t* rgba) {",
        "    if (which < 0 || which >= kCount || !rgba) return;",
        "    const uint8_t* d = kData[kIndex[which]];",
        "    const int n = static_cast<int>(d[0]) + 1;",
        "    const uint8_t* pal = d + 1;",
        "    const uint8_t* run = pal + n * 4;",
        "    const uint32_t row = kSize * 4;",
        "    for (uint32_t y = 0; y < kSize; ++y, rgba += row) {",
        "        int runs = *run++;",
        "        if (!runs)",
        "            for (uint32_t k = 0; y && k < row; ++k) rgba[k] = (rgba - row)[k];   // (like the row above)",
        "        for (uint8_t* out = rgba; runs > 0; --runs, run += 2) {",
        "            const uint8_t* p = pal + static_cast<int>(run[1]) * 4;",
        "            for (int k = 0; k <= run[0]; ++k, out += 4)",
        "                for (int b = 0; b < 4; ++b) out[b] = p[b];",
        "        }",
        "    }",
        "}",
        "// The picture at half its size, kHalf*kHalf: for where it is drawn small. In place",
        "constexpr uint32_t kHalf = kSize / 2;",
        "inline void half(uint8_t* rgba) {",
        "    for (uint32_t y = 0; y < kHalf; ++y)",
        "        for (uint32_t x = 0; x < kHalf; ++x) {",
        "            const uint8_t* q[4] = {rgba + 8 * (y * kSize + x), rgba + 8 * (y * kSize + x) + 4,",
        "                                   rgba + 8 * (y * kSize + x) + 4 * kSize, rgba + 8 * (y * kSize + x) + 4 * kSize + 4};",
        "            uint32_t alpha = 0, sum[3] = {};",
        "            for (const uint8_t* p : q) {",
        "                alpha += p[3];",
        "                for (int k = 0; k < 3; ++k) sum[k] += static_cast<uint32_t>(p[k]) * p[3];",
        "            }",
        "            uint8_t* out = rgba + 4 * (y * kHalf + x);",
        "            for (int k = 0; k < 3; ++k) out[k] = static_cast<uint8_t>(alpha ? (sum[k] + alpha / 2) / alpha : 0);",
        "            out[3] = static_cast<uint8_t>((alpha + 2) / 4);",
        "        }",
        "}",
        "}  // namespace ach_icon",
        "",
    ]
    return "\n".join(lines)


def generate_header(categories, achievements, icons_dir, browser=None):
    """Reads the icon SVGs and renders them to the header text. Returns (header_text, sha256, stats)."""
    slots, unique = icon_names(categories, achievements)
    svgs = read_svgs(icons_dir, unique)
    renders = _render_page(svgs, unique, RENDER_SCALE, ICON_SIZE, browser)
    datas = {}
    for name in unique:
        rgba = renders[name]
        data = encode_icon(rgba)
        if len(decode_icon(data)) != ICON_SIZE * ICON_SIZE * 4:
            raise IconError("internal: encoded icon is malformed for %s" % name)
        datas[name] = data
    text = build_header_text(categories, achievements, svgs, datas)
    return text, svg_sha256(svgs, unique), {n: len(datas[n]) for n in unique}


# --------------------------------------------------------------------------------------------------------------------------
# Contact sheet

def _downsample_premultiplied(img, size):
    pil = load_pil()
    Image = pil[0]
    return img.convert("RGBa").resize((size, size), Image.Resampling.BOX).convert("RGBA")


def make_sheet(path, icons_dir=ICON_DIR, browser=None):
    pil = load_pil()
    if pil is None:
        raise IconError("Pillow is needed for --sheet")
    Image, ImageDraw, ImageFont = pil
    categories, achievements = load_list()
    slots, unique = icon_names(categories, achievements)
    renders = render_icons(icons_dir, unique, browser)
    light = (255, 243, 176, 255)
    dark = (37, 34, 46, 255)
    cell_w, cell_h = 330, 132
    cols = 5
    rows = (len(unique) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cell_w + 12, rows * cell_h + 12), (246, 243, 236, 255))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("segoeui.ttf", 15)
    except Exception:
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", 15)
        except Exception:
            font = ImageFont.load_default()
    for i, name in enumerate(unique):
        gx, gy = i % cols, i // cols
        x0, y0 = 8 + gx * cell_w, 8 + gy * cell_h
        icon96 = _downsample_premultiplied(Image.frombytes("RGBA", (ICON_SIZE, ICON_SIZE), renders[name]), 96)
        icon48 = _downsample_premultiplied(icon96, 48)
        draw.text((x0 + 2, y0), name, fill=(44, 36, 56, 255), font=font)
        draw.rounded_rectangle([x0, y0 + 20, x0 + 154, y0 + 120], radius=8, fill=light)
        sheet.alpha_composite(icon96, (x0 + 4, y0 + 22))
        sheet.alpha_composite(icon48, (x0 + 104, y0 + 56))
        draw.rounded_rectangle([x0 + 158, y0 + 20, x0 + 312, y0 + 120], radius=8, fill=dark)
        sheet.alpha_composite(icon96, (x0 + 162, y0 + 22))
        sheet.alpha_composite(icon48, (x0 + 262, y0 + 56))
    sheet.convert("RGB").save(path)


# --------------------------------------------------------------------------------------------------------------------------
# Write / check

def write_all(icons_dir=ICON_DIR, browser=None):
    categories, achievements = load_list()
    slots, unique = icon_names(categories, achievements)
    os.makedirs(os.path.dirname(JSON_OUT), exist_ok=True)
    with open(JSON_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(build_json(categories, achievements))
    try:
        header_text, svg_hash, stats = generate_header(categories, achievements, icons_dir, browser)
    except IconError as exc:
        print("error: %s (JSON written; %s not written)" % (exc, os.path.relpath(HEADER_OUT, ROOT)), file=sys.stderr)
        return 1
    except BrowserError as exc:
        print("error: %s (JSON written; %s not written)" % (exc, os.path.relpath(HEADER_OUT, ROOT)), file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(HEADER_OUT), exist_ok=True)
    with open(HEADER_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(header_text)
    print("wrote %s, %d icons from %s and %s (%d bytes of source, SVG sha256 %s)" % (
        os.path.relpath(JSON_OUT, ROOT), len(unique), icons_dir,
        os.path.relpath(HEADER_OUT, ROOT), len(header_text), svg_hash[:12]))
    _ = stats, slots
    return 0


def parse_header_hashes(text):
    def grab(name):
        m = re.search(r"constexpr\s+char\s+%s\[\]\s*=\s*\"([0-9a-f]{64})\"\s*;" % name, text)
        return m.group(1) if m else None
    return grab("kSvgSha256"), grab("kSlotsSha256")


def check_all(icons_dir=ICON_DIR):
    categories, achievements = load_list()
    slots, unique = icon_names(categories, achievements)
    problems = []
    # JSON
    if not os.path.exists(JSON_OUT):
        problems.append("missing: %s (run python -I scripts/achievements.py)" % os.path.relpath(JSON_OUT, ROOT))
    else:
        with open(JSON_OUT, encoding="utf-8", newline="") as f:
            got = f.read()
        if got != build_json(categories, achievements):
            problems.append("out of date: %s (run python -I scripts/achievements.py)" % os.path.relpath(JSON_OUT, ROOT))
    # SVGs: every slot's icon must be present, and no SVG in the folder may be unused
    missing, unused = scan_icon_folder(icons_dir, unique)
    svgs = {}
    for name in missing:
        problems.append("missing icon SVG: %s" % os.path.join(icons_dir, name + ".svg"))
    for name in unused:
        problems.append("unused SVG: %s (no slot in the list uses it)" % os.path.join(icons_dir, name))
    if not missing:
        for name in unique:
            with open(os.path.join(icons_dir, name + ".svg"), "rb") as f:
                svgs[name] = normalise_svg(f.read())
    # Header: compares the recorded SHA-256 of the SVGs and list mapping (no browser or Pillow needed)
    if not os.path.exists(HEADER_OUT):
        problems.append("missing: %s (run python -I scripts/achievements.py with a Chromium browser)" %
                        os.path.relpath(HEADER_OUT, ROOT))
    else:
        with open(HEADER_OUT, encoding="utf-8", newline="") as f:
            header = f.read()
        want_svg = svg_sha256(svgs, unique) if len(svgs) == len(unique) else None
        want_slots = slots_sha256(slots, unique)
        got_svg, got_slots = parse_header_hashes(header)
        m_count = re.search(r"constexpr\s+int\s+kCount\s*=\s*(\d+)\s*;", header)
        m_size = re.search(r"constexpr\s+uint32_t\s+kSize\s*=\s*(\d+)\s*;", header)
        if got_svg is None or got_slots is None or not m_count or not m_size:
            problems.append("out of date: %s (its hashes/counts are missing; regenerate with a Chromium browser)" %
                            os.path.relpath(HEADER_OUT, ROOT))
        else:
            if int(m_size.group(1)) != ICON_SIZE or int(m_count.group(1)) != len(slots):
                problems.append("out of date: %s (size/count changed; regenerate with a Chromium browser)" %
                                os.path.relpath(HEADER_OUT, ROOT))
            elif got_slots != want_slots:
                problems.append("out of date: %s (the achievement list changed; regenerate with a Chromium browser)" %
                                os.path.relpath(HEADER_OUT, ROOT))
            elif want_svg is not None and got_svg != want_svg:
                problems.append("out of date: %s (the icon SVGs changed; regenerate with a Chromium browser)" %
                                os.path.relpath(HEADER_OUT, ROOT))
    if problems:
        for p in problems:
            print(p, file=sys.stderr)
        return 1
    print("%s and %s are up to date (%d achievements, %d unique icons)" % (
        os.path.relpath(JSON_OUT, ROOT), os.path.relpath(HEADER_OUT, ROOT), len(achievements), len(unique)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--icons", default=ICON_DIR, metavar="DIR", help="folder with the icon SVGs (default %(default)s)")
    ap.add_argument("--check", action="store_true", help="fail if any generated file is missing or out of date")
    ap.add_argument("--sheet", metavar="PNG", help="write a contact sheet of all icons")
    args = ap.parse_args(argv)
    if args.check and args.sheet:
        ap.error("--check and --sheet are separate")
    try:
        if args.check:
            return check_all(args.icons)
        if args.sheet:
            make_sheet(args.sheet, args.icons)
            print("wrote %s" % args.sheet)
            return 0
        return write_all(args.icons)
    except (ListError, IconError, BrowserError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
