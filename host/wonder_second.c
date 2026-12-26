/* (Wonder, Switch 2 main ec47e6f8) The second, third and fourth local player of one character look different: which 3D models are
   whose, and their textures bound by another id, which the renderer shows in that player's look (gpu/vk/vk_api.h
   MKWVK_SECOND_TEXTURE). The lifted code calls these (nx2/oot_patches.py, patch_wonder_second_player). Guest memory is only
   read; nothing of the game's own textures or materials changes.

   A player's models: actor+0x210 components (count +0x208); 0x24 PlayerComponent (number +0xc8, character +0xd0); 0x31 the
   model selector, one entry per form (count +0x60, entries +0x68, 0x68 bytes each): the form's own actor at +0x58, behind a
   handle (record +0x10, generation +0x18; the record's own generation +0x48 and actor +0x40; an actor whose state +0x2c is
   7..11 is going). That actor's component 1 has its model collection at +0x18 (getter f_802fb2e0): count +0x38, wrappers
   +0x40, each pointing at its model. A draw's context has the model at +8, its materials (0x80 bytes each) at the model's
   +0x110 and the material's index at +0x1a.

   On the world map the players are other actors, with a control of their own (0x25 WorldMapPlayerControl, its update f_802f00b0)
   that has the same three fields, and the same model selector.

   A Wonder transformation (slime, ghost, ball, block, rubber ball) is an actor of its own, whose control component (0x26
   MorphPlayerControl, 0x28 ShabonPlayerControl) has the actor and the player's number at the same places and is updated each
   frame; its models are in its own component 1. The slime's face and cap are children: 0x36 ChildActorRef +0x20, two rings of
   nodes at +8 and +0x68 (their valid flags at +0x50 and +0xb0; node: next +8, +0x10 -> +0x18 a set: count +0x28, entries
   +0x30, each with its actor, tagged, at +0xe0). */
#include "hos.h"
#include "wonder_damage.h"   /* (WONDER_CHEAT_BUILD_ID) */
#include "wonder_second.h"
#include "wonder_palette.h"
#include "wonder_looks.h"
#include "../gpu/vk/vk_api.h"
#include <windows.h>
#include <math.h>
#include <string.h>

int hos_wonder_online_now(void);
int rx_option(int id, int otherwise);
void hos_gpu_track(uint64_t guest, uint64_t size, int on);   /* nvdrv.c */
void rx_nvn_pool_created(uint64_t gpu, uint64_t size);       /* rx_backend.c */

enum { WS_FORMS = 32, WS_MODELS = 64,
       WS_SLOTS = 2 * WS_PLAYERS };   /* (a player's own actor, then + WS_PLAYERS its transformation) */
static SRWLOCK ws_lock = SRWLOCK_INIT;
static uint32_t ws_character[WS_PLAYERS];                      /* + 1: 0 not seen */
static uint64_t ws_models[WS_SLOTS][WS_MODELS];                /* every player's, second or not: a model reused changes hands */
static struct { uint64_t first, end; } ws_materials[WS_SLOTS][WS_MODELS];   /* (each model's) */
static uint64_t ws_shown[WS_SLOTS][WS_MODELS];                 /* (the look its materials' values were last converted for) */
static uint64_t ws_actor[WS_SLOTS], ws_seen[WS_SLOTS];         /* (when last updated, ms) */
static int ws_count[WS_SLOTS], ws_look[WS_PLAYERS];            /* (its ws_second) */
static volatile LONG ws_any;                                   /* (some player has another look: else a draw asks nothing) */

static int ws_pointer(uint64_t p) { return p > 0x10000ULL && !(p & 7); }

static uint64_t ws_component(Ctx *c, uint64_t actor, uint32_t slot) {
    if (!ws_pointer(actor) || (uint32_t)recomp_load32(c, actor + 0x208) <= slot) return 0;
    const uint64_t list = recomp_load64(c, actor + 0x210);
    const uint64_t at = ws_pointer(list) ? recomp_load64(c, list + (uint64_t)slot * 8) : 0;
    return ws_pointer(at) ? at : 0;
}

/* `object`'s virtual function at `slot` is `function`: the class whose fields are read next */
static int ws_class(Ctx *c, uint64_t object, uint32_t slot, uint64_t function) {
    const uint64_t table = recomp_load64(c, object);
    return ws_pointer(table) && recomp_load64(c, table + slot) == function;
}

