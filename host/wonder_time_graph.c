/* Behaviour graphs (AINB). A Sequential (f_8004ae90) and a Repeat in its one-a-frame mode (f_8079ba40) go at most one child per
   update, so a loop of instant children (the graphs' frame counters) runs fps / 60 times too fast. Above 60 fps they step only on
   the updates that complete a 60 Hz frame. Until then the finished child is not run again, as after the step, so its write is
   neither repeated nor lost. A send followed by a reply check is not held (after_send). At ratio 1 every update has a tick and
   nothing changes. At 30 fps they still step once per update. */
#include "hos.h"
#include "wonder_time.h"
#include <math.h>
#include <stdatomic.h>
#include <string.h>

/* ---- what a Set / Add node's value is made of, read from the graph's own file (AINB) in memory ----
   The node's object leads to it: node+8 the context, +0x10 the resource, whose +0x10 is the file and +0x48 its node records.
   Everything read is checked (magic, version, counts, the records' address); anything unexpected leaves the node alone. */
#define VERDICT_READ 0x80u   /* the file was understood */
#define VERDICT_UNREAD 1u    /* it was not: the node is left alone */
#define VERDICT_STEP 2u      /* the value uses a step or frame time already, or comes from the calling graph */
/* What to do with a per-update blackboard Set that accumulates into its own key above 60 fps. */
enum { F_LEAVE, F_GATE, F_ADD, F_DECAY, F_EXB, F_LERP, F_CHASE };
#define FORM(v) ((v) >> 8 & 7u)
#define LAYOUT(v) ((v) >> 11 & 3u)   /* which math node class: where its inputs are */
#define SELF_B(v) ((v) >> 13 & 1u)   /* the key is read by InputB */
#define MATH_NODE(v) ((v) >> 16)
static const struct { const char *name; uint8_t a, b, sign; } math_class[] = {
    {"QueryMathSubF32", 0x28, 0x30, 1},        /* and ...Custom: f_8134c900, f_80c3a640 */
    {"QueryGameMathAddF32", 0x20, 0x28, 0},    /* f_80c39530 */
    {"QueryMathDivF32", 0x28, 0x30, 2},        /* f_8134cba0 */
};
enum { OP_ADD, OP_SUB, OP_DIV };

enum { P_INT, P_BOOL, P_FLOAT, P_STRING, P_VEC, P_PTR, P_TYPES };
enum { BB_STRING, BB_S32, BB_U32, BB_F32, BB_BOOL, BB_VEC, BB_PTR, BB_TYPES };
static const uint8_t io_size[P_TYPES] = {0x10, 0x10, 0x10, 0x10, 0x18, 0x14};
static const uint8_t property_size[P_TYPES] = {0xc, 0xc, 0xc, 0xc, 0x14, 0xc};
static const uint8_t bb_of[P_TYPES] = {BB_S32, BB_BOOL, BB_F32, BB_STRING, BB_VEC, BB_PTR};

typedef struct {
    Ctx *c;
    uint64_t file, pool, records;
    uint32_t nodes;
    char key[64];
    int self, arith, impure, step, broken, count, power;
    int adds, other, first_self, nreads, chases;
    float chase_step;                 /* the constant third argument of Chase, 0 when it is not one */
    char keys[8][64];                 /* the other blackboard keys the value reads */
    uint16_t seen[96];
} Graph;

static uint32_t u8(Graph *g, uint64_t at) { return recomp_load8(g->c, at); }
static uint32_t u16(Graph *g, uint64_t at) { return recomp_load16(g->c, at); }
static uint32_t u32(Graph *g, uint64_t at) { return recomp_load32(g->c, at); }

static void text(Graph *g, uint64_t pool, uint32_t offset, char *out, int size) {
    int i = 0;
    if (offset < 0x400000)
        for (; i < size - 1; i++)
            if (!(out[i] = (char)u8(g, pool + offset + i))) break;
    if (i == size - 1) g->broken = 1;   /* longer than anything compared here */
    out[i] = 0;
}
static int starts(const char *s, const char *prefix) { return !strncmp(s, prefix, strlen(prefix)); }
/* Query nodes that move their `from` input toward a target by a fraction once per update, with no step. Offsets of their
   inputs: the current value, the fraction, and for LerpAngleDir the largest and smallest move and the distance that snaps. */
static const struct { const char *name, *from; uint8_t at, k, most, least, snap; float wrap; } lerp_class[] = {
    {"LerpFloat", "FromF32", 0x20, 0x30, 0, 0, 0, 0.0f},                                     /* 0x817e3280 */
    {"QueryApproarchLudwigThunderRot360", "ThunderRot360", 0x30, 0x28, 0, 0, 0, 360.0f},     /* f_817f3160 */
    {"LerpAngleDir", "FromAngle", 0x28, 0x20, 0x40, 0x48, 0x50, 6.2831855f},                 /* f_817e2e60, radians */
};
static int lerp_of(const char *name) {
    for (unsigned k = 0; k < sizeof lerp_class / sizeof *lerp_class; k++)
        if (starts(name, lerp_class[k].name)) return (int)k;
    return -1;
}
static int step_name(const char *s) {
    return strstr(s, "StepRate") || strstr(s, "VFR") || strstr(s, "FrameDelta") || strstr(s, "DeltaTime") || strstr(s, "DeltaFrame");
}
static void reads(Graph *g, const char *name) {
    const int self = g->key[0] && !strcmp(name, g->key);
    if (!g->nreads++) g->first_self = self;
    if (self) {
        g->self = 1;
        return;
    }
    for (int i = 0; i < 8; i++) {
        if (!strcmp(g->keys[i], name)) return;
        if (!g->keys[i][0]) { memcpy(g->keys[i], name, strlen(name) + 1); return; }
    }
}
static void reads_blackboard(Graph *g, int type, uint32_t index) {
    const uint64_t bb = g->file + u32(g, g->file + 0x20);
    uint32_t before = 0;
    for (int t = 0; t < type; t++) before += u16(g, bb + 8 * t);
    if (index >= u16(g, bb + 8 * type)) { g->broken = 1; return; }
    char name[64];
    text(g, g->pool, u32(g, bb + 8 * BB_TYPES + 8 * (before + index)) & 0x3fffff, name, sizeof name);
    reads(g, name);
}

