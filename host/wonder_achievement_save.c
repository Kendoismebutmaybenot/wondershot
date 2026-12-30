/* (Wondershot) The save reader behind hos_ach_save_read (host/wonder_achievement_save.h): which save fields feed each
   achievement, and how far it is. The field meanings and completion rules were checked against the game's save code and
   real saves (see the task's REPORT). Only the save file is read; a missing field counts as 0, a field that points past the
   buffer makes the whole read fail (0), and no loop follows a count from the file. */
#include "wonder_achievement_save.h"
#include <string.h>

/* A save is a GameData header: magic 01020304, version 1, header length at +8. From 0x20 to the header length are pairs
   {hash, value}: hash 0 starts a section and is skipped, any other hash names a field. Scalars are stored in value; arrays
   are at that offset as {uint32 count, data}: BoolArray bits packed LSB first, other arrays 32-bit little-endian entries. */

enum {
    F_SEEDS, F_WONDER, F_COINS, F_POLE, F_CLEAR, F_MOTHER,
    F_MEDAL, F_BELL, F_LASTBOSS, F_RINRIN, F_FIRSTBOSS, F_DECO, F_MARCH, F_BRIGADE, F_STANDEES, F_BADGE_A, F_BADGE_B,
    F_COUNT
};

typedef struct {
    uint32_t hash;    /* the hash in the save header */
    uint8_t field;    /* F_* */
    uint8_t world;    /* 1..9 for per-world fields, 0 for the top-level ones */
} AchHash;

/* The one table of hashes this reader needs. The hashes are the values stored in the save header (for a struct member, the
   member's DefaultValue hash in GameDataList, not the member name's hash). Comments name the game's field. */
