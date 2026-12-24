"""The second to fourth local player of one character: who they are, which models are theirs, the texture ids their draws bind,
the look those get, and the hooks in the lifted code. Made-up guest memory and functions; no game data."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import oot_patches as P  # noqa: E402

CC = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
CXX = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")

HOS = r'''#pragma once
#include <stdint.h>
#include <string.h>
typedef struct { int unused; } Ctx;
extern const char hos_main_build_id[];
static uint8_t mem[0x100000];
static uint64_t rd(uint64_t a, int n) { uint64_t v = 0; memcpy(&v, mem + a, n); return v; }
static void wr(uint64_t a, uint64_t v, int n) { memcpy(mem + a, &v, n); }
#define recomp_load8(c, a) rd(a, 1)
#define recomp_load16(c, a) rd(a, 2)
#define recomp_load32(c, a) rd(a, 4)
#define recomp_load64(c, a) rd(a, 8)
#define recomp_store8(c, a, v) wr(a, v, 1)
#define recomp_store32(c, a, v) wr(a, v, 4)
static void hos_log(const char *f, ...) { (void)f; }
uint64_t hos_region_try_alloc(uint64_t size, uint64_t align);
uint64_t hos_sys_alloc(uint64_t size, uint64_t align);
#define recomp_store64(c, a, v) wr(a, v, 8)
'''
WINDOWS = r'''#pragma once
typedef long LONG;
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(p) ((void)(p))
#define ReleaseSRWLockExclusive(p) ((void)(p))
#define AcquireSRWLockShared(p) ((void)(p))
#define ReleaseSRWLockShared(p) ((void)(p))
static uint64_t clock_ms = 100000;
static uint64_t GetTickCount64(void) { return clock_ms; }
static LONG InterlockedIncrement(volatile LONG *p) { return ++*p; }
static LONG InterlockedExchange(volatile LONG *p, LONG v) { LONG o = *p; *p = v; return o; }
'''
from test_wonder_material_colours import ZSTD  # noqa: E402
MAIN = r'''
#include "wonder_palette.c"
#include "wonder_second.c"
#include <stdio.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
const char hos_main_build_id[] = WONDER_CHEAT_BUILD_ID;
static int online;
int hos_wonder_online_now(void) { return online; }
static int plays[3];
void hos_looks_plays(uint32_t number, uint32_t character, int here) { plays[0] = (int)number, plays[1] = (int)character, plays[2] = here; }
uint64_t hos_region_try_alloc(uint64_t size, uint64_t align) { (void)size, (void)align; return 0; }
void hos_gpu_track(uint64_t at, uint64_t size, int on) { (void)at, (void)size, (void)on; }
void rx_nvn_pool_created(uint64_t at, uint64_t size) { (void)at, (void)size; }
static int second_colour = 0xf2c800;   /* (the second Mario is Wario's yellow, the first one the game's) */
int rx_option(int id, int otherwise) { return id == HOS_OPT_WONDER_DUPLICATE_COLOUR ? second_colour : otherwise; }
static void wf(uint64_t a, float x, float y, float z) { const float v[3] = {x, y, z}; memcpy(mem + a, v, sizeof v); }
static const float *rf(uint64_t a) { static float v[4][3]; static int n; n = (n + 1) % 4; memcpy(v[n], mem + a, sizeof v[n]); return v[n]; }
static void text(uint64_t a, const char *t) { const uint16_t n = (uint16_t)strlen(t); memcpy(mem + a, &n, 2), memcpy(mem + a + 2, t, n + 1u); }
static void w32(uint64_t a, uint32_t v) { memcpy(mem + a, &v, 4); }
static void w64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }
enum { GLOBAL = 0x11000, HOLDER = 0x11100, MANAGER = 0x12000, SEL_VT = 0x14000, PART_VT = 0x14200, DRAW = 0x15000, STACK = 0x16000 };
static uint64_t player_at(int n) { return 0x20000 + n * 0x8000; }
static uint64_t model_at(int n, int form) { return player_at(n) + 0x6000 + form * 0x400; }
/* a player with two forms, a model each */
static void make(int n, uint32_t character) {
    const uint64_t p = player_at(n), actor = p + 0x400, list = p + 0x800, sel = p + 0xc00, entries = p + 0x1000;
    w32(p + 0xc8, n), w32(p + 0xd0, character), w64(p + 0x10, actor);
    w32(actor + 0x208, 0x40), w64(actor + 0x210, list), w64(list + 0x24 * 8, p), w64(list + 0x31 * 8, sel);
    w64(sel, SEL_VT), w32(sel + 0x60, 2), w64(sel + 0x68, entries);
    for (int f = 0; f < 2; f++) {
        const uint64_t e = entries + f * 0x68, b = p + 0x2000 + f * 0x1000;
        w64(e + 0x10, b), w32(e + 0x18, 5), w64(e + 0x58, b + 0x100);
        w32(b + 0x48, 5), w64(b + 0x40, b + 0x100);
        w32(b + 0x100 + 0x208, 2), w64(b + 0x100 + 0x210, b + 0x400), w64(b + 0x408, b + 0x500);
        w64(b + 0x500, PART_VT), w64(b + 0x518, b + 0x600);
        w32(b + 0x638, 1), w64(b + 0x640, b + 0x700), w64(b + 0x700, b + 0x800), w64(b + 0x800, model_at(n, f));
        w64(model_at(n, f) + 0x110, model_at(n, f) + 0x200);
    }
    w32(MANAGER + 0x1088 + n * 4, 1);
}
static void tick(int n) { hos_wonder_second_tick(0, player_at(n), 0, GLOBAL); }
static uint32_t bind(uint64_t model, uint64_t from) {
    w64(DRAW + 8, model), w32(DRAW + 0x18, 2u << 16);
    memset(mem + STACK, 0, 64);
    w64(STACK + (from == 0x82336470ull ? 32 : 48), DRAW);
    return hos_wonder_second_texture(0, 0x123, model + 0x200 + 2 * 0x80, from, STACK);
}
#define USUAL 0x123u
#define SECOND (0x123u + MKWVK_SECOND_TEXTURE)
/* the second Mario as slime: an actor of its own, a child with the face; one material each */
enum { MORPH = 0x60000, CONTROL = 0x60800, KIDS = 0x60a00, FACE = 0x62000, SET = 0x64000, EMITTER = 0x64400, RESOURCE = 0x64800, BLOCK = 0x66000, FILE_AT = 0x70000, COPIES = 0x90000 };
static void actor_model(uint64_t actor, uint64_t model, const char *material, const char *value, float r) {
    const uint64_t list = actor + 0x300, part = actor + 0x500, set = actor + 0x540, mat = model + 0x200;
    w32(actor + 0x208, 0x40), w64(actor + 0x210, list), w64(list + 8, part);
    w64(part, PART_VT), w64(part + 0x18, set), w32(set + 0x38, 1), w64(set + 0x40, set + 0x80), w64(set + 0x80, set + 0x90), w64(set + 0x90, model);
    w64(model + 0x110, mat), w32(model + 0xfc, 1u << 16), mem[model + 0x14] = 0x05;
    const uint64_t res = model + 0x300, assign = model + 0x400, values = model + 0x410, desc = model + 0x480;
    w64(mat, res), w64(mat + 0x10, model + 0x600), w32(mat + 0x24, 1), w64(mat + 0x48, model + 0x640);
    w64(res + 8, model + 0x700), text(model + 0x700, material), w64(res + 0x10, assign), w64(res + 0x60, model + 0x680);
    w64(assign, values), w32(values + 0x48, 3u << 16), w64(values + 0x20, desc);
    for (int p = 0; p < 3; p++) {   /* (an int; the value; one the shader does not use) */
        w64(desc + p * 0x18 + 8, model + 0x740 + p * 0x20), text(model + 0x740 + p * 0x20, p == 1 ? value : p ? "const_color1" : "other");
        w32(desc + p * 0x18 + 0x10, (p ? 0x0fu : 4u) << 16 | (p * 0x10)), w32(model + 0x680 + p * 4, p == 2 ? 0xffffffffu : p * 0x40);
    }
    wf(model + 0x650, r, 0, 0);
}
/* the life counters' faces: part n shows player n's */
enum { PARTS = 0xa0000, PICTURES = 0xa4000, SLOT = 0xa8000, SLOTS = 0xa9000 };
uint64_t hos_sys_alloc(uint64_t size, uint64_t align) { (void)size, (void)align; return SLOTS; }
static int searches;
uint64_t hos_pcm_part_pane(Ctx *c, uint64_t part, const char *name) {
    (void)c, searches++;
    return strcmp(name, "P_CharaIcon") ? 0 : PICTURES + (part - PARTS);
}
static uint32_t face(int n) {
    const uint64_t to = hos_wonder_second_icon_slot(0, PICTURES + n * 0x400 + 0x200, SLOT);
    if (rd(to + 4, 4) != 0x77 || rd(to + 8, 8) != 0x1234 || rd(SLOT, 4) != 0x123) return 0;   /* (the rest kept; the game's own never written) */
    return (uint32_t)rd(to, 4);
}
static int icons(void) {   /* (players 0 and 1 are Marios now) */
    w32(SLOT, 0x123), w32(SLOT + 4, 0x77), w64(SLOT + 8, 0x1234);
    for (int n = 0; n < 2; n++) {
        const uint64_t part = PARTS + n * 0x400, pane = PICTURES + n * 0x400;
        strcpy((char *)mem + pane + 0xb0, "P_CharaIcon"), w64(pane + 0xd8, pane + 0x200), w32(part + 0x24c, n), w32(part + 0x2a0, 0);
    }
    CHECK(face(1) == USUAL);                        /* (not set yet) */
    for (int k = 0; k < 3; k++) hos_wonder_second_icon(0, PARTS), hos_wonder_second_icon(0, PARTS + 0x400);
    CHECK(searches == 2 && face(0) == USUAL && face(1) == SECOND);
    w32(PARTS + 0x400 + 0x2a0, 1);
    CHECK(face(1) == USUAL);                        /* (shows another character than the player has) */
    w32(PARTS + 0x400 + 0x2a0, 0), w32(PARTS + 0x400 + 0x24c, 0);
    CHECK(face(1) == USUAL);                        /* (given to player 1) */
    w32(PARTS + 0x400 + 0x24c, 99);
    CHECK(face(1) == USUAL);
    w32(PARTS + 0x400 + 0x24c, 1);
    CHECK(face(1) == SECOND);
    online = 1;
    CHECK(face(1) == USUAL);
    online = 0, mem[PICTURES + 0x400 + 0xb0] = 'x';
    CHECK(face(1) == USUAL);                        /* (the screen is gone, its memory another's) */
    mem[PICTURES + 0x400 + 0xb0] = 'P';
    return 0;
}
static int transformation(void) {
    const uint64_t body = MORPH + 0x1000, face = FACE + 0x1000, box = KIDS + 0x100, node = KIDS + 0x200, owner = KIDS + 0x240, set = KIDS + 0x280, entry = KIDS + 0x300;
    actor_model(MORPH, body, "MarioSlimeBodyMat", "const_color6", .5f), actor_model(FACE, face, "MarioSlimeEyeBodyMat", "const_color4", .7f);
    w64(MORPH + 0x300 + 0x26 * 8, CONTROL), w64(MORPH + 0x300 + 0x36 * 8, KIDS), w64(CONTROL + 0x10, MORPH), w32(CONTROL + 0xc8, 1);
    w64(KIDS, 0x836c0478), w64(KIDS + 0x20, box), mem[box + 0x50] = 1, w64(box + 0x10, node), w64(node + 8, box + 8), w64(node + 0x10, owner);
    w64(owner + 0x18, set), w32(set + 0x28, 1), w64(set + 0x30, set + 0x40), w64(set + 0x40, entry), w64(entry + 0xe0, FACE | 2);
    hos_wonder_second_morph_tick(0, CONTROL, 0, GLOBAL);
    CHECK(bind(body, 0x82336470) == SECOND && bind(face, 0x82336470) == SECOND);
    for (int k = 0; k < 2; k++) {   /* asked for again, only the used colour; the rest of the state kept */
        const uint64_t m = k ? face : body;
        CHECK(rd(m + 0x600, 4) == 2 && mem[m + 0x200 + 0x2c] == 1 && mem[m + 0x14] == (0x05 | 0x40));
        wr(m + 0x600, 0, 4), mem[m + 0x200 + 0x2c] = 0, mem[m + 0x14] = 0x05;
    }
    hos_wonder_second_morph_tick(0, CONTROL, 0, GLOBAL);   /* (not every frame) */
    CHECK(!rd(body + 0x600, 4) && mem[body + 0x14] == 5);
    wf(0x1000, 9, 9, 9), hos_wonder_second_colour(0, body + 0x200, 0x1000, 1);
    CHECK(rf(0x1000)[0] > rf(0x1000)[1] && rf(0x1000)[1] > .2f && rf(0x1000)[2] < .01f);
    wf(0x1000, 9, 9, 9), hos_wonder_second_colour(0, body + 0x200, 0x1000, 0);
    CHECK(rf(0x1000)[0] == 9);                                /* (no colour) */
    hos_wonder_second_colour(0, model_at(0, 0) + 0x200, 0x1000, 1);
    CHECK(rf(0x1000)[0] == 9);                                /* (the first player's) */
    second_colour = 0x2a48c8, hos_wonder_second_morph_tick(0, CONTROL, 0, GLOBAL);
    CHECK(rd(body + 0x600, 4) == 2);                          /* another skin: asked again */

    /* the flash: Mario's sparks of the ball's effect */
    const WonderMaterialFile *f = wonder_material_find("content:/Effect/WonderTransformBallMarioLuigi.Nin_Ounce_NVN2.esetb.byml.zs");
    CHECK(f);
    uint32_t at = 0;
    for (unsigned i = f->first; i < (unsigned)f->first + f->count; i++)
        if (!wonder_material_colours[i].who && (wonder_material_colours[i].at[0] & 0xff) == 0xb0 && !at) at = wonder_material_colours[i].at[0] - 0x6b0;
    CHECK(at && !(at & 0xff) && at < 0x1f000);
    CHECK(wonder_effect_role("WonderTransformBallMarioLuigi", at + 0x6b0) == 0 && wonder_effect_role("WonderTransformBallMario", at + 0x6b0) == -1);
    CHECK(wonder_effect_role("WonderTransformBlockSinkMarioLui", at + 0x6b1) == -1 && wonder_effect_role("", 0) == -1);
    memcpy(mem + FILE_AT, "VFXB    ", 8), memcpy(mem + FILE_AT + 0x20, "WonderTransformBallMarioLuigi", 30);
    const uint64_t data = FILE_AT + at - 0x1000;
    w64(EMITTER, SET), w64(EMITTER + 0x40, RESOURCE), w64(RESOURCE, data), w32(SET + 0x234, 77);
    for (int i = 0; i < WS_BLOCK; i++) mem[BLOCK + i] = (uint8_t)(i * 3);
    wf(BLOCK + 0x6b0, 10, .05f, .05f), wf(BLOCK + 0x6c0, 10, .2f, .2f), wf(BLOCK + 0x6d0, 10, .05f, .1f);
    ws_copies = COPIES;
    CHECK(hos_wonder_second_flash(0, EMITTER, BLOCK) == BLOCK);   /* (nobody's) */
    const uint64_t executor = 0x68000, user = 0x68200, tie = 0x68400;
    w64(executor + 0xb8, SET), w32(executor + 0xc0, 77), w64(executor + 0x20, user), w64(user + 0x118, tie), w64(tie + 8, MORPH), w64(tie, 0x1f0), w64(0x1800, 0x1e0);
    hos_wonder_second_flash_made(0, executor, 0x1800 - 0x83a33280ull);
    const uint64_t copy = hos_wonder_second_flash(0, EMITTER, BLOCK);
    CHECK(copy == COPIES && hos_wonder_second_flash(0, EMITTER, BLOCK) == copy);
    for (int k = 0; k < 3; k++) CHECK(rf(copy + 0x6b0 + 16 * k)[2] > 4 && rf(copy + 0x6b0 + 16 * k)[2] > 3 * rf(copy + 0x6b0 + 16 * k)[0]);
    CHECK(rf(BLOCK + 0x6b0)[0] == 10);                        /* (the shared one untouched, and the rest of the copy the same) */
    CHECK(!memcmp(mem + copy, mem + BLOCK, 0x6b0) && !memcmp(mem + copy + 0x6e0, mem + BLOCK + 0x6e0, WS_BLOCK - 0x6e0) && !memcmp(mem + copy + 0x6bc, mem + BLOCK + 0x6bc, 4));
    w32(SET + 0x234, 78);
    CHECK(hos_wonder_second_flash(0, EMITTER, BLOCK) == BLOCK);   /* (the set is another one's now) */
    w32(SET + 0x234, 77), w64(RESOURCE, data + 0x100);
    CHECK(hos_wonder_second_flash(0, EMITTER, BLOCK) == BLOCK);   /* (an emitter with none of these colours) */
    /* the world map: the same players' other actors; what the level had is forgotten at the first of them, and back */
    w64(0x69000 + 0x108, 0x802f00b0);
    for (int p = 0; p < 2; p++) {
        const uint64_t q = player_at(p);
        w64(q, 0x69000), w64(q + 0x800 + 0x25 * 8, q);
        hos_wonder_second_map_tick(0, q, 0, GLOBAL);
        CHECK(bind(body, 0x82336470) == USUAL);
        CHECK(bind(model_at(1, 0), 0x82336470) == (p ? SECOND : USUAL) && bind(model_at(0, 0), 0x82336470) == USUAL);
    }
    w32(player_at(1) + 0xd0, 13), hos_wonder_second_map_tick(0, player_at(1), 0, GLOBAL), w32(player_at(1) + 0xd0, 0);   /* (no player's) */
    CHECK(bind(model_at(1, 0), 0x82336470) == SECOND);
    w64(player_at(1), 0x69200), w64(player_at(1) + 0x10, player_at(0) + 0x400), hos_wonder_second_map_tick(0, player_at(1), 0, GLOBAL);
    w64(player_at(1) + 0x10, player_at(1) + 0x400), hos_wonder_second_map_tick(0, player_at(1), 0, GLOBAL);   /* (another class) */
    CHECK(bind(model_at(1, 0), 0x82336470) == SECOND);
    tick(0);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    w64(RESOURCE, data), clock_ms += 600, tick(0), tick(1);    /* the transformation is over */
    CHECK(bind(body, 0x82336470) == USUAL && bind(model_at(1, 0), 0x82336470) == SECOND);
    return 0;
}
int main(void) {
    uint32_t who[WS_PLAYERS];
    for (int i = 0; i < WS_PLAYERS; i++) who[i] = WS_NOBODY;
    CHECK(!ws_second(who, 0) && !ws_second(who, 1) && !ws_second(who, 99));
    who[0] = 0, who[1] = 0, who[2] = 0, who[3] = 12;
    CHECK(!ws_second(who, 0) && ws_second(who, 1) == 1 && ws_second(who, 2) == 2 && !ws_second(who, 3));
    who[3] = 0;
    CHECK(ws_second(who, 3) == 3);
    who[0] = who[3] = 12;
    CHECK(!ws_second(who, 1) && ws_second(who, 2) && ws_second(who, 3));
    who[0] = who[1] = 6, who[2] = who[3] = 7;   /* (Toadette and Nabbit have none) */
    for (int i = 0; i < 4; i++) CHECK(!ws_second(who, i));

    w64(GLOBAL, HOLDER), w64(HOLDER + 0x50, MANAGER);
    w64(SEL_VT + 0xf0, 0x80161fa0), w64(PART_VT + 0xe8, 0x802fb2e0);
    make(0, 0), make(1, 0);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);        /* (before any update) */
    tick(0), tick(1);
    for (int f = 0; f < 2; f++) {
        CHECK(bind(model_at(0, f), 0x82336470) == USUAL && bind(model_at(0, f), 0x80099e88) == USUAL);
        CHECK(bind(model_at(1, f), 0x82336470) == SECOND && bind(model_at(1, f), 0x80099e88) == SECOND);
    }
    CHECK(bind(model_at(1, 0), 0x1234) == USUAL);            /* (another caller) */
    w64(DRAW + 8, model_at(1, 0)), w64(STACK + 32, DRAW);
    CHECK(hos_wonder_second_texture(0, 0x123, 0x7777, 0x82336470, STACK) == USUAL);   /* (another material) */
    CHECK(hos_wonder_second_texture(0, MKWVK_PCM_ICON_TEXTURE, 0, 0x82336470, STACK) == MKWVK_PCM_ICON_TEXTURE);
    /* a third one has a look of their own */
    make(2, 0), tick(2);
    CHECK(bind(model_at(2, 0), 0x82336470) == SECOND + MKWVK_SECOND_TEXTURE_IDS && bind(model_at(1, 0), 0x82336470) == SECOND);
    w32(MANAGER + 0x1088 + 8, 0), tick(1);
    CHECK(bind(model_at(2, 0), 0x82336470) == USUAL);
    /* another character; back */
    w32(player_at(1) + 0xd0, 1), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    CHECK(ws_look_of(0) == 0 && ws_look_of(4) == 6 && ws_look_of(5) == 5 && ws_look_of(7) == -1 && ws_look_of(8) == 7 && ws_look_of(12) == 4 && ws_look_of(99) == -1);
    CHECK(ws_coloured("PeachGhostHairMat", "const_color3") && !ws_coloured("PeachGhostHairMat", "const_color0") && !ws_coloured("MarioBlockSinkCapMat", "const_color0"));
    CHECK(ws_block_share((float[3]){1, .07f, .06f}) == 0 && ws_block_share((float[3]){2, .22f, .22f}) == 1 && ws_block_share((float[3]){.6f, 0, 0}) == 1);
    w32(player_at(1) + 0xd0, 0), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == SECOND);
    /* a form whose actor is gone is not followed */
    w32(player_at(1) + 0x2048, 6), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL && bind(model_at(1, 1), 0x82336470) == SECOND);
    w32(player_at(1) + 0x2048, 5), w32(player_at(1) + 0x2100 + 0x2c, 8), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    w32(player_at(1) + 0x2100 + 0x2c, 0), tick(1);
    /* a model the first player has now is no longer the second's */
    w64(player_at(0) + 0x2800, model_at(1, 0)), tick(0);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL && bind(model_at(1, 1), 0x82336470) == SECOND);
    w64(player_at(0) + 0x2800, model_at(0, 0)), tick(0), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == SECOND);
    /* another class of selector: its fields are not read */
    w64(SEL_VT + 0xf0, 0x99), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    w64(SEL_VT + 0xf0, 0x80161fa0), tick(1);
    /* online: the game's own */
    online = 1, tick(0);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    CHECK(plays[0] == 0 && plays[1] >= 0 && plays[1] <= 12 && plays[2] == 1);   /* (but whose look a character has: wonder_looks.c) */
    online = 0, tick(0), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == SECOND);
    /* the first player leaves: the other is no second one */
    w32(MANAGER + 0x1088, 0), tick(1);
    CHECK(bind(model_at(1, 0), 0x82336470) == USUAL);
    w32(MANAGER + 0x1088, 1), tick(0), tick(1);
    if (icons()) return 1;
    CHECK(transformation() == 0);
    puts("ok");
    return 0;
}
'''
LOOK = r'''
#include "outfit_colour.h"
#include "vk_api.h"
#include <cstdio>
using namespace outfit_colour;
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    const int first[kSkinned] = {3, 5, 2, 1, 7};   // (Wario, Waluigi, red, green, white)
    for (int who = 0; who < kSkinned; who++) {
        CHECK(look(who) == 0 && duplicate_look(who, 1) == (uint32_t)first[who]);
        for (int mine = 0; mine < kSkins[who]; mine++) {   // (whatever the first one wears, all four differ)
            g_skin[who] = mine;
            uint32_t looks[4] = {look(who), duplicate_look(who, 1), duplicate_look(who, 2), duplicate_look(who, 3)};
            for (int i = 0; i < 4; i++)
                for (int k = 0; k < i; k++) CHECK(looks[i] != looks[k] && looks[i] < (uint32_t)kSkins[who]);
        }
        g_skin[who] = 0;
    }
    CHECK(duplicate_look(Mario, 0) == look(Mario) && duplicate_look(Mario, 4) == look(Mario));
    CHECK(duplicate_look(BlueToad, 1) == (yoshi_colour::kSet | kDuplicateSpots[0]));
    set_spots(0, 0xc02020);                  // (the first Toad's spots are red already)
    CHECK(duplicate_look(BlueToad, 1) == 0 && duplicate_look(BlueToad, 2) == (yoshi_colour::kSet | kDuplicateSpots[1]));
    CHECK(duplicate_yoshi(0, 1) == (int)kDuplicateYoshi[0]);
    yoshi_colour::set_custom(0, 0xf08a20);
    CHECK(duplicate_yoshi(0, 1) == -1 && duplicate_yoshi(0, 2) == (int)kDuplicateYoshi[1]);
    g_skin[Mario] = 2, g_duplicates = 0;     // (the option off: all look the same)
    for (int n = 1; n <= 3; n++) {
        for (int who = 0; who < kWho; who++) CHECK(duplicate_look(who, n) == look(who));
        CHECK(duplicate_yoshi(0, n) == yoshi_colour::custom(0));
    }
    CHECK(look_colour(Mario) == kSkin[0][2].cap && look_second_colour(Mario) == kSkin[0][2].overalls);
    CHECK(look_colour(Luigi) == -1 && look_second_colour(Luigi) == -1 && look_second_colour(BlueToad) == -1);
    g_duplicates = 1;
    yoshi_colour::set_shared(true), set_shared(true);                        // (online: whoever plays each character's, and none here has chosen)
    for (int who = 0; who < kWho; who++) CHECK(!duplicate_look(who, 1));
    CHECK(duplicate_yoshi(0, 1) == -1);
    static_assert(MKWVK_SECOND_TEXTURE >= MKWVK_SECOND_TEXTURE_IDS && (int)MKWVK_SECOND_TEXTURE_END <= (int)MKWVK_PCM_ICON_TEXTURE);
    static_assert(MKWVK_SECOND_TEXTURE + kMaxDuplicates * MKWVK_SECOND_TEXTURE_IDS == MKWVK_SECOND_TEXTURE_END);
    uint8_t spike[8] = {219, 77, 123, 255, 219, 77, 123, 9};
    recolour(spike, 2, 1, Peach, Trim, 0, 2u);
    CHECK(spike[0] == 0x94 && spike[1] == 0x18 && spike[2] == 0x20 && spike[3] == 255 && spike[7] == 9);
    puts("ok");
}
'''


class SecondPlayer(unittest.TestCase):
    def run_c(self, cc, name, source, flags):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            (top / "stub").mkdir()
            (top / "stub/hos.h").write_text(HOS)
            (top / "stub/windows.h").write_text(WINDOWS)
            shutil.copy(ROOT / "host/wonder_second.c", top / "wonder_second.c")   # (its "hos.h" is the stub's)
            (top / "wonder_second.c").write_text((top / "wonder_second.c").read_text(encoding="utf-8")
                                                 .replace('"../gpu/vk/vk_api.h"', '"vk_api.h"'), encoding="utf-8")
            for part in ("wonder_palette.c", "wonder_palette.h", "wonder_material_colours.h"):
                text = (ROOT / "host" / part).read_text(encoding="utf-8")
                (top / part).write_text(text.replace('"../gpu/vk/vk_api.h"', '"vk_api.h"'), encoding="utf-8")
            (top / "stub/zstd.h").write_text(ZSTD)
            (top / name).write_text(source)
            exe = top / "t.exe"
            subprocess.run([cc, *flags, "-Wall", "-Werror", "-Wno-unused-function", "-iquote", str(top / "stub"), "-I", str(top / "stub"),
                            "-I", str(ROOT / "gpu/vk"), "-iquote", str(ROOT / "host"), str(top / name), "-o", str(exe), "-lm"], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))

    def test_host(self):
        self.run_c(CC, "main.c", MAIN, ["-std=gnu11"])

    def test_look(self):
        self.run_c(CXX, "main.cpp", LOOK, ["-std=c++20"])

    def test_hooks(self):
        def function(head, *lines):
            return head + "".join(lines) + "}\n\n"
        parts = [
            function(P.WONDER_SECOND_TICK_HEAD, "    x;\n"),
            function(P.WONDER_SECOND_BIND_HEAD, *P.WONDER_SECOND_BIND_SIG[:2], P.WONDER_SECOND_BIND_STORE, P.WONDER_SECOND_BIND_SIG[2]),
            function(P.WONDER_SECOND_VALUE_HEAD, *P.WONDER_SECOND_VALUE_SIG, P.WONDER_SECOND_VALUE_CALL),
            *(function(head, "    x;\n") for head in P.WONDER_SECOND_MORPH_HEADS),
            function(P.WONDER_SECOND_MAP_HEAD, "TAILCALL(f_802f00c0);\n"),
            function(P.WONDER_SECOND_MADE_HEAD, *P.WONDER_SECOND_MADE_SIG, P.WONDER_SECOND_MADE_CALL),
            function(P.WONDER_SECOND_FLASH_HEAD, *P.WONDER_SECOND_FLASH_SIG, P.WONDER_SECOND_FLASH_CALL),
            function(P.WONDER_SECOND_FLASH2_HEAD, *P.WONDER_SECOND_FLASH2_SIG, P.WONDER_SECOND_FLASH2_STORE),
            function(P.WONDER_SECOND_ICON_HEAD, *P.WONDER_SECOND_ICON_SIG),
            function(P.WONDER_SECOND_SLOT_HEAD, P.WONDER_SECOND_SLOT_SIG[0], P.WONDER_SECOND_SLOT_LOAD, P.WONDER_SECOND_SLOT_SIG[1])]
        src = '#include "a64.h"\n' + "".join(parts) + "void f_1(Ctx *c) {\n}\n"
        out = P.patch_wonder_second_player(src)
        for there in (P.WONDER_SECOND_TICK_HEAD + P.WONDER_SECOND_TICK, P.WONDER_SECOND_BIND + P.WONDER_SECOND_BIND_STORE,
                      P.WONDER_SECOND_VALUE_CALL + P.WONDER_SECOND_VALUE, *(h + P.WONDER_SECOND_MORPH for h in P.WONDER_SECOND_MORPH_HEADS),
                      P.WONDER_SECOND_MAP_HEAD + P.WONDER_SECOND_MAP, P.WONDER_SECOND_MADE_CALL + P.WONDER_SECOND_MADE, P.WONDER_SECOND_FLASH + P.WONDER_SECOND_FLASH_CALL,
                      P.WONDER_SECOND_FLASH2_STORE + P.WONDER_SECOND_FLASH2, P.WONDER_SECOND_ICON_HEAD + P.WONDER_SECOND_ICON,
                      P.WONDER_SECOND_SLOT_LOAD + P.WONDER_SECOND_SLOT + P.WONDER_SECOND_SLOT_SIG[1]):
            self.assertEqual(out.count(there), 1)
        self.assertEqual(out.count(P.WONDER_SECOND_DECL), 1)
        self.assertEqual(P.patch_wonder_second_player(out), out)
        self.assertEqual(P.patch_wonder_second_player("void f_1(Ctx *c) {\n}\n"), "void f_1(Ctx *c) {\n}\n")
        for was, now in (("+ 144", "+ 152"), ("+ 1264", "+ 1268"), ("0x8229b290", "0x8229b294"), ("_b=184ULL", "_b=192ULL")):
            with self.assertRaises(RuntimeError):
                P.patch_wonder_second_player(src.replace(was, now))


if __name__ == "__main__":
    unittest.main()
