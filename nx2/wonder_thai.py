"""Thai for a copy that has only the game's own Thai: python -I nx2/wonder_thai.py --game <the game folder>

The game's update brought Thai (Mals/THth.Product.120, a font for the first console); the Switch 2 Edition's add-on content only
has it from version 1.2.1 on. A copy with an older add-on asks for THth.Product.110 and the Switch 2 font, which are nowhere, and
could not start in Thai. This makes those two files in thai/ from the player's own ones, and host/mods.c serves them:

- the texts: the English ones the game reads, with every message that has an official Thai text in it: the message's own, or that
  of another message with the same English. What Nintendo translated later (Bellabel Park, the Koopalings) stays English. Nothing
  is translated here.
  The add-on numbers some of the texts' control codes anew (a character's face, a pause). The two English archives of the copy say
  how: a message's codes are read in both.
- the font: the first console's archive has every font file of the Switch 2's. What is new there is the picture font in the
  Switch 2's layout and definitions for larger sizes, from the add-on's Korean or Chinese archive and Thai's own next size.

Nothing is made, and an older thai/ is removed, when the copy has all of Thai or none of it. No game text or font is in this file."""
import argparse
import os
import re
import shutil
import struct
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:   # (python -I leaves the script folder off)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mod_formats as formats  # noqa: E402

FOLDER = "thai"
FONT, OLD_FONT = "Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs", "Font/Font_THth.Nin_NX_NVN.bfarc.zs"
DONORS = ["Font/Font_%s.Nin_Ounce_NVN2.bfarc.zs" % lang for lang in ("KRko", "TWzh", "CNzh")]
MASK = "System/RegionLangMask.txt"   # (its third line is the number in the text archives' names)
TEXTS = re.compile(r"(THth|USen)\.Product\.(\d+)\.sarc\.zs\Z")


def pieces(text):
    """([the letters between a text's control codes], [the codes])"""
    letters, codes, at = [], [], 0
    for place, _, _ in formats.msbt_spots(text):
        size = 6 if text[place] == 0xF else 8 + struct.unpack_from("<H", text, place + 6)[0]
        letters.append(text[at:place])
        codes.append(text[place:place + size])
        at = place + size
    return [*letters, text[at:]], codes


def kind(code):
    return code[:6]


def messages(archive):
    """{(file, label): text} of a text archive's files"""
    out = {}
    for name, data in archive.items():
        if name.endswith(".msbt"):
            _, _, labels, texts = formats.msbt_read(data)
            out.update({(name, label): texts[i] for label, i in labels.items()})
    return out


def renumbered(old, new):
    """({a code: the codes it became}, {a code's kind: the kinds it became}), from the messages whose words did not change"""
    codes, kinds = {}, {}
    for key, text in new.items():
        if key in old:
            (was, a), (now, b) = pieces(old[key]), pieces(text)
            if was == now:
                for x, y in zip(a, b, strict=True):
                    codes.setdefault(x, set()).add(y)
                    kinds.setdefault(kind(x), set()).add(kind(y))
    return codes, kinds


def convert(thai, old, new, known):
    """A Thai text of the old archive with the codes the new one has; None when it cannot be told that they fit"""
    (was, a), (now, b), (letters, codes) = pieces(old), pieces(new), pieces(thai)
    if was == now and codes == a:
        codes = b
    else:
        own = {}
        if was == now:
            for x, y in zip(a, b, strict=True):
                own.setdefault(x, set()).add(y)
        out = []
        for c in codes:
            became = own.get(c) or known[0].get(c)
            if became is None:   # (one the English never has: its kind's new number, its own value)
                became = {k + c[6:] for k in known[1].get(kind(c), {kind(c)})}
            if len(became) != 1:
                return None
            out.append(next(iter(became)))
        codes = out
        if was != now and sorted(codes) != sorted(b):
            return None   # (another message now: it may show another number, name or colour)
    return b"".join(x + y for x, y in zip(letters, [*codes, b""], strict=True))


def merge_texts(old_english, new_english, thai):
    """(the new English archive's files with the Thai there is, messages in Thai, messages in all)"""
    was, now, have = messages(old_english), messages(new_english), messages(thai)
    known = renumbered(was, now)
    done, same = {}, {}
    for key, text in now.items():
        if key in have and key in was:
            made = convert(have[key], was[key], text, known)
            if made is not None:
                done[key] = made
                same.setdefault(text, set()).add(made)
    for key, text in now.items():
        if key not in done and len(same.get(text, ())) == 1:
            done[key] = next(iter(same[text]))
    files = {}
    for name, data in new_english.items():
        if name.endswith(".msbt"):
            head, sections, labels, texts = formats.msbt_read(data)
            texts = list(texts)
            for label, i in labels.items():
                texts[i] = done.get((name, label), texts[i])
            data = formats.msbt_write(head, sections, texts)
        files[name] = data
    return files, len(done), len(now)


