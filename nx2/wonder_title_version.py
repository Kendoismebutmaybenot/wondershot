"""Give just the native title-screen version pane the release that built this install.
All message assets are derived locally from the player's RomFS; none are distributed.
"""
import contextlib
import os
from pathlib import Path
import re
import struct
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nup
from wonder_wide_ui import compress, decompress, sarc_nodes

MEMBER = "LayoutMsgRef/TitleRef.msbt"
LABEL = b"T_Version"
PRODUCT = re.compile(r"[A-Za-z]{4}\.Product\.\d+\.sarc\.zs\Z")
VERSION_TAG = struct.pack("<4H", 14, 10, 29, 0)


def u32(data, at=0):
    return struct.unpack_from("<I", data, at)[0]


def p32(n):
    return struct.pack("<I", n)


def title_message(msg, version):
    """Keep every unrelated string, tag and label index. Never grow the game's resource budget."""
    if msg[:10] != b"MsgStdBn\xff\xfe" or msg[12:14] != bytes((1, 3)):
        raise ValueError("unsupported title message format")
    blocks = {}
    at = 32
    for _ in range(struct.unpack_from("<H", msg, 14)[0]):
        hdr, n = msg[at:at + 16], u32(msg, at + 4)
        if at + 16 + n > len(msg):
            raise ValueError("invalid title message extent")
        blocks[hdr[:4]] = (hdr, msg[at + 16:at + 16 + n])
        at += 16 + ((n + 15) & ~15)
    labels = blocks[b"LBL1"][1]
    records = []
    slot = None
    for bucket in range(u32(labels)):
        n, pos = struct.unpack_from("<II", labels, 4 + 8 * bucket)
        for _ in range(n):
            size = labels[pos]
            end = pos + 5 + size
            records.append(labels[pos:end])
            if labels[pos+1:pos+1+size] == LABEL:
                slot = u32(labels, end-4)
            pos = end
    if slot is None:
        raise ValueError("no native title version label")
    txt = blocks[b"TXT2"][1]
    n = u32(txt)
    offsets = list(struct.unpack_from("<%dI" % n, txt, 4)) + [len(txt)]
    if slot >= n or offsets != sorted(offsets) or offsets[0] < 4 + 4*n:
        raise ValueError("invalid title text offsets")
    start, end = offsets[slot:slot+2]
    old = txt[start:end]
    if not any(old[i:i+8] == VERSION_TAG for i in range(0, len(old)-7, 2)):
        raise ValueError("unrecognized title version formatter")
    new = (version + "\0").encode("utf-16-le")
    delta = len(new) - len(old)
    text = bytearray(txt[:start] + new + txt[end:])
    for i in range(slot + 1, n):
        struct.pack_into("<I", text, 4 + 4*i, offsets[i] + delta)

    def build(label_data):
        out = bytearray(msg[:32])
        for tag, (hdr, data) in blocks.items():
            data = label_data if tag == b"LBL1" else text if tag == b"TXT2" else data
            out.extend(tag + p32(len(data)) + hdr[8:] + data)
            out.extend(b"\xab" * (-len(out) % 16))
        struct.pack_into("<I", out, 18, len(out))
        return bytes(out)

    data = build(labels)
    if len(data) > len(msg):
        # LBL1 uses hash(label) % bucket_count: one bucket is valid, including
        # for non-ASCII locales. Only 4-5 labels exist on this page. Reclaim
        # unused lookup-table space rather than enlarge any game resource.
        data = build(p32(1) + p32(len(records)) + p32(12) + b"".join(records))
    return data


def patch_archive(arc, version):
    nodes = sarc_nodes(arc)
    match = [(node, a, b) for name, node, a, b in nodes if name == MEMBER]
    if not match:
        return None
    (node, a, b), = match
    msg = title_message(arc[a:b], version)
    if len(msg) > b - a:
        # Do not give the loader a resource larger than its size-table entry.
        # Store only a genuinely identical, read-only message file once, using
        # its freed range to fit the longer title. All SFAT entries keep their
        # own name and exact logical size; no other message is re-encoded.
        head = u32(arc, 12)
        out = bytearray(arc[:head])
        seen = {}
        for _, nd, s, e in sorted(nodes, key=lambda entry: entry[2]):
            payload = msg if nd == node else arc[s:e]
            if payload not in seen:
                out.extend(bytes((s - len(out)) % 8))
                seen[payload] = len(out) - head
                out.extend(payload)
            off = seen[payload]
            struct.pack_into("<II", out, nd + 8, off, off + len(payload))
        if len(out) > len(arc):
            raise ValueError("title tag exceeds this archive's safe resource size")
        return bytes(out).ljust(len(arc), b"\0")
    out = bytearray(arc)
    out[a:b] = msg.ljust(b-a, b"\0")
    struct.pack_into("<I", out, node+12, a + len(msg) - u32(arc,12))
    return bytes(out)


def generate(game, version):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,79}", version):
        raise ValueError("invalid Wondershot version")
    game = Path(game)
    with contextlib.ExitStack() as stack:
        src = {}
        for folder, index in (("romfs", nup.ROMFS_INDEX), ("dlc", nup.DLC_INDEX)):
            if (game/index).is_file():
                ix = stack.enter_context(nup.IndexedRomfs(str(game/index)))
                for fn, is_dir in ix.listdir("Mals"):
                    if not is_dir and PRODUCT.fullmatch(fn):
                        src.setdefault(fn, []).append(lambda ix=ix, fn=fn: ix.read("Mals/" + fn))
            else:
                for path in (game/folder/"Mals").glob("*.sarc.zs"):
                    if PRODUCT.fullmatch(path.name):
                        src.setdefault(path.name, []).append(path.read_bytes)
        dest = game / "texts"
        manifest = dest / ".wondershot-title-files"
        owned = set(manifest.read_text(encoding="ascii").splitlines()) if manifest.is_file() else set()
        if not src and not owned:
            return 0
        dest.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".title-", dir=dest) as temp:
            staged = Path(temp)
            import zstandard
            for fn, readers in src.items():
                try:
                    original = decompress(readers[0]())
                    # The overlay is mount-independent. Never substitute base-game
                    # dialogue for a distinct same-named DLC language archive.
                    if any(decompress(read()) != original for read in readers[1:]):
                        print("Title version: left distinct base/add-on texts alone:", fn)
                        continue
                    arc = patch_archive(original, version)
                except (ValueError, struct.error, KeyError, IndexError, zstandard.ZstdError) as exc:
                    # A modified or future message format is not a broken game.
                    # Keep this locale's own file and continue preparing the rest.
                    print("Title version: left unsupported text archive alone:", fn, exc)
                    continue
                if arc is None:
                    continue
                name = fn.lower()
                output = dest / name
                data = compress(arc)
                if output.exists() and name not in owned and output.read_bytes() != data:
                    print("Title version: left a user-provided text override alone:", name)
                    continue
                (staged / name).write_bytes(data)
            made = {p.name for p in staged.iterdir()}
            for name in made:
                os.replace(staged / name, dest / name)
            for stale in owned - made:
                if re.fullmatch(r"[a-z]{4}\.product\.\d+\.sarc\.zs", stale):
                    (dest / stale).unlink(missing_ok=True)
            marker = staged / manifest.name
            marker.write_text("".join(name + "\n" for name in sorted(made)), encoding="ascii")
            os.replace(marker, manifest)
        return len(made)


if __name__ == "__main__":
    print("Title version: %s (%d native message archives)" % (sys.argv[2], generate(sys.argv[1], sys.argv[2])))
