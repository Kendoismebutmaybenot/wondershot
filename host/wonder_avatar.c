/* A local portrait belongs beside the profile, not in its save or network fields.
   The guest gets only the normalized, metadata-free square JPEG; never an original image or path. */
#include "wonder_avatar.h"
#include "wonder_avatar_picker.h"
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#include <io.h>
#include <fcntl.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

/* Bound decoder working memory as well as input length and dimensions. In particular a
   PNG's compressed stream can request more inflate space than its dimensions predict. */
#define AV_DECODE_BUDGET (96u * 1024u * 1024u)
typedef union {
    size_t bytes;
    max_align_t alignment;
} AvatarAllocation;
static _Thread_local size_t decoding_bytes;
static void *av_resize(void *ptr, size_t bytes) {
    AvatarAllocation *old = ptr ? (AvatarAllocation *)ptr - 1 : NULL;
    size_t previous = old ? old->bytes : 0;
    if (!bytes) {
        decoding_bytes -= previous;
        free(old);
        return NULL;
    }
    if (bytes > AV_DECODE_BUDGET - (decoding_bytes - previous))
        return NULL;
    AvatarAllocation *next = (AvatarAllocation *)realloc(old, sizeof *next + bytes);
    if (!next)
        return NULL;
    decoding_bytes = decoding_bytes - previous + bytes;
    next->bytes = bytes;
    return next + 1;
}
#define STBI_MALLOC(size) av_resize(NULL, (size))
#define STBI_REALLOC(ptr, size) av_resize((ptr), (size))
#define STBI_FREE(ptr) ((void)av_resize((ptr), 0))
#define STB_IMAGE_STATIC
#define STBI_NO_STDIO
#define STBI_NO_HDR
#define STBI_NO_LINEAR
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_MAX_DIMENSIONS 4096
#define STB_IMAGE_IMPLEMENTATION
#include "../third_party/stb-portrait/stb_image.h"
#define STB_IMAGE_WRITE_STATIC
#define STBI_WRITE_NO_STDIO
#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "../third_party/stb-portrait/stb_image_write.h"

#define AV_FILE_LIMIT (8u * 1024u * 1024u)
#define AV_PIXELS_LIMIT (8u * 1024u * 1024u)
#define AV_PATH_CAP 4096
#ifdef _WIN32
static int wide(const char *s, wchar_t *w) {
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s, -1, w, AV_PATH_CAP) > 0;
}
#endif
static const char *dir(void) {
    const char *p = getenv("WONDER_PROFILE_DIR");
    return p && *p ? p : "user/online";
}
static int portrait_path(char *p) {
    int n = snprintf(p, AV_PATH_CAP, "%s/portrait.jpg", dir());
    return n > 0 && n < AV_PATH_CAP;
}
/* Read the exact bytes from one handle. Reject empty/oversize files and devices/FIFOs. */
static int read_file(const char *path, size_t cap, unsigned char **out) {
    *out = NULL;
#ifdef _WIN32
    wchar_t wp[AV_PATH_CAP];
    if (!wide(path, wp))
        return 0;
    HANDLE h = CreateFileW(wp, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    LARGE_INTEGER size;
    if (GetFileType(h) != FILE_TYPE_DISK || !GetFileSizeEx(h, &size) || size.QuadPart < 1 ||
        (uint64_t)size.QuadPart > cap) {
        CloseHandle(h);
        return 0;
    }
    int n = (int)size.QuadPart;
    unsigned char *b = malloc((size_t)n);
    DWORD got = 0;
    int ok = b && ReadFile(h, b, n, &got, NULL) && got == (DWORD)n;
    CloseHandle(h);
#else
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return 0;
    struct stat st;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size < 1 || (uint64_t)st.st_size > cap) {
        close(fd);
        return 0;
    }
    int n = (int)st.st_size;
    unsigned char *b = malloc((size_t)n);
    int got = 0;
    while (b && got < n) {
        ssize_t r = read(fd, b + got, (size_t)(n - got));
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            break;
        got += (int)r;
    }
    int ok = b && got == n;
    close(fd);
#endif
    if (!ok) {
        free(b);
        return 0;
    }
    *out = b;
    return n;
}
static int decode(const unsigned char *b, int n, int saved, WonderPortrait *out) {
    int w, h, ch;
    if (!stbi_info_from_memory(b, n, &w, &h, &ch) || w < 1 || h < 1 || w > 4096 || h > 4096 ||
        (uint64_t)w * h > AV_PIXELS_LIMIT)
        return 0;
    if (saved && (w != WONDER_AVATAR_SIDE || h != WONDER_AVATAR_SIDE || n < 4 || b[0] != 0xff || b[1] != 0xd8 ||
                  b[n - 2] != 0xff || b[n - 1] != 0xd9))
        return 0;
    unsigned char *data = stbi_load_from_memory(b, n, &w, &h, &ch, 4);
    if (!data)
        return 0;
    unsigned char *rgb = malloc((size_t)w * h * 3);
    if (!rgb) {
        stbi_image_free(data);
        return 0;
    }
    /* Flatten alpha onto a neutral dark background before sampling, not arbitrary transparent RGB. */
    for (int i = 0; i < w * h; i++) {
        const int alpha = data[i * 4 + 3];
        for (int c = 0; c < 3; c++)
            rgb[i * 3 + c] = (unsigned char)((data[i * 4 + c] * alpha + 32 * (255 - alpha) + 127) / 255);
    }
    stbi_image_free(data);
    out->rgb = rgb;
    out->width = w;
    out->height = h;
    return 1;
}
int wonder_avatar_import(const char *source, WonderPortrait *out) {
    if (!source || !out)
        return 0;
    *out = (WonderPortrait){0};
    unsigned char *b;
    int n = read_file(source, AV_FILE_LIMIT, &b);
    int ok = n && decode(b, n, 0, out);
    free(b);
    return ok;
}
/* Coordinates are in 1/256 source pixels, so a drag or a zoom is smooth even
   on a tiny icon, and the square stays strictly inside the image. */
