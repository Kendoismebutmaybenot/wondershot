"""Climb cooldown tick gates at 802ce668/67c, strict grab checks at 80da8064/841c."""

ADDRESSES = {0x802ce620}
MARK = "/* wondershot: climb cooldown */"
HEAD = "void f_802ce620(Ctx *__restrict A64_NOESC c) {\n"
CHECK = "c->x[30] = 0x802ce688ULL; f_802ce6f0(c);"
FIX = r"""
    /* Both native timer paths have joined. Reset current and previous as
       in 80da8020-30, keeping the rate and all other component state. */
    for (unsigned offset = 0x6c; offset <= 0x78; offset += 12) {
        const uint64_t timer = c->x[19] + offset;
        const uint32_t left = recomp_load32(c, timer);
        /* Positive binary32 through FLT_EPSILON, exactly the stopped range. */
        if (left && left <= 0x34000000u) {
            const uint32_t rate = recomp_load32(c, timer + 8);
            if (rate > 0x80000000u && rate < 0xff800000u)
                recomp_store64(c, timer, 0);
        }
    }
"""


def patch(text):
    if MARK in text:
        return text
    if text.count(HEAD) != 1:
        raise ValueError("Missing or duplicate climb update")
    start = text.index(HEAD)
    end = text.index("\n}\n", start)
    body = text[start:end]
    for anchor in (CHECK, "0x802ce6c8ULL; f_801ff3d0(c);", "0x802ce6d0ULL; f_801ff3d0(c);"):
        if body.count(anchor) != 1:
            raise ValueError(f"Unexpected climb timer path: {anchor}")
    return text[:start] + MARK + "\n" + body.replace(CHECK, FIX + CHECK) + text[end:]