/* one EXB command: instructions of 8 bytes, `first` .. `first + n` */
static void command(Graph *g, uint64_t exb, int32_t first, uint32_t n) {
    static const char *const pure[] = {"ClampMinMax", "Max(", "Min(", "Abs(", "CastToFloat", "CastIntToFloat", "CastToInt",
        "CastFloatToInt", "Sin(", "Cos(", "Sqrt(", "Pow(", "IsEnter", "GetX(", "GetY(", "(Vector3F).Length", "(Vector3F).Normalize"};
    const uint64_t code = exb + u32(g, exb + 0x1c), signatures = exb + u32(g, exb + 0x20), pool = exb + u32(g, exb + 0x28);
    if (first < 0) return;
    if (n > 512 || (uint32_t)first + n > u32(g, code)) { g->broken = 1; return; }
    struct { uint16_t at, value; } imm[8] = {{0, 0}};
    unsigned next = 0;
    struct { uint32_t at; float value; } known[8];   /* float constants in the expression's memory */
    unsigned knowns = 0;
    for (uint32_t i = 0; i < n; i++) {
        const uint64_t at = code + 4 + 8 * ((uint32_t)first + i);
        const uint32_t op = u8(g, at);
        if (u8(g, at + 1) == 5 && u8(g, at + 2) == 2 && op != 0x1b) {   /* float GMem[a] = or /= b */
            const uint32_t to = u16(g, at + 4), from = u8(g, at + 3);
            unsigned k = 0;
            while (k < knowns && known[k].at != to) k++;
            float imm_value = 0.0f;
            if (from == 3) {
                const uint32_t bits = u32(g, exb + u32(g, exb + 0x24) + u16(g, at + 6));
                memcpy(&imm_value, &bits, 4);
            }
            if (op == 2 && from == 3) {
                if (k == knowns && knowns < 8) knowns++;
                if (k < knowns) known[k].at = to, known[k].value = imm_value;
            } else if (k < knowns) {
                known[k].value = op == 8 && from == 3 ? known[k].value / imm_value : 0.0f;
            }
        }
        if (op == 2 && u8(g, at + 1) == 3 && u8(g, at + 2) == 2 && u8(g, at + 3) == 0) {   /* store int GMem[a], int b */
            imm[next].at = (uint16_t)u16(g, at + 4), imm[next].value = (uint16_t)u16(g, at + 6);
            next = (next + 1) & 7;
        } else if ((op >= 5 && op <= 0xd)) {
            g->arith = 1;
            if (op <= 6) g->adds++; else g->other = 1;
        } else if (op == 0x1b) {   /* call: u16 where its arguments are, u32 which function */
            const uint32_t args = u16(g, at + 2), which = u32(g, at + 4);
            char name[96];
            if (which >= u32(g, signatures)) { g->broken = 1; return; }
            text(g, pool, u32(g, signatures + 4 + 4 * which), name, sizeof name);
            if (starts(name, "GetBBCode")) {
                const int type = starts(name + 9, "Float") ? BB_F32 : starts(name + 9, "Int") ? BB_S32 :
                                 starts(name + 9, "Bool") ? BB_BOOL : starts(name + 9, "Vector3F") ? BB_VEC :
                                 starts(name + 9, "String") ? BB_STRING : -1;
                int found = 0;
                for (unsigned k = 1; k <= 8 && type >= 0; k++)
                    if (imm[(next - k) & 7].at == args) { reads_blackboard(g, type, imm[(next - k) & 7].value); found = 1; break; }
                if (!found) g->impure = 1;
                continue;
            }
            if (starts(name, "Chase(")) {
                for (unsigned k = 0; k < knowns; k++)
                    if (known[k].at == args + 8) g->chase_step = known[k].value;
                g->chases++;
                g->arith = 1;
                continue;
            }
            g->other = 1;
            if (starts(name, "Pow(")) g->power = 1;
            if (step_name(name)) { g->step = 1; continue; }
            unsigned k = 0;
            while (k < sizeof pure / sizeof *pure && !starts(name, pure[k])) k++;
            if (k == sizeof pure / sizeof *pure) g->impure = 1;
        } else if (op != 1 && op != 2) {
            g->other = 1;
        }
    }
}
static void expression(Graph *g, uint32_t index) {
    const uint32_t at = u32(g, g->file + 0x44);
    const uint64_t exb = g->file + at;
    if (!at || u32(g, exb) != 0x20425845u /* "EXB " */ || u32(g, exb + 4) < 2) { g->broken = 1; return; }
    const uint64_t table = exb + u32(g, exb + 0x18);
    if (index >= u32(g, table)) { g->broken = 1; return; }
    const uint64_t record = table + 4 + 0x1c * (uint64_t)index;
    command(g, exb, (int32_t)u32(g, record), u32(g, record + 4));
    command(g, exb, (int32_t)u32(g, record + 8), u32(g, record + 12));
}

static void walk_node(Graph *g, uint32_t index, int depth);
static void walk_source(Graph *g, uint64_t source, int type, int depth) {
    const int from = (int16_t)u16(g, source), out = (int16_t)u16(g, source + 2);
    const uint32_t flags = u32(g, source + 4);
    if (from <= -100) {   /* several sources */
        const uint64_t list = g->file + u32(g, g->file + 0x38) + 8 * (uint64_t)(-100 - from);
        if (depth > 16 || out < 0 || out > 32) { g->broken = 1; return; }
        for (int i = 0; i < out; i++) walk_source(g, list + 8 * i, type, depth + 1);
        return;
    }
    if ((flags & 0xc2000000u) == 0xc2000000u)
        expression(g, flags & 0xffff);
    else if (flags & 0xc2000000u)
        reads_blackboard(g, (flags >> 26 & 3) ? BB_VEC : bb_of[type], flags & 0xffff);
    if (from >= 0) walk_node(g, (uint32_t)from, depth + 1);
}

