"""Guarded lifted patch for both RecordPosForLockOnWonder conversions.

One tick count is passed from the recording gate through to the ring advance.
The gameplay routines retain original FCVTAS/FP flags, capacity, counters,
loop and early-return behavior. Calls made outside the paired action are stock.
"""
import re

_MARK = "/* wondershot: lock-on sample clock */"
_CALL_RECORD = "c->x[30] = 0x815dd75cULL; f_815dd790(c);"
_CALL_ADVANCE = "c->x[30] = 0x815dd768ULL; f_815dd8c0(c);"
_ENTER = "c->x[30] = 0x815dd6ecULL; f_815dd710(c);"
_SIG = "(Ctx *__restrict A64_NOESC c)"
_FN = re.compile(r"^void f_([0-9a-f]{8})\(Ctx \*__restrict A64_NOESC c\) \{\n", re.M)

_DECL = '''/* wondershot: lock-on sample clock */
extern uint32_t hos_wonder_actor_ticks(uint64_t node, uint32_t kind, uint32_t bits, uint32_t stock);
extern void hos_wonder_actor_ticks_reset(uint64_t node, uint32_t kind);
typedef struct { uint32_t bits, count; } WonderLockOnTicks;
static void wonder_lockon_record(Ctx *c, WonderLockOnTicks *clock);
static void wonder_lockon_advance(Ctx *c, const WonderLockOnTicks *clock);
'''


def patch(s: str) -> str:
    if _MARK in s:
        return s
    starts = list(_FN.finditer(s))
    ids = {"815dd6d0", "815dd710", "815dd790", "815dd8c0"}
    selected = [(i, m) for i, m in enumerate(starts) if m[1] in ids]
    if not selected:
        return s
    if len(selected) != len(ids) or {m[1] for _, m in selected} != ids:
        raise ValueError("lock-on timing sites incomplete or duplicated")

    def one(body, old, new):
        if body.count(old) != 1:
            raise ValueError("lock-on timing anchor missing or ambiguous: " + old)
        return body.replace(old, new, 1)

    for i, m in reversed(selected):
        end = starts[i+1].start() if i+1 < len(starts) else len(s)
        # Starts also include many short native stubs. Insert wrapper directly
        # after the guarded first top-level closing brace, before any neighbors.
        last = s.find("\n}\n", m.end(), end)
        if last < 0:
            raise ValueError("lock-on timing function extent missing")
        end = last+3
        body = s[m.start():end]
        if m[1] == "815dd710":
            body = one(body, _CALL_RECORD,
                       "    WonderLockOnTicks _clock;\n" +
                       _CALL_RECORD.replace("f_815dd790(c)", "wonder_lockon_record(c, &_clock)"))
            body = one(body, _CALL_ADVANCE,
                       _CALL_ADVANCE.replace("f_815dd8c0(c)", "wonder_lockon_advance(c, &_clock)"))
        elif m[1] == "815dd6d0":
            body = one(body, _ENTER,
                       "    hos_wonder_actor_ticks_reset(c->x[19], 1);\n" + _ENTER)
        else:
            record = m[1] == "815dd790"
            target = "10" if record else "9"
            old = "    c->x[" + target + "]=recomp_fp_to_int(c->vreg[0][0]&UINT64_C(0xffffffff),32,32,1,4,c->fpcr,&c->fpsr);"
            name = "wonder_lockon_record" if record else "wonder_lockon_advance"
            qualifier = "" if record else "const "
            if record:
                extra = """
    if (clock) {
        clock->bits = (uint32_t)c->vreg[0][0];
        clock->count = hos_wonder_actor_ticks(c->x[0], 1, clock->bits, (uint32_t)c->x[10]);
        c->x[10] = clock->count;
    }"""
            else:
                extra = """
    if (clock && clock->bits == (uint32_t)c->vreg[0][0]) c->x[9] = clock->count;"""
            body = one(body, old, old+extra)
            body = one(body, m[0], f"static void {name}(Ctx *c, {qualifier}WonderLockOnTicks *clock) {{\n")
            body += f"void f_{m[1]}{_SIG} {{\n    {name}(c, 0);\n}}\n"
        if m[1] == "815dd6d0":
            body = _DECL + body
        s = s[:m.start()] + body + s[end:]
    return s

