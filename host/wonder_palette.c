/* Make a private virtual RomFS copy of the Wonder transformations' files with the chosen character colours. */
#include "wonder_palette.h"
#include "wonder_material_colours.h"
#include "../gpu/vk/vk_api.h"   /* (HOS_OPT_WONDER_LOOK_COLOUR) */
#include <zstd.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

int rx_option(int id, int otherwise);

enum { WONDER_LOOKS = HOS_OPT_WONDER_LOOK_COLOUR_END - HOS_OPT_WONDER_LOOK_COLOUR };
/* (outfit_colour.h, yoshi_colour.h) */
const uint32_t wonder_look_own[WONDER_LOOKS] = {0xcf1414, 0x2c971a, 0xff80b0, 0xffbe2c, 0x6cd6cc, 0x020a96, 0xc4be22,
                                                0x32ad00, 0xd24934, 0xcdba05, 0x3499d0,
                                                0x1044a2, 0x30365c, 0xda4a7a, 0xf26a30, 0xc8e8e8};

static float wonder_linear(unsigned v) {
    const float c = (float)v / 255.0f;
    return c <= 0.04045f ? c / 12.92f : powf((c + 0.055f) / 1.055f, 2.4f);
}
/* The brightest of three; their sum too */
static float wonder_top(const float v[3], float *sum) {
    *sum = v[0] + v[1] + v[2];
    return fmaxf(v[0], fmaxf(v[1], v[2]));
}

void wonder_material_tint(const float own[3], uint32_t from, uint32_t to, float out[3]) {
    float was[3], sum, own_sum, out_sum;
    for (int k = 0; k < 3; k++) {
        was[k] = wonder_linear(from >> (16 - 8 * k) & 255u);
        out[k] = wonder_linear(to >> (16 - 8 * k) & 255u);
    }
    const float hi = wonder_top(own, &own_sum), top = wonder_top(out, &out_sum);
    float scale = hi / wonder_top(was, &sum);
    scale = fminf(scale, fmaxf(1.0f, hi) / fmaxf(top, 1e-6f));
    scale = fminf(scale, fmaxf(3.0f, 1.5f * own_sum) / fmaxf(out_sum, 1e-6f));
    for (int k = 0; k < 3; k++) out[k] *= scale;
}

static const WonderMaterialFile *wonder_material_find(const char *guest) {
    const char *at = guest ? strstr(guest, ":/") : NULL;
    if (!at) return NULL;
    for (size_t i = 0; i < sizeof wonder_material_files / sizeof *wonder_material_files; i++)
        if (!strcmp(at + 2, wonder_material_files[i].name)) return &wonder_material_files[i];
    return NULL;
}
int hos_wonder_material_file(const char *guest) { return wonder_material_find(guest) != NULL; }

int wonder_effect_role(const char *effect, uint32_t at) {
    static const char folder[] = "Effect/";
    const size_t n = strlen(effect);
    if (n < 16) return -1;
    for (size_t i = 0; i < sizeof wonder_material_files / sizeof *wonder_material_files; i++) {
        const WonderMaterialFile *f = &wonder_material_files[i];
        if (strncmp(f->name, folder, sizeof folder - 1)) continue;
        const char *name = f->name + sizeof folder - 1;
        if (strncmp(name, effect, n) || (name[n] != '.' && n < 31)) continue;
        for (unsigned k = f->first; k < (unsigned)f->first + f->count; k++)
            if (wonder_material_colours[k].at[0] == at) return wonder_material_colours[k].who;
        return -1;
    }
    return -1;
}

/* The colours of one unpacked file. How many changed */
unsigned wonder_material_apply(const WonderMaterialFile *file, uint8_t *data, size_t n, const int *chosen) {
    if (n != file->size) return 0;
    uint64_t h = UINT64_C(14695981039346656037), word;
    for (size_t i = 0; i + 8 <= n; i += 8) memcpy(&word, data + i, 8), h = (h ^ word) * UINT64_C(1099511628211);
    if (h != file->hash) return 0;
    float (*own)[3] = malloc(file->count * sizeof *own);   /* (all read first: two colours can share one value) */
    if (!own) return 0;
    const WonderMaterialColour *m = &wonder_material_colours[file->first];
    for (unsigned i = 0; i < file->count; i++)
        for (int k = 0; k < 3; k++) memcpy(&own[i][k], data + m[i].at[k], sizeof(float));
    unsigned changed = 0;
    for (unsigned i = 0; i < file->count; i++) {
        if (chosen[m[i].who] < 0) continue;
        float set[3];
        wonder_material_tint(own[i], wonder_look_own[m[i].who], (uint32_t)chosen[m[i].who], set);
        for (int k = 0; k < 3; k++) memcpy(data + m[i].at[k], &set[k], sizeof(float));
        changed++;
    }
    free(own);
    return changed;
}

/* A colour changed in the menu shows the next time the game loads the file */
uint8_t *hos_wonder_material_frame(const char *guest, const void *compressed, size_t n, size_t *result_size) {
    const WonderMaterialFile *file = wonder_material_find(guest);
    if (!file) return NULL;
    int chosen[WONDER_LOOKS], any = 0;
    for (int who = 0; who < WONDER_LOOKS; who++) chosen[who] = rx_option(HOS_OPT_WONDER_LOOK_COLOUR + who, -1);
    for (unsigned i = file->first; i < (unsigned)file->first + file->count; i++) any |= chosen[wonder_material_colours[i].who] >= 0;
    if (!any || ZSTD_getFrameContentSize(compressed, n) != file->size) return NULL;
    uint8_t *raw = malloc(file->size), *replacement = NULL;
    if (!raw) return NULL;
    const size_t size = ZSTD_decompress(raw, file->size, compressed, n);
    if (!ZSTD_isError(size) && wonder_material_apply(file, raw, size, chosen)) {
        const size_t cap = ZSTD_compressBound(size);
        replacement = malloc(cap);
        if (replacement) {
            const size_t packed = ZSTD_compress(replacement, cap, raw, size, 3);
            if (ZSTD_isError(packed)) { free(replacement); replacement = NULL; }
            else *result_size = packed;
        }
    }
    free(raw);
    return replacement;
}