#define S(hash, field, world) { hash##u, field, world }
static const AchHash ACH_HASHES[] = {
    /* World 1: W_Savanna */
    S(0xa6140d7c, F_SEEDS, 1),    /* W_Savanna.5b4d6efb: Wonder Seed bits */
    S(0x6f9dfc59, F_WONDER, 1),   /* W_Savanna.d3bb2309: Wonder Flower / palace seed */
    S(0xa4dbcac9, F_COINS, 1),    /* W_Savanna.7314467b: 10-flower coin bits (3 bits) */
    S(0x6303c6d1, F_POLE, 1),     /* W_Savanna.70310595: goal pole top touched */
    S(0x0235d948, F_CLEAR, 1),    /* W_Savanna.bcd070ea: goal mask, bit 0 normal, bit 1 secret */
    S(0x55815859, F_MOTHER, 1),   /* W_Savanna.IsGetMotherSeed */
    /* World 2: W_Naka */
    S(0x46721422, F_SEEDS, 2),    /* W_Naka.5b4d6efb */
    S(0xb161b8ab, F_WONDER, 2),   /* W_Naka.d3bb2309 */
    S(0x4ebb08c0, F_COINS, 2),    /* W_Naka.7314467b */
    S(0xe1f4956f, F_POLE, 2),     /* W_Naka.70310595 */
    S(0x03722209, F_CLEAR, 2),    /* W_Naka.bcd070ea */
    /* World 3: W_Yama */
    S(0x4cbd45f6, F_SEEDS, 3),    /* W_Yama.5b4d6efb */
    S(0xcdd48384, F_WONDER, 3),   /* W_Yama.d3bb2309 */
    S(0x0e079bd1, F_COINS, 3),    /* W_Yama.7314467b */
    S(0x1acdef12, F_POLE, 3),     /* W_Yama.70310595 */
    S(0x6486ee21, F_CLEAR, 3),    /* W_Yama.bcd070ea */
    S(0x49abba86, F_MOTHER, 3),   /* W_Yama.IsGetMotherSeed */
    /* World 4: W_Wa */
    S(0xce0879ed, F_SEEDS, 4),    /* W_Wa.5b4d6efb */
    S(0x5aaa3cf1, F_WONDER, 4),   /* W_Wa.d3bb2309 */
    S(0x76c6ed9e, F_COINS, 4),    /* W_Wa.7314467b */
    S(0x572a8a58, F_POLE, 4),     /* W_Wa.70310595 */
    S(0xb0c3ae80, F_CLEAR, 4),    /* W_Wa.bcd070ea */
    S(0xb550d8d6, F_MOTHER, 4),   /* W_Wa.IsGetMotherSeed */
    /* World 5: W_Sabaku */
    S(0x008c08fe, F_SEEDS, 5),    /* W_Sabaku.5b4d6efb */
    S(0xd9031404, F_WONDER, 5),   /* W_Sabaku.d3bb2309 */
    S(0x6daa7028, F_COINS, 5),    /* W_Sabaku.7314467b */
    S(0xb7de5a55, F_POLE, 5),     /* W_Sabaku.70310595 */
    S(0xef8f7386, F_CLEAR, 5),    /* W_Sabaku.bcd070ea */
    S(0x1dcf7f6e, F_MOTHER, 5),   /* W_Sabaku.IsGetMotherSeed */
    /* World 6: W_Kin */
    S(0x95a3ed25, F_SEEDS, 6),    /* W_Kin.5b4d6efb */
    S(0x9afd6f27, F_WONDER, 6),   /* W_Kin.d3bb2309 */
    S(0x2c5ab3e2, F_COINS, 6),    /* W_Kin.7314467b */
    S(0x7a283b2d, F_POLE, 6),     /* W_Kin.70310595 */
    S(0xaeb9e677, F_CLEAR, 6),    /* W_Kin.bcd070ea */
    S(0x0d5a3e00, F_MOTHER, 6),   /* W_Kin.IsGetMotherSeed */
    /* World 7: W_Nettai */
    S(0x2542d582, F_SEEDS, 7),    /* W_Nettai.5b4d6efb */
    S(0xe0ce1f69, F_WONDER, 7),   /* W_Nettai.d3bb2309 */
    S(0x7278166a, F_COINS, 7),    /* W_Nettai.7314467b */
    S(0xe2193823, F_POLE, 7),     /* W_Nettai.70310595 */
    S(0x44bda143, F_CLEAR, 7),    /* W_Nettai.bcd070ea */
    S(0xd4660d2b, F_MOTHER, 7),   /* W_Nettai.IsGetMotherSeed */
    /* World 8: W_Castle */
    S(0x122217a2, F_SEEDS, 8),    /* W_Castle.5b4d6efb */
    S(0x92d1845a, F_WONDER, 8),   /* W_Castle.d3bb2309 */
    S(0x9f6b1bcb, F_COINS, 8),    /* W_Castle.7314467b */
    S(0xab53a72b, F_POLE, 8),     /* W_Castle.70310595 */
    S(0xdbc2c66f, F_CLEAR, 8),    /* W_Castle.bcd070ea */
    /* World 9: W_Himitu */
    S(0x9878250f, F_SEEDS, 9),    /* W_Himitu.5b4d6efb */
    S(0x8ba1cb58, F_WONDER, 9),   /* W_Himitu.d3bb2309 */
    S(0x1f2d0da0, F_COINS, 9),    /* W_Himitu.7314467b */
    S(0x776ba6e8, F_POLE, 9),     /* W_Himitu.70310595 */
    S(0xe4897294, F_CLEAR, 9),    /* W_Himitu.bcd070ea */
    /* Top-level fields */
    S(0xe237fbc6, F_MEDAL, 0),    /* IsGetMedal[6] */
    S(0x37340dee, F_BELL, 0),     /* 37340dee[6]: Switch 2 medals 0..2 (badges, Bellabel Park, standees) */
    S(0x5d3ec9b4, F_LASTBOSS, 0), /* IsAlreadyLastBossCleared */
    S(0x2a86b455, F_RINRIN, 0),   /* PartyWorldDemoInfo.IsDoneRinrinFlowerGetDemo[8] */
    S(0x3638ffbc, F_FIRSTBOSS, 0), /* PartyWorldDemoInfo.IsDefeatedFirstBoss */
    S(0xd7429d94, F_DECO, 0),     /* PartyRewardFlowerData.IsGetDecoFlower[30] */
    S(0x45511c39, F_MARCH, 0),    /* PartyRewardFlowerData.IsGetMarchingFlower[20] */
    S(0xc4fd896b, F_BRIGADE, 0),  /* 42fe1958.IsClear[85] (Toad Brigade Training) */
    S(0xdcf45353, F_STANDEES, 0), /* 27abe011.GetCount[156] (standees) */
    S(0x105df820, F_BADGE_A, 0),  /* 43ce533e.a065f308[100] (badges owned) */
    S(0xe48a1168, F_BADGE_B, 0),  /* 43ce533e.390c435c[100] (badges owned) */
};
#undef S