/* math that only computes from its inputs; *arith: it combines numbers */
static int pure_node(const char *name, int *arith) {
    if (lerp_of(name) >= 0) return *arith = 1;
    static const char *const math[] = {"QueryGameMathAdd", "QueryGameMathSub", "QueryGameMathMul", "QueryGameMathDiv",
        "QueryMathAdd", "QueryMathSub", "QueryMathMul", "QueryMathDiv"};
    static const char *const other[] = {"QueryMathSurplus", "QueryMathAbs", "MathfClamp", "MathiClamp", "MaxF32", "CeilF32",
        "CastIntToFloat", "CastFloatToInt", "MakeVectorFromFloats", "Vector3fGetElements", "FloatToVector", "ScaleVector3f",
        "NormalizeVector", "QueryVec3fHadamard", "GetF32SignReversal", "TernaryOperatorF32", "TernaryOperatorS32",
        "QueryCompareFloat", "QueryCompareInt", "BoolAnd", "QueryCalcNearAngleDir", "QueryF32SignInt"};
    for (unsigned k = 0; k < sizeof math / sizeof *math; k++)
        if (starts(name, math[k])) return *arith = 1;
    for (unsigned k = 0; k < sizeof other / sizeof *other; k++)
        if (starts(name, other[k])) return 1;
    return 0;
}

static uint64_t record_of(const Graph *g, uint32_t index) { return g->records + 0x3c * (uint64_t)index; }

/* a node's input `i` of `type`: the record in the file's input table */
static uint64_t input_at(Graph *g, int type, uint32_t i) {
    return g->file + u32(g, g->file + u32(g, g->file + 0x34) + 8 * type) + io_size[type] * (uint64_t)i;
}

/* every property and input of a node; `key_name` (a string input "BlackboardKey") is not part of the value */
static void walk_params(Graph *g, uint32_t index, int depth) {
    const uint64_t block = g->file + u32(g, record_of(g, index) + 0x14);
    const uint64_t properties = g->file + u32(g, g->file + 0x2c);
    for (int type = 0; type < P_TYPES; type++) {
        const uint32_t base = u32(g, block + 8 * type), n = u32(g, block + 8 * type + 4);
        if (n > 32) { g->broken = 1; return; }
        for (uint32_t i = 0; i < n; i++) {
            const uint64_t p = g->file + u32(g, properties + 4 * type) + property_size[type] * (uint64_t)(base + i);
            const uint32_t flags = u32(g, p + (type == P_PTR ? 8 : 4));
            if ((flags & 0xc2000000u) == 0xc2000000u)
                expression(g, flags & 0xffff);
            else if (flags & 0xc2000000u)
                reads_blackboard(g, (flags >> 26 & 3) ? BB_VEC : bb_of[type], flags & 0xffff);
        }
    }
    for (int type = 0; type < P_TYPES; type++) {
        const uint32_t base = u32(g, block + 48 + 16 * type), n = u32(g, block + 48 + 16 * type + 4);
        if (n > 32) { g->broken = 1; return; }
        for (uint32_t i = 0; i < n; i++) {
            const uint64_t p = input_at(g, type, base + i);
            if (type == P_STRING) {
                char name[64];
                text(g, g->pool, u32(g, p), name, sizeof name);
                if (!strcmp(name, "BlackboardKey")) continue;
            }
            walk_source(g, p + (type == P_PTR ? 8 : 4), type, depth);
        }
    }
}

/* the constant string named `BlackboardKey` among a node's properties or inputs, "" when it has none or it is computed */
static void blackboard_key(Graph *g, uint32_t index, char *out, int size) {
    const uint64_t block = g->file + u32(g, record_of(g, index) + 0x14);
    const uint64_t properties = g->file + u32(g, g->file + 0x2c);
    char name[64];
    out[0] = 0;
    uint32_t base = u32(g, block + 8 * P_STRING), n = u32(g, block + 8 * P_STRING + 4);
    for (uint32_t i = 0; i < n && i < 32; i++) {
        const uint64_t p = g->file + u32(g, properties + 4 * P_STRING) + property_size[P_STRING] * (uint64_t)(base + i);
        text(g, g->pool, u32(g, p), name, sizeof name);
        if (!strcmp(name, "BlackboardKey") && !(u32(g, p + 4) & 0xc2000000u)) text(g, g->pool, u32(g, p + 8), out, size);
    }
    base = u32(g, block + 48 + 16 * P_STRING), n = u32(g, block + 48 + 16 * P_STRING + 4);
    for (uint32_t i = 0; i < n && i < 32; i++) {
        const uint64_t p = input_at(g, P_STRING, base + i);
        text(g, g->pool, u32(g, p), name, sizeof name);
        if (strcmp(name, "BlackboardKey")) continue;
        out[0] = 0;
        if ((int16_t)u16(g, p + 4) == -1 && !(u32(g, p + 8) & 0xc2000000u)) text(g, g->pool, u32(g, p + 12), out, size);
    }
}

static void walk_node(Graph *g, uint32_t index, int depth) {
    for (int i = 0; i < g->count; i++)
        if (g->seen[i] == index) return;
    if (index >= g->nodes || depth > 16 || g->count >= (int)(sizeof g->seen / sizeof *g->seen)) { g->broken = 1; return; }
    g->seen[g->count++] = (uint16_t)index;
    const uint64_t record = record_of(g, index);
    const uint32_t type = u16(g, record);
    char name[96];
    text(g, g->pool, u32(g, record + 8), name, sizeof name);
    if (step_name(name)) g->step = 1;
    if (strstr(name, "Pow")) g->power = 1;
    if (type == 20) {                              /* Element_Expression */
    } else if (type >= 100 && type < 200) {        /* an input of a module: the calling graph's value, not seen from here */
        g->step = 1;
    } else if (type != 0) {
        g->impure = 1;
    } else if ((starts(name, "Get") && (strstr(name, "FromBlackboard") || strstr(name, "FromLocalBlackboard")))) {
        char key[64];
        blackboard_key(g, index, key, sizeof key);
        if (!key[0]) g->impure = 1;
        reads(g, key);
    } else if (!(starts(name, "Get") && strstr(name, "ActorLinkFromBlackBoard")) && !pure_node(name, &g->arith)) {
        g->impure = 1;
    }
    walk_params(g, index, depth);
}

static const char *const sets[] = {"SetS32ToBlackboard", "SetF32ToBlackboard", "SetVec3fToBlackBoard",
    "SetS32ToLocalBlackboard", "SetF32ToLocalBlackboard", "SetVec3fToLocalBlackboard", "AddF32ToLocalBlackboard"};
