"""Wonder Tumble House (issue #55): AssistantRotation's high-FPS Roll/Stop lifecycle and handler ABI.

The AssistantRotation.root graph derives PresentAngle from the 60 Hz integer GetCourseTotalFrame. Above 60 FPS held
render frames repeat PresentAngle, so the Roll node enters on every whole frame and leaves on the held frame: stock
Roll OnEnter (f_814e9a70) re-emits the Roll sound every whole frame, Roll OnLeave (f_814e9ac0) releases the node's
live 16-byte handle pair (f_804c1ac0) on every held frame, and the one-shot Stop (f_814e9c60) fires every held frame.
At 60 FPS the Roll node stays entered through a turn and leaves once at its end, so stock makes one Roll, one release
and one Stop per move/hold cycle.

The fix keeps one live Roll turn above 60 FPS: a repeated Roll OnEnter is folded into the live turn while preserving
the stock handler stack copy and node status flags (node +0x20/+0x28, +0x18), any Roll cancels a pending Stop, Roll
OnLeave suppresses the stock release while active with a readable clock, and Stop is held as one latch stamped by the
whole clock frame. The frame driver f_801fc770 arms on the first whole frame past the Stop's stamp (letting that
frame's actors Roll) and flushes once on a later frame without a Roll: cached handles are copied to reserved live-stack
scratch, released once through f_804c1ac0(-1), and the Stop wrapper f_8128f1e0 runs once on a fresh copy of the live
frame Ctx. At <=60 FPS stock Roll/OnLeave/Stop calls run unchanged; rewound clocks release silently, while invalid
clocks, resets and cap changes clear or hand back to stock without replaying stale state.

This test compiles the real host helper extracted from host/nn_vi.c through nx2/oot_patches.py's transforms of the
real lifted handler shapes (f_814e9a70, f_814e9ac0, f_814e9c60, f_801fc770), with distinct Roll/Stop nodes, real
16-byte output/status effects, a live handle table validating every release, and the graph's actual one-shot
IsCalledRollSE branches driven by the real PresentAngle formula over four complete move/hold cycles at 60/120/137/240
FPS with jitter, skipped clock boundaries and both hook/clock orders. It also compiles the earlier (failed) Stop-only
patch and asserts that it fails the Roll/release/Stop counts.

  python -m unittest tests.test_wonder_tumble_house
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nx2'))
import oot_patches as P

STOCK = r'''#include "a64.h"
void f_814e9a70(Ctx *__restrict A64_NOESC c) {
    /* nop/hint */
    { uint64_t _a=c->x[31], _b=48ULL; uint64_t _r=_a-_b; c->x[31]=_r; }
    { uint64_t _b=c->x[31]; int64_t _o=16; recomp_stp64_sp(c,(_b+_o),c->x[29],c->x[30]); }
    recomp_store64_sp(c,c->x[31] + 32,c->x[19]);
    { uint64_t _a=c->x[31], _b=16ULL; uint64_t _r=_a+_b; c->x[29]=_r; }
    { uint64_t _a=c->x[31], _b=0ULL; uint64_t _r=_a+_b; c->x[8]=_r; }
    { uint64_t _r = ((uint64_t)0 | ((c->x[0]) << 0)); c->x[19] = _r; }
c->x[30] = 0x814e9a90ULL; f_8128f190(c);
    { uint64_t _b=c->x[31]; int64_t _o=0; { uint64_t _p0,_p1; recomp_ldp64(c,(_b+_o),&_p0,&_p1); c->x[8]=_p0; c->x[9]=_p1; } }
    { uint64_t _b=c->x[31]; int64_t _o=16; { uint64_t _p0,_p1; recomp_ldp64(c,(_b+_o),&_p0,&_p1); c->x[29]=_p0; c->x[30]=_p1; } }
    { uint64_t _b=c->x[19]; int64_t _o=32; recomp_stp64_sp(c,(_b+_o),c->x[8],c->x[9]); }
    c->x[8]=recomp_load32(c,c->x[19] + 24);
    c->x[9] = 0x80000000ULL;
    c->x[9] &= 0xFFFFFFFFULL;
    { uint64_t _s = c->x[8]; uint64_t _r = (c->x[9] & ~0x3fffffffULL) | ((_s & 0x3fffffffULL) << 0); _r &= 0xFFFFFFFFULL; c->x[9] = _r; }
    recomp_store32(c,c->x[19] + 24,c->x[9]);
    A64_MARK((c->x[19] + 24), 24);
    c->x[19]=recomp_load64(c,c->x[31] + 32);
    { uint64_t _a=c->x[31], _b=48ULL; uint64_t _r=_a+_b; c->x[31]=_r; }
return;
}
void f_814e9ac0(Ctx *__restrict A64_NOESC c) {
    { uint64_t _a=c->x[0], _b=32ULL; uint64_t _r=_a+_b; c->x[0]=_r; }
    c->x[1] = 0xffffffffULL;
    c->x[1] &= 0xFFFFFFFFULL;
TAILCALL(f_804c1ac0);
}
void f_814e9c60(Ctx *__restrict A64_NOESC c) {
    /* nop/hint */
    { uint64_t _a=c->x[31], _b=48ULL; uint64_t _r=_a-_b; c->x[31]=_r; }
    { uint64_t _b=c->x[31]; int64_t _o=16; recomp_stp64_sp(c,(_b+_o),c->x[29],c->x[30]); }
    recomp_store64_sp(c,c->x[31] + 32,c->x[19]);
    { uint64_t _a=c->x[31], _b=16ULL; uint64_t _r=_a+_b; c->x[29]=_r; }
    { uint64_t _a=c->x[31], _b=0ULL; uint64_t _r=_a+_b; c->x[8]=_r; }
    { uint64_t _r = ((uint64_t)0 | ((c->x[0]) << 0)); c->x[19] = _r; }
c->x[30] = 0x814e9c80ULL; f_8128f1e0(c);
    c->x[8]=recomp_load32(c,c->x[19] + 24);
    c->x[9] = 0x80000000ULL;
    c->x[9] &= 0xFFFFFFFFULL;
    { uint64_t _b=c->x[31]; int64_t _o=16; { uint64_t _p0,_p1; recomp_ldp64(c,(_b+_o),&_p0,&_p1); c->x[29]=_p0; c->x[30]=_p1; } }
    { uint64_t _s = c->x[8]; uint64_t _r = (c->x[9] & ~0x3fffffffULL) | ((_s & 0x3fffffffULL) << 0); _r &= 0xFFFFFFFFULL; c->x[9] = _r; }
    recomp_store32(c,c->x[19] + 24,c->x[9]);
    c->x[19]=recomp_load64(c,c->x[31] + 32);
    { uint64_t _a=c->x[31], _b=48ULL; uint64_t _r=_a+_b; c->x[31]=_r; }
return;
}
void f_801fc770(Ctx *__restrict A64_NOESC c) {
    (void)c;
}
'''

PREAMBLE = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#define A64_NOESC
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(l) ((void)(l))
#define ReleaseSRWLockExclusive(l) ((void)(l))
typedef struct { uint64_t x[32]; } Ctx;
#define A64_MARK(a, n) ((void)(a), (void)(n))
#define TAILCALL(fn) do { fn(c); return; } while (0)
static int fixture_fps = 60;
static int fps_max(void) { return fixture_fps; }
static int fps_step(void) { return fixture_fps; }
static unsigned char fixture_guest[0x40000];
static unsigned char fixture_root[16];
static int fixture_bad_abi;
static char fixture_bad_why[256];
static void fixture_abi_fail(const char *why) {
    if (!fixture_bad_abi) {
        fixture_bad_abi = 1;
        snprintf(fixture_bad_why, sizeof fixture_bad_why, "%s", why);
        fprintf(stderr, "FAIL ABI: %s\n", why);
    }
}
static void *fixture_map(uint64_t a) {
    const uint32_t x = (uint32_t)a;
    if (a != (uint64_t)x) return NULL;
    if (x >= 0x83b30200u && x < 0x83b30200u + (uint32_t)sizeof fixture_root)
        return fixture_root + (x - 0x83b30200u);
    if (x >= 0x1000u && (uint64_t)x - 0x1000u < sizeof fixture_guest)
        return fixture_guest + (x - 0x1000u);
    return NULL;
}
static void *fixture_gp(uint64_t a) {
    void *p = fixture_map(a);
    if (!p) {
        fprintf(stderr, "FAIL guest address %#llx is not mapped\n", (unsigned long long)a);
        exit(96);
    }
    return p;
}
#define GP(a) fixture_gp(a)
static int hos_mem_region(uint64_t addr, uint64_t size) {
    if (!size || addr > UINT64_MAX - size) return 0;
    const uint32_t x = (uint32_t)addr;
    if (addr != (uint64_t)x) return 0;
    if (x >= 0x83b30200u && x <= 0x83b30200u + (uint32_t)sizeof fixture_root &&
        size <= (uint64_t)(0x83b30200u + (uint32_t)sizeof fixture_root - x)) return 1;
    if (x >= 0x1000u) {
        const uint64_t off = (uint64_t)x - 0x1000u;
        if (off <= sizeof fixture_guest && size <= sizeof fixture_guest - off) return 1;
    }
    return 0;
}
static inline void hos_guest_copy(uint64_t a, const void *src, uint64_t n) {
    memcpy(fixture_gp(a), src, (size_t)n);
}
static void recomp_ldp64(Ctx *c, uint64_t a, uint64_t *p0, uint64_t *p1) {
    (void)c; memcpy(p0, fixture_gp(a), 8); memcpy(p1, fixture_gp(a + 8), 8);
}
static void recomp_stp64_sp(Ctx *c, uint64_t a, uint64_t p0, uint64_t p1) {
    (void)c; memcpy(fixture_gp(a), &p0, 8); memcpy(fixture_gp(a + 8), &p1, 8);
}
static void recomp_store64_sp(Ctx *c, uint64_t a, uint64_t v) {
    (void)c; memcpy(fixture_gp(a), &v, 8);
}
static uint64_t recomp_load32(Ctx *c, uint64_t a) {
    (void)c; uint32_t v; memcpy(&v, fixture_gp(a), 4); return v;
}
static uint64_t recomp_load64(Ctx *c, uint64_t a) {
    (void)c; uint64_t v; memcpy(&v, fixture_gp(a), 8); return v;
}
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) {
    (void)c; uint32_t t = (uint32_t)v; memcpy(fixture_gp(a), &t, 4);
}
static void recomp_store64(Ctx *c, uint64_t a, uint64_t v) {
    (void)c; memcpy(fixture_gp(a), &v, 8);
}
#define FIXTURE_MAX_PAIRS 32768
typedef struct { uint64_t d0, d1; int live; } FixturePair;
static FixturePair fixture_pairs[FIXTURE_MAX_PAIRS];
static int fixture_pair_count;
static int fixture_rolls, fixture_stops, fixture_releases;
static int fixture_stops_frame, fixture_stops_handler;
static int fixture_releases_frame, fixture_releases_node;
static int fixture_overlaps;
static int fixture_live_pairs;
static int fixture_in_frame;
static int fixture_event_seq;
static uint64_t fixture_roll_out0, fixture_roll_out1;
static uint64_t fixture_stop_out0, fixture_stop_out1;
static uint64_t fixture_last_roll_node, fixture_last_roll_sp, fixture_last_roll_x8, fixture_last_roll_ctx20;
static uint64_t fixture_last_stop_sp, fixture_last_stop_x8, fixture_last_stop_ctx20, fixture_last_stop_ctx19;
static int fixture_last_stop_seq;
static uint64_t fixture_last_release_x0, fixture_last_release_x1, fixture_last_release_sp;
static uint64_t fixture_last_release_ctx20, fixture_last_release_ctx19;
static int fixture_last_release_seq;
static uint64_t fixture_make_desc(unsigned type, unsigned sub, uint32_t id) {
    uint64_t v = 0;
    const uint8_t b = (uint8_t)type;
    const uint16_t s = (uint16_t)sub;
    memcpy(&v, &b, 1);
    memcpy((unsigned char *)&v + 2, &s, 2);
    memcpy((unsigned char *)&v + 4, &id, 4);
    return v;
}
static void f_8128f190(Ctx *c) {
    fixture_rolls++;
    fixture_last_roll_node = c->x[19];
    fixture_last_roll_sp = c->x[31];
    fixture_last_roll_x8 = c->x[8];
    fixture_last_roll_ctx20 = c->x[20];
    if (!hos_mem_region(c->x[8], 16)) fixture_abi_fail("Roll x8 output pointer is not 16 live guest bytes");
    if (c->x[8] != c->x[31]) fixture_abi_fail("Roll x8 is not its handler stack frame");
    if (c->x[31] < 0x20 || !hos_mem_region(c->x[31] - 0x20, 0x40))
        fixture_abi_fail("Roll handler stack is not live guest stack");
    if (fixture_live_pairs > 0) fixture_overlaps++;
    if (fixture_pair_count <= 0 || fixture_pair_count >= FIXTURE_MAX_PAIRS) {
        fixture_abi_fail("handle pair table exhausted");
        return;
    }
    const uint32_t id = (uint32_t)fixture_pair_count++;
    fixture_pairs[id].d0 = fixture_make_desc(1, 2, id);
    fixture_pairs[id].d1 = fixture_make_desc(2, 3, id);
    fixture_pairs[id].live = 1;
    fixture_live_pairs++;
    fixture_roll_out0 = fixture_pairs[id].d0;
    fixture_roll_out1 = fixture_pairs[id].d1;
    if (hos_mem_region(c->x[8], 16)) {
        memcpy(fixture_gp(c->x[8]), &fixture_roll_out0, 8);
        memcpy(fixture_gp(c->x[8] + 8), &fixture_roll_out1, 8);
    }
}
static void f_8128f1e0(Ctx *c) {
    fixture_stops++;
    if (fixture_in_frame) fixture_stops_frame++; else fixture_stops_handler++;
    fixture_last_stop_sp = c->x[31];
    fixture_last_stop_x8 = c->x[8];
    fixture_last_stop_ctx20 = c->x[20];
    fixture_last_stop_ctx19 = c->x[19];
    if (!hos_mem_region(c->x[8], 16)) fixture_abi_fail("Stop x8 output pointer is not 16 live guest bytes");
    if ((c->x[8] & 15ULL) || (c->x[31] & 15ULL))
        fixture_abi_fail("Stop call stack/x8 is not 16-byte aligned");
    if (c->x[31] < 0x20 || !hos_mem_region(c->x[31] - 0x20, 0x40))
        fixture_abi_fail("Stop call stack is not live guest stack");
    fixture_stop_out0 = fixture_make_desc(3, 4, (uint32_t)fixture_stops);
    fixture_stop_out1 = fixture_make_desc(4, 5, (uint32_t)fixture_stops);
    if (hos_mem_region(c->x[8], 16)) {
        memcpy(fixture_gp(c->x[8]), &fixture_stop_out0, 8);
        memcpy(fixture_gp(c->x[8] + 8), &fixture_stop_out1, 8);
    }
    fixture_last_stop_seq = ++fixture_event_seq;
}
static void f_804c1ac0(Ctx *c) {
    fixture_releases++;
    if (fixture_in_frame) fixture_releases_frame++; else fixture_releases_node++;
    fixture_last_release_x0 = c->x[0];
    fixture_last_release_x1 = c->x[1];
    fixture_last_release_sp = c->x[31];
    fixture_last_release_ctx20 = c->x[20];
    fixture_last_release_ctx19 = c->x[19];
    fixture_last_release_seq = ++fixture_event_seq;
    if ((uint32_t)c->x[1] != 0xffffffffu) fixture_abi_fail("release count x1 is not -1");
    if (!hos_mem_region(c->x[0], 16)) {
        fixture_abi_fail("release pointer is not 16 live guest bytes");
        return;
    }
    uint64_t d0, d1;
    memcpy(&d0, fixture_gp(c->x[0]), 8);
    memcpy(&d1, fixture_gp(c->x[0] + 8), 8);
    int found = 0;
    for (int i = 1; i < fixture_pair_count; i++) {
        if (fixture_pairs[i].d0 == d0 && fixture_pairs[i].d1 == d1) {
            found = 1;
            if (!fixture_pairs[i].live)
                fixture_abi_fail("release of an already released handle pair");
            else {
                fixture_pairs[i].live = 0;
                fixture_live_pairs--;
            }
            break;
        }
    }
    if (!found) fixture_abi_fail("release of an unknown handle pair");
}
static void fixture_set_clock(double clock) {
    const uint64_t p = 0x1000, q = 0x1100;
    const uint32_t base = 0;
    memcpy(fixture_root, &p, 8);
    memcpy(fixture_gp(0x1000 + 72), &q, 8);
    memcpy(fixture_gp(0x1100 + 48), &clock, 8);
    memcpy(fixture_gp(0x1100 + 56), &base, 4);
}
static void fixture_clear_clock(void) { memset(fixture_root, 0, sizeof fixture_root); }
'''

LEGACY_HOST_HELPER = r'''
typedef struct { int pending; int armed; int32_t whole; } WonderRotationLatch;
static WonderRotationLatch wonder_rotation_latch;
static SRWLOCK wonder_rotation_lock = SRWLOCK_INIT;
static volatile int wonder_rotation_active;
static void wonder_rotation_clear_locked(void) {
    wonder_rotation_latch.pending = 0;
    wonder_rotation_latch.armed = 0;
    __atomic_store_n(&wonder_rotation_active, 0, __ATOMIC_RELEASE);
}
static uint64_t wr_load64(uint64_t a) { uint64_t v; memcpy(&v, GP(a), sizeof v); return v; }
static int wr_clock_readable(uint64_t a, uint64_t n) {
    return a && a <= UINT64_MAX - n && hos_mem_region(a, n);
}
static int wonder_rotation_whole(int32_t *out) {
    if (!wr_clock_readable(0x83b30200ULL, 8)) return 0;
    uint64_t p = wr_load64(0x83b30200ULL);
    if (!p || p > UINT64_MAX - 0x48 || !wr_clock_readable(p + 72, 8)) return 0;
    uint64_t q = wr_load64(p + 72);
    if (!q || q > UINT64_MAX - 0x3c || !wr_clock_readable(q + 48, 12)) return 0;
    double now;
    memcpy(&now, GP(q + 48), sizeof now);
    uint32_t base;
    memcpy(&base, GP(q + 56), sizeof base);
    double age = now - (double)base;
    if (!(age > 0.0)) age = 0.0;
    if (!(age < 2147483647.0)) age = 2147483647.0;
    *out = (int32_t)age;
    return 1;
}
void hos_wonder_rotation_reset(void) {
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    wonder_rotation_clear_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
}
void hos_wonder_rotation_roll(void) {
    if (!__atomic_load_n(&wonder_rotation_active, __ATOMIC_ACQUIRE)) return;
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (wonder_rotation_latch.pending) wonder_rotation_clear_locked();
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
}
int hos_wonder_rotation_stop(void) {
    if (fps_max() <= 60) {
        AcquireSRWLockExclusive(&wonder_rotation_lock);
        wonder_rotation_clear_locked();
        ReleaseSRWLockExclusive(&wonder_rotation_lock);
        return 1;
    }
    int32_t whole = 0;
    const int ok = wonder_rotation_whole(&whole);
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (!ok) {
        wonder_rotation_clear_locked();
        ReleaseSRWLockExclusive(&wonder_rotation_lock);
        return 1;
    }
    if (!wonder_rotation_latch.pending) {
        wonder_rotation_latch.whole = whole;
        wonder_rotation_latch.pending = 1;
        wonder_rotation_latch.armed = 0;
        __atomic_store_n(&wonder_rotation_active, 1, __ATOMIC_RELEASE);
    }
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    return 0;
}
int hos_wonder_rotation_tick(Ctx *live, Ctx *call) {
    if (!__atomic_load_n(&wonder_rotation_active, __ATOMIC_ACQUIRE)) return 0;
    int32_t whole = 0;
    const int ok = wonder_rotation_whole(&whole);
    int due = 0;
    AcquireSRWLockExclusive(&wonder_rotation_lock);
    if (wonder_rotation_latch.pending) {
        if (!ok || whole < wonder_rotation_latch.whole) {
            wonder_rotation_clear_locked();
        } else if (whole > wonder_rotation_latch.whole) {
            if (wonder_rotation_latch.armed) {
                due = 1;
                wonder_rotation_clear_locked();
            } else {
                wonder_rotation_latch.armed = 1;
            }
        }
    } else {
        __atomic_store_n(&wonder_rotation_active, 0, __ATOMIC_RELEASE);
    }
    ReleaseSRWLockExclusive(&wonder_rotation_lock);
    if (!due || !live || !call) return 0;
    const uint64_t live_sp = live->x[31];
    if (live_sp < 0x500) return 0;
    const uint64_t sp = (live_sp - 0x100) & ~15ULL;
    if (sp < 0x400 || !hos_mem_region(sp - 0x400, 0x500)) return 0;
    *call = *live;
    call->x[31] = sp;
    call->x[8] = sp + 0x80;
    return 1;
}
'''

MAIN = r'''
#define REQUIRE(cond, msg) do { if (!(cond)) { fprintf(stderr, "FAIL %s:%d: %s\n", __func__, __LINE__, (msg)); return 1; } } while (0)
#define LIVE_STACK 0x3f000ULL
#define ROLL_NODE0 0x2000ULL
#define STOP_NODE0 0x2200ULL
#define ROLL_FLAGS_INIT 0x40001234U
#define STOP_FLAGS_INIT 0x40005678U
#define ROLL_SENTINEL0 0x1111111111111111ULL
#define ROLL_SENTINEL1 0x2222222222222222ULL
#define STOP_SENTINEL0 0xfeedfacecafebeefULL
#define STOP_SENTINEL1 0x0123456789abcdefULL

typedef struct {
    float present_angle, old_angle;
    int in_roll, is_called_roll;
    int roll_entries, roll_leaves, stop_requests;
} GraphModel;

static void init_node(uint64_t node, uint32_t flags, uint64_t out0, uint64_t out1) {
    recomp_store32(NULL, node + 0x18, flags);
    recomp_store64(NULL, node + 0x20, out0);
    recomp_store64(NULL, node + 0x28, out1);
}
static void init_pair(uint64_t roll_node, uint64_t stop_node) {
    init_node(roll_node, ROLL_FLAGS_INIT, ROLL_SENTINEL0, ROLL_SENTINEL1);
    init_node(stop_node, STOP_FLAGS_INIT, STOP_SENTINEL0, STOP_SENTINEL1);
}
static uint32_t node_flags(uint64_t node) { return (uint32_t)recomp_load32(NULL, node + 0x18); }
static uint64_t node_out0(uint64_t node) { return recomp_load64(NULL, node + 0x20); }
static uint64_t node_out1(uint64_t node) { return recomp_load64(NULL, node + 0x28); }
static int check_stop_node(uint64_t stop_node) {
    if (node_flags(stop_node) != ((STOP_FLAGS_INIT & 0x3fffffffU) | 0x80000000U)) {
        fprintf(stderr, "FAIL Stop node flags %#x\n", node_flags(stop_node));
        return 1;
    }
    if (node_out0(stop_node) != STOP_SENTINEL0 || node_out1(stop_node) != STOP_SENTINEL1) {
        fprintf(stderr, "FAIL Stop node wrote node output\n");
        return 1;
    }
    return 0;
}
static void fixture_reset_run(int fps) {
    hos_wonder_rotation_reset();
    fixture_fps = fps;
    fixture_bad_abi = 0;
    fixture_bad_why[0] = 0;
    fixture_rolls = fixture_stops = fixture_releases = 0;
    fixture_stops_frame = fixture_stops_handler = 0;
    fixture_releases_frame = fixture_releases_node = 0;
    fixture_overlaps = 0;
    fixture_live_pairs = 0;
    fixture_pair_count = 1;
    fixture_in_frame = 0;
    fixture_event_seq = 0;
    memset(fixture_pairs, 0, sizeof fixture_pairs);
    fixture_roll_out0 = fixture_roll_out1 = 0;
    fixture_stop_out0 = fixture_stop_out1 = 0;
    fixture_last_roll_node = fixture_last_roll_sp = fixture_last_roll_x8 = fixture_last_roll_ctx20 = 0;
    fixture_last_stop_sp = fixture_last_stop_x8 = fixture_last_stop_ctx20 = fixture_last_stop_ctx19 = 0;
    fixture_last_stop_seq = 0;
    fixture_last_release_x0 = fixture_last_release_x1 = fixture_last_release_sp = 0;
    fixture_last_release_ctx20 = fixture_last_release_ctx19 = 0;
    fixture_last_release_seq = 0;
    fixture_set_clock(0.0);
}
static void fixture_drop_sound_state(void) {
    fixture_live_pairs = 0;
    fixture_pair_count = 1;
    memset(fixture_pairs, 0, sizeof fixture_pairs);
}
static void reset_ctx(Ctx *c) {
    memset(c, 0, sizeof *c);
    c->x[31] = LIVE_STACK;
    c->x[19] = 0x7777;
    c->x[8] = 0x8888;
    c->x[20] = 0;
}
static int roll_call(Ctx *c, uint64_t node) {
    const uint64_t old19 = c->x[19], old31 = c->x[31];
    const uint32_t pre_flags = node_flags(node);
    const int rolls0 = fixture_rolls, rel0 = fixture_releases;
    c->x[0] = node;
    f_814e9a70(c);
    if (c->x[19] != old19) { fprintf(stderr, "FAIL Roll x19 not restored\n"); return 21; }
    if (c->x[31] != old31) { fprintf(stderr, "FAIL Roll x31 not restored\n"); return 22; }
    if (fixture_bad_abi) return 23;
    if (fixture_releases != rel0) { fprintf(stderr, "FAIL Roll OnEnter released handles\n"); return 24; }
    const int calls = fixture_rolls - rolls0;
    if (calls != 0 && calls != 1) { fprintf(stderr, "FAIL Roll wrapper calls %d\n", calls); return 25; }
    if (node_flags(node) != (uint32_t)((pre_flags & 0x3fffffffU) | 0x80000000U)) {
        fprintf(stderr, "FAIL Roll node flags %#x want %#x\n", node_flags(node),
                (unsigned)((pre_flags & 0x3fffffffU) | 0x80000000U));
        return 26;
    }
    if (node_out0(node) != fixture_roll_out0 || node_out1(node) != fixture_roll_out1) {
        fprintf(stderr, "FAIL Roll node output pair mismatch (wrapper calls=%d)\n", calls);
        return 27;
    }
    if (calls == 1 && fixture_last_roll_node != node) {
        fprintf(stderr, "FAIL Roll node identity %#llx want %#llx\n",
                (unsigned long long)fixture_last_roll_node, (unsigned long long)node);
        return 28;
    }
    return calls;
}
static int roll_leave_call(Ctx *c, uint64_t node) {
    const int rel0 = fixture_releases;
    const uint64_t old19 = c->x[19], old31 = c->x[31], old20 = c->x[20];
    c->x[0] = node;
    f_814e9ac0(c);
    if (c->x[19] != old19) { fprintf(stderr, "FAIL RollLeave changed live x19\n"); return 31; }
    if (c->x[31] != old31) { fprintf(stderr, "FAIL RollLeave changed live x31\n"); return 32; }
    if (fixture_bad_abi) return 33;
    const int released = fixture_releases - rel0;
    if (released < 0 || released > 1) { fprintf(stderr, "FAIL RollLeave releases %d\n", released); return 34; }
    if (released == 1) {
        if (fixture_last_release_x0 != node + 0x20ULL ||
            (uint32_t)fixture_last_release_x1 != 0xffffffffu || fixture_last_release_sp != old31) {
            fprintf(stderr, "FAIL Roll OnLeave stock release ABI x0=%#llx x1=%#llx sp=%#llx\n",
                    (unsigned long long)fixture_last_release_x0,
                    (unsigned long long)fixture_last_release_x1,
                    (unsigned long long)fixture_last_release_sp);
            return 35;
        }
    }
    c->x[20] = old20;
    return released;
}
static int stop_call(Ctx *c, uint64_t node, uint32_t marker) {
    const uint64_t old19 = c->x[19], old31 = c->x[31], old20 = c->x[20];
    const uint32_t pre_flags = node_flags(node);
    const int stops0 = fixture_stops;
    const int handler0 = fixture_stops_handler, frame0 = fixture_stops_frame;
    c->x[0] = node;
    c->x[20] = marker;
    f_814e9c60(c);
    c->x[20] = old20;
    if (c->x[19] != old19) { fprintf(stderr, "FAIL Stop x19 not restored\n"); return 41; }
    if (c->x[31] != old31) { fprintf(stderr, "FAIL Stop x31 not restored\n"); return 42; }
    if (fixture_bad_abi) return 43;
    if (node_flags(node) != (uint32_t)((pre_flags & 0x3fffffffU) | 0x80000000U)) {
        fprintf(stderr, "FAIL Stop node flags %#x\n", node_flags(node));
        return 44;
    }
    if (node_out0(node) != STOP_SENTINEL0 || node_out1(node) != STOP_SENTINEL1) {
        fprintf(stderr, "FAIL Stop node wrote node output\n");
        return 45;
    }
    const int calls = fixture_stops - stops0;
    if (calls != 0 && calls != 1) { fprintf(stderr, "FAIL Stop wrapper calls %d\n", calls); return 46; }
    if (calls == 1) {
        if (fixture_stops_handler != handler0 + 1 || fixture_stops_frame != frame0) {
            fprintf(stderr, "FAIL immediate Stop was not a direct handler call\n");
            return 47;
        }
        if (fixture_last_stop_ctx20 != marker) {
            fprintf(stderr, "FAIL immediate Stop replayed stale x20\n");
            return 48;
        }
    } else if (fixture_stops_handler != handler0 || fixture_stops_frame != frame0) return 49;
    return calls;
}
static int frame_tick(Ctx *c, uint32_t marker) {
    c->x[20] = marker;
    const Ctx before = *c;
    const int stops0 = fixture_stops, rel0 = fixture_releases;
    fixture_in_frame = 1;
    f_801fc770(c);
    fixture_in_frame = 0;
    if (memcmp(c, &before, sizeof before) != 0) {
        fprintf(stderr, "FAIL frame hook changed live driver Ctx\n");
        return 41;
    }
    if (fixture_bad_abi) return 42;
    const uint64_t live_sp = c->x[31];
    const uint64_t expect_sp = (live_sp - 0x100ULL) & ~15ULL;
    if (fixture_stops > stops0) {
        if (fixture_stops != stops0 + 1) {
            fprintf(stderr, "FAIL frame hook emitted %d Stops at once\n", fixture_stops - stops0);
            return 43;
        }
        if (fixture_last_stop_ctx20 != marker) {
            fprintf(stderr, "FAIL deferred Stop replayed stale Ctx (marker %#x want %#x)\n",
                    (unsigned)fixture_last_stop_ctx20, (unsigned)marker);
            return 44;
        }
        if (fixture_last_stop_ctx19 != c->x[19]) {
            fprintf(stderr, "FAIL deferred Stop replayed stale x19/node context\n");
            return 45;
        }
        if (live_sp < 0x500 || fixture_last_stop_sp >= live_sp ||
            fixture_last_stop_sp + 0x100ULL > live_sp || fixture_last_stop_sp != expect_sp) {
            fprintf(stderr, "FAIL deferred Stop stack %#llx is not reserved below live SP %#llx\n",
                    (unsigned long long)fixture_last_stop_sp, (unsigned long long)live_sp);
            return 46;
        }
        if (fixture_last_stop_x8 != expect_sp + 0x80ULL ||
            fixture_last_stop_x8 + 16ULL > live_sp) {
            fprintf(stderr, "FAIL deferred Stop x8 scratch is not on the live guest stack\n");
            return 47;
        }
        if (recomp_load64(NULL, fixture_last_stop_x8) != fixture_stop_out0 ||
            recomp_load64(NULL, fixture_last_stop_x8 + 8) != fixture_stop_out1) {
            fprintf(stderr, "FAIL deferred Stop scratch output was not written\n");
            return 48;
        }
    } else if (fixture_stops != stops0) return 49;
    if (fixture_releases > rel0) {
        if (fixture_releases != rel0 + 1) {
            fprintf(stderr, "FAIL frame hook released %d handle pairs at once\n", fixture_releases - rel0);
            return 51;
        }
        if (fixture_last_release_ctx20 != marker || fixture_last_release_ctx19 != c->x[19]) {
            fprintf(stderr, "FAIL deferred release replayed stale Ctx context\n");
            return 52;
        }
        if (live_sp < 0x500 || fixture_last_release_sp != expect_sp ||
            fixture_last_release_x0 != expect_sp + 0x60ULL ||
            (uint32_t)fixture_last_release_x1 != 0xffffffffu) {
            fprintf(stderr, "FAIL deferred release ABI sp=%#llx x0=%#llx x1=%#llx\n",
                    (unsigned long long)fixture_last_release_sp,
                    (unsigned long long)fixture_last_release_x0,
                    (unsigned long long)fixture_last_release_x1);
            return 53;
        }
        if (fixture_stops > stops0 && !(fixture_last_release_seq < fixture_last_stop_seq)) {
            fprintf(stderr, "FAIL deferred release did not precede Stop\n");
            return 54;
        }
    } else if (fixture_releases != rel0) return 55;
    return 12;   /* (0 signals "no frame actions"; 12 means the hook ran cleanly) */
}

/* PresentAngle from the graph: StopTime 300 and AngleFrame 300 (CyclePerFrame 1200 / (360 / RotaryAngle 90))
   give the 600-frame quarter; four quarters make the 2400-frame turn. */
static float angle_for_frame(int32_t t) {
    const float angle_frame = 1200.0f / (360.0f / 90.0f);
    const int base = (int)(angle_frame + 300.0f);
    int mod = t % base;
    if (mod < 0) mod += base;
    int div = t / base;
    if (div < 0) div -= 1;
    int deg = (div * 90) % 360;
    if (deg < 0) deg += 360;
    const int within = mod >= (int)angle_frame ? (int)angle_frame : mod;
    const float frac = (90.0f / angle_frame) * (float)within;
    return frac + (float)deg;
}
static void model_init(GraphModel *m) {
    m->present_angle = 0.0f;
    m->old_angle = 0.0f;
    m->in_roll = m->is_called_roll = 0;
    m->roll_entries = m->roll_leaves = m->stop_requests = 0;
}
static int model_update(GraphModel *m, Ctx *c, uint64_t roll_node, uint64_t stop_node,
                        int32_t t, uint32_t stop_marker) {
    m->old_angle = m->present_angle;
    m->present_angle = angle_for_frame(t);
    if (m->present_angle != m->old_angle) {
        if (!m->in_roll) {
            m->in_roll = 1;
            m->is_called_roll = 1;
            m->roll_entries++;
            const int r = roll_call(c, roll_node);
            if (r > 1) return r;
        }
    } else {
        if (m->in_roll) {
            m->in_roll = 0;
            m->roll_leaves++;
            const int r = roll_leave_call(c, roll_node);
            if (r > 1) return r;
        }
        if (m->is_called_roll) {
            m->is_called_roll = 0;
            m->stop_requests++;
            const int r = stop_call(c, stop_node, stop_marker);
            if (r > 1) return r;
        }
    }
    return 0;
}
static int run_cycle(int fps, int jitter, int skip, int clock_first, uint64_t roll_node, uint64_t stop_node) {
    Ctx c;
    reset_ctx(&c);
    fixture_reset_run(fps);
    init_pair(roll_node, stop_node);
    GraphModel m;
    model_init(&m);
    double clock = 0.0;
    fixture_set_clock(clock);
    if (frame_tick(&c, 0xabc00000u) != 12) return 11;
    const double base = 60.0 / (double)fps;
    int frame = 0;
    while (clock < 2390.0 && frame < fps * 120) {
        frame++;
        double dt = base;
        if (jitter) dt *= (frame % 3 == 0) ? 0.98 : ((frame % 3 == 1) ? 1.03 : 0.99);
        if (skip && frame % 29 == 0) dt += 2.25;
        const uint32_t marker = 0xabc00000u + (uint32_t)frame;
        if (clock_first) {
            clock += dt;
            fixture_set_clock(clock);
            if (frame_tick(&c, marker) != 12) return 12;
        } else {
            if (frame_tick(&c, marker) != 12) return 13;
            clock += dt;
            fixture_set_clock(clock);
        }
        const int32_t t = (int32_t)clock;
        const int ur = model_update(&m, &c, roll_node, stop_node, t, 0xdead0000u + (uint32_t)frame);
        if (ur != 0) return 14;
    }
    if (fixture_bad_abi) {
        fprintf(stderr, "FAIL cycle fps=%d jitter=%d skip=%d order=%s: %s\n",
                fps, jitter, skip, clock_first ? "clock-first" : "hook-first", fixture_bad_why);
        return 52;
    }
    if (m.in_roll || m.is_called_roll) {
        fprintf(stderr, "FAIL graph model ended mid-turn fps=%d order=%d\n", fps, clock_first);
        return 53;
    }
    if (m.roll_entries != m.roll_leaves || m.roll_leaves != m.stop_requests) {
        fprintf(stderr, "FAIL one-shot IsCalledRollSE model entries=%d leaves=%d stop_requests=%d\n",
                m.roll_entries, m.roll_leaves, m.stop_requests);
        return 54;
    }
    if (check_stop_node(stop_node)) return 55;
    if (fixture_rolls != 4 || fixture_releases != 4 || fixture_stops != 4) {
        fprintf(stderr,
                "FAIL cycle fps=%d jitter=%d skip=%d order=%s: Roll wrapper starts=%d releases=%d"
                "(frame=%d,node=%d) Stops=%d(frame=%d,handler=%d) roll_entries=%d roll_leaves=%d"
                " stop_requests=%d overlaps=%d live=%d (want starts=4 releases=4 Stops=4)\n",
                fps, jitter, skip, clock_first ? "clock-first" : "hook-first",
                fixture_rolls, fixture_releases, fixture_releases_frame, fixture_releases_node,
                fixture_stops, fixture_stops_frame, fixture_stops_handler,
                m.roll_entries, m.roll_leaves, m.stop_requests,
                fixture_overlaps, fixture_live_pairs);
        return 60;
    }
    if (fixture_overlaps != 0 || fixture_live_pairs != 0) {
        fprintf(stderr, "FAIL cycle fps=%d overlaps=%d live_pairs=%d\n",
                fps, fixture_overlaps, fixture_live_pairs);
        return 61;
    }
    if (fps <= 60) {
        if (m.roll_entries != 4 || m.roll_leaves != 4 || m.stop_requests != 4) {
            fprintf(stderr, "FAIL 60 fps stock lifecycle entries=%d leaves=%d stop_requests=%d\n",
                    m.roll_entries, m.roll_leaves, m.stop_requests);
            return 62;
        }
        if (fixture_releases_node != 4 || fixture_releases_frame != 0 ||
            fixture_stops_handler != 4 || fixture_stops_frame != 0) {
            fprintf(stderr, "FAIL 60 fps stock paths releases(node=%d frame=%d) stops(handler=%d frame=%d)\n",
                    fixture_releases_node, fixture_releases_frame,
                    fixture_stops_handler, fixture_stops_frame);
            return 63;
        }
    } else {
        if (m.roll_entries <= 100 || m.roll_leaves <= 100 || m.stop_requests <= 100) {
            fprintf(stderr, "FAIL >60 fps repeated phases not exercised: fps=%d entries=%d leaves=%d stop_requests=%d\n",
                    fps, m.roll_entries, m.roll_leaves, m.stop_requests);
            return 64;
        }
        if (fixture_releases_node != 0 || fixture_releases_frame != 4 ||
            fixture_stops_handler != 0 || fixture_stops_frame != 4) {
            fprintf(stderr, "FAIL >60 fps deferred paths fps=%d releases(node=%d frame=%d) stops(handler=%d frame=%d)\n",
                    fps, fixture_releases_node, fixture_releases_frame,
                    fixture_stops_handler, fixture_stops_frame);
            return 65;
        }
    }
    if (node_flags(roll_node) != ((ROLL_FLAGS_INIT & 0x3fffffffU) | 0x80000000U) ||
        node_flags(stop_node) != ((STOP_FLAGS_INIT & 0x3fffffffU) | 0x80000000U)) {
        fprintf(stderr, "FAIL final node flags roll=%#x stop=%#x\n",
                node_flags(roll_node), node_flags(stop_node));
        return 66;
    }
    if (node_out0(roll_node) != fixture_roll_out0 || node_out1(roll_node) != fixture_roll_out1 ||
        node_out0(stop_node) != STOP_SENTINEL0 || node_out1(stop_node) != STOP_SENTINEL1) {
        fprintf(stderr, "FAIL final node output pair\n");
        return 67;
    }
    printf("cycle fps=%d jitter=%d skip=%d order=%s: starts=%d releases=%d(node=%d,frame=%d) "
           "Stops=%d(handler=%d,frame=%d) roll_entries=%d roll_leaves=%d stop_requests=%d\n",
           fps, jitter, skip, clock_first ? "clock-first" : "hook-first",
           fixture_rolls, fixture_releases, fixture_releases_node, fixture_releases_frame,
           fixture_stops, fixture_stops_handler, fixture_stops_frame,
           m.roll_entries, m.roll_leaves, m.stop_requests);
    return 0;
}
static int abi_and_context_test(void) {
    Ctx c;
    reset_ctx(&c);
    const uint64_t roll_node = ROLL_NODE0 + 0x40, stop_node = STOP_NODE0 + 0x80;

    /* <=60 stock: Roll writes 16 bytes to node +0x20/+0x28 and flags; OnLeave releases node +0x20 once; Stop is immediate. */
    fixture_reset_run(60);
    init_pair(roll_node, stop_node);
    fixture_set_clock(10.0);
    if (roll_call(&c, roll_node) != 1) return 1;
    const uint64_t out0 = node_out0(roll_node), out1 = node_out1(roll_node);
    REQUIRE(fixture_live_pairs == 1 && fixture_rolls == 1, "60 fps Roll wrapper/live pair");
    REQUIRE(roll_leave_call(&c, roll_node) == 1, "60 fps Roll OnLeave stock release");
    REQUIRE(fixture_live_pairs == 0 && fixture_releases == 1, "60 fps release balance");
    REQUIRE(stop_call(&c, stop_node, 0xdead0001u) == 1, "60 fps immediate Stop");
    REQUIRE(fixture_stops == 1 && fixture_stops_handler == 1, "60 fps Stop handler path");
    REQUIRE(node_out0(roll_node) == out0 && node_out1(roll_node) == out1, "60 fps Roll output preserved");
    if (check_stop_node(stop_node)) return 2;

    /* >60 distinct Roll/Stop nodes: suppressed OnLeave, deferred Stop, frame arms then flushes release before Stop. */
    fixture_reset_run(137);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(20.0);
    REQUIRE(roll_call(&c, roll_node) == 1, ">60 Roll wrapper");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, ">60 Roll OnLeave release suppressed");
    REQUIRE(fixture_live_pairs == 1 && fixture_releases == 0, ">60 live pair kept across held frame");
    REQUIRE(stop_call(&c, stop_node, 0xdeadbeefu) == 0, ">60 Stop deferred");
    REQUIRE(fixture_stops == 0 && check_stop_node(stop_node) == 0, ">60 deferred Stop still updates flags");
    fixture_set_clock(21.0);
    REQUIRE(frame_tick(&c, 0xbeef0001u) == 12, ">60 arm frame tick");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, ">60 arm frame emits nothing");
    REQUIRE(frame_tick(&c, 0xbeef0002u) == 12, ">60 flush frame tick");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0, ">60 one deferred release and Stop");
    REQUIRE(fixture_stops_frame == 1 && fixture_releases_frame == 1, ">60 flush uses frame Ctx paths");
    REQUIRE(fixture_last_stop_ctx20 == 0xbeef0002u, ">60 fresh frame marker used");
    REQUIRE(frame_tick(&c, 0xbeef0003u) == 12 && frame_tick(&c, 0xbeef0004u) == 12, ">60 idle frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1, ">60 no duplicate Stop/release");

    /* Duplicate Roll preserves live 16 bytes and flags, cancels an armed pending Stop, then turn finishes once. */
    fixture_reset_run(240);
    reset_ctx(&c);
    const uint64_t roll_node2 = ROLL_NODE0 + 0x240, stop_node2 = STOP_NODE0 + 0x280;
    init_pair(roll_node2, stop_node2);
    fixture_set_clock(50.0);
    REQUIRE(roll_call(&c, roll_node2) == 1, "240 duplicate-test first Roll");
    const uint64_t pair0 = node_out0(roll_node2), pair1 = node_out1(roll_node2);
    REQUIRE(roll_leave_call(&c, roll_node2) == 0, "240 leave suppressed");
    REQUIRE(stop_call(&c, stop_node2, 0x1111u) == 0, "240 Stop pending");
    fixture_set_clock(51.0);
    REQUIRE(frame_tick(&c, 0xbeef0010u) == 12, "240 pending arm frame");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "240 armed pending not flushed yet");
    recomp_store32(NULL, roll_node2 + 0x18, 0x4000ace1u);
    REQUIRE(roll_call(&c, roll_node2) == 0, "240 duplicate Roll skips wrapper");
    REQUIRE(fixture_rolls == 1 && fixture_releases == 0, "240 duplicate Roll no new wrapper/release");
    REQUIRE(node_out0(roll_node2) == pair0 && node_out1(roll_node2) == pair1,
            "240 duplicate Roll preserves live 16-byte output");
    REQUIRE(node_flags(roll_node2) == 0x8000ace1u, "240 duplicate Roll still updates status flags");
    fixture_set_clock(52.0);
    REQUIRE(frame_tick(&c, 0xbeef0012u) == 12 && frame_tick(&c, 0xbeef0013u) == 12, "240 canceled ticks");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0 && fixture_live_pairs == 1,
            "240 duplicate Roll canceled pending Stop");
    REQUIRE(roll_leave_call(&c, roll_node2) == 0, "240 final leave suppressed");
    REQUIRE(stop_call(&c, stop_node2, 0x2222u) == 0, "240 final Stop deferred");
    fixture_set_clock(53.0);
    REQUIRE(frame_tick(&c, 0xbeef0014u) == 12, "240 final arm frame");
    REQUIRE(frame_tick(&c, 0xbeef0015u) == 12, "240 final flush frame");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "240 final one release and Stop");
    return 0;
}
static int negative_controls(void) {
    Ctx c;
    const uint64_t roll_node = ROLL_NODE0 + 0x300, stop_node = STOP_NODE0 + 0x340;

    /* Frozen clock (pause-like): pending waits without emitting; once time advances it arms then flushes once. */
    fixture_reset_run(240);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(70.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "pause Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "pause leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x41u) == 0, "pause Stop deferred");
    for (int i = 0; i < 20; i++)
        REQUIRE(frame_tick(&c, 0x100u + (uint32_t)i) == 12, "pause frozen frame tick");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0 && fixture_live_pairs == 1,
            "frozen clock emits nothing");
    fixture_set_clock(71.0);
    REQUIRE(frame_tick(&c, 0x120u) == 12, "pause arm frame");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "pause arm emits nothing");
    REQUIRE(frame_tick(&c, 0x121u) == 12, "pause flush frame");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "pause flush emits one release and Stop");

    /* Rewound clock: release cached pair silently (no Stop in the new phase), then fresh turn works. */
    fixture_reset_run(120);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(500.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "reset Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "reset leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x30u) == 0, "reset Stop pending");
    fixture_set_clock(501.0);
    REQUIRE(frame_tick(&c, 0x31u) == 12, "reset arm frame");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "reset arm emits nothing");
    fixture_set_clock(0.0);
    REQUIRE(frame_tick(&c, 0x32u) == 12, "reset rewind frame");
    REQUIRE(fixture_stops == 0 && fixture_releases == 1 && fixture_live_pairs == 0,
            "rewound clock releases silently once");
    fixture_set_clock(1.0);
    REQUIRE(frame_tick(&c, 0x34u) == 12 && frame_tick(&c, 0x35u) == 12, "reset idle frames");
    REQUIRE(fixture_stops == 0 && fixture_releases == 1, "rewound clock no stale Stop");
    REQUIRE(roll_call(&c, roll_node) == 1, "fresh Roll after rewind");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "fresh leave after rewind");
    REQUIRE(stop_call(&c, stop_node, 0x36u) == 0, "fresh Stop after rewind");
    fixture_set_clock(2.0);
    REQUIRE(frame_tick(&c, 0x37u) == 12 && frame_tick(&c, 0x38u) == 12, "fresh flush frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 2 && fixture_live_pairs == 0,
            "fresh turn after rewind emits one release and Stop");

    /* Explicit transition reset clears pending/active/handles; stale work never sounds in the new stage. */
    fixture_reset_run(120);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(10.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "explicit reset Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "explicit reset leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x37u) == 0, "explicit reset Stop pending");
    fixture_set_clock(11.0);
    REQUIRE(frame_tick(&c, 0x38u) == 12, "explicit reset arm frame");
    hos_wonder_rotation_reset();
    fixture_drop_sound_state();
    REQUIRE(frame_tick(&c, 0x39u) == 12 && frame_tick(&c, 0x3au) == 12, "explicit reset idle frames");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "explicit reset suppresses stale Stop/release");
    fixture_set_clock(5.0);
    init_pair(roll_node, stop_node);
    REQUIRE(roll_call(&c, roll_node) == 1, "post-reset Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "post-reset leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x3bu) == 0, "post-reset Stop deferred");
    fixture_set_clock(6.0);
    REQUIRE(frame_tick(&c, 0x3cu) == 12 && frame_tick(&c, 0x3du) == 12, "post-reset flush frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "post-reset fresh turn emits one release and Stop");

    /* Invalid clock pointer chain: pending clears safely without replaying a wrapper into stale state. */
    fixture_reset_run(120);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(20.0);
    REQUIRE(stop_call(&c, stop_node, 0x3du) == 0, "invalid-clock Stop pending");
    fixture_clear_clock();
    REQUIRE(frame_tick(&c, 0x3eu) == 12, "invalid-clock clear frame");
    fixture_set_clock(21.0);
    REQUIRE(frame_tick(&c, 0x3fu) == 12 && frame_tick(&c, 0x40u) == 12, "invalid-clock idle frames");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "invalid clock clears pending without stale Stop");

    /* Invalid clock with live handles: Roll OnLeave allows stock release; Stop falls back to one immediate wrapper. */
    fixture_reset_run(120);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(30.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "invalid-clock live Roll");
    fixture_clear_clock();
    REQUIRE(roll_leave_call(&c, roll_node) == 1, "invalid clock allows stock Roll OnLeave release");
    REQUIRE(fixture_live_pairs == 0 && fixture_releases == 1, "invalid clock stock release balance");
    REQUIRE(stop_call(&c, stop_node, 0x41u) == 1, "invalid clock Stop falls back immediate");
    REQUIRE(fixture_stops == 1 && fixture_stops_handler == 1, "invalid clock one immediate Stop");
    fixture_set_clock(31.0);
    REQUIRE(frame_tick(&c, 0x42u) == 12 && frame_tick(&c, 0x43u) == 12, "invalid-clock fallback ticks");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1, "invalid clock fallback leaves no latch");
    return 0;
}
static int reset_cap_pause_controls(void) {
    Ctx c;
    const uint64_t roll_node = ROLL_NODE0 + 0x380, stop_node = STOP_NODE0 + 0x3c0;

    /* Duplicate Stop requests while pending coalesce: both stop nodes update flags, one release and one Stop. */
    fixture_reset_run(137);
    reset_ctx(&c);
    const uint64_t stop_node2 = STOP_NODE0 + 0x400;
    init_pair(roll_node, stop_node);
    init_node(stop_node2, STOP_FLAGS_INIT, STOP_SENTINEL0, STOP_SENTINEL1);
    fixture_set_clock(70.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "duplicate Stop setup Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "duplicate Stop setup leave");
    REQUIRE(stop_call(&c, stop_node, 0x20u) == 0, "duplicate Stop first request");
    REQUIRE(stop_call(&c, stop_node2, 0x21u) == 0, "duplicate Stop second request");
    REQUIRE(fixture_stops == 0 && fixture_live_pairs == 1, "duplicate Stop requests pending");
    if (check_stop_node(stop_node) || check_stop_node(stop_node2)) return 1;
    fixture_set_clock(71.0);
    REQUIRE(frame_tick(&c, 0x22u) == 12 && frame_tick(&c, 0x23u) == 12, "duplicate Stop flush frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "duplicate Stop coalesces to one release and Stop");
    fixture_set_clock(72.0);
    REQUIRE(frame_tick(&c, 0x24u) == 12 && frame_tick(&c, 0x25u) == 12, "duplicate Stop idle frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1, "duplicate Stop no later sound");

    /* Cap drops to 60 while a true deferred Stop is pending: flush once, later stock Stops are immediate. */
    fixture_reset_run(240);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(30.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "cap-drop Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "cap-drop leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x50u) == 0, "cap-drop Stop deferred");
    fixture_fps = 60;
    fixture_set_clock(31.0);
    REQUIRE(frame_tick(&c, 0x51u) == 12, "cap-drop arm frame");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0, "cap-drop arm emits nothing");
    REQUIRE(frame_tick(&c, 0x52u) == 12, "cap-drop flush frame");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "cap-drop pending flushes one release and Stop");
    REQUIRE(stop_call(&c, stop_node, 0x53u) == 1, "cap-drop later stock Stop immediate");
    REQUIRE(fixture_stops == 2 && fixture_stops_handler == 1, "cap-drop immediate Stop handler path");
    fixture_set_clock(32.0);
    REQUIRE(frame_tick(&c, 0x54u) == 12, "cap-drop idle frame");
    REQUIRE(fixture_stops == 2 && fixture_releases == 1, "cap-drop no stale latch");

    /* Cap drops while a false pending Stop waits, then Roll cancels it in the live turn without leaking handles. */
    fixture_reset_run(240);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(40.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "cap-drop cancel Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "cap-drop cancel leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x60u) == 0, "cap-drop cancel Stop pending");
    fixture_fps = 60;
    REQUIRE(roll_call(&c, roll_node) == 0, "cap-drop Roll at 60 folds into live turn");
    REQUIRE(fixture_rolls == 1 && fixture_live_pairs == 1, "cap-drop Roll at 60 keeps one live pair");
    fixture_set_clock(41.0);
    REQUIRE(frame_tick(&c, 0x61u) == 12 && frame_tick(&c, 0x62u) == 12, "cap-drop canceled ticks");
    REQUIRE(fixture_stops == 0 && fixture_releases == 0 && fixture_live_pairs == 1,
            "cap-drop Roll canceled pending Stop");
    REQUIRE(roll_leave_call(&c, roll_node) == 1, "cap-drop 60 leave releases stock");
    REQUIRE(fixture_releases == 1 && fixture_live_pairs == 0, "cap-drop 60 leave release balance");
    REQUIRE(stop_call(&c, stop_node, 0x63u) == 1, "cap-drop 60 Stop immediate");
    REQUIRE(fixture_stops == 1 && fixture_stops_handler == 1, "cap-drop 60 one Stop");

    /* Cap rises while pending waits: still one release and Stop, no stuck loop. */
    fixture_reset_run(120);
    reset_ctx(&c);
    init_pair(roll_node, stop_node);
    fixture_set_clock(80.0);
    REQUIRE(roll_call(&c, roll_node) == 1, "cap-rise Roll");
    REQUIRE(roll_leave_call(&c, roll_node) == 0, "cap-rise leave suppressed");
    REQUIRE(stop_call(&c, stop_node, 0x70u) == 0, "cap-rise Stop pending");
    fixture_fps = 240;
    fixture_set_clock(81.0);
    REQUIRE(frame_tick(&c, 0x71u) == 12 && frame_tick(&c, 0x72u) == 12, "cap-rise flush frames");
    REQUIRE(fixture_stops == 1 && fixture_releases == 1 && fixture_live_pairs == 0,
            "cap-rise one release and Stop");
    return 0;
}
int main(void) {
    const int rates[] = {60, 120, 137, 240};
    for (int i = 0; i < 4; i++) {
        const int fps = rates[i];
        for (int order = 0; order < 2; order++) {
            for (int jitter = 0; jitter < 2; jitter++) {
                for (int skip = 0; skip < 2; skip++) {
                    const uint64_t roll_node = ROLL_NODE0 + 0x500 + (uint64_t)(i * 4 + order * 2 + jitter) * 0x100;
                    const uint64_t stop_node = STOP_NODE0 + 0x500 + (uint64_t)(i * 4 + order * 2 + jitter) * 0x100 + 0x40;
                    if (run_cycle(fps, jitter, skip, order, roll_node, stop_node) != 0) return 10;
                }
            }
        }
    }
    if (abi_and_context_test() != 0) return 50;
    if (negative_controls() != 0) return 51;
    if (reset_cap_pause_controls() != 0) return 52;
    puts("PASS: Tumble House keeps one Roll start, one release and one Stop per move/hold cycle at 60-240 FPS");
    return 0;
}
'''


def compiler():
    env = os.environ.get('WONDER_TEST_CC')
    if env:
        return env
    for name in ('clang', 'gcc', 'cc'):
        path = shutil.which(name)
        if path:
            return path
    local = ROOT.parent / 'longshot-wonder/LongshotBuilder/tools/llvm-mingw/bin/clang.exe'
    return str(local) if local.exists() else None


def host_helper():
    src = (ROOT / 'host' / 'nn_vi.c').read_text(encoding='utf-8')
    m = re.search(r'typedef struct \{\n    int pending;.*?\n'
                  r'int hos_wonder_rotation_tick\(Ctx \*live, Ctx \*call\) \{.*?\n\}\n', src, re.S)
    return m.group(0) if m else None


def legacy_patch(s):
    """The earlier failed Stop-only patch: Roll always wraps, OnLeave still releases, Stop is latched."""
    mark = "(legacy issue 55 Stop latch)"
    if (P.WONDER_ROTATION_ROLL_CALL not in s or P.WONDER_ROTATION_STOP_CALL not in s or
            P.WONDER_ROTATION_FRAME_HEAD not in s):
        raise AssertionError('fixture no longer has the legacy patch anchors')
    roll_old = ("    hos_wonder_rotation_roll();   /* " + mark + " */\n" +
                P.WONDER_ROTATION_ROLL_CALL)
    s = s.replace(P.WONDER_ROTATION_ROLL_CALL, roll_old, 1)
    stop_old = ("    if (hos_wonder_rotation_stop()) { c->x[30] = 0x814e9c80ULL; f_8128f1e0(c); }"
                "   /* " + mark + " */\n")
    s = s.replace(P.WONDER_ROTATION_STOP_CALL, stop_old, 1)
    frame_old = ("    {\n"
                 "        Ctx _rot_call;\n"
                 "        if (hos_wonder_rotation_tick(c, &_rot_call)) {\n"
                 "            f_8128f1e0(&_rot_call);\n"
                 "        }\n"
                 "    }\n")
    s = s.replace(P.WONDER_ROTATION_FRAME_HEAD, P.WONDER_ROTATION_FRAME_HEAD + frame_old, 1)
    decl = ("extern void hos_wonder_rotation_roll(void);\n"
            "extern int hos_wonder_rotation_stop(void);\n"
            "extern int hos_wonder_rotation_tick(Ctx *live, Ctx *call);\n")
    s = s.replace('#include "a64.h"\n', '#include "a64.h"\n' + decl, 1)
    return s


def build_source(mode='new'):
    fixture = STOCK
    if mode == 'new':
        helper = host_helper()
        if not helper:
            raise AssertionError('host/nn_vi.c has no AssistantRotation sound helper')
        patch = getattr(P, 'patch_wonder_rotation_sound', None)
        if patch is None:
            raise AssertionError('nx2/oot_patches.py has no AssistantRotation sound patch')
        fixture = patch(STOCK)
    elif mode == 'legacy':
        helper = LEGACY_HOST_HELPER
        fixture = legacy_patch(STOCK)
    elif mode == 'stock':
        helper = host_helper() or ''
    else:
        raise ValueError(mode)
    body = fixture.replace('#include "a64.h"\n', '', 1)
    return PREAMBLE + '\n' + helper + '\n' + body + '\n' + MAIN


HAS_PATCH = hasattr(P, 'patch_wonder_rotation_sound')


class TumbleHouseSoundTests(unittest.TestCase):
    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_patch_idempotent_anchors_and_declarations(self):
        out = P.patch_wonder_rotation_sound(STOCK)
        self.assertEqual(out.count('hos_wonder_rotation_roll(c)'), 1)
        self.assertEqual(out.count('hos_wonder_rotation_roll_result(c->x[31])'), 1)
        self.assertEqual(out.count('hos_wonder_rotation_roll_leave()'), 1)
        self.assertEqual(out.count('if (hos_wonder_rotation_stop())'), 1)
        self.assertEqual(out.count('hos_wonder_rotation_tick(c, &_rot_call)'), 1)
        self.assertEqual(out.count('f_804c1ac0(&_rot_release)'), 1)
        self.assertEqual(out.count(P.WONDER_ROTATION_MARK), 4)
        self.assertIn(P.WONDER_ROTATION_DECL, out)
        self.assertIn('void f_8128f1e0(Ctx *A64_NOESC);', out)
        self.assertIn('void f_804c1ac0(Ctx *A64_NOESC);', out)
        self.assertNotIn('_rot_save', out)
        self.assertNotIn('Ctx _rot_ctx', out)
        self.assertNotIn('memcpy(out, &s->ctx', out)
        self.assertEqual(P.patch_wonder_rotation_sound(out), out)
        self.assertEqual(P.patch_wonder_rotation_sound('#include "a64.h"\n'), '#include "a64.h"\n')
        with self.assertRaises(RuntimeError):
            P.patch_wonder_rotation_sound(STOCK.replace(P.WONDER_ROTATION_ROLL_CALL, 'x;\n', 1))
        with self.assertRaises(RuntimeError):
            P.patch_wonder_rotation_sound(STOCK.replace(P.WONDER_ROTATION_STOP_CALL, 'y;\n', 1))
        with self.assertRaises(RuntimeError):
            P.patch_wonder_rotation_sound(STOCK.replace(P.WONDER_ROTATION_LEAVE_CALL, 'TAILCALL(other);\n', 1))
        sound_only = STOCK.replace(P.WONDER_ROTATION_FRAME_HEAD + '    (void)c;\n}\n', '')
        self.assertIn('hos_wonder_rotation_roll(c)', P.patch_file(sound_only, 'test.c')[0])

    @unittest.skipUnless(HAS_PATCH, 'no patch yet')
    def test_sound_cycle_regression(self):
        cc = compiler()
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory(prefix='wonder-tumble-') as d:
            def compile_and_run(mode):
                src, exe = os.path.join(d, mode + '.c'), os.path.join(d, mode + '.exe')
                Path(src).write_text(build_source(mode), encoding='utf-8')
                build = subprocess.run([cc, '-std=gnu11', '-O2', src, '-o', exe],
                                       capture_output=True, text=True)
                self.assertEqual(build.returncode, 0, build.stderr)
                return subprocess.run([exe], capture_output=True, text=True)

            run = compile_and_run('new')
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('PASS', run.stdout)
            self.assertIn('starts=4 releases=4', run.stdout)

            # The earlier Stop-only patch still wraps Roll every whole frame and releases every held frame.
            old = compile_and_run('legacy')
            self.assertNotEqual(old.returncode, 0, old.stdout + old.stderr)
            self.assertIn('Roll wrapper starts=', old.stderr)
            self.assertIn('want starts=4 releases=4 Stops=4', old.stderr)

            # Unpatched stock handlers fail the same high-FPS counts.
            stock = compile_and_run('stock')
            self.assertNotEqual(stock.returncode, 0, stock.stdout + stock.stderr)
            self.assertIn('Roll wrapper starts=', stock.stderr)
            print(run.stdout, end='')


if __name__ == '__main__':
    unittest.main(verbosity=2)
