"""Larry's Showdown above 60 FPS: the boss stayed hidden after the second hit (host/wonder_time_graph.c).

BossLarry's damage graph is a Sequential: send a message to the six pincer blocks, then a node that counts their six replies
(BossLarryIsReadyExitPedestal) and only counts what arrives after it started. Model one-update replies. Above 60 fps
the Sequential's step was held for a 60 Hz frame, so the counter started after some replies had arrived and never reached six.
The blocks do the same to BossLarry (reply, then wait for its answer). Compiles the real handler and 60 Hz clock with a model
of the Sequential's calc, over a graph built here; no game data.

  python -m unittest tests.test_wonder_larry_replies
  Set WONDER_LARRY_GEN to a local build's sa/gen directory to also run the game's
  lifted counter initialization, message handling and completion check. Only
  delivery times are supplied by this test. No lifted code is stored here.
"""
import re
import struct
import subprocess
import sys
import tempfile
import shutil
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_wonder_time_graph import CC, FAKE_HOS  # noqa: E402

SEQ, LOOP, REPEAT, PARALLEL_SEND, PARALLEL_OTHER, SEND, REPLY, OTHER, WAIT, CHECK, SELECT, BLOCK, RECEIVE, CONDITION, UNRELATED = range(15)


def graph():
    """An AINB 0x408 of Sequentials (type 2), one with IsLoop, one other one-a-step node, over a Simultaneous around a send."""
    pool = bytearray(b"\0")

    def word(text):
        at = len(pool)
        pool.extend(text.encode() + b"\0")
        return at

    # (type, name, IsLoop, children)
    nodes = [(2, "", False, [PARALLEL_SEND, CHECK]),
             (2, "", True, [PARALLEL_SEND, CHECK]),
             (6, "", False, [PARALLEL_SEND]),
             (3, "", False, [SEND, OTHER]),
             (3, "", False, [OTHER]),
             (0, "BossLarrySendMsgAllPincerBlock", False, []),
             (0, "SendMessageToActor", False, []),
             (0, "DummyAction", False, []),
             (0, "BossLarryIsReadyExitPedestal", False, []),
             (3, "", False, [OTHER, SELECT]),
             (7, "", False, [OTHER]),
             (2, "", False, [REPLY, CONDITION]),
             (0, "IsReceiveMessage", False, []),
             (0, "BoolToSuccess", False, []),
             (2, "", False, [PARALLEL_SEND, OTHER])]
    block, base = 144, 0x74 + 0x3C * len(nodes)
    blocks, records, props, at = [], [], [], base
    for i, (kind, name, loop, children) in enumerate(nodes):
        spans = [(0, 0)] * 6
        if kind == 2:
            spans[1] = (len(props), 1)
            props.append((word("IsLoop"), int(loop)))
        body = b"".join(struct.pack("<II", *s) for s in spans) + bytes(96)
        # plug counts (10 x count, start); type 2 is the children, then their offsets and records
        counts = bytearray(20)
        counts[4] = len(children)
        inputs = {SELECT: [WAIT], CONDITION: [RECEIVE]}.get(i, [])
        counts[0] = counts[5] = len(inputs)
        children = inputs + children
        here = at + block + 20 + 4 * len(children)
        plugs = bytes(counts) + b"".join(struct.pack("<I", here + 8 * k) for k in range(len(children)))
        plugs += b"".join(struct.pack("<II", child, 0) for child in children)
        blocks.append(body + plugs)
        records.append(struct.pack("<HhHBBIIIIHHHHIHHI", kind, i, 0, 0, 0, word(name), 0, 0, at,
                                   0, 0, 0, 0, 0, 0, 0, 0) + bytes([i + 1]) * 16)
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
    return bytes(out)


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
#ifdef LARRY_LIFT
#define A64_NOESC
static int ready;
static void f_808995a0(Ctx *c) { ready = (int)c->x[1]; }
static void recomp_store64_sp(Ctx *c, uint64_t at, uint64_t v) { (void)c; memcpy(mem + at, &v, 8); }
static void recomp_stp64_sp(Ctx *c, uint64_t at, uint64_t a, uint64_t b) {
    recomp_store64_sp(c, at, a);
    recomp_store64_sp(c, at + 8, b);
}
static void recomp_ldp64(Ctx *c, uint64_t at, uint64_t *a, uint64_t *b) {
    *a = recomp_load64(c, at);
    *b = recomp_load64(c, at + 8);
}
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-variable"
#include "counter.h"
#pragma GCC diagnostic pop
static void counter(void (*fn)(Ctx *)) {
    Ctx c = {0};
    c.x[31] = sizeof mem;
    c.x[0] = 0x1200;
    c.x[1] = 0x1300;
    recomp_store32(&c, c.x[1] + 4, 100);
    fn(&c);
}
#endif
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
    memcpy(mem + CONTEXT + 0x10, &resource, 8), memcpy(mem + RESOURCE + 0x10, &file, 8), memcpy(mem + RESOURCE + 0x48, &records, 8);
    for (uint16_t i = 0; i < NODES; i++) memcpy(mem + NODE(i) + 8, &context, 8), memcpy(mem + NODE(i) + 0x1c, &i, 2);
}
static float rate(int fps, int update) {   /* 60 Hz frames in this update; fps 0: uncapped, 61..1000 fps and uneven */
    if (fps == -1) return (float[]){0.25f, 1.1f, 0.42f, 0.5f, 0.36f}[update % 5];
    if (fps) return 60.0f / (float)fps;
    static unsigned seed = 1;
    if (!update) seed = 1;
    seed = seed * 1103515245u + 12345u;
    return 60.0f / (float)(61 + (seed >> 8) % 940);
}