static unsigned set_kind(Graph *g, uint32_t index) {
    char name[96];
    text(g, g->pool, u32(g, record_of(g, index) + 8), name, sizeof name);
    unsigned k = 0;
    while (k < sizeof sets / sizeof *sets && strcmp(name, sets[k])) k++;
    return k;
}

/* How the node's own key reaches a value: not at all, by copying only, in a recognised accumulation, or under other math. */
enum { R_NONE, R_COPY, R_FORM, R_OTHER };
typedef struct { unsigned form, layout, self_b, node; } Form;

static int trace_node(Graph *g, uint32_t index, int depth, Form *f);
static int under_math(int r) { return r >= R_FORM ? R_OTHER : r; }

/* an expression alone: what it reads and does (g's own key) */
static Graph alone(const Graph *g, uint32_t index) {
    Graph e = {.c = g->c, .file = g->file, .pool = g->pool, .records = g->records, .nodes = g->nodes};
    memcpy(e.key, g->key, sizeof e.key);
    expression(&e, index);
    return e;
}
/* the key plus or minus one other value, nothing else */
static int plain_add(const Graph *e) { return e->adds == 1 && !e->other && e->first_self && !e->broken; }

static int trace_source(Graph *g, uint64_t source, int type, int depth, Form *f) {
    const int from = (int16_t)u16(g, source);
    const uint32_t flags = u32(g, source + 4);
    if (depth > 12) { g->broken = 1; return R_OTHER; }
    if (from <= -100) {   /* several sources */
        Graph all = *g;
        all.self = 0, all.count = 0;
        walk_source(&all, source, type, depth);
        return all.self ? R_OTHER : R_NONE;
    }
    if ((flags & 0xc2000000u) == 0xc2000000u) {
        const Graph e = alone(g, flags & 0xffff);
        const int below = from >= 0 ? trace_node(g, (uint32_t)from, depth + 1, f) : R_NONE;
        if (e.self && e.chases) {
            /* Chase(key, target, constant): the key is the value chased, nothing else reads it */
            if (e.chases != 1 || !e.first_self || e.adds || e.broken || !(e.chase_step > 0.0f && e.chase_step < 1.0f))
                return R_OTHER;
            f->form = F_CHASE, f->node = (unsigned)(e.chase_step * 65536.0f + 0.5f);
            return R_FORM;
        }
        if (e.self && e.arith) {
            if (!plain_add(&e)) return R_OTHER;
            f->form = F_EXB;
            return R_FORM;
        }
        if (e.arith) return below ? R_OTHER : R_NONE;
        return e.self && below < R_COPY ? R_COPY : below;   /* an expression that only clamps or copies */
    }
    if (flags & 0xc2000000u) {
        Graph one = *g;
        one.self = 0;
        reads_blackboard(&one, (flags >> 26 & 3) ? BB_VEC : bb_of[type], flags & 0xffff);
        return one.self ? R_COPY : R_NONE;
    }
    return from >= 0 ? trace_node(g, (uint32_t)from, depth + 1, f) : R_NONE;
}

static int trace_node(Graph *g, uint32_t index, int depth, Form *f) {
    if (index >= g->nodes || depth > 12) { g->broken = 1; return R_OTHER; }
    const uint64_t record = record_of(g, index);
    const uint32_t node_type = u16(g, record);
    char name[96];
    text(g, g->pool, u32(g, record + 8), name, sizeof name);
    if (starts(name, "Get") && (strstr(name, "FromBlackboard") || strstr(name, "FromLocalBlackboard"))) {
        char key[64];
        blackboard_key(g, index, key, sizeof key);
        return !strcmp(key, g->key) ? R_COPY : R_NONE;
    }
    unsigned cls = 0;
    while (cls < sizeof math_class / sizeof *math_class && !starts(name, math_class[cls].name)) cls++;
    const int math = cls < sizeof math_class / sizeof *math_class, clamp = starts(name, "MathfClamp");
    const int lerp = lerp_of(name);
    int from_value = R_NONE, lerp_other = R_NONE;
    const uint64_t block = g->file + u32(g, record + 0x14);
    int most = R_NONE, a = R_NONE, b = R_NONE, value = R_NONE;
    Form inner = {0};
    if (node_type == 20) {                           /* Element_Expression: the math is in a property */
        const uint64_t properties = g->file + u32(g, g->file + 0x2c);
        for (int type = 0; type < P_TYPES; type++) {
            const uint32_t base = u32(g, block + 8 * type), n = u32(g, block + 8 * type + 4);
            for (uint32_t i = 0; i < n && i < 32; i++) {
                const uint64_t p = g->file + u32(g, properties + 4 * type) + property_size[type] * (uint64_t)(base + i);
                const uint32_t flags = u32(g, p + (type == P_PTR ? 8 : 4));
                if ((flags & 0xc2000000u) != 0xc2000000u) continue;
                const Graph e = alone(g, flags & 0xffff);
                if (!e.self) continue;
                if (!plain_add(&e)) return e.arith ? R_OTHER : R_COPY;
                f->form = F_EXB;
                return R_FORM;
            }
        }
    }
    for (int type = 0; type < P_TYPES; type++) {
        const uint32_t base = u32(g, block + 48 + 16 * type), n = u32(g, block + 48 + 16 * type + 4);
        for (uint32_t i = 0; i < n && i < 32; i++) {
            const uint64_t p = input_at(g, type, base + i);
            char input[64];
            text(g, g->pool, u32(g, p), input, sizeof input);
            if (!strcmp(input, "BlackboardKey")) continue;
            Form found = {0};
            const int r = trace_source(g, p + (type == P_PTR ? 8 : 4), type, depth, &found);
            if (lerp >= 0 && !strcmp(input, lerp_class[lerp].from)) from_value = r;
            else if (lerp >= 0 && r) lerp_other = r;
            if (math && !strcmp(input, "InputA")) a = r;
            if (math && !strcmp(input, "InputB")) b = r;
            if (clamp && !strcmp(input, "F32")) value = r, inner = found;
            else if (clamp && r) return R_OTHER;     /* the key is a bound */
            if (r > most) most = r, inner = clamp ? inner : found;
        }
    }
    if (lerp >= 0) {
        /* LerpAngleDir's direction and target may look at the current angle too */
        if (from_value == R_COPY && (lerp_class[lerp].most || !lerp_other)) {
            f->form = F_LERP, f->layout = (unsigned)lerp, f->node = index;
            return R_FORM;
        }
        return most ? R_OTHER : R_NONE;
    }
    if (clamp) {
        *f = inner;
        return value == R_FORM && inner.form == F_DECAY ? R_OTHER : value;
    }
    if (math) {
        const unsigned op = math_class[cls].sign;
        if (a == R_COPY && !b) {
            f->form = op == OP_DIV ? F_DECAY : F_ADD, f->layout = cls, f->self_b = 0, f->node = index;
            return R_FORM;
        }
        if (b == R_COPY && !a && op == OP_ADD) {
            f->form = F_ADD, f->layout = cls, f->self_b = 1, f->node = index;
            return R_FORM;
        }
        return a || b ? R_OTHER : R_NONE;
    }
    static const char *const copies[] = {"MakeVectorFromFloats", "Vector3fGetElements", "FloatToVector", "CastIntToFloat",
        "CastFloatToInt", "TernaryOperator"};
    for (unsigned k = 0; k < sizeof copies / sizeof *copies; k++)
        if (starts(name, copies[k])) return under_math(most);
    return most ? R_OTHER : R_NONE;
}