/* BadgeInfoParam (Bootup pack) has 45 entries. Each Id is a value of the BadgeId enum; the owned arrays are indexed by the
   enum position minus 1 (BadgeId00 = 0). All 45 have IsEnableEquip; 17 also have IsPartyReward/IsUnionBadge (ids 1, 2, 3,
   5, 6, 7, 10, 11, 12, 13, 16, 18, 20, 24, 26, 30, 31), and 3 have IsAtt (ids 17, 45, 56). Medal 4 needs every badge with
   IsEnableEquip and not IsAtt: the 25 ordinary plus the 17 union = 42 ids. */
#define ACH_BADGE_MEDAL_MASK 0x06e2c5cff53d7fffull
/* The 17 IsPartyReward / IsUnionBadge ids, for the Dual Badge achievements. */
#define ACH_BADGE_UNION_MASK 0x00000000c5153ceeull

/* The target of each achievement, straight from wonder_achievement_list.h. */
#define ACH_CAT(id, title, icon)
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon) target,
static const uint32_t ACH_TARGET[HOS_ACH_COUNT] = {
#include "wonder_achievement_list.h"
};
#undef ACH
#undef ACH_CAT

typedef struct {
    const uint8_t *file;
    size_t size;
    uint32_t val[F_COUNT][10];
    uint8_t has[F_COUNT][10];
} AchSave;

typedef struct {
    const uint8_t *data;
    uint32_t count;
} AchArr;

static uint32_t ach_rd32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint32_t ach_popcount32(uint32_t v) {
    v = v - ((v >> 1) & 0x55555555u);
    v = (v & 0x33333333u) + ((v >> 2) & 0x33333333u);
    v = (v + (v >> 4)) & 0x0f0f0f0fu;
    return (v * 0x01010101u) >> 24;
}

static uint32_t ach_min(uint32_t a, uint32_t b) {
    return a < b ? a : b;
}

/* An array field: absent is empty (0); a present field whose {count, data} does not fit in the file is -1. */
static int ach_array(const AchSave *s, int field, int world, int bits, AchArr *out) {
    uint32_t off;
    uint64_t need;
    out->data = NULL;
    out->count = 0;
    if (world < 0 || world >= 10 || !s->has[field][world]) return 0;
    off = s->val[field][world];
    if ((uint64_t)off + 4 > (uint64_t)s->size) return -1;
    out->count = ach_rd32(s->file + off);
    need = bits ? (((uint64_t)out->count + 7) >> 3) : (uint64_t)out->count * 4;
    if (need > (uint64_t)s->size - (uint64_t)off - 4) return -1;
    out->data = s->file + off + 4;
    return 0;
}

static uint32_t ach_word(const AchArr *a, uint32_t i) {
    if (!a->data || i >= a->count) return 0;
    return ach_rd32(a->data + (size_t)i * 4);
}

static int ach_bit(const AchArr *a, uint32_t i) {
    if (!a->data || i >= a->count) return 0;
    return (a->data[i >> 3] >> (i & 7)) & 1;
}

static int ach_bool(const AchSave *s, int field, int world) {
    return s->has[field][world] && s->val[field][world] != 0;
}

/* The ten courses with a secret exit (world, course number). */
static int ach_secret_course(int w, int i) {
    if (w == 1) return i == 3 || i == 5 || i == 11;
    if (w == 3) return i == 31 || i == 10;
    if (w == 4) return i == 4;
    if (w == 5) return i == 3;
    if (w == 6) return i == 7;
    if (w == 7) return i == 1 || i == 4;
    return 0;
}

/* The six expert badge challenges. */
static int ach_expert_course(int w, int i) {
    if (w == 1) return i == 22;
    if (w == 3) return i == 35;
    if (w == 5) return i == 30;
    if (w == 7) return i == 43 || i == 44 || i == 45;
    return 0;
}

