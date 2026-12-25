"""A looping Sequential / Repeat over instant children by game time (host/wonder_time_graph.c): as many steps a second as at
60 fps, each child run once per step, incrementS32's count,
AddF32's sum, the job-mode runners' constant step
the two frame counts
the blackboard Sets (which are scaled by game time, held to 60 Hz frames or left alone) over a graph built here. Compiles the real handlers and clock with a model of the node runner; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("WONDER_TEST_CC") or shutil.which("clang") or shutil.which("gcc")

FAKE_HOS = r'''#pragma once
#include <stdint.h>
#include <string.h>
typedef struct { uint64_t x[32]; int n, z, c, v; uint64_t vreg[32][2]; } Ctx;
extern uint8_t mem[];
#define L(n, t) static inline uint64_t recomp_load##n(Ctx *c, uint64_t at) { (void)c; t v; memcpy(&v, mem + at, sizeof v); return v; }
L(8, uint8_t) L(16, uint16_t) L(32, uint32_t) L(64, uint64_t)
static inline void recomp_store32(Ctx *c, uint64_t at, uint64_t v) { (void)c; uint32_t w = (uint32_t)v; memcpy(mem + at, &w, 4); }
'''

MAIN = r'''
#include <stdio.h>
#include <math.h>
#include <stdlib.h>
#include "hos.h"
#include "wonder_time.h"
#include "graph.h"
void hos_wt_graph_step(Ctx *c);
void hos_wt_graph_node(Ctx *c);
void hos_wt_graph_count(Ctx *c);
uint8_t mem[0x10000];
static int hooked;
void hos_wt_graph_set(Ctx *c);
void hos_wt_graph_value(Ctx *c);
void hos_wt_graph_store(Ctx *c);
void hos_wt_graph_grad(Ctx *c);
/* a node object leads to its graph's file: node+8 the context, +0x10 the resource, its +0x10 the file, +0x48 the node records */
#define OBJECT 0x800
#define CONTEXT 0x900
#define RESOURCE 0xa00
#define GRAPH 0x8000
#define KIND 0xb00
#define BOARD 0xc00           /* the blackboard's floats: V W P O F D E */
#define TABLE 0x3000
#define MATH(i) (0x4000 + 0x100 * (i))
enum { V, W, P, O, F, D, E, G, L };
static void load_graph(void) {
    const uint64_t context = CONTEXT, resource = RESOURCE, file = GRAPH, records = GRAPH + 0x74;
    memcpy(mem + GRAPH, graph, sizeof graph);
    memcpy(mem + CONTEXT + 0x10, &resource, 8), memcpy(mem + RESOURCE + 0x10, &file, 8);
    memcpy(mem + RESOURCE + 0x48, &records, 8), memcpy(mem + OBJECT + 8, &context, 8);
    const uint64_t kind = KIND, table = TABLE;
    const uint32_t one = 1, count = NODES;
    memcpy(mem + OBJECT + 0x40, &kind, 8), memcpy(mem + KIND, &one, 4);
    memcpy(mem + CONTEXT + 0x28, &count, 4), memcpy(mem + CONTEXT + 0x30, &table, 8);
    for (int i = 0; i < NODES; i++) {
        const uint64_t object = MATH(i);
        const uint16_t index = (uint16_t)i;
        memcpy(mem + TABLE + 0x18 * i, &object, 8);
        memcpy(mem + object + 8, &context, 8), memcpy(mem + object + 0x1c, &index, 2);
    }
}
static float peek(uint64_t at) { float v; memcpy(&v, mem + at, 4); return v; }
static void poke(uint64_t at, float v) { memcpy(mem + at, &v, 4); }
/* a math node's inputs: pointers, tagged in their low bits */
static void wire(int node, int at_a, uint64_t a, int at_b, uint64_t b) {
    a |= 1, b |= 2;
    memcpy(mem + MATH(node) + at_a, &a, 8), memcpy(mem + MATH(node) + at_b, &b, 8);
}
static void use_node(uint16_t index, uint32_t flags) {
    memcpy(mem + OBJECT + 0x1c, &index, 2), memcpy(mem + OBJECT + 0x18, &flags, 4);
}
/* the per-update calc of a Set node: does it write this update? */
static int set_writes(int node, uint32_t flags, uint32_t *after) {
    Ctx c = {0};
    use_node((uint16_t)node, flags);
    c.x[19] = OBJECT, c.x[8] = 1;   /* IsSetWhenUpdate */
    if (hooked) hos_wt_graph_set(&c);
    if (after) memcpy(after, mem + OBJECT + 0x18, 4);
    return (int)c.x[8];
}
/* one update of a float Set: the calc, then the typed set with the value the graph computed; what gets stored in `slot` */
static void float_set(int node, int slot, float computed) {
    Ctx c = {0};
    if (!set_writes(node, 2u, NULL)) return;
    memcpy(&c.vreg[8][0], &computed, 4);
    c.x[0] = OBJECT;
    if (hooked) hos_wt_graph_value(&c);
    c.x[19] = OBJECT, c.x[9] = BOARD, c.x[8] = (uint64_t)slot;
    if (hooked) hos_wt_graph_store(&c);
    float stored;
    memcpy(&stored, &c.vreg[8][0], 4);
    poke(BOARD + 4 * slot, stored);
}
static WonderTime now = {.ticks = 1, .ratio = 1.0f};
/* CalcErinGradSpeed: speed plus the slope's acceleration, no higher than the table's maximum */
static float grad_update(float speed, float acceleration, float most) {
    Ctx c = {0};
    const float value = acceleration + speed;
    memcpy(&c.vreg[1][0], &speed, 4), memcpy(&c.vreg[8][0], &value, 4);
    if (hooked) hos_wt_graph_grad(&c);
    float out;
    memcpy(&out, &c.vreg[8][0], 4);
    return out > most ? most : out;
}
uint32_t hos_wonder_ticks(void) { return now.ticks; }
float hos_wonder_ratio(void) { return now.ratio; }
void hos_wt_graph_add(Ctx *c);
void hos_wt_graph_wait(Ctx *c);
void hos_wt_graph_countdown(Ctx *c);
void hos_wt_graph_job(Ctx *c);
void hos_wt_graph_job_pair(Ctx *c);

#define PARENT 0x100
#define CHILD(i) (0x200 + 0x100 * (i))
static int runs[4], done[4], at, steps;

/* f_8004a380 on a leaf: bit 0 of the byte at +0x1f returns at once; else it does its work and is finished */
static void run_child(Ctx *c, int i) {
    c->x[0] = CHILD(i);
    c->x[8] = 0;
    if (hooked) hos_wt_graph_node(c);
    if (c->x[8] & 1) return;
    runs[i]++, done[i] = 1;
}
/* one update of the parent: the calc's step, then the current child */
static void update(int children) {
    Ctx c = {0};
    if (done[at]) {
        c.x[19] = PARENT, c.x[20] = CHILD(at), c.z = 0;   /* tst w8,#0xc: finished */
        if (hooked) hos_wt_graph_step(&c);
        if (!c.z) {
            done[at] = 0;
            at = (at + 1) % children;
            done[at] = 0;
            steps++;
        }
    }
    run_child(&c, at);
}
static void reset(uint32_t flags) {
    memset(mem, 0, sizeof mem);
    memset(runs, 0, sizeof runs);
    memset(done, 0, sizeof done);
    memcpy(mem + PARENT + 0x18, &flags, 4);
    now = (WonderTime){.ticks = 1, .ratio = 1.0f};
    at = 0, steps = 0;
}
#define CHECK(x) do { if (!(x)) { printf("line %d: %s (fps %d, children %d, steps %d)\n", __LINE__, #x, fps, children, steps); return 1; } } while (0)
/* incrementS32's calc on a node that stays running: the value it writes */
static uint32_t counter;
static void count_update(void) {
    Ctx c = {0};
    c.x[19] = PARENT, c.x[20] = counter, c.x[2] = (uint32_t)(counter + 1);
    if (hooked) hos_wt_graph_count(&c);
    counter = (uint32_t)c.x[2];
    mem[PARENT + 0x18] |= 2;   /* the runner, after the node's first calc */
}
/* f_814ac810: blackboard = s8 + input, through the hook when called from a node */
#define INPUT 0x800
static float board;
static int add_node = ADD_PLAIN;
static void add_once(void) {
    Ctx c = {0};
    uint32_t flags;
    memcpy(&flags, mem + PARENT + 0x18, 4);
    use_node((uint16_t)add_node, flags);
    const float in = 0.5f;
    memcpy(mem + INPUT, &in, 4);
    c.x[19] = OBJECT, c.x[8] = INPUT | 1;   /* the pointer's low bits are tags */
    memcpy(&c.vreg[8][0], &board, 4);
    if (hooked) hos_wt_graph_add(&c);
    float s8;
    memcpy(&s8, &c.vreg[8][0], 4);
    board = s8 + in;
}
/* a job-mode runner's constant step (frames, seconds) over `updates`, summed, through both forms of the hook */
static float job_frames[2], job_seconds[2];
static void job_update(void) {
    Ctx c = {0};
    const float one = 1.0f, dt = 1.0f / 60.0f;
    uint32_t lo, hi;
    memcpy(&lo, &one, 4), memcpy(&hi, &dt, 4);
    c.vreg[0][0] = lo, c.vreg[1][0] = hi, c.x[8] = (uint64_t)hi << 32 | lo;
    if (hooked) hos_wt_graph_job(&c), hos_wt_graph_job_pair(&c);
    for (int i = 0; i < 2; i++) {
        float s0, s1;
        uint32_t a = i ? (uint32_t)c.x[8] : (uint32_t)c.vreg[0][0], b = i ? (uint32_t)(c.x[8] >> 32) : (uint32_t)c.vreg[1][0];
        memcpy(&s0, &a, 4), memcpy(&s1, &b, 4);
        job_frames[i] += s0, job_seconds[i] += s1;
    }
}
/* WaitFrameNonVFR's calc: count += 1.0 until it reaches the target */
static int wait_update(float *count, int target) {
    Ctx c = {0};
    const float one = 1.0f;
    memcpy(&c.vreg[1][0], &one, 4);
    if (hooked) hos_wt_graph_wait(&c);
    float add;
    memcpy(&add, &c.vreg[1][0], 4);
    *count += add;
    return *count >= (float)target;
}
/* CheckFrameCount's tick: true once nothing is left */
static int countdown_update(int32_t *left) {
    Ctx c = {0};
    c.x[8] = (uint32_t)*left;
    if (hooked) hos_wt_graph_countdown(&c);
    const int32_t w = (int32_t)c.x[8] - 1;
    if (w >= 0) *left = w;
    return *left == 0;
}
static int total_runs(void) { return runs[0] + runs[1] + runs[2] + runs[3]; }

int main(int argc, char **argv) {
    const int rates[] = {60, 90, 120, 137, 144, 165, 240, 360, 1000};
    int fps = 0, children = 0;
    hooked = argc > 1 && atoi(argv[1]);
    for (children = 1; children <= 4; children++) {
        for (unsigned k = 0; k < sizeof rates / sizeof *rates; k++) {
            fps = rates[k];
            reset(0);
            for (int n = 0; n < fps * 100; n++) {
                wonder_time_advance(&now, (float)(60.0 / fps));
                update(children);
            }
            /* a step a 60 Hz frame for 100 s, each child run once per step */
            CHECK(abs(steps - 6000) <= 2);
            CHECK(total_runs() == steps + 1);
        }
        /* the rate changes from update to update */
        reset(0);
        unsigned x = 1;
        double frames = 0;
        for (int n = 0; n < 100000; n++) {
            x = x * 1664525u + 1013904223u;
            fps = rates[(x >> 16) % 9];
            wonder_time_advance(&now, (float)(60.0 / fps));
            frames += 60.0 / fps;
            update(children);
        }
        CHECK(fabs(steps - frames) <= 2);
        CHECK(total_runs() == steps + 1);
        /* 30 fps: one step per update, as before (not corrected) */
        fps = 30;
        reset(0);
        for (int n = 0; n < 300; n++) wonder_time_advance(&now, 2.0f), update(children);
        CHECK(steps == 299 && total_runs() == 300);
        /* flags bit 28 (children chained within an update): never held */
        fps = 240;
        reset(1u << 28);
        for (int n = 0; n < 240; n++) wonder_time_advance(&now, 0.25f), update(children);
        CHECK(steps == 239 && total_runs() == 240);
    }
    children = 0;
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        fps = k < sizeof rates / sizeof *rates ? rates[k] : 30;
        reset(0), counter = 0;
        for (int n = 0; n < fps * 100; n++) {
            wonder_time_advance(&now, (float)(60.0 / fps));
            count_update();
        }
        steps = (int)counter;
        CHECK(abs(steps - 6000) <= 2);
        /* entered again on an update with no tick: that first update still adds its 1 */
        reset(0), counter = 0;
        wonder_time_advance(&now, 0.25f);
        count_update();
        CHECK(counter == 1);
    }
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        fps = k < sizeof rates / sizeof *rates ? rates[k] : 30;
        reset(0), board = 0, add_node = ADD_PLAIN;
        load_graph();
        wonder_time_advance(&now, (float)(60.0 / fps));
        add_once();                            /* entering: the whole input, at every rate */
        steps = (int)board;
        CHECK(board == 0.5f);
        mem[PARENT + 0x18] |= 2;
        for (int n = 0; n < fps * 100; n++) {   /* the calc's add, one an update */
            wonder_time_advance(&now, (float)(60.0 / fps));
            add_once();
        }
        steps = (int)board;
        CHECK(fabsf(board - 3000.5f) < 6.0f);   /* f32 rounding of the sum */
        /* an input the graph already multiplies by a step is left as it is */
        board = 0, add_node = ADD_STEPPED;
        for (int n = 0; n < 100; n++) wonder_time_advance(&now, (float)(60.0 / fps)), add_once();
        CHECK(board == 50.0f);
    }
    /* the blackboard Sets: accumulating writes run on 60 Hz frames, everything else every update */
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        const int vary = k == sizeof rates / sizeof *rates;
        fps = vary ? 0 : rates[k];
        reset(0);
        load_graph();
        int writes[SETS] = {0}, updates = 0;
        double frames = 0;
        unsigned x = 7;
        for (int n = 0; n < (vary ? 100000 : fps * 100); n++) {
            x = x * 1664525u + 1013904223u;
            const float ratio = (float)(60.0 / (vary ? rates[(x >> 16) % 9] : fps));
            wonder_time_advance(&now, ratio), frames += ratio, updates++;
            for (int i = 0; i < SETS; i++) {
                uint32_t after;
                const int wrote = set_writes(i, 2u, &after);
                writes[i] += wrote;
                if (!wrote) CHECK(after == 0x80000002u);   /* finished, as after the write */
            }
        }
        for (int i = 0; i < SETS; i++) {
            steps = writes[i], children = i;
            CHECK(gated[i] ? fabs(writes[i] - frames) <= 2 : writes[i] == updates);
        }
        /* the first write after entering is never held */
        wonder_time_advance(&now, 0.25f), wonder_time_advance(&now, 0.25f);
        for (int i = 0; i < SETS; i++) CHECK(set_writes(i, 0, NULL) == 1);
        children = 0;
    }
    /* scaled writes: the value after any update is what 60 fps has at that moment, and it moves on every update */
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        const int vary = k == sizeof rates / sizeof *rates;
        fps = vary ? 0 : rates[k];
        if (!vary && fps == 60) continue;
        reset(0);
        load_graph();
        const uint64_t c_add = 0xd00, c_sub = 0xd04, c_div = 0xd08, high = 0xd0c;
        poke(c_add, 0.3f), poke(c_sub, 0.7f), poke(c_div, 1.05f), poke(high, 100.0f);
        wire(SC_ADD_MATH, 0x20, c_add, 0x28, BOARD + 4 * V);     /* c + V, under a clamp */
        wire(SC_SUB_MATH, 0x28, BOARD + 4 * W, 0x30, c_sub);     /* W - c */
        wire(SC_DIV_MATH, 0x28, BOARD + 4 * D, 0x30, c_div);     /* D / k */
        poke(BOARD + 4 * V, 0.0f), poke(BOARD + 4 * W, 10.0f), poke(BOARD + 4 * D, 1000.0f);
        poke(BOARD + 4 * E, 5.0f), poke(BOARD + 4 * P, 0.25f);
        double frames = 0;
        unsigned x = 3;
        for (int n = 0; frames < 500.0; n++) {
            x = x * 1664525u + 1013904223u;
            const float ratio = (float)(60.0 / (vary ? rates[1 + (x >> 16) % 8] : fps));
            wonder_time_advance(&now, ratio), frames += ratio;
            const float v = peek(BOARD + 4 * V), w = peek(BOARD + 4 * W), d = peek(BOARD + 4 * D), e = peek(BOARD + 4 * E);
            float_set(SC_CLAMP, V, fminf(v + 0.3f, peek(high)));
            float_set(SC_SUB, W, w - 0.7f);
            float_set(SC_DECAY, D, d / 1.05f);
            float_set(SC_EXB, E, e + peek(BOARD + 4 * P));
            steps = n;
            const double top = fmin(0.3 * frames, 100.0);
            CHECK(fabs(peek(BOARD + 4 * V) - top) < 0.02);
            CHECK(top >= 100.0 || peek(BOARD + 4 * V) > v);
            CHECK(fabs(peek(BOARD + 4 * W) - (10.0 - 0.7 * frames)) < 0.05);
            CHECK(peek(BOARD + 4 * W) < w);
            const double decayed = 1000.0 * pow(1.0 / 1.05, frames);
            CHECK(fabs(peek(BOARD + 4 * D) - decayed) < 0.002 * decayed + 1e-4);
            CHECK(peek(BOARD + 4 * D) < d || d < 1e-3f);
            CHECK(fabs(peek(BOARD + 4 * E) - (5.0 + 0.25 * frames)) < 0.05);
            CHECK(peek(BOARD + 4 * E) > e);
        }
        CHECK(peek(BOARD + 4 * V) == 100.0f);                    /* the bound itself, not close to it */
        {   /* a chase by a constant step, a lerp, and an angle lerp with a largest and smallest move (radians) */
            const uint64_t to = 0xd10, rate = 0xd14, goal = 0xd18, most = 0xd1c, least = 0xd20, snap = 0xd24, share = 0xd28;
            poke(to, 80.0f), poke(rate, 0.1f), poke(goal, 3.0f), poke(most, 0.05f), poke(least, 0.02f), poke(snap, 0.0001f);
            poke(share, 0.1f);
            poke(BOARD + 4 * G, 0.0f), poke(BOARD + 4 * L, 10.0f);
            wire(SC_LERP_NODE, 0x20, BOARD + 4 * L, 0x28, to);
            wire(SC_LERP_NODE, 0x30, rate, 0x30, rate);
            double at_frames = 0;
            for (int n = 0; at_frames < 60.0; n++) {
                x = x * 1664525u + 1013904223u;
                const float ratio = (float)(60.0 / (vary ? rates[1 + (x >> 16) % 8] : fps));
                wonder_time_advance(&now, ratio), at_frames += ratio;
                const float g = peek(BOARD + 4 * G), l = peek(BOARD + 4 * L);
                float_set(SC_CHASE, G, fminf(g + 0.2f, 3.0f));
                float_set(SC_LERP, L, l + 0.1f * (80.0f - l));
                steps = n;
                CHECK(fabs(peek(BOARD + 4 * G) - fmin(0.2 * at_frames, 3.0)) < 0.002);
                CHECK(g >= 3.0f || peek(BOARD + 4 * G) > g);
                CHECK(fabs(peek(BOARD + 4 * L) - (80.0 - 70.0 * pow(0.9, at_frames))) < 0.01);
                CHECK(peek(BOARD + 4 * L) > l);
            }
            CHECK(peek(BOARD + 4 * G) == 3.0f);
            /* 3 rad at most 0.05 a 60 Hz frame, then a tenth of what is left, then at least 0.02, onto the target */
            wire(SC_ANGLE_NODE, 0x28, BOARD + 4 * L, 0x20, share);
            wire(SC_ANGLE_NODE, 0x40, most, 0x48, least);
            wire(SC_ANGLE_NODE, 0x50, snap, 0x50, snap);
            poke(BOARD + 4 * L, 0.0f);
            at_frames = 0;
            double arrived = 0;
            for (int n = 0; n < 20000 && !arrived; n++) {
                x = x * 1664525u + 1013904223u;
                const float ratio = (float)(60.0 / (vary ? rates[1 + (x >> 16) % 8] : fps));
                wonder_time_advance(&now, ratio), at_frames += ratio;
                const float l = peek(BOARD + 4 * L), diff = 3.0f - l;
                const float size = fminf(fmaxf(fabsf(diff) * 0.1f, fminf(0.02f, fabsf(diff))), 0.05f);
                float_set(SC_ANGLE, L, l + copysignf(size, diff));
                steps = n;
                if (at_frames < 45.0) CHECK(fabs(peek(BOARD + 4 * L) - 0.05 * at_frames) < 0.002);
                CHECK(peek(BOARD + 4 * L) > l || fabsf(diff) < 0.001f);
                if (fabsf(3.0f - peek(BOARD + 4 * L)) < 0.001f) arrived = at_frames;
            }
            /* 60 fps: 50 frames at the cap, then 0.5 rad down to 0.2 by tenths, then 10 of the smallest step */
            CHECK(arrived > 66.0 && arrived < 73.0);
        }
        /* a value outside the bound is brought in at once */
        poke(BOARD + 4 * V, 120.0f);
        wonder_time_advance(&now, 0.25f);
        float_set(SC_CLAMP, V, 100.0f);
        CHECK(peek(BOARD + 4 * V) == 100.0f);
        /* left alone, every update: a copy beside arithmetic, a difference from last update's value, a stepped increment */
        const int plain[3] = {SC_COPY, SC_DELTA, SC_TAINT};
        for (int i = 0; i < 3; i++) {
            now = (WonderTime){.ticks = 0, .ratio = 0.25f};
            float_set(plain[i], V, 7.0f + i);
            CHECK(peek(BOARD + 4 * V) == 7.0f + i);
        }
        /* a store of another kind has no old value to read: held to 60 Hz frames */
        const uint32_t other_kind = 0;
        memcpy(mem + KIND, &other_kind, 4);
        CHECK(set_writes(SC_EXB, 2u, NULL) == 0);
    }
    /* a speed CalcErinGradSpeed builds up itself: the same at every moment as at 60 fps, moving on every update */
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        const int vary = k == sizeof rates / sizeof *rates;
        fps = vary ? 0 : rates[k];
        reset(0);
        float speed = 0.0f;
        double frames = 0;
        unsigned x = 5;
        for (int n = 0; frames < 120.0; n++) {
            x = x * 1664525u + 1013904223u;
            const float ratio = (float)(60.0 / (vary ? rates[(x >> 16) % 9] : fps));
            wonder_time_advance(&now, ratio), frames += ratio;
            const float next = grad_update(speed, 0.05f, 4.0f);
            steps = n;
            CHECK(fabs(next - fmin(0.05 * frames, 4.0)) < 0.002);
            CHECK(speed >= 4.0f || next > speed);
            speed = next;
        }
        CHECK(speed == 4.0f);
    }
    /* ratio 1 and 2-tick updates: every value as the game computed it */
    reset(0);
    load_graph();
    for (int n = 0; n < 100; n++) {
        wonder_time_advance(&now, n & 1 ? 2.0f : 1.0f);
        const int sc[7] = {SC_CLAMP, SC_SUB, SC_DECAY, SC_EXB, SC_CHASE, SC_LERP, SC_ANGLE};
        for (int i = 0; i < 7; i++) {
            float_set(sc[i], V, 0.125f * n);
            CHECK(peek(BOARD + 4 * V) == 0.125f * n);
        }
    }
    /* ratio 1 and 2-tick updates: every write as it is */
    reset(0);
    load_graph();
    for (int n = 0; n < 100; n++) {
        wonder_time_advance(&now, n & 1 ? 2.0f : 1.0f);
        for (int i = 0; i < SETS; i++) CHECK(set_writes(i, 2u, NULL) == 1);
    }
    /* another graph where one was: the verdict is read again (node 0's GUID and value change) */
    now = (WonderTime){.ticks = 0, .ratio = 0.25f};
    wire(9, 0x20, BOARD + 4 * V, 0x28, 0xd00);
    poke(BOARD + 4 * V, 1.0f), poke(0xd00, 0.5f);
    float_set(0, V, 1.5f);
    CHECK(peek(BOARD + 4 * V) == 1.125f);
    mem[GRAPH + 0x74 + 0x2c] ^= 1;
    memcpy(mem + GRAPH + OTHER_KEY_AT, "Z", 2);   /* it now writes a key it does not read */
    poke(BOARD + 4 * V, 1.0f);
    float_set(0, V, 1.5f);
    CHECK(peek(BOARD + 4 * V) == 1.5f);
    /* a node object that leads nowhere is left alone */
    memset(mem + CONTEXT, 0, 0x200);
    CHECK(set_writes(1, 2u, NULL) == 1);
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        fps = k < sizeof rates / sizeof *rates ? rates[k] : 30;
        reset(0);
        memset(job_frames, 0, sizeof job_frames), memset(job_seconds, 0, sizeof job_seconds);
        for (int n = 0; n < fps * 100; n++) wonder_time_advance(&now, (float)(60.0 / fps)), job_update();
        for (int i = 0; i < 2; i++) {
            steps = (int)job_frames[i];
            CHECK(fabsf(job_frames[i] - 6000.0f) < 12.0f);
            CHECK(fabsf(job_seconds[i] - 100.0f) < 0.2f);
        }
    }
    for (unsigned k = 0; k <= sizeof rates / sizeof *rates; k++) {
        fps = k < sizeof rates / sizeof *rates ? rates[k] : 30;
        reset(0);
        /* 600 60 Hz frames are 10 s at every rate */
        float count = 0;
        int32_t left = 600;
        int waited = 0, counted = 0, n = 0;
        while ((!waited || !counted) && n < fps * 100) {
            wonder_time_advance(&now, (float)(60.0 / fps));
            n++;
            if (!waited && wait_update(&count, 600)) waited = n;
            if (!counted && countdown_update(&left)) counted = n;
        }
        steps = waited;
        CHECK(fabs((double)waited / fps - 10.0) < 0.05);
        steps = counted;
        CHECK(fabs((double)counted / fps - 10.0) < 0.05);
        CHECK(left == 0);
    }
    puts("ok");
    return 0;
}
'''


def graph():
    """A small AINB (version 0x408, EXB 3) with one Set of each kind the classifier tells apart, built from nothing."""
    import struct
    pool = bytearray(b"\0")

    def word(text):
        at = len(pool)
        pool.extend(text.encode() + b"\0")
        return at

    BB_FLAG = 0x80000000   # a parameter bound to a blackboard entry
    EXB_FLAG = 0xC2000000
    float_keys, int_keys = ["V", "W", "P", "O", "F", "D", "E", "G", "L"], ["N"]

    def inp(name, node=-1, flags=0, default=0, out=0):
        return struct.pack("<IhhII", word(name), node, out, flags, default)

    exprs, instructions, signatures = [], [], []
    floats = bytearray()

    def expr(calls):
        """[(op, datatype, ...)] as 8-byte instructions; returns the flags that bind a parameter to it"""
        first = len(instructions)
        for c in calls:
            if c[0] == "fimm":       # store float GMem[a], a float kept in the parameter section
                instructions.append(struct.pack("<BBBBHH", 2, 5, 2, 3, c[1], len(floats)))
                floats.extend(struct.pack("<f", c[2]))
            elif c[0] == "imm":      # store int GMem[a], int b
                instructions.append(struct.pack("<BBBBHH", 2, 3, 2, 0, c[1], c[2]))
            elif c[0] == "add":
                instructions.append(struct.pack("<BBBBHH", 5, 3, 2, 0, 0, 1))
            else:
                if c[1] not in signatures:
                    signatures.append(c[1])
                instructions.append(struct.pack("<BBHI", 0x1B, 0, c[2], signatures.index(c[1])))
        instructions.append(struct.pack("<BBHI", 1, 0, 0, 0))
        exprs.append((first, len(instructions) - first))
        return EXB_FLAG | (len(exprs) - 1)

    get_int, step_rate = "GetBBCodeInt( Int, Int )", "StepRate( Float )"
    count = [("imm", 0, 0), ("cfn", get_int, 0), ("add",)]
    plus = expr(count)
    plus_step = expr(count + [("cfn", step_rate, 4)])

    # (name, type, key, [(param type, record)], key as a property)
    INT, FLOAT, STRING = 0, 2, 3
    key_in = lambda k: (STRING, inp("BlackboardKey", default=word(k)))
    value = lambda **a: (FLOAT, inp("F32", **a))
    sets = [
        ("SetF32ToBlackboard", "V", [value(node=9)], False),                   # 0: V + 0.5 through a math node
        ("SetS32ToLocalBlackboard", "N", [(INT, inp("S32", flags=plus))], True),        # 1: N + 1 in an expression
        ("SetS32ToLocalBlackboard", "N", [(INT, inp("S32", flags=plus_step))], True),   # 2: it uses StepRate
        ("SetF32ToBlackboard", "V", [value(node=10)], False),                  # 3: reads another key
        ("SetF32ToBlackboard", "V", [value(node=11)], False),                  # 4: through a node not known to be pure
        ("SetF32ToBlackboard", "V", [value(flags=BB_FLAG | 0)], False),        # 5: a copy of itself: nothing adds up
        ("SetF32ToBlackboard", "V", [value(node=12)], False),                  # 6: a step node in the chain
        ("AddF32ToLocalBlackboard", "V", [value()], False),                    # 7: adds a constant
        ("AddF32ToLocalBlackboard", "V", [value(node=12)], False),             # 8: adds a stepped value
    ]
    add = lambda name, *p: (name, None, list(p), False)
    bb = lambda name, key: (FLOAT, inp(name, flags=BB_FLAG | float_keys.index(key)))
    node = lambda name, at: (FLOAT, inp(name, node=at))
    constant = lambda name: (FLOAT, inp(name))
    write = lambda key, v: ("SetF32ToBlackboard", key, [v], False)
    get_float = "GetBBCodeFloat( Float, Int )"
    sum_exb = expr([("imm", 0, float_keys.index("E")), ("cfn", get_float, 0),
                    ("imm", 4, float_keys.index("P")), ("cfn", get_float, 4), ("add",)])
    chase = expr([("imm", 0, float_keys.index("G")), ("cfn", get_float, 0), ("fimm", 4, 3.0), ("fimm", 8, 0.2),
                  ("cfn", "Chase( Float, Float, Float, Float )", 0)])
    nodes = sets + [
        add("QueryGameMathAddF32", bb("InputA", "V"), constant("InputB")),                     # 9: V + c
        add("QueryGameMathAddF32", bb("InputA", "W"), constant("InputB")),                     # 10: W + c
        add("PlayerCalcMaxVelocity", (FLOAT, inp("A", node=9))),                               # 11
        add("GetMulF32StepRate", (FLOAT, inp("A", flags=BB_FLAG | 0))),                        # 12
        write("V", node("F32", 14)),                                                           # 13: clamped add
        add("MathfClamp2ByPlug", node("F32", 15), constant("Max"), constant("Min")),           # 14
        add("QueryGameMathAddF32", constant("InputA"), bb("InputB", "V")),                     # 15: c + V
        write("W", node("F32", 17)),                                                           # 16: subtraction
        add("QueryMathSubF32Custom", bb("InputA", "W"), constant("InputB")),                   # 17
        write("D", node("F32", 19)),                                                           # 18: decay
        add("QueryMathDivF32", bb("InputA", "D"), constant("InputB")),                         # 19
        write("E", (FLOAT, inp("F32", flags=sum_exb))),                                        # 20: E + P in an expression
        write("V", node("F32", 22)),                                                           # 21: V copied, W added to
        add("MakeVectorFromFloats", bb("f32_X", "V"), node("f32_Y", 10)),                      # 22
        write("O", bb("F32", "P")),                                                            # 23: O keeps P's last value
        write("V", node("F32", 25)),                                                           # 24: V + (P - O)
        add("QueryGameMathAddF32", bb("InputA", "V"), node("InputB", 26)),                     # 25
        add("QueryMathSubF32", bb("InputA", "P"), bb("InputB", "O")),                          # 26
        write("F", node("F32", 28)),                                                           # 27: F is stepped
        add("GetMulF32StepRate", constant("A")),                                               # 28
        write("V", node("F32", 30)),                                                           # 29: V + F
        add("QueryGameMathAddF32", bb("InputA", "V"), bb("InputB", "F")),                      # 30
        write("G", (FLOAT, inp("F32", flags=chase))),                                          # 31: Chase(G, 3, 0.2)
        write("L", node("F32", 33)),                                                           # 32: a lerp of itself
        add("LerpFloat", bb("FromF32", "L"), constant("Rate"), constant("ToF32")),             # 33
        write("L", node("F32", 35)),                                                           # 34: an angle lerp
        add("LerpAngleDir", bb("FromAngle", "L"), constant("ToAngle"), constant("Limit")),     # 35
    ]

    inputs = {t: [] for t in range(6)}
    properties = {t: [] for t in range(6)}
    records, blocks = [], []
    block_size = 6 * 8 + 6 * 16
    base = 0x74 + 0x3C * len(nodes)
    for i, (name, key, params, as_property) in enumerate(nodes):
        prop_span, in_span = [(0, 0)] * 6, [(0, 0)] * 6
        params = list(params)
        if key is not None:
            if as_property:
                prop_span[STRING] = (len(properties[STRING]), 1)
                properties[STRING].append(struct.pack("<III", word("BlackboardKey"), 0, word(key)))
            else:
                params.append(key_in(key))
        for t in range(6):
            mine = [r for kind, r in params if kind == t]
            in_span[t] = (len(inputs[t]), len(mine))
            inputs[t] += mine
        blocks.append(b"".join(struct.pack("<II", *s) for s in prop_span)
                      + b"".join(struct.pack("<IIII", s[0], s[1], 0, 0) for s in in_span))
        records.append(struct.pack("<HhHBBIIIIHHHHIHHI", 0, i, 0, 0, 0, word(name), 0, 0, base + block_size * i,
                                   0, 0, 0, 0, 0, 0, 0, 0) + bytes([i + 1]) * 16)

    out = bytearray(0x74) + b"".join(records) + b"".join(blocks)

    def section(data):
        at = len(out)
        out.extend(data)
        return at

    # inputs: 6 (input, output) offsets, then the records
    head = bytearray()
    at = len(out) + 6 * 8
    for t in range(6):
        size = sum(map(len, inputs[t]))
        head += struct.pack("<II", at, at + size)
        at += size
    io_at = section(head + b"".join(b"".join(inputs[t]) for t in range(6)))
    head, at = bytearray(), len(out) + 6 * 4
    for t in range(6):
        head += struct.pack("<I", at)
        at += sum(map(len, properties[t]))
    property_at = section(head + b"".join(b"".join(properties[t]) for t in range(6)))
    board = bytearray()
    for t, keys in enumerate(([], int_keys, [], float_keys, [], [], [])):
        board += struct.pack("<HHHH", len(keys), 0, 0, 0)
    for k in int_keys + float_keys:
        board += struct.pack("<II", word(k), 0)
    board_at = section(board)
    code = struct.pack("<I", len(instructions)) + b"".join(instructions)
    table = struct.pack("<I", len(exprs)) + b"".join(struct.pack("<iIiIIHHHH", -1, 0, f, n, 0, 0, 0, 0, 0) for f, n in exprs)
    names = bytearray(b"\0")
    offsets = []
    for text in signatures:
        offsets.append(len(names))
        names += text.encode() + b"\0"
    sigs = struct.pack("<I", len(signatures)) + b"".join(struct.pack("<I", o) for o in offsets)
    parts = [table, code, sigs, bytes(names), bytes(floats)]
    starts, at = [], 0x2C
    for part in parts:
        starts.append(at)
        at += len(part)
    exb = b"EXB " + struct.pack("<10I", 3, 0, 0, 0, 0, starts[0], starts[1], starts[2], starts[4], starts[3]) + b"".join(parts)
    exb_at = section(exb)
    pool_at = section(pool)
    struct.pack_into("<4sIIIIIIIII", out, 0, b"AIB ", 0x408, 0, 0, len(nodes), 0, 0, 0, board_at, pool_at)
    for header, value_at in ((0x2C, property_at), (0x34, io_at), (0x38, io_at), (0x44, exb_at)):
        struct.pack_into("<I", out, header, value_at)
    # node 0 writes "V": rename the key string it points at, a copy of its own
    first_key = next(r for r in inputs[STRING])
    other_key = pool_at + struct.unpack_from("<I", first_key, 12)[0]
    return bytes(out), other_key


def graph_header():
    data, other_key = graph()
    return ("static const unsigned char graph[] = {%s};\n#define OTHER_KEY_AT %d\n#define SETS 7\n#define ADD_PLAIN 7\n"
            "#define ADD_STEPPED 8\n#define NODES 36\n#define SC_CHASE 31\n#define SC_LERP 32\n#define SC_LERP_NODE 33\n#define SC_ANGLE 34\n"
            "#define SC_ANGLE_NODE 35\nstatic const int gated[SETS] = {0, 1, 0, 0, 0, 0, 0};\n"
            "#define SC_CLAMP 13\n#define SC_ADD_MATH 15\n#define SC_SUB 16\n#define SC_SUB_MATH 17\n#define SC_DECAY 18\n"
            "#define SC_DIV_MATH 19\n#define SC_EXB 20\n#define SC_COPY 21\n#define SC_DELTA 24\n#define SC_TAINT 29\n"
            % (",".join(map(str, data)), other_key))


@unittest.skipUnless(CC, "a C compiler is needed")
class GraphSteps(unittest.TestCase):
    def test_steps(self):
        with tempfile.TemporaryDirectory(prefix="wonder-graph-") as tmp:
            tmp = Path(tmp)
            (tmp / "hos.h").write_text(FAKE_HOS, encoding="utf-8")
            (tmp / "graph.h").write_text(graph_header(), encoding="utf-8")
            (tmp / "main.c").write_text(MAIN, encoding="utf-8")
            # beside the fake hos.h, so it is the one included
            shutil.copy(ROOT / "host" / "wonder_time_graph.c", tmp)
            exe = tmp / "t.exe"
            subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(tmp), "-I", str(ROOT / "host"), str(tmp / "main.c"),
                            str(tmp / "wonder_time_graph.c"), "-o", str(exe), *([] if os.name == "nt" else ["-lm"])], check=True)
            r = subprocess.run([str(exe), "1"], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))
            # without the hooks 90 fps already steps too often
            r = subprocess.run([str(exe), "0"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("fps 90", r.stdout)

    def test_sites(self):
        sys.path.insert(0, str(ROOT / "nx2"))
        import wonder_time_graph
        host = (ROOT / "host" / "wonder_time_graph.c").read_text(encoding="utf-8")
        for _, _, code in wonder_time_graph.SITES:
            self.assertIn("void %s(Ctx *c) {" % code.split("(")[0], host)


if __name__ == "__main__":
    unittest.main()