/* the Set's value input: the one that is not the key's name; 0 when there is none */
static uint64_t value_input(Graph *g, uint32_t index, int *type) {
    const uint64_t block = g->file + u32(g, record_of(g, index) + 0x14);
    for (int t = 0; t < P_TYPES; t++) {
        const uint32_t base = u32(g, block + 48 + 16 * t), n = u32(g, block + 48 + 16 * t + 4);
        for (uint32_t i = 0; i < n && i < 32; i++) {
            const uint64_t p = input_at(g, t, base + i);
            char name[64];
            text(g, g->pool, u32(g, p), name, sizeof name);
            if (!strcmp(name, "BlackboardKey")) continue;
            *type = t;
            return p + (t == P_PTR ? 8 : 4);
        }
    }
    return 0;
}

/* Looks at what writes the keys the value reads. A writer that scales by a step makes this a per-update amount already
   (STEP). A writer that only copies another key the value also reads makes their difference a per-update amount (LEAVE). */
static unsigned writers(const Graph *g) {
    unsigned found = 0;
    for (uint32_t i = 0; i < g->nodes && i < 4096; i++) {
        Graph w = {.c = g->c, .file = g->file, .pool = g->pool, .records = g->records, .nodes = g->nodes};
        if (set_kind(&w, i) >= 6) continue;
        char key[64];
        blackboard_key(&w, i, key, sizeof key);
        int k = 0;
        while (k < 8 && g->keys[k][0] && strcmp(g->keys[k], key)) k++;
        if (k == 8 || !g->keys[k][0]) continue;
        memcpy(w.key, key, sizeof w.key);
        w.seen[w.count++] = (uint16_t)i;
        walk_params(&w, i, 0);
        if (w.broken) continue;
        if (w.step && !w.power) found |= VERDICT_STEP;
        if (!w.arith && !w.self && w.keys[0][0] && !w.keys[1][0])
            for (int j = 0; j < 8; j++)
                if (!strcmp(g->keys[j], w.keys[0])) found |= 1u << 31;
    }
    return found;
}

static uint32_t classify(Graph *g, uint32_t index) {
    const unsigned k = set_kind(g, index);
    if (k == sizeof sets / sizeof *sets) return VERDICT_READ;
    blackboard_key(g, index, g->key, sizeof g->key);
    g->seen[g->count++] = (uint16_t)index;
    walk_params(g, index, 0);
    if (g->broken) return 0;
    uint32_t verdict = VERDICT_READ | (g->step ? VERDICT_STEP : 0);
    if (k >= 6 || !g->self || !g->arith || g->impure || g->step) return verdict;
    const unsigned written = writers(g);
    if (written & VERDICT_STEP) return verdict | VERDICT_STEP;
    if (written >> 31) return verdict;
    if (k == 0 || k == 3) return verdict | F_GATE << 8;   /* integers count whole frames */
    int type = 0;
    const uint64_t source = value_input(g, index, &type);
    Form f = {0};
    const int r = source ? trace_source(g, source, type, 0, &f) : R_OTHER;
    if (g->broken) return 0;
    if (r < R_FORM) return r == R_NONE && !source ? verdict | F_GATE << 8 : verdict;
    /* a form without a node holding the old value is only scaled in the actor's blackboard (k 1): its store is hooked */
    if (r != R_FORM || (k != 1 && (k != 4 || f.form == F_EXB || f.form == F_CHASE))) return verdict | F_GATE << 8;
    return verdict | f.form << 8 | f.layout << 11 | f.self_b << 13 | (uint32_t)f.node << 16;
}

/* Verdicts by node, one word each (tag and verdict together: no lock, no torn entry). The tag holds the node's GUID and where
   it lies, so a graph loaded where another was is read again. */
static _Atomic uint64_t verdicts[4096];

/* the graph a node object is part of, and its index there; 0 when the file is not one this reads */
static int graph_of(Ctx *c, uint64_t node, Graph *g, uint32_t *index) {
    const uint64_t context = recomp_load64(c, node + 8);
    if (!context) return 0;
    const uint64_t resource = recomp_load64(c, context + 0x10);
    if (!resource) return 0;
    *g = (Graph){.c = c, .file = recomp_load64(c, resource + 0x10), .records = recomp_load64(c, resource + 0x48)};
    *index = recomp_load16(c, node + 0x1c);
    if (!g->file || u32(g, g->file) != 0x20424941u /* "AIB " */ || u32(g, g->file + 4) != 0x408) return 0;
    g->nodes = u32(g, g->file + 0x10);
    const uint32_t commands = u32(g, g->file + 0xc);
    if (*index >= g->nodes || commands > 4096 || g->records != g->file + 0x74 + 0x18 * (uint64_t)commands) return 0;
    g->pool = g->file + u32(g, g->file + 0x24);
    return 1;
}

