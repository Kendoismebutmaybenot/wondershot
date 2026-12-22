"""The Cheats tab's Yoshi & Nabbit damage: its rules (host/wonder_damage.h) and its lift patch; no game code."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nx2'))
import oot_patches as P

MAIN = r'''
#include "wonder_damage.h"
#include <assert.h>
#include <stdio.h>

/* the hits the game's tables give: a Yoshi's, a Nabbit's, a knockback without a table change, an instant death, an empty request */
static const WdHit yoshi = {0, WD_KNOCKBACK_SMALL, -1, 1}, nabbit = {0, WD_ONLY_EFFECT, -1, -1},
                   bump = {0, WD_KNOCKBACK_SMALL, -1, -1}, lava = {1, WD_IGNORE, 5, -1}, none = {0, WD_IGNORE, -1, -1};

static int same(WdHit a, WdHit b) {
    return a.damage == b.damage && a.reaction == b.reaction && a.death == b.death && a.transition == b.transition;
}
static WdResult hit(WdPlayer *p, int mode, int who, WdHit in, WdHit *out) {
    *out = in;
    return wd_hit(p, mode, who, 1, out);
}
/* play for `frames` 60 Hz frames at `fps` */
static void play(WdPlayer *p, int frames, int fps) {
    for (int i = 0; i < frames * fps / 60; i++) wd_tick(p, WD_TWO_HITS, p->component, 0, 1, 60.0f / fps);
}
static void spawn(WdPlayer *p, uint64_t component) { wd_tick(p, WD_TWO_HITS, component, 0, 1, 1.0f); }

int main(void) {
    WdHit h;
    for (uint32_t t = 0; t < 16; t++)
        assert(wd_character(t) == (t >= 8 && t <= 11 ? WD_YOSHI : t == 7 ? WD_NABBIT : WD_NOBODY));

    {   /* Off, and every other character: the game's own */
        WdPlayer p = {0};
        assert(hit(&p, WD_OFF, WD_YOSHI, yoshi, &h) == WD_UNTOUCHED && same(h, yoshi));
        assert(hit(&p, WD_ONE_HIT, WD_NOBODY, yoshi, &h) == WD_UNTOUCHED && same(h, yoshi));
    }
    {   /* what does not count stays the game's in both modes */
        WdPlayer p = {0};
        for (int mode = WD_ONE_HIT; mode <= WD_TWO_HITS; mode++) {
            assert(hit(&p, mode, WD_YOSHI, none, &h) == WD_UNTOUCHED && same(h, none));
            assert(hit(&p, mode, WD_NABBIT, none, &h) == WD_UNTOUCHED && same(h, none));
            assert(hit(&p, mode, WD_NABBIT, lava, &h) == WD_UNTOUCHED && same(h, lava));
        }
    }
    {   /* one hit */
        WdPlayer p = {0};
        assert(hit(&p, WD_ONE_HIT, WD_YOSHI, yoshi, &h) == WD_KILL && h.damage == 1);
        assert(hit(&p, WD_ONE_HIT, WD_NABBIT, nabbit, &h) == WD_KILL && h.damage == 1);
        WdHit shock = {0, WD_ELECTRIC, -1, -1};
        assert(hit(&p, WD_ONE_HIT, WD_NABBIT, shock, &h) == WD_KILL);
    }
    for (int fps = 60; fps <= 240; fps *= 2) {   /* two hits, the same game time of recovery at every rate */
        WdPlayer p = {0};
        spawn(&p, 100);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT && same(h, yoshi));
        play(&p, (int)WD_RECOVERY - 2, fps);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_SWALLOWED && same(h, none));
        play(&p, 4, fps);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_KILL && h.damage == 1);
    }
    /* Captured in gameplay: the first and occasional later Yoshi hits omit the table change.
       All three settings must count them once, without counting repeated contacts during recovery. */
    for (int mode = WD_ONE_HIT; mode <= WD_THREE_HITS; ++mode) {
        WdPlayer p = {0};
        for (int n = 1; n <= mode; ++n) {
            wd_tick(&p, mode, 100, 0, 1, WD_RECOVERY);
            assert(hit(&p, mode, WD_YOSHI, n == 2 ? yoshi : bump, &h) ==
                   (n == mode ? WD_KILL : WD_HURT));
            if (n < mode) {
                assert(p.hurt == n);
                assert(hit(&p, mode, WD_YOSHI, bump, &h) == WD_SWALLOWED && same(h, none));
                assert(p.hurt == n);
            }
        }
        assert(h.damage == 1);
    }
    {   /* Gameplay trace: Nabbit receives both effect-only and table-less small knockback hits. */
        for (int mode = WD_ONE_HIT; mode <= WD_THREE_HITS; ++mode) {
            for (int first = 0; first < 2; ++first) {
                WdPlayer p = {0};
                for (int n = 0; n < mode; ++n) {
                    const WdHit in = ((n+first)&1) ? nabbit : bump;
                    assert(hit(&p, mode, WD_NABBIT, in, &h) ==
                           (n+1 == mode ? WD_KILL : WD_HURT));
                    if (n+1 < mode) {
                        assert(hit(&p, mode, WD_NABBIT, bump, &h) == WD_SWALLOWED);
                        wd_tick(&p, mode, p.component, 0, 1, WD_RECOVERY);
                    }
                }
            }
        }
    }
    {   /* Nabbit's first of two knocks back, without Yoshi's table switch */
        WdPlayer p = {0};
        spawn(&p, 100);
        assert(hit(&p, WD_TWO_HITS, WD_NABBIT, nabbit, &h) == WD_HURT && same(h, bump));
    }
    {   /* a power-up heals: the next hit is a first hit again */
        WdPlayer p = {0};
        spawn(&p, 100);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT);
        wd_heal(&p);
        play(&p, 150, 120);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT);
    }
    {   /* players apart: one's damage and healing are not the other's */
        WdPlayer a = {0}, b = {0};
        spawn(&a, 100), spawn(&b, 200);
        assert(hit(&a, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT);
        assert(hit(&b, WD_TWO_HITS, WD_NABBIT, nabbit, &h) == WD_HURT);
        wd_heal(&b);
        play(&a, 150, 60), play(&b, 150, 60);
        assert(hit(&a, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_KILL);
        assert(hit(&b, WD_TWO_HITS, WD_NABBIT, nabbit, &h) == WD_HURT);
    }
    {   /* full again after a death, a respawn or a restart (a new component), a pit, or the cheat off */
        for (int way = 0; way < 4; way++) {
            WdPlayer p = {0};
            spawn(&p, 100);
            assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT);
            if (way == 0) wd_tick(&p, WD_TWO_HITS, 101, 0, 1, 1.0f);
            if (way == 1) wd_tick(&p, WD_TWO_HITS, 100, 1, 1, 1.0f);
            if (way == 2) wd_tick(&p, WD_TWO_HITS, 100, 0, 0, 1.0f);
            if (way == 3) wd_tick(&p, WD_ONE_HIT, 100, 0, 1, 1.0f);
            assert(!p.hurt && p.recovery == 0);
        }
        WdPlayer p = {0};   /* an instant death while hurt leaves nothing behind either */
        spawn(&p, 100);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, yoshi, &h) == WD_HURT);
        assert(hit(&p, WD_TWO_HITS, WD_YOSHI, lava, &h) == WD_UNTOUCHED && same(h, lava) && !p.hurt);
    }
    for (int who = WD_YOSHI; who <= WD_NABBIT; ++who) {
        const WdHit sample = who == WD_YOSHI ? yoshi : nabbit;
        WdPlayer p = {0};
        uint8_t stock = 1;
        assert(hit(&p, WD_THREE_HITS, who, sample, &h) == WD_HURT && p.hurt == 1);
        assert(!wd_pickup(&p, WD_THREE_HITS, who, WD_MUSHROOM, &stock) && stock == 1);
        assert(hit(&p, WD_THREE_HITS, who, sample, &h) == WD_SWALLOWED && p.hurt == 1);
        wd_tick(&p, WD_THREE_HITS, 0, 0, 1, WD_RECOVERY);
        assert(hit(&p, WD_THREE_HITS, who, sample, &h) == WD_HURT && p.hurt == 2);
        assert(wd_pickup(&p, WD_THREE_HITS, who, WD_MUSHROOM, &stock) && p.hurt == 1 && stock == 0);
        stock = 1;
        assert(!wd_pickup(&p, WD_THREE_HITS, who, WD_MUSHROOM, &stock) && p.hurt == 1 && stock == 1);
        assert(wd_pickup(&p, WD_THREE_HITS, who, WD_POWER_UP, &stock) && !p.hurt && stock == 0);
        for (int n = 1; n <= 3; n++) {
            wd_tick(&p, WD_THREE_HITS, 0, 0, 1, WD_RECOVERY);
            assert(hit(&p, WD_THREE_HITS, who, sample, &h) == (n < 3 ? WD_HURT : WD_KILL));
        }
        assert(!p.hurt && h.damage == 1);
    }
    puts("ok");
    return 0;
}
'''


class Rules(unittest.TestCase):
    def test_rules(self):
        cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('gcc')
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as tmp:
            source, exe = Path(tmp) / 'damage.c', Path(tmp) / 'damage.exe'
            source.write_text(MAIN, encoding='utf-8')
            subprocess.run([cc, '-std=c11', '-Wall', '-Werror', '-I', str(ROOT / 'host'), str(source), '-o', str(exe)],
                           check=True)
            self.assertEqual(subprocess.check_output([str(exe)], text=True).strip(), 'ok')


# host/wonder_damage.c itself over a made-up guest memory: what a pickup does to the player and to the reserve
HOS_H = r'''
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
typedef struct { int unused; } Ctx;
extern const char hos_main_build_id[];
static uint8_t mem[0x20000];
#define GP(a) (mem + (a))
static uint64_t recomp_load8(Ctx *c, uint64_t a) { (void)c; return mem[a]; }
static uint64_t recomp_load16(Ctx *c, uint64_t a) { uint16_t v; (void)c; memcpy(&v, mem + a, 2); return v; }
static uint64_t recomp_load32(Ctx *c, uint64_t a) { uint32_t v; (void)c; memcpy(&v, mem + a, 4); return v; }
static uint64_t recomp_load64(Ctx *c, uint64_t a) { uint64_t v; (void)c; memcpy(&v, mem + a, 8); return v; }
static void recomp_store8(Ctx *c, uint64_t a, uint64_t v) { (void)c; mem[a] = (uint8_t)v; }
static void recomp_store16(Ctx *c, uint64_t a, uint64_t v) { uint16_t w = (uint16_t)v; (void)c; memcpy(mem + a, &w, 2); }
static void recomp_store32(Ctx *c, uint64_t a, uint64_t v) { uint32_t w = (uint32_t)v; (void)c; memcpy(mem + a, &w, 4); }
static void hos_log(const char *text, ...) { (void)text; }
static int64_t now_ns = 1000000000;
static int64_t hos_now_ns(void) { return now_ns; }
'''

PICKUPS = r'''
#include "wonder_damage.c"
#include <assert.h>
#include <stdio.h>

const char hos_main_build_id[] = WONDER_CHEAT_BUILD_ID;
static int option, online;
int rx_option(int id, int otherwise) { return id == HOS_OPT_WONDER_PLAYER_DAMAGE ? option : otherwise; }
int hos_wonder_online_now(void) { return online; }
volatile uint64_t hos_step_info_addr;
static Ctx ctx;

static void put32(uint64_t a, uint32_t v) { recomp_store32(&ctx, a, v); }
static void put64(uint64_t a, uint64_t v) { memcpy(mem + a, &v, 8); }

/* player n of a character type: actor, component list, PlayerComponent, and the two receivers' own objects */
static uint64_t actor_of(int n) { return 0x1000 + 0x1000 * (uint64_t)n; }
static uint64_t node_of(int n) { return actor_of(n) + 0xa00; }
static uint64_t state_of(int n) { return actor_of(n) + 0xb00; }
static void player(int n, uint32_t type) {
    const uint64_t actor = actor_of(n), list = actor + 0x400, component = actor + 0x700;
    put32(actor + 0x208, 0x40), put64(actor + 0x210, list), put64(list + 0x24 * 8, component);
    put32(component + 0xc8, n), put32(component + 0xd0, type);
    put64(node_of(n) + 8, actor + 0xa40), put64(actor + 0xa48, actor + 0x500), put64(actor + 0x6f0, actor);
    put64(state_of(n) + 0x10, actor);
}

/* an item's node, context and actor, and its message with IsEnableItemStock set: the sender's id. The actor's own +0x138
   is not the name */
enum { ITEM = 0x10000, ITEM_NODE = 0x12000, ITEM_AI = 0x12100, ITEM_CONTEXT = 0x13000, MESSAGE = 0x11000, ENVELOPE = 0x11100 };
static uint32_t item_sends(const char *name, uint32_t id) {
    strcpy((char *)mem + ITEM + 0x600, name);
    put64(ITEM_NODE + 8, ITEM_AI), put64(ITEM_AI + 8, ITEM_CONTEXT);
    put64(ITEM_CONTEXT + 0x138, ITEM + 0x600), put64(ITEM_CONTEXT + 0x1f0, ITEM);
    put64(ITEM + 0x138, 0), put32(ITEM + 0x388, id);
    mem[MESSAGE + 0x59] = 1;
    hos_wonder_item_send(&ctx, ITEM_NODE);
    return id;
}

/* the game's part after the hook: the reserve is written only when the message allows it */
static const char *reserve;
static void receive(int n, int state, uint32_t id, const char *item) {
    if (state) {
        put32(ENVELOPE, id), put64(ENVELOPE + 0x10, MESSAGE);
        hos_wonder_pickup_state(&ctx, state_of(n), ENVELOPE);
    } else
        hos_wonder_pickup_node(&ctx, node_of(n), id, MESSAGE);
    if (mem[MESSAGE + 0x59]) reserve = item;
}
static void pick(int n, int state, const char *item) {
    static uint32_t id = 500;
    receive(n, state, item_sends(item, ++id), item);
}

static void hurt(int n) { wd_players[n].hurt = 1; }
static int is_hurt(int n) { return wd_players[n].hurt; }

/* Exercise the installed callbacks rather than setting the host hurt flag directly. */
enum { MANAGER_GLOBAL = 0x15000, MANAGER_HOLDER = 0x15100, MANAGER = 0x16000 };
static uint64_t damage_component(int generation) {
    const uint64_t actor = actor_of(0), damage = actor + 0x800 + 0x100 * (uint64_t)generation;
    put64(actor + 0x400 + 0x2b * 8, damage);
    put64(damage + 0x10, actor);
    recomp_store16(&ctx, damage + 0x38, 1);
    return damage;
}
static void qualifying_hit(uint64_t damage, uint32_t type) {
    recomp_store16(&ctx, damage + 0x90, 0);
    put32(damage + 0x9c, type == 7 ? WD_ONLY_EFFECT : WD_KNOCKBACK_SMALL);
    put32(damage + 0xa0, (uint32_t)-1);
    put32(damage + 0xa8, type == 7 ? (uint32_t)-1 : 1);
    hos_wonder_damage_hit(&ctx, damage);
}
static void respawn_pickups(void) {
    put64(MANAGER_GLOBAL, MANAGER_HOLDER);
    put64(MANAGER_HOLDER + 0x50, MANAGER);
    for (uint32_t type = 7; type <= 8; type++)
        for (int replaced = 0; replaced <= 1; replaced++)
            for (int late_flag = 0; late_flag <= 1; late_flag++) {
                memset(wd_players, 0, sizeof wd_players);
                player(0, type);
                uint64_t damage = damage_component(0);
                mem[MANAGER + 0xf68] = 0;
                hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                qualifying_hit(damage, type);
                reserve = NULL;
                pick(0, 0, "ItemKinoko");       /* control: before the first death */
                assert(!is_hurt(0) && !reserve);
                for (int i = 0; i < 3; i++) {
                    /* Pit death. The manager's per-player flag can outlive the old component. */
                    mem[MANAGER + 0xf68] = 1;
                    recomp_store16(&ctx, damage + 0x38, 0);
                    hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                    hos_wonder_damage_reset(&ctx, damage);
                    damage = damage_component(replaced && ((i + 1) & 1));
                    hos_wonder_damage_reset(&ctx, damage);
                    if (!late_flag) mem[MANAGER + 0xf68] = 0;
                    qualifying_hit(damage, type); /* immediate-hit path before the first live tick */
                    assert(is_hurt(0));
                    hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                    reserve = "ItemDrillSuit";
                    put32(MESSAGE + 0x20, 1);
                    pick(0, i & 1, "ItemBalloon");
                    assert(!is_hurt(0) && !strcmp(reserve, "ItemDrillSuit"));
                    mem[MANAGER + 0xf68] = 0;
                    hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                    reserve = NULL;
                    pick(0, i & 1, "ItemKinoko");
                    assert(reserve && !strcmp(reserve, "ItemKinoko")); /* full: normal reserve */
                }
                /* A later death is still recognized once the manager flag has dropped. */
                for (int i = 0; i < 120; i++) hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                qualifying_hit(damage, type);
                assert(is_hurt(0));
                mem[MANAGER + 0xf68] = 1;
                hos_wonder_damage_tick(&ctx, damage, MANAGER_GLOBAL);
                assert(!is_hurt(0));
            }
}

int main(void) {
    static const uint32_t types[] = {7, 8, 9, 10, 11};   /* Nabbit and the four Yoshis */
    static const char *const heals[] = {"ItemKinoko", "ItemKinokoKoopaJr", "ItemFireFlower", "ItemElephantSuit",
                                        "ItemElephantSuitKoopa", "ItemKoopalingsElephantSuit", "ItemDrillSuit",
                                        "ItemAwaFlower", "ItemAwaFlowerKoopa", "ItemFlowerPlayerFlower",
                                        "ItemKoopalingsFlowerPot"};
    for (unsigned t = 0; t < 5; t++)
        for (int state = 0; state < 2; state++) {
            player(0, types[t]);
            option = WD_TWO_HITS, online = 0;
            for (unsigned i = 0; i < sizeof heals / sizeof *heals; i++) {   /* hurt + fresh pickup, empty reserve */
                hurt(0), reserve = NULL;
                pick(0, state, heals[i]);
                assert(!is_hurt(0) && !reserve);
            }
            hurt(0), reserve = "ItemDrillSuit";   /* hurt, with something in the reserve already: untouched */
            pick(0, state, "ItemFireFlower");
            assert(!is_hurt(0) && !strcmp(reserve, "ItemDrillSuit"));

            reserve = NULL;   /* full health: the game stores it */
            pick(0, state, "ItemFireFlower");
            assert(!is_hurt(0) && !strcmp(reserve, "ItemFireFlower"));

            hurt(0), reserve = NULL;   /* that one taken out again: heals once and does not go back */
            pick(0, state, "ItemFireFlower");
            assert(!is_hurt(0) && !reserve);

            hurt(0);   /* what does not heal keeps the game's behaviour */
            pick(0, state, "ItemSuperStar");
            assert(is_hurt(0) && !strcmp(reserve, "ItemSuperStar"));
            reserve = NULL;   /* (and so does a message no item sent) */
            mem[MESSAGE + 0x59] = 1;
            receive(0, state, 77, "ItemKinoko");
            assert(is_hurt(0) && reserve);

            for (int off = 0; off < 3; off++) {   /* one hit, cheat off, online */
                option = off == 0 ? WD_ONE_HIT : off == 1 ? WD_OFF : WD_TWO_HITS, online = off == 2;
                hurt(0), reserve = NULL;
                pick(0, state, "ItemKinoko");
                assert(reserve && mem[MESSAGE + 0x59] == 1);
            }
        }
    option = WD_TWO_HITS, online = 0;
    memset(wd_players, 0, sizeof wd_players);

    for (uint32_t type = 0; type < 16; type++) {   /* every other character, whatever is left of an earlier state */
        if (wd_character(type)) continue;
        player(0, type), hurt(0), reserve = NULL;
        pick(0, 0, "ItemKinoko");
        assert(reserve);
    }

    player(0, 8), player(1, 7);   /* local multiplayer: the picker's own health decides */
    memset(wd_players, 0, sizeof wd_players);
    hurt(0), reserve = NULL;
    pick(1, 0, "ItemKinoko");
    assert(is_hurt(0) && reserve);
    reserve = NULL;
    pick(0, 0, "ItemKinoko");
    assert(!is_hurt(0) && !reserve);

    hurt(0), reserve = NULL;   /* both receivers see one message: the second does not give the reserve back */
    uint32_t id = item_sends("ItemKinoko", 900);
    receive(0, 0, id, "ItemKinoko");
    receive(0, 1, id, "ItemKinoko");
    assert(!reserve);

    for (uint32_t form = 0; form < 16; form++) {   /* out of the reserve: a bubble, known by the form it gives */
        const int power = form == 1 || form == 2 || form == 3 || form == 4 || form == 6 || form == 9;
        hurt(0), reserve = NULL;
        put32(MESSAGE + 0x20, form);
        pick(0, 0, "ItemBalloon");
        assert(is_hurt(0) == !power && (reserve == NULL) == power);
        wd_players[0].hurt = 0, reserve = NULL;   /* (at full health any bubble is the game's own) */
        pick(0, 0, "ItemBalloon");
        assert(reserve);
    }
    hurt(0), reserve = NULL;   /* the form counts for bubbles only */
    put32(MESSAGE + 0x20, 1);
    pick(0, 0, "ItemSuperStar");
    assert(is_hurt(0) && reserve);

    hurt(0), reserve = NULL;   /* many other items sent meanwhile do not lose the one being picked up */
    id = item_sends("ItemKinoko", 901);
    for (uint32_t i = 0; i < WD_SENDS - 1; i++) item_sends("ItemSuperStar", 2000 + i);
    mem[MESSAGE + 0x59] = 1;
    receive(0, 0, id, "ItemKinoko");
    assert(!is_hurt(0) && !reserve);
    respawn_pickups();
    /* The checkpoint has its own engine event, not an item message. Test tagged AI inputs,
       eligible characters, nonzero player slot, reserve, and the first eligible hit after healing. */
    put64(ITEM_NODE + 0x20, ITEM_CONTEXT + 1);
    put64(ITEM_NODE + 0x28, ITEM_CONTEXT + 6);
    put32(ITEM_CONTEXT, 0x101);
    for (uint32_t type = 0; type < 16; type++) {
        option = WD_TWO_HITS, online = 0;
        put32(ITEM_CONTEXT + 4, type);
        hurt(0), hurt(1);
        wd_players[1].recovery = 13.0f;
        reserve = "ItemDrillSuit";
        hos_wonder_checkpoint(&ctx, ITEM_NODE);
        assert(is_hurt(0) && is_hurt(1) == !wd_character(type));
        assert(wd_players[1].recovery == 13.0f && !strcmp(reserve, "ItemDrillSuit"));
        if (wd_character(type)) {
            wd_players[1].recovery = 0;
            WdHit next = type == 7 ? (WdHit){0, WD_ONLY_EFFECT, -1, -1} :
                                     (WdHit){0, WD_KNOCKBACK_SMALL, -1, 1};
            assert(wd_hit(&wd_players[1], WD_TWO_HITS, wd_character(type), 1, &next) == WD_HURT);
        }
    }
    put32(ITEM_CONTEXT + 4, 7);
    for (int i = 0; i < 3; i++) {
        option = i == 0 ? WD_ONE_HIT : i == 1 ? WD_OFF : WD_TWO_HITS;
        online = i == 2;
        wd_dirty = 0;
        hurt(1);
        hos_wonder_checkpoint(&ctx, ITEM_NODE);
        assert(is_hurt(1));
    }
    /* The first hit seen by the real host hook immediately exposes the right bandage bit.
       A further eligible hit after recovery kills in two-hit mode and clears it. */
    for (uint32_t type = 7; type <= 11; ++type) {
        memset(wd_players, 0, sizeof wd_players);
        option = WD_TWO_HITS, online = 0;
        player(0, type);
        const uint64_t d = damage_component(0);
        mem[MANAGER + 0xf68] = 0;
        hos_wonder_damage_tick(&ctx, d, MANAGER_GLOBAL);
        assert(hos_wonder_bandages() == 0);
        qualifying_hit(d, type);
        assert(hos_wonder_bandages() == (1u << (type - 7)));
        for (int i = 0; i < 120; i++) hos_wonder_damage_tick(&ctx, d, MANAGER_GLOBAL);
        qualifying_hit(d, type);
        assert(recomp_load16(&ctx, d + 0x90) == 1);
        assert(hos_wonder_bandages() == 0);
    }
    // Three-hit pickups and checkpoint healing exercise the actual host callbacks.
    option = WD_THREE_HITS, online = 0;
    memset(wd_players, 0, sizeof wd_players);
    player(0, 8); player(1, 7);
    for (int receiver = 0; receiver < 2; ++receiver) {
        wd_players[0].hurt = 1; reserve = NULL;
        pick(0, receiver, "ItemKinoko");
        assert(is_hurt(0) == 1 && reserve && !strcmp(reserve, "ItemKinoko"));
        wd_players[0].hurt = 2; reserve = "ItemDrillSuit";
        put32(MESSAGE + 0x20, 1);
        pick(0, receiver, "ItemBalloon");
        assert(is_hurt(0) == 1 && !strcmp(reserve, "ItemDrillSuit"));
        wd_players[0].hurt = 2;  // From one hit remaining straight to full.
        pick(0, receiver, "ItemFireFlower");
        assert(!is_hurt(0) && !strcmp(reserve, "ItemDrillSuit"));
    }
    put32(ITEM_CONTEXT, 1);
    put32(ITEM_CONTEXT + 4, 7);
    for (uint32_t type = 7; type <= 11; ++type) {
        put32(ITEM_CONTEXT + 4, type);
        for (int lost = 0; lost <= 2; ++lost) {
            wd_players[0].hurt = 2; wd_players[1].hurt = lost;
            wd_players[1].mode = WD_THREE_HITS;
            wd_players[1].recovery = 13.0f;
            wd_dirty = 0;
            hos_wonder_checkpoint(&ctx, ITEM_NODE);
            assert(is_hurt(0) == 2 && is_hurt(1) == (lost ? lost - 1 : 0));
            assert(wd_dirty == (lost != 0) && wd_players[1].recovery == 13.0f);
            assert(!strcmp(reserve, "ItemDrillSuit"));
        }
    }
    wd_dirty=1;
    wd_players[0].mode = wd_players[1].mode = WD_THREE_HITS;
    wd_players[0].seen_ns = wd_players[1].seen_ns = now_ns;
    wd_players[0].skin = 8; wd_players[1].skin = 7;
    assert(hos_wonder_bandages() == 3u);
    wd_players[1].skin = 8; wd_players[1].hurt = 0;
    assert(hos_wonder_bandages() == 0);  // Do not paint a healthy duplicate.
    wd_players[1].seen_ns = 0;
    assert(hos_wonder_bandages() == 2u);
    now_ns += 1000000001;
    assert(hos_wonder_bandages() == 0);

    option = WD_TWO_HITS, online = 0;
    hurt(1);
    put32(ITEM_CONTEXT, 12);
    hos_wonder_checkpoint(&ctx, ITEM_NODE);
    assert(is_hurt(1));
    puts("ok");
    return 0;
}
'''


class Pickups(unittest.TestCase):
    def test_healing_and_the_reserve(self):
        cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('gcc')
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as tmp:
            host, vk = Path(tmp) / 'host', Path(tmp) / 'gpu' / 'vk'
            host.mkdir(), vk.mkdir(parents=True)
            for name in ('wonder_damage.c', 'wonder_damage.h', 'wonder_air.h'):
                shutil.copy(ROOT / 'host' / name, host / name)
            (host / 'hos.h').write_text(HOS_H, encoding='utf-8')
            (vk / 'vk_api.h').write_text('enum { HOS_OPT_WONDER_PLAYER_DAMAGE = 902, HOS_OPT_WONDER_ONLINE, '
                                         'HOS_OPT_WONDER_LIVES, HOS_OPT_WONDER_INVINCIBLE, HOS_OPT_WONDER_MOON_JUMP, '
                                         'HOS_OPT_WONDER_DOUBLE_SPEED };\n', encoding='utf-8')
            source, exe = host / 'pickups.c', Path(tmp) / 'pickups.exe'
            source.write_text(PICKUPS, encoding='utf-8')
            posix = [] if os.name == 'nt' else ['-I', str(ROOT / 'host' / 'posix'), '-I', str(ROOT / 'host')]
            subprocess.run([cc, '-std=gnu11', '-Wall', '-Werror', '-Wno-unused-function', *posix, str(source),
                            '-o', str(exe)], check=True)
            self.assertEqual(subprocess.check_output([str(exe)], text=True).strip(), 'ok')


def lifted():
    """The patched functions' shape, as the lift writes them."""
    out = '#include "a64.h"\n'
    for addr in sorted({site[0] for site in P.WONDER_DAMAGE_SITES}):
        sigs = dict.fromkeys(site[2] for site in P.WONDER_DAMAGE_SITES if site[0] == addr)
        out += 'void f_%x(Ctx *__restrict A64_NOESC c) {\n%s}\n' % (addr, ''.join(sigs))
    return out


