"""Switch 2 RecordPosForLockOnWonder vtable entries 83816ec8 / 83816ed0."""

ADDRESSES = {0x815dd6d0, 0x815dd710, 0x815dd780}
MARK = "/* wondershot: lock-on recorder */"
ENTER = "c->x[30] = 0x815dd6ecULL; f_815dd710(c);"
UPDATE = "TAILCALL(f_815dd710);"

# calc writes a default vector before it tries to output the ring head.
# A zero tick with an empty ring must keep the last complete sample instead.
HELPER = r"""
extern uint32_t hos_wonder_actor_ticks(uint64_t, uint32_t, uint32_t, uint32_t);
extern void hos_wonder_actor_ticks_reset(uint64_t, uint32_t);
static void wonder_lockon_calc(Ctx *c, int enter) {
    const uint64_t node = c->x[0], step = c->x[1] + 8;
    if (enter) hos_wonder_actor_ticks_reset(node, 1);
    const uint32_t bits = recomp_load32(c, step);
    /* Positive float bits below 1.0. UINT32_MAX means stock timing. */
    uint32_t ticks = UINT32_MAX;
    if (bits && bits < 0x3f800000)
        ticks = enter ? 1 : hos_wonder_actor_ticks(node, 1, bits, UINT32_MAX);
    if (ticks == UINT32_MAX) {
        f_815dd710(c);
        return;
    }
    uint64_t out = 0, xy = 0;
    uint32_t z = 0;
    if (!ticks && !recomp_load32(c, node + 0x30)) {
        out = recomp_load64(c, node + 0x40) & ~UINT64_C(3);
        if (out) {
            xy = recomp_load64(c, out);
            z = recomp_load32(c, out + 8);
        }
    }
    recomp_store32(c, step, ticks ? 0x3f800000 : 0);
    f_815dd710(c);
    recomp_store32(c, step, bits);
    if (out) {
        recomp_store64(c, out, xy);
        recomp_store32(c, out + 8, z);
    }
}
"""


def patch(text):
    if MARK in text:
        return text
    for address, anchor, replacement in (
        ("815dd6d0", ENTER, ENTER.replace("f_815dd710(c)", "wonder_lockon_calc(c, 1)")),
        ("815dd780", UPDATE, "wonder_lockon_calc(c, 0);\nreturn;"),
    ):
        head = f"void f_{address}(Ctx *__restrict A64_NOESC c) {{\n"
        if text.count(head) != 1:
            raise ValueError(f"Missing or duplicate lock-on caller {address}")
        start = text.index(head)
        end = text.index("\n}\n", start)
        body = text[start:end]
        if body.count(anchor) != 1:
            raise ValueError(f"Unexpected lock-on call at {address}")
        prefix = MARK + HELPER if anchor == ENTER else ""
        text = text[:start] + prefix + body.replace(anchor, replacement) + text[end:]
    return text