/* An actor's own models: its component 1's */
static int ws_gather_own(Ctx *c, uint64_t actor, uint64_t module, uint64_t out[WS_MODELS], int n) {
    if (!ws_pointer(actor) || (uint32_t)recomp_load32(c, actor + 0x2c) - 7u < 5u) return n;
    const uint64_t part = ws_component(c, actor, 1);
    if (!part || !ws_class(c, part, 0xe8, module + 0x802fb2e0ULL)) return n;
    const uint64_t set = recomp_load64(c, part + 0x18);
    if (!ws_pointer(set)) return n;
    const uint32_t models = (uint32_t)recomp_load32(c, set + 0x38);
    const uint64_t list = recomp_load64(c, set + 0x40);
    if (models > WS_MODELS || !ws_pointer(list)) return n;
    for (uint32_t i = 0; i < models && n < WS_MODELS; i++) {
        const uint64_t wrapper = recomp_load64(c, list + (uint64_t)i * 8);
        const uint64_t model = ws_pointer(wrapper) ? recomp_load64(c, wrapper) : 0;
        if (ws_pointer(model)) out[n++] = model;
    }
    return n;
}

static int ws_gather_forms(Ctx *c, uint64_t actor, uint64_t module, uint64_t out[WS_MODELS]) {
    const uint64_t selector = ws_component(c, actor, 0x31);
    if (!selector || !ws_class(c, selector, 0xf0, module + 0x80161fa0ULL)) return 0;
    const uint32_t forms = (uint32_t)recomp_load32(c, selector + 0x60);
    const uint64_t entries = recomp_load64(c, selector + 0x68);
    if (forms > WS_FORMS || !ws_pointer(entries)) return 0;
    int n = 0;
    for (uint32_t f = 0; f < forms; f++) {
        const uint64_t entry = entries + (uint64_t)f * 0x68, record = recomp_load64(c, entry + 0x10);
        const uint32_t generation = (uint32_t)recomp_load32(c, entry + 0x18);
        if (generation == 0xffffffffu || !ws_pointer(record) || (uint32_t)recomp_load32(c, record + 0x48) != generation) continue;
        const uint64_t child = recomp_load64(c, entry + 0x58);
        if (recomp_load64(c, record + 0x40) == child) n = ws_gather_own(c, child, module, out, n);
    }
    return n;
}

/* A transformation's: its own, then its children's (the slime's face and cap) */
static int ws_gather_morph(Ctx *c, uint64_t actor, uint64_t module, uint64_t out[WS_MODELS]) {
    int n = ws_gather_own(c, actor, module, out, 0);
    const uint64_t children = ws_component(c, actor, 0x36);
    if (!children || recomp_load64(c, children) != module + 0x836c0478ULL) return n;
    const uint64_t box = recomp_load64(c, children + 0x20);
    if (!ws_pointer(box)) return n;
    for (int k = 0; k < 2; k++) {
        const uint64_t ring = box + (k ? 0x68 : 8);
        if (!recomp_load8(c, box + (k ? 0xb0 : 0x50))) continue;
        uint64_t node = recomp_load64(c, ring + 8);
        for (int i = 0; i < 16 && ws_pointer(node) && node != ring; i++, node = recomp_load64(c, node + 8)) {
            const uint64_t owner = recomp_load64(c, node + 0x10), set = ws_pointer(owner) ? recomp_load64(c, owner + 0x18) : 0;
            const uint32_t entries = ws_pointer(set) ? (uint32_t)recomp_load32(c, set + 0x28) : 0;
            const uint64_t list = entries ? recomp_load64(c, set + 0x30) : 0;
            if (entries > 32 || !ws_pointer(list)) continue;
            for (uint32_t e = 0; e < entries; e++) {
                const uint64_t entry = recomp_load64(c, list + (uint64_t)e * 8), actor_at = ws_pointer(entry) ? recomp_load64(c, entry + 0xe0) : 1;
                if (!(actor_at & 1)) n = ws_gather_own(c, actor_at & ~3ULL, module, out, n);
            }
        }
    }
    return n;
}

static void ws_text(Ctx *c, uint64_t at, char *out, size_t room) {   /* (a length, then the letters) */
    size_t n = ws_pointer(at & ~7ULL) ? (uint16_t)recomp_load16(c, at) : 0;
    n = n < room ? n : room - 1;
    for (size_t i = 0; i < n; i++) out[i] = (char)recomp_load8(c, at + 2 + i);
    out[n] = 0;
}

/* A material's const_color values converted again for the GPU, as the game's own setter asks for it (f_8232cf20): they are
   only when they change, and most never do after the model is made, before whose it is was known */