def definition(like, small, size):
    """A composite font definition (FCPX) for a size between small's and like's: like's, at that size, each part's height and
    spacing between the two"""
    count, = struct.unpack_from("<I", like, 36)
    if like[:4] != b"FCPX" or len(small) != len(like) or small[36:40] != like[36:40] or 72 + 40 * count > len(like):
        raise ValueError("a font definition that is not the one this was written for")
    out = bytearray(like)
    struct.pack_into("<f", out, 28, size)
    for at in range(72, 72 + 40 * count, 40):
        struct.pack_into("<h", out, at + 2, struct.unpack_from("<h", small, at + 2)[0])
        struct.pack_into("<i", out, at + 8, (struct.unpack_from("<i", small, at + 8)[0] + struct.unpack_from("<i", like, at + 8)[0]) // 2)
    return bytes(out)


def merge_font(thai, donor):
    """The Switch 2's Thai font archive's files, from the first console's and another language's for the Switch 2"""
    files = dict(thai)
    files["font/PictureFont.bffnt"] = donor["font/PictureFont.bffnt"]
    size = {name: struct.unpack_from("<f", data, 28)[0] for name, data in donor.items() if name.endswith(".bfcpx")}
    for name in sorted(size.keys() - files.keys()):
        if name == "fcpx/MsgFontM.bfcpx":
            files[name] = definition(files["fcpx/MsgFontL.bfcpx"], files["fcpx/MsgFont.bfcpx"], size[name])
        elif name == "fcpx/NewMarioFontLL.bfcpx":
            data = bytearray(files["fcpx/NewMarioFontL.bfcpx"])
            struct.pack_into("<f", data, 28, size[name])
            files[name] = bytes(data)
        else:   # (the outline font: Latin only, one for every language)
            files[name] = donor[name]
            for font in re.findall(rb"[\w.-]+\.bf[ot]tf", donor[name]):
                if "scft/" + font.decode() not in files and font != b"nintendo_ext_003.bfttf":
                    raise ValueError("%s needs a font Thai has not" % name)
    return files


class Files:
    """The game's files as the game sees them: romfs/ (the add-on's layered in), or the .nup's through its index"""

    def __init__(self, game):
        import nup
        index = os.path.join(game, nup.ROMFS_INDEX)
        self.index = nup.IndexedRomfs(index) if os.path.isfile(index) else None
        self.root = os.path.join(game, "romfs")

    def names(self, folder):
        if self.index:
            return {name for name, is_dir in self.index.listdir(folder) if not is_dir}
        try:
            return set(os.listdir(os.path.join(self.root, folder)))
        except FileNotFoundError:
            return set()

    def read(self, rel):
        if self.index:
            return self.index.read(rel)
        with open(os.path.join(self.root, *rel.split("/")), "rb") as f:
            return f.read()

    def close(self):
        if self.index:
            self.index.close()


def generate(files, out, say=print):
    """thai/ at out when the copy has some of Thai and not all; whether it was made"""
    shutil.rmtree(out, ignore_errors=True)
    found = {m.groups() for m in map(TEXTS.match, files.names("Mals")) if m}
    fonts = {"Font/" + name for name in files.names("Font")}
    if MASK.split("/")[1] not in files.names("System"):
        return False
    lines = files.read(MASK).decode("ascii", "replace").split()
    number = next((x for x in lines if re.fullmatch(r"\d{3}", x)), None)
    olds = sorted((n for lang, n in found if lang == "THth" and n != number and ("USen", n) in found), key=int, reverse=True)
    has_texts, has_font = ("THth", number) in found, FONT in fonts
    donor = next((d for d in DONORS if d in fonts), None)
    if has_texts and has_font or not (has_texts or olds):
        return False
    if ("USen", number) not in found or not (has_font or (OLD_FONT in fonts and donor)):
        say("Thai: this copy has some of its files, but not enough of them to start the game in Thai")
        return False
    made = {}

    def archive(rel):
        return formats.sarc_read(formats.unpack(files.read(rel)))

    if not has_font:
        made[FONT] = formats.sarc_write(merge_font(archive(OLD_FONT), archive(donor)), formats.unpack(files.read(donor)))
    if not has_texts:
        name = "Mals/%s.Product.%s.sarc.zs"
        texts, thai, whole = merge_texts(archive(name % ("USen", olds[0])), archive(name % ("USen", number)), archive(name % ("THth", olds[0])))
        made[name % ("THth", number)] = formats.sarc_write(texts, formats.unpack(files.read(name % ("USen", number))))
    part = out + ".part"
    shutil.rmtree(part, ignore_errors=True)
    for rel, data in made.items():
        path = os.path.join(part, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(formats.pack(data))
    os.replace(part, out)   # (whole or not at all)
    if has_texts:
        say("Thai: its font for the Switch 2 was made from this copy's own files")
    else:
        say("Thai: this copy's add-on content has no Thai yet. The game's own Thai is used: %d of %d messages, the others in English. "
            "Add-on content 1.2.1 has all of them" % (thai, whole))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", required=True, help="the game folder (it holds romfs or wondershot_romfs.idx)")
    args = parser.parse_args(argv)
    files = Files(args.game)
    try:
        generate(files, os.path.join(args.game, FOLDER))
    finally:
        files.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
