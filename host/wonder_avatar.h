/* Local account portraits. No online-service or transport dependency. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#define WONDER_AVATAR_SIDE 256
#define WONDER_AVATAR_LIMIT (128u * 1024u)
typedef struct {
    unsigned char *rgb;
    int width, height;
} WonderPortrait;
int wonder_avatar_import(const char *source, WonderPortrait *out);
int wonder_avatar_crop(const WonderPortrait *source, unsigned char *square);
/* Axes are normalized over the available travel for the given zoom. Both
   center-preserving zoom and sampling use the same integer crop geometry. */
int wonder_avatar_crop_adjust(const WonderPortrait *source, unsigned char *square, unsigned zoom, int x, int y);
int wonder_avatar_crop_span(const WonderPortrait *source, unsigned zoom, int vertical);
unsigned wonder_avatar_crop_drag(const WonderPortrait *source, unsigned zoom, int vertical);
int wonder_avatar_save(const unsigned char *square);
int wonder_avatar_reset(void);
/* On success returns the entire validated JPEG length; otherwise zero and leaves dst untouched. */
size_t wonder_avatar_read(unsigned char *dst, size_t cap);
int wonder_avatar_view(unsigned char *rgb);
#ifdef _WIN32
__declspec(dllexport)
#else
__attribute__((visibility("default")))
#endif
int wonder_profile_picture_ui(int op, void *out, unsigned size);