static void ws_convert_again(Ctx *c, uint64_t model) {
    const uint64_t materials = recomp_load64(c, model + 0x110);
    const uint32_t count = (uint16_t)recomp_load16(c, model + 0xfe);
    int asked = 0;
    for (uint32_t m = 0; ws_pointer(materials) && m < count; m++) {
        const uint64_t at = materials + m * 0x80ULL, resource = recomp_load64(c, at), dirty = recomp_load64(c, at + 0x10);
        if (!ws_pointer(resource) || !ws_pointer(dirty)) continue;
        const uint64_t places = recomp_load64(c, resource + 0x60), assign = recomp_load64(c, resource + 0x10);
        const uint64_t values = ws_pointer(assign) ? recomp_load64(c, assign) : 0;
        if (!ws_pointer(values) || !ws_pointer(places & ~7ULL)) continue;
        const uint32_t n = (uint16_t)recomp_load16(c, values + 0x4a), words = (uint32_t)recomp_load32(c, at + 0x24);
        const uint64_t list = recomp_load64(c, values + 0x20);
        int any = 0;
        for (uint32_t p = 0; ws_pointer(list) && p < n && p >> 5 < words; p++) {
            char value[16];
            if (recomp_load8(c, list + p * 0x18ULL + 0x12) != 0x0f || (int32_t)recomp_load32(c, places + p * 4ULL) < 0) continue;
            ws_text(c, recomp_load64(c, list + p * 0x18ULL + 8), value, sizeof value);
            if (strncmp(value, "const_color", 11)) continue;
            const uint64_t word = dirty + (p >> 5) * 4ULL;
            recomp_store32(c, word, (uint32_t)recomp_load32(c, word) | 1u << (p & 31));
            any = 1;
        }
        if (any) recomp_store8(c, at + 0x2c, recomp_load8(c, at + 0x2c) | 1), asked = 1;
    }
    if (!asked) return;
    const uint32_t state = (uint8_t)recomp_load8(c, model + 0x14);
    recomp_store8(c, model + 0x14, (state & 0x3f) | (~(~0u << (state >> 2 & 3)) & 3u) << 6);
}

/* The colour chosen for one of WonderMaterialColour's, as player 1 of a character has it and as its look-th duplicate does.
   0 when they are the same */
static int ws_colours(int who, int look, uint32_t *from, uint32_t *to) {
    const int first = rx_option(HOS_OPT_WONDER_LOOK_COLOUR + who, -1), mine = rx_option(HOS_OPT_WONDER_DUPLICATE_COLOUR + 16 * (look - 1) + who, -1);
    *from = first >= 0 ? (uint32_t)first : wonder_look_own[who];
    *to = mine >= 0 ? (uint32_t)mine : wonder_look_own[who];
    return first != mine;
}

/* While playing online: who plays which character, for the looks they chose (wonder_looks.c) */
static void ws_online(Ctx *c, uint32_t number, uint32_t character, uint64_t manager_global) {
    if (ws_any) InterlockedExchange(&ws_any, 0);
    const uint64_t holder = recomp_load64(c, manager_global), manager = holder ? recomp_load64(c, holder + 0x50) : 0;
    if (number < WS_PLAYERS && manager) hos_looks_plays(number, character, recomp_load32(c, manager + 0x1088 + (uint64_t)number * 4) != 0);
}
static void ws_flash_memory(void);
static int ws_on_map;   /* (ws_lock) the slots are the world map's players: those of a level and of the map are never there together */

