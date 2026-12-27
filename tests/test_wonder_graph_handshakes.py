"""Send/reply handoffs in nested or condition-wrapped AINB steps above 60 FPS.

Uses synthetic AINB 0x408 graphs that have the shapes of the real graphs:
- BossLarry third Pincer attack: send -> BoolToSuccess(IsReceiveMsgEndAttackPincerBlock3rd)
- BossLarry end-break wait: send -> BoolToSuccess(BoolAnd(GetPincerBlockEndBreakMsgInfo, ...))
- ObjectRaceGoalGate: send in a Branch's condition chain -> Branch(IsReceiveMessage)
- BossLemmyRidingManager: nested Parallel send -> nested Parallel/Sequential reply
Compiles the real host/wonder_time_graph.c handlers with a model of the Sequential
transition and one-update replies; no game data.

  python -m unittest tests.test_wonder_graph_handshakes
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_wonder_time_graph import CC, FAKE_HOS  # noqa: E402


def build_graph():
    """Return (AINB bytes, constants dict, scenarios list)."""
    pool = bytearray(b"\0")
    strings = {}

    def word(text):
        if text in strings:
            return strings[text]
        at = len(pool)
        pool.extend(text.encode() + b"\0")
        strings[text] = at
        return at

    # (type, name, conditions, children, is_loop)
    nodes = []

    def add(kind, name="", conds=(), children=(), loop=False):
        i = len(nodes)
        nodes.append((kind, name, list(conds), list(children), loop))
        return i

    dummy = add(0, "DummyAction")
    # 1. Larry third Pincer attack.
    l_recv3 = add(0, "IsReceiveMsgEndAttackPincerBlock3rd")
    l_reply = add(0, "BoolToSuccess", conds=(l_recv3,))
    l_send = add(0, "BossLarrySendMsgToAttackPincerBlock")
    l_parent = add(2, "", children=(l_send, l_reply))
    # 2. Larry's GetPincerBlockEndBreakMsgInfo wait (BoolToSuccess -> BoolAnd -> Get...).
    l_info = add(0, "GetPincerBlockEndBreakMsgInfo")
    l_and = add(0, "BoolAnd", conds=(l_info,))
    l_reply2 = add(0, "BoolToSuccess", conds=(l_and,))
    l_send2 = add(0, "BossLarrySendMsgToAttackPincerBlock")
    l_parent2 = add(2, "", children=(l_send2, l_reply2))
    # 3. Race goal gate: send under a Branch's condition chain -> receive Branch.
    r_recv = add(0, "IsReceiveMessage")
    r_pre = add(7, "", conds=(r_recv,), children=(dummy, dummy))
    r_sendmsg = add(0, "SendMessageToNpcHanachan")
    r_getlink = add(0, "GetLinkSingleActorByActorName", conds=(r_sendmsg,))
    r_send = add(7, "", conds=(r_getlink,), children=(dummy, dummy))
    r_recv2 = add(0, "IsReceiveMessage")
    r_reply = add(7, "", conds=(r_recv2,), children=(dummy, dummy))
    r_parent = add(2, "", children=(r_pre, r_send, r_reply, dummy))
    # 4. Lemmy: direct Parallel send -> nested Parallel/Sequential BoolToSuccess reply.
    m_recv = add(0, "IsReceiveMessage")
    m_bool = add(0, "BoolToSuccess", conds=(m_recv,))
    m_seq = add(2, "", children=(m_bool, dummy))
    m_reply = add(3, "", children=(dummy, m_seq))
    m_send_act = add(0, "SendMessageToActor")
    m_send = add(3, "", children=(m_send_act, dummy))
    m_parent = add(2, "", children=(m_send, m_reply))
    # 5. Lemmy: Parallel->Parallel send -> Parallel->Sequential->Sequential reply.
    m2_recv = add(0, "IsReceiveMessage")
    m2_bool = add(0, "BoolToSuccess", conds=(m2_recv,))
    m2_seq2 = add(2, "", children=(m2_bool, dummy))
    setup = add(3, children=(add(0, "SetF32ToBlackboard"), add(0, "_LocalModule_3512cb401c83.module")))
    m2_seq1 = add(2, "", children=(setup, m2_seq2))
    later = add(2, children=(add(0, "WaitFrame"), m2_seq2))
    delayed = add(2, children=(l_send, later))
    m2_reply = add(3, "", children=(dummy, m2_seq1))
    m2_send_act = add(0, "SendMessageForSystemActor")
    m2_send2 = add(3, "", children=(m2_send_act,))
    m2_send1 = add(3, "", children=(m2_send2, dummy))
    m2_parent = add(2, "", children=(m2_send1, m2_reply))
    # 6. Ordinary waits stay held: a no-send Sequential, a looping Sequential, and
    #    an unrelated node.
    plain_child = add(0, "DummyAction")
    plain_parent = add(2, "", children=(plain_child, dummy))
    loop_parent = add(2, "", children=(l_send, l_reply), loop=True)
    unrelated = add(0, "DummyAction")

    block = 144
    base = 0x74 + 0x3C * len(nodes)
    blocks, records, props = [], [], []
    at = base
    for idx, (kind, name, conds, children, loop) in enumerate(nodes):
        spans = [(0, 0)] * 6
        if kind == 2:
            spans[1] = (len(props), 1)
            props.append((word("IsLoop"), int(loop)))
        body = b"".join(struct.pack("<II", *s) for s in spans) + bytes(96)
        targets = conds + children
        counts = bytearray(20)
        counts[0] = len(conds)          # type 0: condition / input chain
        counts[4] = len(children)       # type 2: children
        counts[5] = len(conds)          # type 2 start (as the host's plug_target expects)
        here = at + block + 20 + 4 * len(targets)
        plugs = bytes(counts)
        plugs += b"".join(struct.pack("<I", here + 8 * k) for k in range(len(targets)))
        plugs += b"".join(struct.pack("<II", t, 0) for t in targets)
        blocks.append(body + plugs)
        records.append(struct.pack("<HhHBBIIIIHHHHIHHI", kind, idx, 0, 0, 0, word(name), 0, 0, at,
                                   0, 0, 0, 0, 0, 0, 0, 0) + bytes([idx + 1]) * 16)
        at += len(blocks[-1])
    out = bytearray(0x74) + b"".join(records) + b"".join(blocks)
    property_at = len(out)
    records_at = property_at + 24
    out.extend(struct.pack("<6I", records_at, records_at, *[records_at] * 4))
    out.extend(b"".join(struct.pack("<III", name, 0, value) for name, value in props))
    pool_at = len(out)
    out.extend(pool)
    struct.pack_into("<4sIIIIIIIII", out, 0, b"AIB ", 0x408, 0, 0, len(nodes), 0, 0, 0, 0, pool_at)
    struct.pack_into("<I", out, 0x2C, property_at)
    names = {
        "NODES": len(nodes),
        "LARRY_PARENT": l_parent, "LARRY_SEND": l_send, "LARRY_REPLY": l_reply,
        "LARRY2_PARENT": l_parent2, "LARRY2_SEND": l_send2, "LARRY2_REPLY": l_reply2,
        "RACE_PARENT": r_parent, "RACE_SEND": r_send, "RACE_REPLY": r_reply,
        "LEMMY_PARENT": m_parent, "LEMMY_SEND": m_send, "LEMMY_REPLY": m_reply,
        "LEMMY2_PARENT": m2_parent, "LEMMY2_SEND": m2_send1, "LEMMY2_REPLY": m2_reply,
        "PLAIN_PARENT": plain_parent, "PLAIN_SEND": plain_child,
        "LOOP_PARENT": loop_parent, "LOOP_SEND": l_send,
        "UNRELATED": unrelated, "DELAYED": delayed,
    }
    scenarios = [
        ("larry3", l_parent, l_send, l_reply),
        ("larry-break", l_parent2, l_send2, l_reply2),
        ("race-gate", r_parent, r_send, r_reply),
        ("lemmy-parallel-seq", m_parent, m_send, m_reply),
        ("lemmy-nested", m2_parent, m2_send1, m2_reply),
    ]
    return bytes(out), names, scenarios


MAIN = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "hos.h"
#include "wonder_time.h"
#include "graph.h"
void hos_wt_graph_step(Ctx *c);
void hos_wt_graph_node(Ctx *c);
uint8_t mem[0x10000];
static WonderTime now = {.ticks = 1, .ratio = 1.0f};
uint32_t hos_wonder_ticks(void) { return now.ticks; }
float hos_wonder_ratio(void) { return now.ratio; }
#define CONTEXT 0x100
#define RESOURCE 0x200
#define NODE(i) (0x400 + 0x40 * (i))
#define GRAPH 0x2000
static void load(void) {
    const uint64_t context = CONTEXT, resource = RESOURCE, file = GRAPH, records = GRAPH + 0x74;
    memset(mem, 0, sizeof mem);
    memcpy(mem + GRAPH, graph, sizeof graph);
    memcpy(mem + CONTEXT + 0x10, &resource, 8);
    memcpy(mem + RESOURCE + 0x10, &file, 8);
    memcpy(mem + RESOURCE + 0x48, &records, 8);
    for (uint16_t i = 0; i < NODES; i++) {
        const uint64_t node = NODE(i);
        memcpy(mem + node + 8, &context, 8);
        memcpy(mem + node + 0x1c, &i, 2);
    }
}
static float rate(int fps, int update) {
    if (fps == -1) {
        static const float mixed[] = {0.25f, 0.72f, 0.36f, 0.5f, 0.17f, 1.0f, 0.125f, 0.833333f};
        return mixed[update % (int)(sizeof mixed / sizeof *mixed)];
    }
    if (fps == 0) {
        static unsigned seed;
        if (!update) seed = 1;
        seed = seed * 1103515245u + 12345u;
        return 60.0f / (float)(61 + (seed >> 8) % 940);
    }
    return 60.0f / (float)fps;
}
/* One send then one one-update reply in a Sequential. Returns the update the reply is seen, or -1. */
static int exchange(int fps, int phase, int parent, int sender, int check) {
    load();
    now = (WonderTime){0};
    for (int i = 0; i < phase; i++) wonder_time_advance(&now, rate(fps, i));
    int sent = -1, finished = 0, at = 0;
    for (int u = 0; u < 20000; u++) {
        wonder_time_advance(&now, rate(fps, u + phase));
        Ctx c = {0};
        if (finished && at == 0) {
            c.x[19] = NODE(parent), c.x[20] = NODE(sender), c.z = 0;
            hos_wt_graph_step(&c);
            if (!c.z) at = 1, finished = 0;
        }
        c.x[0] = NODE(at == 0 ? sender : check), c.x[8] = 0;
        hos_wt_graph_node(&c);
        if (!(c.x[8] & 1)) {
            if (at == 0 && sent < 0) sent = u, finished = 1;
            if (at == 1) {
                if (u == sent + 1) return u;
                if (u > sent + 2000) return -1;
            }
        }
    }
    return -1;
}
/* Updates until a finished child's Sequential steps, starting at a tickless update. */
static int held_updates(int fps, int parent, int child) {
    load();
    now = (WonderTime){0};
    for (int u = 1; u < 100; u++) {
        wonder_time_advance(&now, rate(fps, u - 1));
        Ctx c = {0};
        c.x[19] = NODE(parent), c.x[20] = NODE(child), c.z = 0;
        hos_wt_graph_step(&c);
        if (!c.z) return u;
    }
    return -1;
}
typedef struct { const char *name; int parent, sender, check; } Scenario;
static const Scenario scenarios[] = {
    {"larry3", LARRY_PARENT, LARRY_SEND, LARRY_REPLY},
    {"larry-break", LARRY2_PARENT, LARRY2_SEND, LARRY2_REPLY},
    {"race-gate", RACE_PARENT, RACE_SEND, RACE_REPLY},
    {"lemmy-parallel-seq", LEMMY_PARENT, LEMMY_SEND, LEMMY_REPLY},
    {"lemmy-nested", LEMMY2_PARENT, LEMMY2_SEND, LEMMY2_REPLY},
};
int main(void) {
    static const int rates[] = {60, 120, 144, 165, 240, -1, 0, 360, 1000};
    int bad = 0;
    for (unsigned s = 0; s < sizeof scenarios / sizeof *scenarios; s++) {
        for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
            const int fps = rates[k];
            int stalls = 0;
            for (int phase = 0; phase < 24; phase++)
                if (exchange(fps, phase, scenarios[s].parent, scenarios[s].sender, scenarios[s].check) != 1) stalls++;
            if (stalls) {
                printf("%s: %d FPS: %d/24 phases stalled\n", scenarios[s].name, fps, stalls);
                bad = 1;
            }
        }
    }
    /* Ordinary waits, loops and unrelated nodes stay held above 60 FPS. */
    static const int held_rates[] = {120, 144, 165, 240, 0, 360, 1000};
    for (unsigned k = 0; k < sizeof held_rates / sizeof *held_rates; k++) {
        const int fps = held_rates[k];
        const int plain = held_updates(fps, PLAIN_PARENT, PLAIN_SEND);
        const int loop = held_updates(fps, LOOP_PARENT, LOOP_SEND);
        const int unrelated = held_updates(fps, UNRELATED, PLAIN_SEND);
        if (held_updates(fps, DELAYED, LOOP_SEND) != plain || plain < 2 || loop != plain || unrelated != plain) {
            printf("%d FPS: hold changed (sizeof plain %d, loop %d, unrelated %d)\n", fps, plain, loop, unrelated);
            bad = 1;
        }
    }
    if (!bad) puts("PASS: all send/reply handoffs stay in sync at every rate");
    return bad;
}
'''


@unittest.skipUnless(CC, "a C compiler is needed")
class GraphHandshakes(unittest.TestCase):
    def test_nested_handshakes_at_every_rate(self):
        data, names, _ = build_graph()
        defs = "".join("#define %s %d\n" % kv for kv in names.items())
        with tempfile.TemporaryDirectory(prefix="wonder-handshakes-") as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(FAKE_HOS, encoding="utf-8")
            (tmp / "graph.h").write_text(
                "static const unsigned char graph[] = {%s};\n" % ",".join(map(str, data)) + defs,
                encoding="utf-8")
            (tmp / "main.c").write_text(MAIN, encoding="utf-8")
            shutil.copy(ROOT / "host" / "wonder_time_graph.c", tmp)
            exe = tmp / "t.exe"
            subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(tmp), "-I", str(ROOT / "host"),
                            str(tmp / "main.c"), str(tmp / "wonder_time_graph.c"), "-o", str(exe),
                            *([] if os.name == "nt" else ["-lm"])], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    unittest.main()