/* The Sequential's calc as f_8004ae90 does it: a finished child steps to the next one (hos_wt_graph_step may hold it), then the
   current child runs, entered on its first run. Child 0 sends, child 1 counts replies that arrive while it runs; `latency[i]` is
   the number of updates reply i takes. Returns the updates until all `n` arrived, -1 when the wait never ends. */
static int exchange(int fps, int phase, int parent, int sender, const int *latency, int n) {
    load();
    now = (WonderTime){0};
    for (int i = 0; i < phase; i++) wonder_time_advance(&now, rate(fps, i));
    int at = 0, finished = 0, sent = -1, got = 0;
    for (int u = 0; u < 20000; u++) {
        wonder_time_advance(&now, rate(fps, u + phase));
        Ctx c = {0};
        if (finished && at == 0) {
            c.x[19] = NODE(parent), c.x[20] = NODE(sender), c.z = 0;
            hos_wt_graph_step(&c);
            if (!c.z) at = 1, finished = 0;
        }
        c.x[0] = NODE(at == 0 ? sender : (parent == BLOCK ? CONDITION : CHECK)), c.x[8] = 0;
        hos_wt_graph_node(&c);
        if (!(c.x[8] & 1)) {
            if (at == 0 && sent < 0) sent = u, finished = 1;
#ifdef LARRY_LIFT
            if (parent == SEQ) {
                if (at == 1 && !got) {
                    counter(f_816c70a0);
                    got = 1;
                }
                /* Dispatch even before entry. A late reset discards early replies. */
                for (int i = 0; i < n; i++)
                    if (u == sent + latency[i]) counter(f_816c7170);
                if (at == 1) {
                    counter(f_816c7100);
                    if (ready) return u;
                }
            } else
#endif
            if (at == 1) {
                for (int i = 0; i < n; i++) got += u == sent + latency[i];
                if (got == n) return u;
            }
        }
        if (at == 1 && u > sent + 2000) break;
    }
    return -1;
}

/* updates until the finished child's Sequential steps, from an update that completes no 60 Hz frame */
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

int main(void) {
    static const int rates[] = {60, 120, 144, 165, 240, 0, -1};
    /* six blocks: stress both immediate and delayed replies, in updates */
    static const int six[6] = {1, 1, 2, 3, 40, 90}, one[1] = {1};
    int bad = 0;
    for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
        const int fps = rates[k];
        for (int phase = 0; phase < 24; phase++) {
            const int larry = exchange(fps, phase, SEQ, PARALLEL_SEND, six, 6);      /* Larry: six replies */
            const int block = exchange(fps, phase, BLOCK, REPLY, one, 1);              /* a block: Larry's answer */
            if (larry != 90 || block != 1) printf("fps %d phase %d: stalls (larry %d, block %d)\n", fps, phase, larry, block), bad = 1;
        }
        /* everything else is held as before: a child with no send, a looping Sequential, a node that is no Sequential */
        const int plain = held_updates(fps, SEQ, PARALLEL_OTHER), loop = held_updates(fps, LOOP, PARALLEL_SEND);
        const int repeat = held_updates(fps, REPEAT, PARALLEL_SEND), send = held_updates(fps, SEQ, PARALLEL_SEND);
        printf("fps %d: send %d, no send %d, loop %d, repeat %d\n", fps, send, plain, loop, repeat);
        if (send != 1 || held_updates(fps, UNRELATED, PARALLEL_SEND) != plain || loop != plain || repeat != plain || (fps > 60 && plain < 2)) bad = 1;
    }
    puts(bad ? "FAIL" : "PASS");
    return bad;
}
'''


@unittest.skipUnless(CC, "a C compiler is needed")
class LarryReplies(unittest.TestCase):
    def test_replies_arrive_at_every_rate(self):
        with tempfile.TemporaryDirectory(prefix="wonder-larry-") as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(FAKE_HOS, encoding="utf-8")
            data = graph()
            (tmp / "graph.h").write_text("static const unsigned char graph[] = {%s};\n#define NODES 15\n"
                                         "enum { SEQ, LOOP, REPEAT, PARALLEL_SEND, PARALLEL_OTHER, SEND, REPLY, OTHER, WAIT, CHECK, SELECT, BLOCK, RECEIVE, CONDITION, UNRELATED };\n"
                                         % ",".join(map(str, data)), encoding="utf-8")
            (tmp / "main.c").write_text(MAIN, encoding="utf-8")
            shutil.copy(ROOT / "host" / "wonder_time_graph.c", tmp)
            exe = tmp / "t.exe"
            flags = []
            if gen := os.environ.get("WONDER_LARRY_GEN"):
                functions = {}
                for path in Path(gen).glob("code_*.c"):
                    data = path.read_bytes()
                    if b"void f_816c71" not in data and b"void f_816c70" not in data:
                        continue
                    for addr in (b"816c70a0", b"816c7100", b"816c7170"):
                        match = re.search(rb"^void f_" + addr + rb"\(.*?^}", data, re.M | re.S)
                        if match:
                            functions[addr] = match.group()
                    if len(functions) == 3:
                        break
                self.assertEqual(len(functions), 3, "missing lifted Larry counter functions")
                (tmp / "counter.h").write_bytes(b"\n".join(functions.values()))
                flags.append("-DLARRY_LIFT")
            subprocess.run([CC, *flags, "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(tmp), "-I", str(ROOT / "host"), str(tmp / "main.c"),
                            str(tmp / "wonder_time_graph.c"), "-o", str(exe), *([] if os.name == "nt" else ["-lm"])], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