/* One update of a player's actor (slot: its number, or + WS_PLAYERS for a transformation, whose character is not known) */
static void ws_update(Ctx *c, uint64_t actor, uint32_t number, uint32_t slot, uint32_t character,
                      uint64_t manager_global, const uint64_t *models, int n, int map) {
    const uint64_t holder = recomp_load64(c, manager_global);
    const uint64_t manager = holder ? recomp_load64(c, holder + 0x50) : 0;
    if (!manager) return;
    uint32_t playing[WS_PLAYERS];
    for (uint32_t i = 0; i < WS_PLAYERS; i++) playing[i] = (uint32_t)recomp_load32(c, manager + 0x1088 + (uint64_t)i * 4);
    const uint64_t now_ms = GetTickCount64();

    AcquireSRWLockExclusive(&ws_lock);
    if (map != ws_on_map) {   /* (the other place's models are gone: something else may be where they were) */
        ws_on_map = map;
        memset(ws_count, 0, sizeof ws_count), memset(ws_actor, 0, sizeof ws_actor), memset(ws_look, 0, sizeof ws_look);
    }
    if (character != WS_NOBODY) ws_character[number] = character + 1;
    uint32_t now[WS_PLAYERS];
    for (uint32_t i = 0; i < WS_PLAYERS; i++) {
        now[i] = playing[i] && ws_character[i] ? ws_character[i] - 1 : WS_NOBODY;
        if (!playing[i]) ws_character[i] = 0, ws_count[i] = ws_count[i + WS_PLAYERS] = 0;
    }
    const uint32_t other = slot < WS_PLAYERS ? slot + WS_PLAYERS : slot - WS_PLAYERS;
    if (ws_seen[other] + 500 < now_ms) ws_count[other] = 0, ws_actor[other] = 0;   /* (that actor is gone, or not updated) */
    uint64_t shown[WS_MODELS] = {0};
    for (int i = 0; i < n; i++)
        for (int k = 0; k < ws_count[slot]; k++)
            if (ws_models[slot][k] == models[i]) shown[i] = ws_shown[slot][k];
    memcpy(ws_models[slot], models, (size_t)n * sizeof *models);
    for (int i = 0; i < n; i++) {
        const uint64_t first = recomp_load64(c, models[i] + 0x110);
        ws_materials[slot][i].first = first;
        ws_materials[slot][i].end = ws_pointer(first) ? first + 0x80ULL * (uint16_t)recomp_load16(c, models[i] + 0xfe) : first;
    }
    ws_count[slot] = playing[number] ? n : 0;
    ws_actor[slot] = actor, ws_seen[slot] = now_ms;
    for (uint32_t p = 0; p < WS_SLOTS; p++) {   /* (a model that was another player's before is this one's now) */
        if (p == slot) continue;
        for (int i = 0; i < ws_count[p]; i++)
            for (int k = 0; k < n; k++)
                if (ws_models[p][i] == models[k]) {
                    const int last = --ws_count[p];
                    ws_materials[p][i] = ws_materials[p][last];
                    ws_shown[p][i] = ws_shown[p][last];
                    ws_models[p][i--] = ws_models[p][last];
                    break;
                }
    }
    int any = 0, changed = 0;
    for (uint32_t i = 0; i < WS_PLAYERS; i++) {
        const int second = ws_second(now, i);
        changed |= i == number && second != ws_look[i];
        any |= ws_look[i] = second;
    }
    const int second = ws_look[number], who = ws_look_of(now[number]);
    uint32_t from = 0, to = 0;
    const uint64_t want = second && who >= 0 && ws_colours(who, second, &from, &to) ? 1ULL << 48 | (uint64_t)to << 24 | from : 0;
    for (int i = 0; i < ws_count[slot]; i++) {
        /* (another material array in the same place is another model) */
        const uint64_t mark = want ? (want ^ ws_materials[slot][i].first << 8) | 1ULL << 63 : 0;
        if (shown[i] != mark) ws_convert_again(c, models[i]);
        ws_shown[slot][i] = mark;
    }
    ReleaseSRWLockExclusive(&ws_lock);
    if (any) ws_flash_memory();
    InterlockedExchange(&ws_any, any);
    static unsigned said;
    static int told[WS_SLOTS];
    if ((changed || (slot >= WS_PLAYERS && told[slot] != n)) && said++ < 80)
        hos_log("wonder: P%u, character %u%s: look %d (0: the usual), %d models", number + 1, now[number], map ? " on the map" : slot < WS_PLAYERS ? "" : " transformed", second, n);
    told[slot] = n;
}

/* (online co-op's previews, wonder_coop.c) how often a level's player, and a world map's, was updated */
static uint32_t ws_level_updates, ws_map_updates;
void hos_wonder_second_seen(uint32_t *level, uint32_t *map) {
    *level = __atomic_load_n(&ws_level_updates, __ATOMIC_RELAXED), *map = __atomic_load_n(&ws_map_updates, __ATOMIC_RELAXED);
}

/* PlayerComponent::calc (f_802ecb20), each player's every update. A paused game keeps what was last seen */
void hos_wonder_second_tick(Ctx *c, uint64_t player, uint64_t module, uint64_t manager_global) {
    if (!player || strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID)) return;
    const uint64_t actor = recomp_load64(c, player + 0x10);
    const uint32_t number = (uint32_t)recomp_load32(c, player + 0xc8);
    if (number >= WS_PLAYERS || ws_component(c, actor, 0x24) != player) return;
    __atomic_add_fetch(&ws_level_updates, 1, __ATOMIC_RELAXED);
    if (hos_wonder_online_now()) { ws_online(c, number, (uint32_t)recomp_load32(c, player + 0xd0), manager_global); return; }
    uint64_t models[WS_MODELS];
    const int n = ws_gather_forms(c, actor, module, models);
    ws_update(c, actor, number, number, (uint32_t)recomp_load32(c, player + 0xd0), manager_global, models, n, 0);
}

/* The world map's players: WorldMapPlayerControl's update (f_802f00b0) */
void hos_wonder_second_map_tick(Ctx *c, uint64_t control, uint64_t module, uint64_t manager_global) {
    if (!control || strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID)) return;
    const uint64_t actor = recomp_load64(c, control + 0x10);
    const uint32_t number = (uint32_t)recomp_load32(c, control + 0xc8), character = (uint32_t)recomp_load32(c, control + 0xd0);
    if (number >= WS_PLAYERS || character > 12u || ws_component(c, actor, 0x25) != control ||
        !ws_class(c, control, 0x108, module + 0x802f00b0ULL)) return;
    __atomic_add_fetch(&ws_map_updates, 1, __ATOMIC_RELAXED);
    if (hos_wonder_online_now()) { ws_online(c, number, character, manager_global); return; }
    uint64_t models[WS_MODELS];
    const int n = ws_gather_forms(c, actor, module, models);
    ws_update(c, actor, number, number, character, manager_global, models, n, 1);
}

