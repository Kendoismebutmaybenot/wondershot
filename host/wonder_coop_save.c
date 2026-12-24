/* (Wondershot) The saves of an online co-op session: see wonder_coop_save.h */
#include "wonder_coop_save.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <direct.h>
#include <io.h>
#include <windows.h>
#define make_dir(p) _mkdir(p)
#else
#include <dirent.h>
#include <unistd.h>
#define make_dir(p) mkdir(p, 0700)
#endif

/* A save's file: letters, digits and _ and one ending. Names come from another PC: nothing that leads out of the folder */
static int name_ok(const char *n) {
    const size_t len = strlen(n);
    if (len < 5 || len > 40 || strcmp(n + len - 4, ".sav")) return 0;
    for (size_t i = 0; i < len - 4; i++)
        if (!((n[i] >= 'a' && n[i] <= 'z') || (n[i] >= '0' && n[i] <= '9') || n[i] == '_')) return 0;
    return 1;
}
static int by_name(const void *a, const void *b) { return strcmp(a, b); }
static int list(const char *dir, char names[WCS_FILES][48]) {
    int n = 0;
#ifdef _WIN32
    char pattern[1200];
    struct _finddata_t f;
    snprintf(pattern, sizeof pattern, "%s/*.sav", dir);
    const intptr_t h = _findfirst(pattern, &f);
    if (h == -1) return 0;
    do if (n < WCS_FILES && !(f.attrib & _A_SUBDIR) && name_ok(f.name)) strcpy(names[n++], f.name); while (!_findnext(h, &f));
    _findclose(h);
#else
    DIR *d = opendir(dir);
    if (!d) return 0;
    for (struct dirent *e; (e = readdir(d));) if (n < WCS_FILES && name_ok(e->d_name)) strcpy(names[n++], e->d_name);
    closedir(d);
#endif
    qsort(names, (size_t)n, sizeof *names, by_name);
    return n;
}
int wcs_folders(const char *path) {
    char p[1200];
    if ((size_t)snprintf(p, sizeof p, "%s", path) >= sizeof p) return 0;
    for (char *s = p + 1; *s; s++)
        if (*s == '/' || *s == '\\') {
            const char was = *s;
            *s = 0, make_dir(p), *s = was;
        }
    make_dir(p);
    struct stat st;
    return !stat(p, &st) && (st.st_mode & S_IFDIR);
}
static uint8_t *slurp(const char *dir, const char *name, unsigned *size) {
    char path[1300];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    uint8_t *b = malloc(WCS_BLOB_MAX + 1);
    const size_t n = b ? fread(b, 1, WCS_BLOB_MAX + 1, f) : 0;
    const int bad = ferror(f);
    fclose(f);
    if (!b || bad || n > WCS_BLOB_MAX) { free(b); return NULL; }
    *size = (unsigned)n;
    return b;
}
/* Written beside and then put in its place: a file is the old one or the new one, never part of one */
static int put_file(const char *dir, const char *name, const uint8_t *data, unsigned size) {
    char path[1300], tmp[1310];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    snprintf(tmp, sizeof tmp, "%s.coop-new", path);
    FILE *f = fopen(tmp, "wb");
    if (!f) return 0;
    int ok = fwrite(data, 1, size, f) == size && !fflush(f);
#ifndef _WIN32
    ok = ok && !fsync(fileno(f));
#endif
    ok = !fclose(f) && ok;
#ifdef _WIN32
    ok = ok && MoveFileExA(tmp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
#else
    ok = ok && !rename(tmp, path);
#endif
    if (!ok) remove(tmp);
    return ok;
}
static void empty(const char *dir) {
    char names[WCS_FILES][48], path[1300];
    const int n = list(dir, names);
    for (int i = 0; i < n; i++) snprintf(path, sizeof path, "%s/%s", dir, names[i]), remove(path);
}

unsigned wcs_pack(const char *dir, uint8_t *out, unsigned cap) {
    char names[WCS_FILES][48];
    const int n = list(dir, names);
    unsigned at = 1;
    if (!n || !cap) return 0;
    out[0] = (uint8_t)n;
    for (int i = 0; i < n; i++) {
        unsigned size;
        uint8_t *b = slurp(dir, names[i], &size);
        if (!b || size > cap || at + 52 > cap - size) { free(b); return 0; }
        memset(out + at, 0, 48), strcpy((char *)out + at, names[i]);
        for (int k = 0; k < 4; k++) out[at + 48 + (unsigned)k] = (uint8_t)(size >> (8 * k));
        memcpy(out + at + 52, b, size), at += 52 + size;
        free(b);
    }
    return at;
}
int wcs_unpack(const char *dir, const uint8_t *blob, unsigned size) {
    unsigned at = 1;
    if (size < 1 || !blob[0] || blob[0] > WCS_FILES) return 0;
    for (int write = 0; write < 2; write++) {   /* (looked through to its end before anything is written) */
        if (write) {
            if (!wcs_folders(dir)) return 0;
            empty(dir);
        }
        at = 1;
        for (int i = 0; i < blob[0]; i++) {
            if (size - at < 52 || blob[at + 47] || !name_ok((const char *)blob + at)) return 0;
            const char *name = (const char *)blob + at;
            const uint8_t *s = blob + at + 48;
            const unsigned len = s[0] | (unsigned)s[1] << 8 | (unsigned)s[2] << 16 | (unsigned)s[3] << 24;
            if (len > size - at - 52) return 0;
            if (write && !put_file(dir, name, blob + at + 52, len)) { empty(dir); return 0; }
            at += 52 + len;
        }
        if (at != size) return 0;
    }
    return 1;
}
uint64_t wcs_sum(const char *dir) {
    uint8_t *b = malloc(WCS_BLOB_MAX);
    const unsigned n = b ? wcs_pack(dir, b, WCS_BLOB_MAX) : 0;
    uint64_t h = 14695981039346656037ULL;
    for (unsigned i = 0; i < n; i++) h = (h ^ b[i]) * 1099511628211ULL;
    free(b);
    return n ? h | 1 : 0;
}
static int copy_all(const char *from, const char *to) {
    char names[WCS_FILES][48];
    const int n = list(from, names);
    for (int i = 0; i < n; i++) {
        unsigned size;
        uint8_t *b = slurp(from, names[i], &size);
        const int ok = b && put_file(to, names[i], b, size);
        free(b);
        if (!ok) return 0;
    }
    return n > 0;
}
int wcs_give_back(const char *session, const char *own, const char *before, uint64_t *known, const char **why) {
    const uint64_t now = wcs_sum(own), next = wcs_sum(session);
    *why = "";
    if (!next) { *why = "the session has no save"; return 0; }
    if (now != *known) { *why = "this PC's save was changed by something else"; return 0; }
    if (now == next) return 1;
    if (now && !wcs_sum(before) && (!wcs_folders(before) || !copy_all(own, before) || wcs_sum(before) != now)) {
        *why = "no copy of this PC's save could be kept";
        return 0;
    }
    if (!wcs_folders(own) || !copy_all(session, own)) {
        *why = "a file could not be written";
        if (now) copy_all(before, own);
        *known = wcs_sum(own);
        return 0;
    }
    *known = wcs_sum(own);
    return *known == next;
}