static uint32_t node_verdict(Ctx *c, uint64_t node) {
    Graph g;
    uint32_t index;
    if (!graph_of(c, node, &g, &index)) return 0;
    const uint64_t record = record_of(&g, index);
    uint64_t tag = recomp_load64(c, record + 0x2c) ^ recomp_load64(c, record + 0x34) * 0x9e3779b97f4a7c15ull;
    tag = (tag ^ record ^ (uint64_t)u32(&g, record + 0x14) << 32) * 0xff51afd7ed558ccdull;
    tag ^= tag >> 29;
    _Atomic uint64_t *slot = &verdicts[tag >> 8 & 4095];
    const uint64_t held = atomic_load_explicit(slot, memory_order_relaxed);
    if (held >> 32 == tag >> 32 && (uint32_t)held) return (uint32_t)held;
    uint32_t verdict = classify(&g, index);
    if (!verdict) verdict = VERDICT_UNREAD;   /* kept too: a file that is not understood is not walked again every update */
    atomic_store_explicit(slot, (tag & ~0xffffffffull) | verdict, memory_order_relaxed);
    return verdict;
}

/* AINB 0x408: ten (count, start) pairs followed by offsets grouped by plug type.
   Type 2 runs children, type 0 connects the condition read by a selector or BoolToSuccess. */
static uint64_t graph_plugs(Graph *g, uint32_t index) {
    return g->file + u32(g, record_of(g, index) + 0x14) + 24 * P_TYPES;
}

static uint32_t plug_target(Graph *g, uint64_t plugs, unsigned type, unsigned i) {
    if (type == 2) i += u8(g, plugs) + u8(g, plugs + 2);
    return u32(g, g->file + u32(g, plugs + 20 + 4 * (uint64_t)i));
}

static int is_send_name(const char *name) {
    return strstr(name, "SendMessage") || strstr(name, "SendMsg");
}
static int is_reply_name(const char *name) {
    return !strcmp(name, "IsReceiveMessage") || !strcmp(name, "BossLarryIsReadyExitPedestal") ||
           !strcmp(name, "IsReceiveMsgEndAttackPincerBlock3rd") || !strcmp(name, "GetPincerBlockEndBreakMsgInfo");
}
/* Lemmy's riding manager enters a setup Parallel followed by its receive
   sequence. Do not consider arbitrary future waits part of the handoff. */
static int riding_setup(Graph *g, uint32_t index) {
    if (index >= g->nodes || u16(g, record_of(g, index)) != 3) return 0;
    const uint64_t plugs = graph_plugs(g, index);
    if (u8(g, plugs + 4) != 2) return 0;
    const uint32_t module = plug_target(g, plugs, 2, 1);
    if (module >= g->nodes) return 0;
    char name[64];
    text(g, g->pool, u32(g, record_of(g, module) + 8), name, sizeof name);
    return !strcmp(name, "_LocalModule_3512cb401c83.module");
}

/* Follow the conditions evaluated on entry and the actions of a Parallel,
   never the possible outcomes of a Branch. Bound both depth and total work
   because a graph can reference the same subgraph through many inputs. */
static int message_tree(Graph *g, uint32_t index, int reply, unsigned depth, unsigned *left) {
    if (index >= g->nodes || !depth || !*left) return 0;
    --*left;
    const uint64_t record = record_of(g, index);
    char name[96];
    text(g, g->pool, u32(g, record + 8), name, sizeof name);
    if (reply ? is_reply_name(name) : is_send_name(name)) return 1;
    const unsigned type = u16(g, record);
    const uint64_t plugs = graph_plugs(g, index);
    const unsigned plug = type == 3 || (reply && type == 2) ? 2 : 0;
    unsigned count = u8(g, plugs + 2 * plug);
    if (reply && type == 2 && count > 1)
        count = riding_setup(g, plug_target(g, plugs, 2, 0)) ? 2 : 1;
    for (unsigned i = 0; i < count && *left; i++)
        if (message_tree(g, plug_target(g, plugs, plug, i), reply, depth - 1, left)) return 1;
    return 0;
}

static int message_step(Graph *g, uint32_t index, int reply) {
    unsigned left = 64;
    return message_tree(g, index, reply, 10, &left);
}

/* Larry broadcasts to six pincer blocks, then starts a fresh six-reply count.
   The blocks in turn send and check for a message. Holding either transition
   until a whole tick can miss replies between updates. Keep the game's next-
   update handoff for these pairs, without accelerating loops or ordinary waits. */
static int after_send(Ctx *c, uint64_t node, uint64_t child) {
    Graph g;
    uint32_t index, finished;
    if (!graph_of(c, node, &g, &index) || u16(&g, record_of(&g, index)) != 2) return 0;
    const uint64_t block = g.file + u32(&g, record_of(&g, index) + 0x14);
    const uint32_t first = u32(&g, block + 8 * P_BOOL), count = u32(&g, block + 8 * P_BOOL + 4);
    for (uint32_t i = 0; i < count && i < 32; i++) {
        const uint64_t p = g.file + u32(&g, g.file + u32(&g, g.file + 0x2c) + 4 * P_BOOL) + property_size[P_BOOL] * (uint64_t)(first + i);
        char name[64];
        text(&g, g.pool, u32(&g, p), name, sizeof name);
        if (!strcmp(name, "IsLoop") && u32(&g, p + 8)) return 0;
    }
    if (recomp_load64(c, child + 8) != recomp_load64(c, node + 8)) return 0;
    finished = recomp_load16(c, child + 0x1c);
    if (!message_step(&g, finished, 0)) return 0;
    const uint64_t plugs = graph_plugs(&g, index);
    const unsigned n = u8(&g, plugs + 4);
    for (unsigned i = 1; i < n; i++) {
        if (plug_target(&g, plugs, 2, i - 1) == finished)
            return message_step(&g, plug_target(&g, plugs, 2, i), 1);
    }
    return 0;
}

/* from a held step to the node runner's call for that child, on the same thread */
static __thread uint64_t held_child;

/* after `tst w8,#0xc`: z clear when the child (x20) of the node (x19) is finished; z set leaves the calc as it is */
void hos_wt_graph_step(Ctx *c) {
    held_child = 0;
    if (c->z || hos_wonder_ticks()) return;
    /* flags bit 28: a finished child reruns its parent in the same update (f_8004ad90); holding it would spin */
    if (recomp_load32(c, c->x[19] + 0x18) & (1u << 28)) return;
    if (after_send(c, c->x[19], c->x[20])) return;
    c->z = 1;
    held_child = c->x[20];
}