int hos_ach_save_read(const uint8_t *file, size_t size, uint32_t have[HOS_ACH_COUNT]) {
    AchSave s;
    uint32_t hdr;
    uint32_t seeds, coins, poles, secret, expert, special, final_final, all_medals;
    uint32_t badges, duals, standees, found, brigade, deco, band, koopalings;
    int story_first, arrive, i, w;
    uint32_t out[HOS_ACH_COUNT];

    if (!file || !have) return 0;
    if (size < 0x20) return 0;
    if (ach_rd32(file) != 0x01020304u || ach_rd32(file + 4) != 1u) return 0;
    hdr = ach_rd32(file + 8);
    if (hdr < 0x20 || (hdr & 7u) != 0 || hdr > 0x100000u || (uint64_t)hdr > (uint64_t)size) return 0;

    memset(&s, 0, sizeof s);
    s.file = file;
    s.size = size;
    for (uint32_t off = 0x20; off < hdr; off += 8) {
        uint32_t h = ach_rd32(file + off), v;
        if (h == 0) continue;
        for (size_t k = 0; k < sizeof ACH_HASHES / sizeof ACH_HASHES[0]; k++) {
            if (ACH_HASHES[k].hash == h) {
                v = ach_rd32(file + off + 4);
                s.val[ACH_HASHES[k].field][ACH_HASHES[k].world] = v;
                s.has[ACH_HASHES[k].field][ACH_HASHES[k].world] = 1;
                break;
            }
        }
    }

    seeds = coins = poles = secret = expert = special = final_final = 0;
    story_first = 0;
    for (w = 1; w <= 9; w++) {
        AchArr a_seeds, a_wonder, a_coins, a_pole, a_clear;
        if (ach_array(&s, F_SEEDS, w, 0, &a_seeds) < 0 ||
            ach_array(&s, F_WONDER, w, 0, &a_wonder) < 0 ||
            ach_array(&s, F_COINS, w, 0, &a_coins) < 0 ||
            ach_array(&s, F_POLE, w, 1, &a_pole) < 0 ||
            ach_array(&s, F_CLEAR, w, 0, &a_clear) < 0) return 0;
        for (i = 0; i <= 80; i++) {
            uint32_t cleared = ach_word(&a_clear, (uint32_t)i);
            uint32_t coin = ach_word(&a_coins, (uint32_t)i);
            if (!(w == 9 && i == 10)) { /* The Final-Final Test is not in the medal totals */
                seeds += ach_popcount32(ach_word(&a_seeds, (uint32_t)i));
                seeds += ach_word(&a_wonder, (uint32_t)i) != 0 ? 1u : 0u;
                coins += ach_popcount32(coin & 7u);
                poles += (uint32_t)ach_bit(&a_pole, (uint32_t)i);
            }
            if ((cleared & 2u) != 0 && ach_secret_course(w, i)) secret++;
            if ((cleared & 1u) != 0) {
                /* A cleared course with a 10-flower-coin field (7314467b) is a real course; the opening (1,1), badge
                   house (1,60) and storyteller (1,79) do not carry coins. The first course itself, cleared without one of
                   them, counts too. */
                if (coin != 0 || (w == 1 && i == 2)) story_first = 1;
                if (w == 9 && i >= 1 && i <= 9) special++;
                if (w == 9 && i == 10) final_final = 1;
                if (ach_expert_course(w, i)) expert++;
            }
        }
    }

    {
        AchArr medal, bell, rinrin, decoarr, march, brig, stand, badge_a, badge_b;
        if (ach_array(&s, F_MEDAL, 0, 1, &medal) < 0 ||
            ach_array(&s, F_BELL, 0, 1, &bell) < 0 ||
            ach_array(&s, F_RINRIN, 0, 1, &rinrin) < 0 ||
            ach_array(&s, F_DECO, 0, 1, &decoarr) < 0 ||
            ach_array(&s, F_MARCH, 0, 1, &march) < 0 ||
            ach_array(&s, F_BRIGADE, 0, 1, &brig) < 0 ||
            ach_array(&s, F_STANDEES, 0, 0, &stand) < 0 ||
            ach_array(&s, F_BADGE_A, 0, 1, &badge_a) < 0 ||
            ach_array(&s, F_BADGE_B, 0, 1, &badge_b) < 0) return 0;

        if (ach_bit(&medal, 1)) seeds = 224; /* IsGetMedal[1]: every seed */
        if (ach_bit(&medal, 2)) coins = 303; /* every 10-flower coin */
        if (ach_bit(&medal, 3)) poles = 88;  /* every goal pole top */
        if (ach_bit(&bell, 0)) {
            badges = 42; /* 37340dee[0]: every badge */
        } else {
            badges = 0;
            for (uint32_t id = 0; id < 64; id++) {
                if (!ach_bit(&badge_a, id) && !ach_bit(&badge_b, id)) continue;
                if (((ACH_BADGE_MEDAL_MASK >> id) & 1ull) != 0) badges++;
            }
        }
        duals = 0;
        for (uint32_t id = 0; id < 64; id++) {
            if (!ach_bit(&badge_a, id) && !ach_bit(&badge_b, id)) continue;
            if (((ACH_BADGE_UNION_MASK >> id) & 1ull) != 0) duals++;
        }
        standees = found = 0;   /* (13 characters with 12 each; a new game holds the first of every one: not collected) */
        for (i = 0; i <= 155; i++)
            if (ach_word(&stand, (uint32_t)i) != 0) standees++, found += i % 12 != 0;
        if (ach_bit(&bell, 2)) standees = 156, found = 143; /* 37340dee[2]: every standee */

        koopalings = 0;
        for (i = 1; i <= 7; i++) koopalings += (uint32_t)ach_bit(&rinrin, (uint32_t)i);
        arrive = koopalings > 0 || ach_bool(&s, F_FIRSTBOSS, 0);
        brigade = 0;
        for (i = 1; i <= 84; i++) brigade += (uint32_t)ach_bit(&brig, (uint32_t)i);
        deco = 0;
        for (i = 0; i <= 25; i++) deco += (uint32_t)ach_bit(&decoarr, (uint32_t)i);
        band = 0;
        for (i = 0; i <= 11; i++) band += (uint32_t)ach_bit(&march, (uint32_t)i);
        all_medals = 0;
        for (i = 0; i <= 3; i++) all_medals += (uint32_t)ach_bit(&medal, (uint32_t)i);
        for (i = 0; i <= 2; i++) all_medals += (uint32_t)ach_bit(&bell, (uint32_t)i);
    }

    for (i = 0; i < HOS_ACH_COUNT; i++) out[i] = HOS_ACH_SAVE_SILENT;
#define ACH_SET(id, value) do { \
        out[ACH_ID_##id] = ach_min((uint32_t)(value), ACH_TARGET[ACH_ID_##id]); \
    } while (0)
    ACH_SET(1, story_first ? 1u : 0u);                 /* story_first_course */
    ACH_SET(2, ach_bool(&s, F_MOTHER, 1) ? 1u : 0u);   /* story_world_1 */
    ACH_SET(3, ach_bool(&s, F_MOTHER, 3) ? 1u : 0u);   /* story_world_2 */
    ACH_SET(4, ach_bool(&s, F_MOTHER, 4) ? 1u : 0u);   /* story_world_3 */
    ACH_SET(5, ach_bool(&s, F_MOTHER, 5) ? 1u : 0u);   /* story_world_4 */
    ACH_SET(6, ach_bool(&s, F_MOTHER, 6) ? 1u : 0u);   /* story_world_5 */
    ACH_SET(7, ach_bool(&s, F_MOTHER, 7) ? 1u : 0u);   /* story_world_6 */
    ACH_SET(8, ach_bool(&s, F_LASTBOSS, 0) ? 1u : 0u); /* story_bowser */
    ACH_SET(9, seeds);                                 /* seeds_30 */
    ACH_SET(10, seeds);                                /* seeds_120 */
    ACH_SET(11, seeds);                                /* seeds_all */
    ACH_SET(12, coins);                                /* flower_coins_50 */
    ACH_SET(13, coins);                                /* flower_coins_all */
    ACH_SET(14, poles);                                /* poles_20 */
    ACH_SET(15, poles);                                /* poles_all */
    ACH_SET(16, secret);                               /* secret_exit */
    ACH_SET(17, secret);                               /* secret_exits_all */
    ACH_SET(18, badges);                               /* badges_8 */
    ACH_SET(19, badges);                               /* badges_all */
    ACH_SET(20, found);                                /* standees_12 */
    ACH_SET(21, standees);                             /* standees_all */
    ACH_SET(22, special);                              /* special_first */
    ACH_SET(23, special);                              /* special_all */
    ACH_SET(24, expert);                               /* expert_badges */
    ACH_SET(25, arrive ? 1u : 0u);                     /* bellabel_arrive */
    ACH_SET(26, koopalings);                           /* bellabel_koopalings */
    ACH_SET(27, brigade);                              /* brigade_10 */
    ACH_SET(28, brigade);                              /* brigade_all */
    ACH_SET(29, deco);                                 /* decor_all */
    ACH_SET(30, band);                                 /* band_all */
    ACH_SET(31, duals);                                /* dual_first */
    ACH_SET(32, duals);                                /* dual_all */
    ACH_SET(33, all_medals);                           /* all_medals */
    ACH_SET(41, final_final);                          /* final_final */
#undef ACH_SET
    memcpy(have, out, sizeof out);
    return 1;
}