/* The same of a transformation: MorphPlayerControl's (f_80dd7f60, the slime's calls it) and ShabonPlayerControl's (f_80e08cd0) */
void hos_wonder_second_morph_tick(Ctx *c, uint64_t control, uint64_t module, uint64_t manager_global) {
    if (!control || strcmp(hos_main_build_id, WONDER_CHEAT_BUILD_ID) || hos_wonder_online_now()) return;
    const uint64_t actor = recomp_load64(c, control + 0x10);
    const uint32_t number = (uint32_t)recomp_load32(c, control + 0xc8);
    if (number >= WS_PLAYERS || (ws_component(c, actor, 0x26) != control && ws_component(c, actor, 0x28) != control)) return;
    uint64_t models[WS_MODELS];
    const int n = ws_gather_morph(c, actor, module, models);
    ws_update(c, actor, number, number + WS_PLAYERS, WS_NOBODY, manager_global, models, n, 0);
}

/* f_8009a360, a material's texture about to be bound: the id to bind. `from` is its return address, which says which of its
   two callers' registers (saved on its stack) has the draw's context */
uint32_t hos_wonder_second_texture(Ctx *c, uint32_t texture, uint64_t material, uint64_t from, uint64_t stack) {
    if (!ws_any || texture >= MKWVK_SECOND_TEXTURE_IDS) return texture;
    const uint64_t draw = from == 0x82336470ULL ? recomp_load64(c, stack + 32) : from == 0x80099e88ULL ? recomp_load64(c, stack + 48) : 0;
    if (!ws_pointer(draw)) return texture;
    const uint64_t model = recomp_load64(c, draw + 8);
    if (!ws_pointer(model)) return texture;
    int second = 0;
    AcquireSRWLockShared(&ws_lock);
    for (uint32_t p = 0; p < WS_SLOTS && !second; p++)
        if (ws_look[p % WS_PLAYERS])
            for (int i = 0; i < ws_count[p] && !second; i++) if (ws_models[p][i] == model) second = ws_look[p % WS_PLAYERS];
    ReleaseSRWLockShared(&ws_lock);
    if (!second || material != recomp_load64(c, model + 0x110) + ((uint64_t)recomp_load16(c, draw + 0x1a) << 7)) return texture;
    static volatile LONG said;
    if (!said && !InterlockedExchange(&said, 1)) hos_log("wonder: another player's model is drawn with its own textures");
    return texture + MKWVK_SECOND_TEXTURE + (uint32_t)(second - 1) * MKWVK_SECOND_TEXTURE_IDS;
}

/* f_8229b1c0, one value of a material just written to where the GPU reads it (`to`): a transformation's colours are such values,
   and the material's own copy of them is the character's, for every player of it. MaterialObj +0 its resource (name +8;
   +0x10 -> -> +0x20 the values' descriptions, 0x18 bytes each: name +8, place +0x10, type +0x12), +0x48 its own values */
void hos_wonder_second_colour(Ctx *c, uint64_t material, uint64_t to, uint32_t index) {
    if (!ws_any) return;
    int look = 0;
    uint32_t character = WS_NOBODY;
    AcquireSRWLockShared(&ws_lock);
    for (uint32_t p = 0; p < WS_SLOTS && !look; p++)
        if (ws_look[p % WS_PLAYERS])
            for (int i = 0; i < ws_count[p] && !look; i++)
                if (material >= ws_materials[p][i].first && material < ws_materials[p][i].end)
                    look = ws_look[p % WS_PLAYERS], character = ws_character[p % WS_PLAYERS] - 1;
    ReleaseSRWLockShared(&ws_lock);
    const int who = look ? ws_look_of(character) : -1;
    if (who < 0) return;
    const uint64_t resource = recomp_load64(c, material);
    const uint64_t list = recomp_load64(c, recomp_load64(c, recomp_load64(c, resource + 0x10)) + 0x20) + (uint64_t)index * 0x18;
    if (recomp_load8(c, list + 0x12) != 0x0f) return;
    char name[64], value[16];
    ws_text(c, recomp_load64(c, list + 8), value, sizeof value);
    if (strncmp(value, "const_color", 11)) return;
    ws_text(c, recomp_load64(c, resource + 8), name, sizeof name);
    const int eye = value[11] == '5' && !value[12] && (!strcmp(name, "EyeLMat") || !strcmp(name, "EyeRMat"));
    if (!eye && !ws_coloured(name, value)) return;
    uint32_t was, wanted;
    if (!ws_colours(who, look, &was, &wanted)) return;
    union { uint32_t u[3]; float f[3]; } own, set;
    const uint64_t from = recomp_load64(c, material + 0x48) + (uint16_t)recomp_load16(c, list + 0x10);
    for (int k = 0; k < 3; k++) own.u[k] = (uint32_t)recomp_load32(c, from + 4 * k);
    if (own.f[0] <= 0 && own.f[1] <= 0 && own.f[2] <= 0) return;
    if (value[11] == '5' && own.u[0] == own.u[1] && own.u[1] == own.u[2] && fabsf(own.f[0] - 0.21404f) < 1e-3f) return;   /* (every model's grey: no glow) */
    wonder_material_tint(own.f, was, wanted, set.f);
    const float share = strstr(name, "BlockSink") ? ws_block_share(own.f) : 1.0f;
    for (int k = 0; k < 3; k++) {
        set.f[k] = own.f[k] + (set.f[k] - own.f[k]) * share;
        recomp_store32(c, to + 4 * k, set.u[k]);
    }
    static volatile LONG said;
    if (!said && !InterlockedExchange(&said, 1)) hos_log("wonder: another player's %s has its own %s", name, value);
}

