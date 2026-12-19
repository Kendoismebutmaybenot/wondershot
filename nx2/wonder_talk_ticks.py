"""TalkWindow AINB action countdown whole-tick carry (f_8169ae30 / f_8169b030).

Above 60 FPS the action step is fractional (60/FPS): the stock fcvtzs cut at
f_8169b0bc yields 0, so the wait count at +0x24 never reaches zero and the
talk window never opens. Reuse the per-instance whole-tick carry in host/
wonder_actor_ticks.h (kind 2) so the count advances at 60 Hz of game time.
"""

ADDRESSES = (0x8169ae30, 0x8169b030)
MARK = "/* wondershot: TalkWindow countdown ticks */"
DECL = ("extern uint32_t hos_wonder_actor_ticks(uint64_t, uint32_t, uint32_t, uint32_t);\n"
        "extern void hos_wonder_actor_ticks_reset(uint64_t, uint32_t);\n")
ENTER_RESET = "    hos_wonder_actor_ticks_reset(c->x[0], 2); /* WONDER_TALK_TICK_RESET_ENTER */\n"
DONE_RESET = "    hos_wonder_actor_ticks_reset(c->x[19], 2); /* WONDER_TALK_TICK_RESET_DONE */\n"
CAST = "    c->x[9]=recomp_fp_to_int(c->vreg[0][0]&UINT64_C(0xffffffff),32,32,1,3,c->fpcr,&c->fpsr);\n"
CARRY = ("    c->x[9] = hos_wonder_actor_ticks(c->x[19], 2, (uint32_t)c->vreg[0][0], "
         "(uint32_t)c->x[9]); " + MARK + "\n")
DECREMENT = ("    { uint64_t _a=c->x[8],_b=((uint64_t)(uint32_t)(((uint32_t)(c->x[9])) << 0)),"
             "_r=_a-_b; _r&=0xFFFFFFFFULL; c->x[8]=_r; }\n")
STORE_COUNT = "    recomp_store32(c,c->x[19] + 36,c->x[8]);\n"
INIT_COUNT = "L_8169afb8:;\n" + STORE_COUNT
DONE = ("L_8169b0cc:;\n"
        "    c->x[20] = 0x1ULL;\n"
        "    c->x[20] &= 0xFFFFFFFFULL;\n")


def _span(text, address):
    head = f"void f_{address}(Ctx *__restrict A64_NOESC c) {{\n"
    if text.count(head) != 1:
        raise ValueError(f"Missing or duplicate TalkWindow function {address}")
    start = text.index(head)
    end = text.find("\nvoid f_", start + len(head))
    if end < 0:
        end = len(text)
    return start, end, head


def patch(text):
    if MARK in text:
        return text
    enter_start, enter_end, enter_head = _span(text, "8169ae30")
    done_start, done_end, done_head = _span(text, "8169b030")
    enter = text[enter_start:enter_end]
    if enter.count(INIT_COUNT) != 1:
        raise ValueError("TalkWindow enter countdown initialization changed shape")
    done = text[done_start:done_end]
    seq = CAST + DECREMENT + STORE_COUNT
    if done.count(seq) != 1 or done.count(CAST) != 1:
        raise ValueError("TalkWindow countdown cast/decrement changed shape")
    if done.count(DONE) != 1:
        raise ValueError("TalkWindow countdown completion branch changed shape")

    enter = enter.replace(enter_head, enter_head + ENTER_RESET, 1)
    done = done.replace(seq, CAST + CARRY + DECREMENT + STORE_COUNT, 1)
    done = done.replace(DONE, "L_8169b0cc:;\n" + DONE_RESET +
                        "    c->x[20] = 0x1ULL;\n"
                        "    c->x[20] &= 0xFFFFFFFFULL;\n", 1)
    pieces = sorted(((enter_start, enter_end, enter), (done_start, done_end, done)))
    for start, end, body in reversed(pieces):
        text = text[:start] + body + text[end:]

    need = ""
    if "extern uint32_t hos_wonder_actor_ticks(" not in text:
        need += DECL.splitlines(True)[0]
    if "extern void hos_wonder_actor_ticks_reset(" not in text:
        need += DECL.splitlines(True)[1]
    if need:
        header = '#include "a64.h"\n'
        if text.count(header) != 1:
            raise ValueError("Missing unique lifted header")
        text = text.replace(header, header + need, 1)
    return text