/* f_8004a380 returns at once when bit 0 of the byte in w8 is set */
void hos_wt_graph_node(Ctx *c) {
    if (held_child && c->x[0] == held_child) {
        held_child = 0;
        c->x[8] |= 1;
    }
}

/* after `add w2,w20,#1` (w20: the blackboard's value, x19: the node). The first update after the node is entered (flags bit 1
   still clear: f_8020bc40 clears it, the runner sets it after the calc) adds 1 as it does; later ones add the whole frames. */
void hos_wt_graph_count(Ctx *c) {
    if (recomp_load32(c, c->x[19] + 0x18) & 2u) c->x[2] = (uint32_t)(c->x[20] + hos_wonder_ticks());
}

/* after `ldr x8,[x19,#0x30]` (x19: the node, x8: its input, s8: the blackboard's value); the next instructions store s8 + input.
   The add made on entering the node (flags bit 1 clear) stays whole; the calc's later ones, one an update, take the input by
   the update's game time, unless the graph already multiplies it by a step. */
void hos_wt_graph_add(Ctx *c) {
    const float ratio = hos_wonder_ratio();
    if (ratio == 1.0f || !(recomp_load32(c, c->x[19] + 0x18) & 2u)) return;
    const uint32_t verdict = node_verdict(c, c->x[19]);
    if (!(verdict & VERDICT_READ) || (verdict & VERDICT_STEP)) return;
    const uint32_t in_bits = recomp_load32(c, c->x[8] & ~3ull);
    uint32_t bits = (uint32_t)c->vreg[8][0];
    float in, value;
    memcpy(&in, &in_bits, 4);
    memcpy(&value, &bits, 4);
    value += in * (ratio - 1.0f);
    memcpy(&bits, &value, 4);
    c->vreg[8][0] = bits;
}

/* from the per-update Set calc to the typed set it makes, on the same thread */
static __thread struct { uint64_t node, object; uint32_t verdict; float ratio; } scaling;

static float load_float(Ctx *c, uint64_t at) {
    const uint32_t bits = recomp_load32(c, at);
    float value;
    memcpy(&value, &bits, 4);
    return value;
}
static void store_s8(Ctx *c, float value) {
    uint32_t bits;
    memcpy(&bits, &value, 4);
    c->vreg[8][0] = bits;
}
/* the math node's object: the graph context's table of node objects (f_8020bc40) */
static uint64_t math_object(Ctx *c, uint64_t node, uint32_t index) {
    const uint64_t context = recomp_load64(c, node + 8);
    if (index >= recomp_load32(c, context + 0x28)) return 0;
    const uint64_t table = recomp_load64(c, context + 0x30);
    const uint64_t object = table ? recomp_load64(c, table + 0x18 * (uint64_t)index) : 0;
    if (!object || recomp_load64(c, object + 8) != context || recomp_load16(c, object + 0x1c) != index) return 0;
    return object;
}

/* after `ldrb w8,[x8]` (IsSetWhenUpdate) in the per-update calcs of the blackboard Set nodes (x19: the node): f_80623850 (the
   actor's blackboard) and f_80c03d90 (the graph's own). A write that adds to its own last value by pure arithmetic is made to
   follow game time: a recognised float form is scaled at the write (below); an integer counter or an unrecognised form runs
   only on updates that complete a 60 Hz frame. Everything else, the write on entering the node, and every write at ratio 1
   are left alone. */
void hos_wt_graph_set(Ctx *c) {
    scaling.node = 0;
    const float ratio = hos_wonder_ratio();
    if (ratio == 1.0f || (c->x[8] & 0xff) != 1) return;
    const uint64_t node = c->x[19];
    const uint32_t flags = recomp_load32(c, node + 0x18);
    if (!(flags & 2u)) return;
    const uint32_t verdict = node_verdict(c, node), form = FORM(verdict);
    if (form == F_LEAVE) return;
    if (form != F_GATE) {
        const int stored = form == F_EXB || form == F_CHASE;   /* no node holds the old value */
        const uint64_t object = stored ? 0 : math_object(c, node, MATH_NODE(verdict));
        /* the store hook sees the old value only in the actor's own array (kind 1, f_8016c2c0) */
        if (stored ? recomp_load32(c, recomp_load64(c, node + 0x40)) == 1 : object != 0) {
            if (ratio < 1.0f)
                scaling.node = node, scaling.object = object, scaling.verdict = verdict, scaling.ratio = ratio;
            return;
        }
    }
    if (hos_wonder_ticks()) return;
    c->x[8] = 0;
    recomp_store32(c, node + 0x18, (flags & 0x3fffffffu) | 0x80000000u);   /* finished, as after the write */
}

/* a fraction k of the way each 60 Hz frame is 1-(1-k)^r of it after r of a frame */
static float fraction(float k, float ratio) { return 1.0f - powf(1.0f - k, ratio); }

/* `value` is what one more 60 Hz frame makes of `old`: what `ratio` of a frame makes of it */
static float lerped(Ctx *c, float old, float value) {
    const unsigned cls = LAYOUT(scaling.verdict);
    const uint64_t object = scaling.object;
#define INPUT_OF(at) load_float(c, recomp_load64(c, object + (at)) & ~3ull)
    const float k = INPUT_OF(lerp_class[cls].k), wrap = lerp_class[cls].wrap, ratio = scaling.ratio;
    const float moved = wrap ? remainderf(value - old, wrap) : value - old, size = fabsf(moved);
    float most = 0.0f, least = 0.0f;
    if (lerp_class[cls].most) {
        most = fabsf(INPUT_OF(lerp_class[cls].most)), least = fabsf(INPUT_OF(lerp_class[cls].least));
        if (size <= fabsf(INPUT_OF(lerp_class[cls].snap))) return value;
    }
#undef INPUT_OF
    float step;
    if (most > 0.0f && size >= most * 0.999f) step = most * ratio;
    else if (least > 0.0f && size <= least * 1.001f) step = fminf(least * ratio, size);
    else {
        if (!(k > 0.0f && k < 1.0f)) return value;   /* the whole way at once */
        step = size * fraction(k, ratio) / k;
        if (least > 0.0f) step = fmaxf(step, fminf(least * ratio, size));
    }
    float out = old + copysignf(step, moved);
    if (wrap) out = value + remainderf(out - value, wrap);   /* in the range the node gave */
    return out;
}

