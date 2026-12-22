/* The Wonder transformations in the chosen character colours: what of them is no texture (host/wonder_palette.c). */
#pragma once
#include <stddef.h>
#include <stdint.h>

#define WONDER_MATERIAL_INPUT_LIMIT (8u * 1024u * 1024u)   /* (a compressed file's size; the largest is a ghost's model) */
/* A transformation's model, material animation or effect file (wonder_material_colours.h): whether `guest` is one, and it in the
   colours chosen now (a new zstd frame to free; NULL when nothing was chosen, or the file is not the supported game's) */
int hos_wonder_material_file(const char *guest);
uint8_t *hos_wonder_material_frame(const char *guest, const void *compressed, size_t n, size_t *result_size);
/* `own`, a value (linear RGB) that shows a character's colour `from` (0xRRGGBB, sRGB), as it would be with the colour `to`:
   as bright beside it. Not so bright that a white glares where the game has a red */
void wonder_material_tint(const float own[3], uint32_t from, uint32_t to, float out[3]);
/* Which of a character's colours (HOS_OPT_WONDER_LOOK_COLOUR's order) a transformation's effect file has at the place `at`, -1
   none. `effect` is the name in the file's own header, of which it keeps 32 letters */
int wonder_effect_role(const char *effect, uint32_t at);
/* The main colour each look replaces, by HOS_OPT_WONDER_LOOK_COLOUR's order */
extern const uint32_t wonder_look_own[];