/* ---- the faces beside the life counters (a level's, the world map's, the one after a miss): one picture a character, the same
   for both of its players. A counter's part: +0x24c its player's number, +0x2a0 the character it shows ---- */
enum { WS_ICONS = 32, WS_SLOT_BUFS = 64 };
static struct { uint64_t part, pane, material; int told; } ws_icons[WS_ICONS];   /* (ws_lock) */
uint64_t hos_pcm_part_pane(Ctx *c, uint64_t part, const char *name);   /* wonder_pc_menu.c */

static int ws_icon_pane(Ctx *c, uint64_t pane) {
    static const char name[] = "P_CharaIcon";
    for (unsigned i = 0; i < sizeof name; i++) if ((char)recomp_load8(c, pane + 0xb0 + i) != name[i]) return 0;
    return 1;
}

/* f_80269520, a counter's face about to be set (or found right): which picture is this part's */
void hos_wonder_second_icon(Ctx *c, uint64_t part) {
    if (!ws_any || !ws_pointer(part)) return;
    uint32_t at = WS_ICONS;
    AcquireSRWLockShared(&ws_lock);
    for (uint32_t i = 0; i < WS_ICONS; i++)
        if (ws_icons[i].part == part && recomp_load64(c, ws_icons[i].pane + 0xd8) == ws_icons[i].material && ws_icon_pane(c, ws_icons[i].pane)) at = i;
    ReleaseSRWLockShared(&ws_lock);
    if (at < WS_ICONS) return;
    const uint64_t pane = hos_pcm_part_pane(c, part, "P_CharaIcon"), material = pane ? recomp_load64(c, pane + 0xd8) : 0;
    if (!ws_pointer(material)) return;
    static uint32_t next;
    AcquireSRWLockExclusive(&ws_lock);
    for (uint32_t i = 0; i < WS_ICONS; i++) {
        if (ws_icons[i].part == part) at = i;
        else if (ws_icons[i].material == material) memset(&ws_icons[i], 0, sizeof ws_icons[i]);
    }
    if (at == WS_ICONS) at = next++ % WS_ICONS;
    ws_icons[at].part = part, ws_icons[at].pane = pane, ws_icons[at].material = material, ws_icons[at].told = 0;
    ReleaseSRWLockExclusive(&ws_lock);
}

/* f_821fc110, a picture's first texture about to be bound: the slot to bind, a copy with that player's texture when the picture
   is a duplicate's face. The part is asked again each time: it may be given to another player, or be gone */