#define CROP_UNIT 256
static int valid_picture(const WonderPortrait *s) {
    return s && s->rgb && s->width > 0 && s->height > 0 && s->width <= 4096 && s->height <= 4096 &&
           (uint64_t)s->width * s->height <= AV_PIXELS_LIMIT;
}
static int crop_side(const WonderPortrait *s, unsigned zoom) {
    const int short_edge = s->width < s->height ? s->width : s->height;
    if (zoom < WONDER_PICTURE_ZOOM_MIN)
        zoom = WONDER_PICTURE_ZOOM_MIN;
    if (zoom > WONDER_PICTURE_ZOOM_MAX)
        zoom = WONDER_PICTURE_ZOOM_MAX;
    return short_edge * CROP_UNIT * WONDER_PICTURE_ZOOM_MIN / (int)zoom;
}
int wonder_avatar_crop_span(const WonderPortrait *s, unsigned zoom, int vertical) {
    return valid_picture(s) ? (vertical ? s->height : s->width) * CROP_UNIT - crop_side(s, zoom) : 0;
}
unsigned wonder_avatar_crop_drag(const WonderPortrait *s, unsigned zoom, int vertical) {
    const int span = wonder_avatar_crop_span(s, zoom, vertical);
    if (!span)
        return 0;
    const uint64_t raw = (uint64_t)(2 * WONDER_PICTURE_PAN_MAX) * crop_side(s, zoom) / span;
    return raw > 1000000 ? 1000000 : raw ? (unsigned)raw : 1;
}
static int crop_origin(int travel, int pan) {
    if (pan < -WONDER_PICTURE_PAN_MAX)
        pan = -WONDER_PICTURE_PAN_MAX;
    if (pan > WONDER_PICTURE_PAN_MAX)
        pan = WONDER_PICTURE_PAN_MAX;
    return (int)((int64_t)travel * (pan + WONDER_PICTURE_PAN_MAX) / (2 * WONDER_PICTURE_PAN_MAX));
}
static int min_int(int a, int b) { return a < b ? a : b; }
static int max_int(int a, int b) { return a > b ? a : b; }
/* Exact box filter for downsampling. Each output pixel covers the same area;
   movement in preview does not resample already-decoded/scaled output. */
