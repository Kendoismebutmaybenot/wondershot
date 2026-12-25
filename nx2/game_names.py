"""Which numbered files the player's copy of the game opens.

Some of the game's files have a number in their name (RSDB/UIScreen.Product.121.rstbl.byml.zs), and one folder can hold several of
them: the Switch 1 game's, those of the Switch 2 Edition (110) and those of a newer add-on (121 with 1.2.1). The number is not the
same for every file: with 1.2.1 the texts are 121, the layout lists 120 and the AI's 110. The game reads its own number from
System/RegionLangMask.txt, and from System/AddressTable/Product.<number> the name it opens for each file. So does this.
"""

import os
import re
import struct

import mod_formats as formats

MASK = "System/RegionLangMask.txt"
ADDRESSES = "System/AddressTable/Product.%s.Nin_Ounce_NVN2.atbl.byml.zs"
SIZES = "System/Resource/ResourceSizeTable.Product.%s.Nin_Ounce_NVN2.rsizetable.zs"
NUMBER = re.compile(r"\.Product\.\d{3}(?=\.)")
# What reading a copy without these files, or with others, can end in
UNREADABLE = (OSError, KeyError, ValueError, IndexError, struct.error)


def plain(name):
    """A file's name without its number"""
    return NUMBER.sub(".Product", name)


def addresses(data):
    """{a name without number: the name the game opens} of an address table (a big-endian BYML: one dictionary of texts)"""
    def u32(at):
        return struct.unpack_from(">I", data, at)[0]

    def count(at, kind):
        if u32(at) >> 24 != kind:
            raise ValueError("not an address table")
        return u32(at) & 0xFFFFFF

    def texts(at):
        starts = [at + u32(at + 4 + 4 * i) for i in range(count(at, 0xC2))]
        return [data[s:data.index(0, s)].decode() for s in starts]
    if data[:2] != b"BY":
        raise ValueError("not an address table")
    keys, values, root = texts(u32(4)), texts(u32(8)), u32(12)
    pairs = [struct.unpack_from(">II", data, root + 4 + 8 * i) for i in range(count(root, 0xC1))]
    if any(key & 0xFF != 0xA0 for key, _ in pairs):
        raise ValueError("not an address table")
    return {keys[key >> 8]: values[value] for key, value in pairs}


class Names:
    """number: the game's own, as a text, or None for a copy that does not say. opens: {a name without number: the name opened}"""

    def __init__(self, read):
        self.number, self.opens = None, {}
        try:
            self.number = next(x for x in read(MASK).decode("ascii", "replace").split() if re.fullmatch(r"\d{3}", x))
            table = addresses(formats.unpack(read(ADDRESSES % self.number)))
        except (*UNREADABLE, StopIteration):
            return
        # (the table leaves the packing out: every file in it but the few plain texts is packed)
        self.opens = {k + z: v + z for k, v in table.items() for z in ("", ".zs")}

    @property
    def sizes(self):
        """The resource size table the game reads"""
        return SIZES % (self.number or "110")


def of(game):
    """The Names of a game folder: its romfs, or the .nup's through its index"""
    import nup
    index = os.path.join(game, nup.ROMFS_INDEX)
    if os.path.isfile(index):
        with nup.IndexedRomfs(index) as files:
            return Names(files.read)

    def read(name):
        with open(os.path.join(game, "romfs", *name.split("/")), "rb") as f:
            return f.read()
    return Names(read)