uint64_t hos_wonder_second_icon_slot(Ctx *c, uint64_t material, uint64_t slot) {
    if (!ws_any || !material || !slot || hos_wonder_online_now()) return slot;
    int look = 0, tell = 0;
    uint32_t number = WS_NOBODY, character = WS_NOBODY;
    AcquireSRWLockShared(&ws_lock);
    for (int i = 0; i < WS_ICONS; i++) {
        if (ws_icons[i].material != material) continue;
        const uint64_t part = ws_icons[i].part, pane = ws_icons[i].pane;
        if (recomp_load64(c, pane + 0xd8) != material || !ws_icon_pane(c, pane)) break;
        number = (uint32_t)recomp_load32(c, part + 0x24c), character = (uint32_t)recomp_load32(c, part + 0x2a0);
        if (number < WS_PLAYERS && character <= 12u && ws_character[number] == character + 1) look = ws_look[number];
        tell = !ws_icons[i].told, ws_icons[i].told = 1;
        break;
    }
    ReleaseSRWLockShared(&ws_lock);
    const uint32_t texture = number != WS_NOBODY ? (uint32_t)recomp_load32(c, slot) : 0;
    static volatile LONG said;
    if (tell && InterlockedIncrement(&said) <= 24)
        hos_log("wonder: a life counter's face: P%u, character %u, look %d, texture %#x", number + 1, character, look, texture);
    if (!look || texture >= MKWVK_SECOND_TEXTURE_IDS) return slot;
    static uint64_t bufs;
    static volatile LONG next;
    if (!bufs) bufs = hos_sys_alloc(16 * WS_SLOT_BUFS, 16);
    if (!bufs) return slot;
    const uint64_t to = bufs + 16u * ((uint32_t)InterlockedIncrement(&next) % WS_SLOT_BUFS);
    recomp_store64(c, to, recomp_load64(c, slot));
    recomp_store64(c, to + 8, recomp_load64(c, slot + 8));
    recomp_store32(c, to, texture + MKWVK_SECOND_TEXTURE + (uint32_t)(look - 1) * MKWVK_SECOND_TEXTURE_IDS);
    return to;
}

/* ---- the flash and sparks of a transformation: one emitter set of nn::vfx a player, its emitters' colours in a block the GPU
   reads, one for every set of that name. A second player's draws bind a copy of the block in that player's colours ---- */
enum { WS_BLOCK = 0xcc0, WS_BLOCK_ROOM = 0xd00, WS_BLOCKS = 256, WS_FLASHES = 32 };
static struct { uint64_t set; uint32_t generation, player; } ws_flash[WS_FLASHES];
static struct { uint64_t block, colours, used; int plain; } ws_copy[WS_BLOCKS];   /* (of which, in what, when last drawn; plain: no colour of the character's in it) */
static uint64_t ws_copies;                                             /* (their guest memory) */
static volatile LONG ws_flash_any;

static void ws_flash_memory(void) {
    static volatile LONG once;
    if (once || InterlockedExchange(&once, 1)) return;
    const uint64_t size = WS_BLOCKS * WS_BLOCK_ROOM, at = hos_region_try_alloc(size, 0x10000);
    if (!at) return;
    hos_gpu_track(at, size, 1);
    rx_nvn_pool_created(at, size);
    AcquireSRWLockExclusive(&ws_lock);
    ws_copies = at;
    ReleaseSRWLockExclusive(&ws_lock);
}

/* f_8008c2c0, an effect's emitter set just made: `executor` +0xb8 the set, +0xc0 its generation (the set's own at +0x234), +0x20
   the effect's user, whose +0x118 is the object that ties it to its actor (+8) */
void hos_wonder_second_flash_made(Ctx *c, uint64_t executor, uint64_t module) {
    if (!ws_any) return;
    const uint64_t set = recomp_load64(c, executor + 0xb8), user = recomp_load64(c, executor + 0x20);
    const uint32_t generation = (uint32_t)recomp_load32(c, executor + 0xc0);
    const uint64_t tie = ws_pointer(user) ? recomp_load64(c, user + 0x118) : 0;
    if (!ws_pointer(set) || !ws_pointer(tie) || (uint32_t)recomp_load32(c, set + 0x234) != generation ||
        recomp_load64(c, tie) != recomp_load64(c, module + 0x83a33280ULL) + 0x10) return;
    const uint64_t actor = recomp_load64(c, tie + 8);
    if (!ws_pointer(actor)) return;
    /* (a transformation's actor may not have been updated yet: then its control's own number) */
    uint32_t number = WS_NOBODY;
    const uint64_t control = ws_component(c, actor, 0x26) ? ws_component(c, actor, 0x26) : ws_component(c, actor, 0x28);
    if (control && recomp_load64(c, control + 0x10) == actor) number = (uint32_t)recomp_load32(c, control + 0xc8);
    AcquireSRWLockExclusive(&ws_lock);
    for (uint32_t p = 0; p < WS_SLOTS && number >= WS_PLAYERS; p++)
        if (ws_actor[p] == actor) number = p % WS_PLAYERS;
    static uint32_t next;
    if (number < WS_PLAYERS && ws_look[number]) {
        uint32_t at = WS_FLASHES;
        for (uint32_t i = 0; i < WS_FLASHES; i++) if (ws_flash[i].set == set) at = i;
        if (at == WS_FLASHES) at = next++ % WS_FLASHES;
        ws_flash[at].set = set, ws_flash[at].generation = generation, ws_flash[at].player = number;
        ws_flash_any = 1;
    }
    ReleaseSRWLockExclusive(&ws_lock);
}

/* An emitter's static block about to be bound (f_821ac8a0, f_821ac740): the address to bind. `emitter` +0 its set, +0x40 its
   resource, whose +0 is its data in the effect file */