static void crop_area(const WonderPortrait *s, unsigned char *out, int side, int left, int top) {
    enum { edge = WONDER_AVATAR_SIDE, pixel = CROP_UNIT * edge };
    const uint64_t den = (uint64_t)side * side;
    for (int y = 0; y < edge; ++y) {
        const int y0 = top * edge + y * side, y1 = y0 + side;
        for (int x = 0; x < edge; ++x) {
            const int x0 = left * edge + x * side, x1 = x0 + side;
            uint64_t sums[3] = {0};
            for (int sy = y0 / pixel; sy <= (y1 - 1) / pixel; ++sy) {
                const int wy = min_int(y1, (sy + 1) * pixel) - max_int(y0, sy * pixel);
                for (int sx = x0 / pixel; sx <= (x1 - 1) / pixel; ++sx) {
                    const int wx = min_int(x1, (sx + 1) * pixel) - max_int(x0, sx * pixel);
                    const unsigned char *p = s->rgb + 3 * (sy * s->width + sx);
                    for (int c = 0; c < 3; ++c)
                        sums[c] += (uint64_t)(unsigned)wx * (unsigned)wy * p[c];
                }
            }
            for (int c = 0; c < 3; ++c)
                out[3 * (y * edge + x) + c] = (unsigned char)((sums[c] + den / 2) / den);
        }
    }
}
/* Center samples with bilinear interpolation when enlarged. Do not filter
   in pixels outside the frame, so strong borders don't tint a selected crop. */