class LiftPatch(unittest.TestCase):
    def test_every_site_once(self):
        out = P.patch_wonder_player_damage(lifted())
        self.assertEqual(out.count('    hos_wonder_damage_tick(c, '), 1)
        self.assertEqual(out.count('    hos_wonder_damage_hit(c, c->x[19]);\n'), 2)
        self.assertEqual(out.count('    ' + P.WONDER_INVINCIBLE_CALL + '\n'), 2)
        self.assertEqual(out.count('    hos_wonder_damage_reset(c, c->x[0]);\n'), 1)
        self.assertEqual(out.count('    hos_wonder_item_send(c, c->x[0]);\n'), 2)
        # a pickup is seen before the receiver gets to the reserve
        self.assertIn('L_809d85e4:;\n    hos_wonder_pickup_node(c, c->x[19], (uint32_t)c->x[25], c->x[20]);\n', out)
        self.assertIn('L_80dd8428:;\n    hos_wonder_pickup_state(c, c->x[19], c->x[20]);\n', out)
        self.assertIn(P.WONDER_CHECKPOINT_COMMIT +
                      '    if (c->x[0] & 1) hos_wonder_checkpoint(c, c->x[19]);\nL_81671958:;\n', out)
        self.assertEqual(out.count(P.WONDER_DAMAGE_DECL), 1)
        # invincibility intercepts before the hit and before the game reads its cost
        for label in ('L_80435918:;', 'L_80d246b0:;'):
            self.assertIn(label + '\n    ' + P.WONDER_INVINCIBLE_CALL + '\n    hos_wonder_damage_hit(c, c->x[19]);\n' +
                          P.WONDER_DAMAGE_COST, out)
        self.assertEqual(P.patch_wonder_player_damage(out), out)

    def test_other_code_is_left_alone(self):
        other = '#include "a64.h"\nvoid f_80000000(Ctx *__restrict A64_NOESC c) {\n}\n'
        self.assertEqual(P.patch_wonder_player_damage(other), other)

    def test_a_changed_function_stops_the_build(self):
        for addr in {site[0] for site in P.WONDER_DAMAGE_SITES}:
            with self.assertRaises(RuntimeError):
                P.patch_wonder_player_damage('void f_%x(Ctx *__restrict A64_NOESC c) {\n    return;\n}\n' % addr)


if __name__ == '__main__':
    unittest.main()