uint64_t hos_wonder_second_flash(Ctx *c, uint64_t emitter, uint64_t block) {
    if (!ws_any || !ws_flash_any || !ws_pointer(emitter) || !ws_pointer(block) || block >> 40) return block;
    const uint64_t set = recomp_load64(c, emitter), resource = recomp_load64(c, emitter + 0x40);
    if (!ws_pointer(set) || !ws_pointer(resource)) return block;
    int look = 0, who = -1;
    uint64_t copies;
    AcquireSRWLockShared(&ws_lock);
    for (int i = 0; i < WS_FLASHES; i++)
        if (ws_flash[i].set == set) {
            const uint32_t p = ws_flash[i].player;
            if (ws_flash[i].generation == (uint32_t)recomp_load32(c, set + 0x234) && ws_character[p]) look = ws_look[p], who = ws_look_of(ws_character[p] - 1);
            break;
        }
    copies = ws_copies;
    ReleaseSRWLockShared(&ws_lock);
    uint32_t from[2] = {0}, to[2] = {0};
    if (!look || who < 0 || !copies || !ws_colours(who, look, &from[0], &to[0])) return block;
    if (who < 5) ws_colours(11 + who, look, &from[1], &to[1]);
    /* (with a few of its own words: the same address may hold another effect later) */
    const uint64_t data = recomp_load64(c, resource);
    uint64_t colours = (uint64_t)(from[0] ^ from[1] * 31u) << 32 | (to[0] ^ to[1] * 31u);
    for (int k = 0; k < 4; k++) colours = (colours ^ (k == 3 ? data : recomp_load64(c, block + (k == 2 ? 0x7b0 : 0x6b0 + 16 * k)))) * UINT64_C(1099511628211);

    const uint64_t now = GetTickCount64();
    uint64_t out = block;
    AcquireSRWLockExclusive(&ws_lock);
    int at = -1, oldest = 0;
    for (int i = 0; i < WS_BLOCKS && at < 0; i++) {
        if (ws_copy[i].block == block && ws_copy[i].colours == colours) at = i;
        if (ws_copy[i].used < ws_copy[oldest].used) oldest = i;
    }
    char name[33];
    uint32_t place = 0;
    if (at < 0 && ws_copy[oldest].used + 5000 < now && ws_pointer(data)) {   /* (else the GPU may still read it) */
        for (uint32_t back = 0; back < 0x40000 && !place; back += 0x100)
            if ((uint32_t)recomp_load32(c, (data & ~0xffULL) - back) == 0x42584656u)   /* "VFXB" */
                place = back + (uint32_t)(data & 0xff) + 0x1000;                           /* (it is at 0x1000 of the file) */
        if (place && !(data & 0xff)) {
            const uint64_t top = data - (place - 0x1000);
            for (int i = 0; i < 32; i++) name[i] = (char)recomp_load8(c, top + 0x20 + i);
            name[32] = 0;
            const uint64_t mine = copies + (uint64_t)oldest * WS_BLOCK_ROOM;
            int painted = 0;
            for (int k = 0; k < 16; k++) {   /* (eight keys of either colour. The first is the constant one, where there are none) */
                int role = k < 8 ? wonder_effect_role(name, place + 0x6b0 + 16 * k) : -1;
                if (role < 0 && !(k & 7)) role = wonder_effect_role(name, place + (k ? 0xff8 : 0xfe8));
                if (role != who && !(who < 5 && role == 11 + who)) continue;
                if (!painted++)
                    for (uint32_t i = 0; i < WS_BLOCK; i += 4) recomp_store32(c, mine + i, recomp_load32(c, block + i));
                union { uint32_t u[3]; float f[3]; } own, set_to;
                const uint64_t key = 0x6b0 + (k & 7) * 16 + (k >> 3) * 0x100;
                for (int i = 0; i < 3; i++) own.u[i] = (uint32_t)recomp_load32(c, block + key + 4 * i);
                wonder_material_tint(own.f, from[role != who], to[role != who], set_to.f);
                for (int i = 0; i < 3; i++) recomp_store32(c, mine + key + 4 * i, set_to.u[i]);
            }
            at = oldest, ws_copy[at].block = block, ws_copy[at].colours = colours, ws_copy[at].plain = !painted;
        }
    }
    if (at >= 0) {
        ws_copy[at].used = now;
        if (!ws_copy[at].plain) out = copies + (uint64_t)at * WS_BLOCK_ROOM;
    }
    ReleaseSRWLockExclusive(&ws_lock);
    static volatile LONG said;
    if (out != block && !said && !InterlockedExchange(&said, 1)) hos_log("wonder: another player's transformation effect has its own colours");
    return out;
}
