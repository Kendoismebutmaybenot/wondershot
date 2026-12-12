"""BalloonKillerMarioCalcMove. Keep the game's input, collision and timer decisions."""
ADDRESSES = (0x814bc290, 0x814bc7d0)
MARK = "/* wondershot: balloon movement */"

# Body contact adds a vector every update until the five-frame countdown expires.
# Use the timer's own previous/current values, including the partial last update.
# Only adjust the two velocity copies if the original sensor test allowed the add.
DECL = r"""
extern volatile uint32_t hos_frame_seconds_bits;
static float balloon_float(Ctx *c, uint64_t at) {
    uint32_t bits = recomp_load32(c, at);
    float value;
    memcpy(&value, &bits, 4);
    return value;
}
"""
SAVE = r"""
    if (__atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED)) {
        balloon_contact = 1;
        for (int i = 0; i < 3; ++i)
            balloon_before[i] = balloon_float(c, c->x[19] + 0x40 + 4*i);
    }
"""
CONTACT = r"""
    if (balloon_contact) {
        const uint64_t node = c->x[19];
        const float prev = balloon_float(c, node + 0x8c);
        const float now = balloon_float(c, node + 0x88);
        const float step = prev - now;
        if (step >= 0 && step < 1 && prev > 0) {
            const float weight = now < 0 ? prev : step;
            for (int i = 0; i < 3; ++i) {
                const float dv = balloon_float(c, node + 0x4c + 4*i);
                const float v = balloon_before[i] + dv * weight;
                uint32_t bits;
                memcpy(&bits, &v, 4);
                recomp_store32(c, node + 0x40 + 4*i, bits);
                recomp_store32(c, node + 0x28 + 4*i, bits);
            }
        }
    }
"""

# Jet acceleration already multiplies by step. On continuation only, s0 holds
# that step and x19 still points to the node. The countdown was ticked before
# this call, so its positive remainder is the budget for the upcoming update.
JET = r"""
    if (__atomic_load_n(&hos_frame_seconds_bits, __ATOMIC_RELAXED)) {
        float step;
        memcpy(&step, c->vreg[0], 4);
        const float left = balloon_float(c, c->x[19] + 0xc4);
        if (step < 1 && left > 0 && left < step)
            memcpy(c->vreg[0], &left, 4);
    }
"""


def patch(text):
    if MARK in text:
        return text

    def insert(body, at, extra, before=False):
        if body.count(at) != 1:
            raise ValueError(f"Balloon movement anchor missing or ambiguous: {at}")
        return body.replace(at, extra + at if before else at + extra)

    for address in ADDRESSES:
        head = f"void f_{address:x}(Ctx *__restrict A64_NOESC c) {{\n"
        if text.count(head) != 1:
            raise ValueError(f"Missing or duplicate balloon function {address:x}")
        start = text.index(head)
        end = text.index("\n}\n", start)
        body = text[start:end]
        if address == 0x814bc290:
            body = insert(body, head, "    int balloon_contact = 0;\n    float balloon_before[3];\n")
            body = insert(body, "if (c->z) { goto L_814bc3a0; }\n", SAVE)
            body = insert(body, "c->x[30] = 0x814bc3a8ULL; f_801ff3d0(c);", CONTACT)
            body = MARK + DECL + body
        else:
            body = insert(body, "goto L_814bc934;", JET, before=True)
        text = text[:start] + body + text[end:]
    return text