/* after `ldr s8,[x8]` in the float typed sets f_8016c2c0 and f_8016ce20 (x0: the node, s8: the new value). The math node's
   inputs still hold the old value and the increment (or divisor) it was made from. */
void hos_wt_graph_value(Ctx *c) {
    const unsigned form = FORM(scaling.verdict);
    if (!scaling.node || scaling.node != c->x[0] || form == F_EXB || form == F_CHASE) return;
    scaling.node = 0;
    if (form == F_LERP) {
        const float from = load_float(c, recomp_load64(c, scaling.object + lerp_class[LAYOUT(scaling.verdict)].at) & ~3ull);
        const uint32_t new_bits = (uint32_t)c->vreg[8][0];
        float target;
        memcpy(&target, &new_bits, 4);
        store_s8(c, lerped(c, from, target));
        return;
    }
    const unsigned cls = LAYOUT(scaling.verdict), self_b = SELF_B(scaling.verdict);
    const unsigned at_self = self_b ? math_class[cls].b : math_class[cls].a, at_other = self_b ? math_class[cls].a : math_class[cls].b;
    const float old = load_float(c, recomp_load64(c, scaling.object + at_self) & ~3ull);
    const uint32_t bits = (uint32_t)c->vreg[8][0];
    float value;
    memcpy(&value, &bits, 4);
    if (FORM(scaling.verdict) == F_DECAY) {   /* old * k an update becomes old * k^r */
        const float factor = value / old;
        if (old != 0.0f && factor > 0.0f && isfinite(factor)) store_s8(c, old * powf(factor, scaling.ratio));
        return;
    }
    float increment = load_float(c, recomp_load64(c, scaling.object + at_other) & ~3ull);
    if (math_class[cls].sign == OP_SUB) increment = -increment;
    const float moved = value - old, step = fabsf(increment) * scaling.ratio;
    /* a bound that cuts the move shorter than the step, or moves it the other way, is taken whole */
    if (increment * moved > 0.0f && step < fabsf(moved)) store_s8(c, old + copysignf(step, moved));
}

/* after `ldr x9,[x0,#0x128]` in f_8016c2c0 (x19: the node, x9: the values, w8: the index, s8: the new value), for an
   expression that adds one value to the key or chases a target with it: there is no math node, the old value is in the array */
void hos_wt_graph_store(Ctx *c) {
    const unsigned form = FORM(scaling.verdict);
    if (!scaling.node || scaling.node != c->x[19] || (form != F_EXB && form != F_CHASE)) return;
    scaling.node = 0;
    const float old = load_float(c, c->x[9] + 4 * (uint64_t)(uint32_t)c->x[8]);
    const uint32_t bits = (uint32_t)c->vreg[8][0];
    float value;
    memcpy(&value, &bits, 4);
    if (form == F_EXB) {
        store_s8(c, old + (value - old) * scaling.ratio);
        return;
    }
    /* Chase (0x82444af0) moves at most its step toward the target and lands on it */
    const float moved = value - old, step = (float)MATH_NODE(scaling.verdict) / 65536.0f * scaling.ratio;
    if (step < fabsf(moved)) store_s8(c, old + copysignf(step, moved));
}

/* after `fmadd s8,s8,s0,s1` in CalcErinGradSpeed (f_816d5ef0): s1 the speed it was given, s8 that plus one 60 Hz frame's
   acceleration. The table's maximum is applied next. Its Set reads a native node, so the hooks above leave it alone. */
void hos_wt_graph_grad(Ctx *c) {
    const float ratio = hos_wonder_ratio();
    if (ratio >= 1.0f) return;
    const uint32_t from = (uint32_t)c->vreg[1][0], to = (uint32_t)c->vreg[8][0];
    float speed, value;
    memcpy(&speed, &from, 4), memcpy(&value, &to, 4);
    store_s8(c, speed + (value - speed) * ratio);
}

/* A graph update's step is two floats: 60 Hz frames (1.0 in these constants) and seconds. Job-mode runners pass constants. */
static uint32_t scaled(uint32_t bits, float ratio) {
    float value;
    memcpy(&value, &bits, 4);
    value *= ratio;
    memcpy(&bits, &value, 4);
    return bits;
}

/* after `ldr s1,[x8,#0xd24]`, with s0 = 1.0 */
void hos_wt_graph_job(Ctx *c) {
    const float ratio = hos_wonder_ratio();
    if (ratio == 1.0f) return;
    c->vreg[0][0] = scaled((uint32_t)c->vreg[0][0], ratio);
    c->vreg[1][0] = scaled((uint32_t)c->vreg[1][0], ratio);
}

/* x8 holds the two floats, s0 in the low word */
void hos_wt_graph_job_pair(Ctx *c) {
    const float ratio = hos_wonder_ratio();
    if (ratio == 1.0f) return;
    c->x[8] = (uint64_t)scaled((uint32_t)(c->x[8] >> 32), ratio) << 32 | scaled((uint32_t)c->x[8], ratio);
}

/* after `fmov s1,#1.0`: WaitFrameNonVFR counts the whole 60 Hz frames, not the updates */
void hos_wt_graph_wait(Ctx *c) {
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1) return;
    const float value = (float)ticks;
    uint32_t bits;
    memcpy(&bits, &value, 4);
    c->vreg[1][0] = bits;
}

/* after `ldr w8,[x0,#0x20]`; the next instructions take 1 off, stop below 0 and report whether 0 is left. CheckFrameCount loses
   the whole 60 Hz frames: w8 is set so that taking 1 leaves that. */
void hos_wt_graph_countdown(Ctx *c) {
    const int32_t left = (int32_t)c->x[8];
    const uint32_t ticks = hos_wonder_ticks();
    if (ticks == 1 || left <= 0) return;
    c->x[8] = (uint32_t)(((uint32_t)left > ticks ? left - (int32_t)ticks : 0) + 1);
}