static void crop_linear(const WonderPortrait *s, unsigned char *out, int side, int left, int top) {
    enum { edge = WONDER_AVATAR_SIDE };
    const int x_first = left / CROP_UNIT, x_last = (left + side - 1) / CROP_UNIT;
    const int y_first = top / CROP_UNIT, y_last = (top + side - 1) / CROP_UNIT;
    for (int y = 0; y < edge; ++y) {
        const int y_fixed = max_int(
            y_first * CROP_UNIT, min_int(y_last * CROP_UNIT, top + ((2 * y + 1) * side) / (2 * edge) - CROP_UNIT / 2));
        const int y0 = y_fixed / CROP_UNIT, y1 = min_int(y0 + 1, y_last), fy = y_fixed % CROP_UNIT;
        for (int x = 0; x < edge; ++x) {
            const int x_fixed =
                max_int(x_first * CROP_UNIT,
                        min_int(x_last * CROP_UNIT, left + ((2 * x + 1) * side) / (2 * edge) - CROP_UNIT / 2));
            const int x0 = x_fixed / CROP_UNIT, x1 = min_int(x0 + 1, x_last), fx = x_fixed % CROP_UNIT;
            for (int c = 0; c < 3; ++c) {
                const int a =
                    s->rgb[3 * (y0 * s->width + x0) + c] * (CROP_UNIT - fx) + s->rgb[3 * (y0 * s->width + x1) + c] * fx;
                const int b =
                    s->rgb[3 * (y1 * s->width + x0) + c] * (CROP_UNIT - fx) + s->rgb[3 * (y1 * s->width + x1) + c] * fx;
                const int sum = a * (CROP_UNIT - fy) + b * fy;
                out[3 * (y * edge + x) + c] =
                    (unsigned char)((sum + CROP_UNIT * CROP_UNIT / 2) / (CROP_UNIT * CROP_UNIT));
            }
        }
    }
}
int wonder_avatar_crop_adjust(const WonderPortrait *s, unsigned char *out, unsigned zoom, int x, int y) {
    if (!valid_picture(s) || !out)
        return 0;
    const int side = crop_side(s, zoom);
    const int left = crop_origin(s->width * CROP_UNIT - side, x);
    const int top = crop_origin(s->height * CROP_UNIT - side, y);
    if (side >= WONDER_AVATAR_SIDE * CROP_UNIT)
        crop_area(s, out, side, left, top);
    else
        crop_linear(s, out, side, left, top);
    return 1;
}
int wonder_avatar_crop(const WonderPortrait *s, unsigned char *out) {
    return wonder_avatar_crop_adjust(s, out, WONDER_PICTURE_ZOOM_MIN, 0, 0);
}
typedef struct {
    unsigned char *b;
    size_t n;
    int failed;
} Encoded;
static void append(void *user, void *p, int n) {
    Encoded *e = user;
    if (e->failed || n < 0 || (size_t)n > WONDER_AVATAR_LIMIT - e->n) {
        e->failed = 1;
        return;
    }
    memcpy(e->b + e->n, p, (size_t)n);
    e->n += (size_t)n;
}
static int mkdir_private(const char *name) {
#ifdef _WIN32
    wchar_t wp[AV_PATH_CAP];
    return wide(name, wp) && (!_wmkdir(wp) || errno == EEXIST);
#else
    return !mkdir(name, 0700) || errno == EEXIST;
#endif
}
static int replace_file(const char *dest, const unsigned char *data, size_t len) {
    /* The profile already exists normally. If running offline or a fresh import,
       create only the known standard directory or the selected profile directory. */
    if (!strcmp(dir(), "user/online") && !mkdir_private("user"))
        return 0;
    if (!mkdir_private(dir()))
        return 0;
#ifdef _WIN32
    wchar_t path[AV_PATH_CAP], temp[AV_PATH_CAP];
    if (!wide(dest, path))
        return 0;
    if (swprintf(temp, AV_PATH_CAP, L"%ls.tmp-%lu-%lu", path, GetCurrentProcessId(), GetCurrentThreadId()) < 0)
        return 0;
    HANDLE h = CreateFileW(temp, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    DWORD wrote = 0;
    int ok = WriteFile(h, data, (DWORD)len, &wrote, NULL) && wrote == len && FlushFileBuffers(h);
    if (!CloseHandle(h))
        ok = 0;
    if (ok)
        ok = MoveFileExW(temp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) != 0;
    if (!ok)
        DeleteFileW(temp);
#else
    char temp[AV_PATH_CAP];
    if (snprintf(temp, sizeof temp, "%s.tmp-XXXXXX", dest) >= (int)sizeof temp)
        return 0;
    int fd = mkstemp(temp);
    if (fd < 0)
        return 0;
    size_t pos = 0;
    while (pos < len) {
        ssize_t n = write(fd, data + pos, len - pos);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        pos += (size_t)n;
    }
    int ok = pos == len && !fsync(fd);
    if (close(fd))
        ok = 0;
    if (ok)
        ok = rename(temp, dest) == 0;
    if (!ok)
        unlink(temp);
#endif
    return ok;
}
int wonder_avatar_save(const unsigned char *square) {
    char path[AV_PATH_CAP];
    if (!square || !portrait_path(path))
        return 0;
    Encoded e = {malloc(WONDER_AVATAR_LIMIT), 0, 0};
    if (!e.b)
        return 0;
    int ok =
        stbi_write_jpg_to_func(append, &e, WONDER_AVATAR_SIDE, WONDER_AVATAR_SIDE, 3, square, 88) && e.n && !e.failed;
    if (ok)
        ok = replace_file(path, e.b, e.n);
    free(e.b);
    return ok;
}
int wonder_avatar_reset(void) {
    char path[AV_PATH_CAP];
    if (!portrait_path(path))
        return 0;
#ifdef _WIN32
    wchar_t wp[AV_PATH_CAP];
    if (!wide(path, wp))
        return 0;
    if (DeleteFileW(wp))
        return 1;
    DWORD err = GetLastError();
    return err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND;
#else
    return !unlink(path) || errno == ENOENT;
#endif
}
static size_t stored(unsigned char *dst, size_t cap, unsigned char *rgb) {
    char path[AV_PATH_CAP];
    if (!portrait_path(path))
        return 0;
    unsigned char *b;
    int n = read_file(path, WONDER_AVATAR_LIMIT, &b);
    if (!n)
        return 0;
    WonderPortrait s = {0};
    int ok = (size_t)n <= cap && decode(b, n, 1, &s);
    if (ok && dst)
        memcpy(dst, b, (size_t)n);
    if (ok && rgb)
        memcpy(rgb, s.rgb, 3 * WONDER_AVATAR_SIDE * WONDER_AVATAR_SIDE);
    free(b);
    free(s.rgb);
    return ok ? (size_t)n : 0;
}
size_t wonder_avatar_read(unsigned char *dst, size_t cap) { return stored(dst, cap, NULL); }
int wonder_avatar_view(unsigned char *rgb) { return stored(NULL, WONDER_AVATAR_LIMIT, rgb) != 0; }
