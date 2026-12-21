/* Local folder browsing; a directory is read only when the player opens it.
   We never crawl children, upload files, read images before confirmation of
   a selection, or write anywhere except the existing portrait store. */
#include "wonder_avatar_picker.h"
#include "wonder_avatar.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <shlobj.h>
#else
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <fcntl.h>
#include <unistd.h>
#endif

#define PATH_BYTES 4096
#define MAX_ENTRIES 4096
#define MAX_SCANNED 16384
#define RGB_BYTES (WONDER_PICTURE_SIDE * WONDER_PICTURE_SIDE * 3)

typedef struct {
    WonderPictureItem *entries;
    uint32_t count, used, page, truncated;
    char path[PATH_BYTES]; /* empty is the locations view */
} Snapshot;
static Snapshot browse;
static unsigned char pending[RGB_BYTES];
static int pending_valid;
static WonderPortrait preview_source;
static unsigned preview_zoom;
static int preview_x, preview_y;
static void discard_preview(void) {
    free(preview_source.rgb);
    preview_source = (WonderPortrait){0};
    pending_valid = 0;
    preview_zoom = WONDER_PICTURE_ZOOM_MIN;
    preview_x = preview_y = 0;
}

static char location_paths[32][PATH_BYTES];

static int is_sep(char c) {
#ifdef _WIN32
    return c == '/' || c == '\\';
#else
    return c == '/';
#endif
}
static int copy(char *into, size_t cap, const char *path) {
    const size_t n = path ? strlen(path) : 0;
    if (!n || n >= cap)
        return 0;
    memcpy(into, path, n + 1);
    return 1;
}
static int joined(char out[PATH_BYTES], const char *base, const char *name) {
    const size_t n = strlen(base), m = strlen(name);
    const int slash = n && !is_sep(base[n - 1]);
    if (!n || !m || n + slash + m >= PATH_BYTES)
        return 0;
    memcpy(out, base, n);
    if (slash)
        out[n] = '/';
    memcpy(out + n + slash, name, m + 1);
    return 1;
}
static unsigned lower(unsigned char c) { return c >= 'A' && c <= 'Z' ? c + ('a' - 'A') : c; }
static int ascii_nocase(const char *a, const char *b) {
    while (*a && lower((unsigned char)*a) == lower((unsigned char)*b)) {
        ++a;
        ++b;
    }
    return (int)lower((unsigned char)*a) - (int)lower((unsigned char)*b);
}
static int image_name(const char *name) {
    const char *s = strrchr(name, '.');
    return s && (!ascii_nocase(s, ".png") || !ascii_nocase(s, ".jpg") || !ascii_nocase(s, ".jpeg"));
}
static int by_name(const void *a, const void *b) {
    const WonderPictureItem *x = a, *y = b;
    if (x->kind != y->kind)
        return x->kind > y->kind ? -1 : 1; /* directories before files */
    const int d = ascii_nocase(x->name, y->name);
    return d ? d : strcmp(x->name, y->name);
}
/* Validate before display, including control bytes/newlines in unusual local filenames. */
static int utf8_name(const char *name) {
    for (const unsigned char *p = (const unsigned char *)name; *p;) {
        const unsigned char c = *p++;
        if (c < 0x20 || c == 0x7f)
            return 0;
        if (c < 0x80)
            continue;
        const int more = c >= 0xc2 && c <= 0xdf ? 1 : c >= 0xe0 && c <= 0xef ? 2 : c >= 0xf0 && c <= 0xf4 ? 3 : 0;
        if (!more || *p < 0x80 || *p > 0xbf || (c == 0xe0 && *p < 0xa0) || (c == 0xed && *p > 0x9f) ||
            (c == 0xf0 && *p < 0x90) || (c == 0xf4 && *p > 0x8f))
            return 0;
        for (int i = 0; i < more; ++i)
            if (*p < 0x80 || *p++ > 0xbf)
                return 0;
    }
    return 1;
}
static int add(Snapshot *s, const char *name, unsigned kind) {
    if (!utf8_name(name) || !*name || *name == '.')
        return 1;
    if (s->count == MAX_ENTRIES) {
        s->truncated = 1;
        return 0;
    }
    if (s->count == s->used) {
        const uint32_t next = s->used ? s->used * 2 : 32;
        WonderPictureItem *grown = realloc(s->entries, next * sizeof *grown);
        if (!grown) {
            s->truncated = 1;
            return 0;
        }
        s->entries = grown;
        s->used = next;
    }
    WonderPictureItem *e = &s->entries[s->count];
    memset(e, 0, sizeof *e);
    if (copy(e->name, sizeof e->name, name)) {
        e->kind = kind;
        ++s->count;
    }
    return 1;
}
#ifdef _WIN32
static int wpath(const char *name, wchar_t out[PATH_BYTES]) {
    return MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, name, -1, out, PATH_BYTES) > 0;
}
static int utf8(const wchar_t *wide, char *out, unsigned cap) {
    return WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide, -1, out, cap, NULL, NULL) > 0;
}
static int local_drive(const char *path) {
    if (!path[0] || path[1] != ':' || !is_sep(path[2]))
        return 0;
    wchar_t root[] = {(wchar_t)path[0], L':', L'\\', 0};
    const UINT type = GetDriveTypeW(root);
    return type == DRIVE_FIXED || type == DRIVE_REMOVABLE || type == DRIVE_RAMDISK;
}
static int directory(const char *path) {
    wchar_t wide[PATH_BYTES];
    if (!local_drive(path) || !wpath(path, wide))
        return 0;
    const DWORD attrs = GetFileAttributesW(wide);
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY);
}
static int scan(Snapshot *s) {
    char pattern[PATH_BYTES];
    wchar_t wide[PATH_BYTES];
    if (!directory(s->path) || !joined(pattern, s->path, "*") || !wpath(pattern, wide))
        return 0;
    WIN32_FIND_DATAW f;
    HANDLE iter = FindFirstFileW(wide, &f);
    if (iter == INVALID_HANDLE_VALUE)
        return GetLastError() == ERROR_FILE_NOT_FOUND; /* empty */
    unsigned scanned = 0;
    int stopped = 0;
    do {
        if (++scanned > MAX_SCANNED) {
            stopped = s->truncated = 1;
            break;
        }
        if (f.dwFileAttributes & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))
            continue;
        if ((f.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
            (f.dwReserved0 == IO_REPARSE_TAG_MOUNT_POINT || f.dwReserved0 == IO_REPARSE_TAG_SYMLINK))
            continue;
        char name[WONDER_PICTURE_LABEL_BYTES];
        if (!utf8(f.cFileName, name, sizeof name))
            continue;
        const int folder = (f.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
        if ((folder || image_name(name)) && !add(s, name, folder ? WONDER_PICTURE_FOLDER : WONDER_PICTURE_FILE)) {
            stopped = 1;
            break;
        }
    } while (FindNextFileW(iter, &f));
    const int ok = stopped || GetLastError() == ERROR_NO_MORE_FILES;
    FindClose(iter);
    return ok;
}
static int named_path(unsigned i, char out[PATH_BYTES]) {
    /* Pictures, Downloads and Profile. Do not ask Explorer to create missing folders. */
    static const GUID ids[] = {
        {0x33E28130, 0x4E1E, 0x4676, {0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB}},
        {0x374DE290, 0x123F, 0x4565, {0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B}},
        {0x5E6C858F, 0x0E22, 0x4760, {0x9A, 0xFE, 0xEA, 0x33, 0x17, 0xB6, 0x71, 0x73}},
    };
    wchar_t *path = NULL;
    const HRESULT hr = SHGetKnownFolderPath(&ids[i], KF_FLAG_DONT_VERIFY, NULL, &path);
    const int ok = SUCCEEDED(hr) && path && utf8(path, out, PATH_BYTES);
    CoTaskMemFree(path);
    if (ok)
        return 1;
    wchar_t home[PATH_BYTES];
    const DWORD n = GetEnvironmentVariableW(L"USERPROFILE", home, PATH_BYTES);
    char h[PATH_BYTES];
    if (!n || n >= PATH_BYTES || !utf8(home, h, sizeof h))
        return 0;
    return i == 2 ? copy(out, PATH_BYTES, h) : joined(out, h, i == 0 ? "Pictures" : "Downloads");
}
#else
static int directory(const char *path) {
    struct stat st;
    return path && path[0] == '/' && !stat(path, &st) && S_ISDIR(st.st_mode);
}
static int scan(Snapshot *s) {
    DIR *d = opendir(s->path);
    if (!d)
        return 0;
    unsigned scanned = 0;
    int ok = 1;
    for (;;) {
        errno = 0;
        struct dirent *e = readdir(d);
        if (!e) {
            ok = errno == 0;
            break;
        }
        if (++scanned > MAX_SCANNED) {
            s->truncated = 1;
            break;
        }
        if (e->d_name[0] == '.')
            continue;
        int folder = e->d_type == DT_DIR, file = e->d_type == DT_REG;
        if (e->d_type == DT_UNKNOWN) {
            struct stat st;
            if (fstatat(dirfd(d), e->d_name, &st, AT_SYMLINK_NOFOLLOW))
                continue;
            folder = S_ISDIR(st.st_mode);
            file = S_ISREG(st.st_mode);
        }
        if ((folder || (file && image_name(e->d_name))) &&
            !add(s, e->d_name, folder ? WONDER_PICTURE_FOLDER : WONDER_PICTURE_FILE))
            break;
    }
    closedir(d);
    return ok;
}
static int named_path(unsigned i, char out[PATH_BYTES]) {
    const char *home = getenv("HOME");
    if (!home || *home != '/')
        return 0;
    if (i == 2)
        return copy(out, PATH_BYTES, home);
    const char *config = getenv("XDG_CONFIG_HOME");
    char path[PATH_BYTES];
    if ((config && *config == '/' && joined(path, config, "user-dirs.dirs")) ||
        (joined(path, home, ".config/user-dirs.dirs"))) {
        const int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        struct stat st;
        FILE *f = fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size >= 0 && st.st_size <= 64 * PATH_BYTES
                      ? fdopen(fd, "r")
                      : NULL;
        if (!f && fd >= 0)
            close(fd);
        if (f) {
            char line[PATH_BYTES];
            const char *tag = i == 0 ? "XDG_PICTURES_DIR=" : "XDG_DOWNLOAD_DIR=";
            const size_t tag_n = strlen(tag);
            unsigned lines = 0;
            while (lines++ < 64 && fgets(line, sizeof line, f)) {
                if (strncmp(line, tag, tag_n) || line[tag_n] != '"')
                    continue;
                char *val = line + tag_n + 1;
                char *end = strchr(val, '"');
                if (!end)
                    continue;
                *end = 0;
                int good = 0;
                if (!strncmp(val, "$HOME/", 6))
                    good = joined(out, home, val + 6);
                else if (!strncmp(val, "${HOME}/", 8))
                    good = joined(out, home, val + 8);
                else if (*val == '/')
                    good = copy(out, PATH_BYTES, val);
                /* No environment expansion, shell escapes or subprocess. */
                if (good && directory(out)) {
                    fclose(f);
                    return 1;
                }
            }
            fclose(f);
        }
    }
    return joined(out, home, i == 0 ? "Pictures" : "Downloads");
}
#endif
static int location(unsigned i, char out[PATH_BYTES]) {
#ifdef WONDER_AVATAR_PICKER_TEST_LOCATIONS
    static const char *vars[] = {"WONDER_AVATAR_TEST_PICTURES", "WONDER_AVATAR_TEST_DOWNLOADS",
                                 "WONDER_AVATAR_TEST_HOME"};
    const char *mock = getenv(vars[i]);
    if (mock)
        return copy(out, PATH_BYTES, mock) && directory(out);
#endif
    return named_path(i, out) && directory(out);
}
static void commit_snapshot(Snapshot *s) {
    free(browse.entries);
    browse = *s;
    discard_preview();
}
static int open_folder(const char *path) {
    Snapshot s = {0};
    if (!copy(s.path, sizeof s.path, path) || !scan(&s)) {
        free(s.entries);
        return 0;
    }
    if (s.count)
        qsort(s.entries, s.count, sizeof *s.entries, by_name);
    commit_snapshot(&s);
    return 1;
}
static void add_location(Snapshot *s, const char *label, const char *path, unsigned special) {
    const uint32_t before = s->count;
    if (before < sizeof location_paths / sizeof *location_paths && add(s, label, WONDER_PICTURE_LOCATION) &&
        s->count > before) {
        s->entries[before].special = special;
        copy(location_paths[before], sizeof *location_paths, path);
    }
}
static int open_locations(void) {
    Snapshot s = {0};
    char path[PATH_BYTES];
    static const char *labels[] = {"Pictures", "Downloads", "Home"};
    for (unsigned i = 0; i < 3; ++i)
        if (location(i, path))
            add_location(&s, labels[i], path, WONDER_PICTURE_PICTURES + i);
#ifdef _WIN32
    DWORD drives = GetLogicalDrives();
    for (unsigned i = 0; i < 26; ++i)
        if ((drives & (1u << i)) != 0) {
            char root[] = {(char)('A' + i), ':', '\\', 0};
            if (local_drive(root))
                add_location(&s, root, root, WONDER_PICTURE_LITERAL);
        }
#else
    add_location(&s, "File system", "/", WONDER_PICTURE_FILESYSTEM);
#endif
    if (!s.count) {
        free(s.entries);
        return 0;
    }
    commit_snapshot(&s);
    return 1;
}
static int parent_folder(void) {
    char p[PATH_BYTES];
    if (!copy(p, sizeof p, browse.path))
        return open_locations();
#ifdef _WIN32
    const size_t root_len = 3; /* only drive-letter paths enter this browser */
#else
    const size_t root_len = 1;
#endif
    size_t len = strlen(p);
    while (len > root_len && is_sep(p[len - 1]))
        --len;
    if (len <= root_len)
        return open_locations();
    while (len > root_len && !is_sep(p[len - 1]))
        --len;
    while (len > root_len && is_sep(p[len - 1]))
        --len;
    p[len] = 0;
    return open_folder(p);
}
static void rgba_from_rgb(unsigned char *rgba, const unsigned char *rgb) {
    for (size_t i = 0; i < RGB_BYTES / 3; ++i) {
        memcpy(rgba + i * 4, rgb + i * 3, 3);
        rgba[i * 4 + 3] = 255;
    }
}
static uint32_t page_count(void) {
    return browse.count ? (browse.count + WONDER_PICTURE_PAGE_SIZE - 1) / WONDER_PICTURE_PAGE_SIZE : 1;
}
static void export_snapshot(WonderPictureList *out) {
    memset(out, 0, sizeof *out);
    out->page = browse.page;
    out->pages = page_count();
    out->truncated = browse.truncated;
    const size_t path_len = strlen(browse.path);
    if (path_len >= sizeof out->location) {
        /* Preserve the useful end, not half of a UTF-8 codepoint. */
        const char *suffix = browse.path + path_len - sizeof out->location + 4;
        while (((unsigned char)*suffix & 0xc0) == 0x80)
            ++suffix;
        snprintf(out->location, sizeof out->location, "...%s", suffix);
    } else
        memcpy(out->location, browse.path, path_len + 1);
    const uint32_t first = browse.page * WONDER_PICTURE_PAGE_SIZE;
    const uint32_t remaining = browse.count - first;
    out->count = remaining > WONDER_PICTURE_PAGE_SIZE ? WONDER_PICTURE_PAGE_SIZE : remaining;
    if (out->count)
        memcpy(out->items, browse.entries + first, out->count * sizeof *out->items);
}
static int clamp_pan(int64_t v) {
    return v < -WONDER_PICTURE_PAN_MAX  ? -WONDER_PICTURE_PAN_MAX
           : v > WONDER_PICTURE_PAN_MAX ? WONDER_PICTURE_PAN_MAX
                                        : (int)v;
}
static int adjusted_pan(int requested, int previous, unsigned zoom, int vertical) {
    const int now = wonder_avatar_crop_span(&preview_source, zoom, vertical);
    if (!now)
        return 0;
    if (zoom != preview_zoom && requested == previous) {
        /* Keep the old point centered on zoom whenever it is still reachable. */
        const int old = wonder_avatar_crop_span(&preview_source, preview_zoom, vertical);
        const int64_t numerator = (int64_t)previous * old;
        return clamp_pan((numerator + (numerator < 0 ? -(now / 2) : now / 2)) / now);
    }
    return clamp_pan(requested);
}
static int adjust_preview(WonderPictureCrop *crop) {
    if (!pending_valid)
        return -1;
    const unsigned zoom = crop->zoom < WONDER_PICTURE_ZOOM_MIN   ? WONDER_PICTURE_ZOOM_MIN
                          : crop->zoom > WONDER_PICTURE_ZOOM_MAX ? WONDER_PICTURE_ZOOM_MAX
                                                                 : crop->zoom;
    const int x = adjusted_pan(crop->pan_x, preview_x, zoom, 0);
    const int y = adjusted_pan(crop->pan_y, preview_y, zoom, 1);
    if ((zoom != preview_zoom || x != preview_x || y != preview_y) &&
        !wonder_avatar_crop_adjust(&preview_source, pending, zoom, x, y))
        return -1;
    preview_zoom = crop->zoom = zoom;
    preview_x = crop->pan_x = x;
    preview_y = crop->pan_y = y;
    crop->drag_x = wonder_avatar_crop_drag(&preview_source, zoom, 0);
    crop->drag_y = wonder_avatar_crop_drag(&preview_source, zoom, 1);
    rgba_from_rgb(crop->rgba, pending);
    return 1;
}
static int picker_locked(int op, void *out, unsigned size) {
    if (op == WONDER_PICTURE_STATE)
        return wonder_avatar_view(NULL) ? 2 : 1;
    if (op == WONDER_PICTURE_RESET) {
        discard_preview();
        return wonder_avatar_reset() ? 1 : -1;
    }
    if (op == WONDER_PICTURE_CURRENT) {
        if (!out || size != WONDER_PICTURE_RGBA_BYTES)
            return -1;
        unsigned char *rgb = malloc(RGB_BYTES);
        if (!rgb)
            return -1;
        const int ok = wonder_avatar_view(rgb);
        if (ok)
            rgba_from_rgb(out, rgb);
        free(rgb);
        return ok;
    }
    if (op == WONDER_PICTURE_ADJUST)
        return out && size == sizeof(WonderPictureCrop) ? adjust_preview(out) : -1;
    if (op == WONDER_PICTURE_DISCARD) {
        discard_preview();
        memset(pending, 0, sizeof pending);
        return 1;
    }
    if (op == WONDER_PICTURE_CLOSE) {
        Snapshot empty = {0};
        commit_snapshot(&empty);
        memset(pending, 0, sizeof pending);
        memset(location_paths, 0, sizeof location_paths);
        return 1;
    }
    if (op == WONDER_PICTURE_SAVE) {
        if (!pending_valid || !wonder_avatar_save(pending))
            return -1;
        discard_preview();
        memset(pending, 0, sizeof pending);
        return 1;
    }
    if (op == WONDER_PICTURE_ENTER) {
        WonderPictureOpen *sel = out;
        if (!sel || size != sizeof *sel)
            return -1;
        const uint32_t n = browse.page * WONDER_PICTURE_PAGE_SIZE + sel->index;
        discard_preview();
        if (sel->index >= WONDER_PICTURE_PAGE_SIZE || n >= browse.count)
            return -1;
        const WonderPictureItem *e = &browse.entries[n];
        char path[PATH_BYTES];
        if (e->kind == WONDER_PICTURE_LOCATION)
            return open_folder(location_paths[n]) ? 1 : -1;
        if (!joined(path, browse.path, e->name))
            return -1;
        if (e->kind == WONDER_PICTURE_FOLDER)
            return open_folder(path) ? 1 : -1;
        if (!wonder_avatar_import(path, &preview_source))
            return -1;
        pending_valid = wonder_avatar_crop(&preview_source, pending);
        if (!pending_valid) {
            discard_preview();
            return -1;
        }
        rgba_from_rgb(sel->rgba, pending);
        return 2;
    }
    if (!out || size != sizeof(WonderPictureList))
        return -1;
    int ok = 1;
    if (op == WONDER_PICTURE_OPEN) {
        char p[PATH_BYTES];
        discard_preview();
        ok = (location(0, p) && open_folder(p)) || (location(2, p) && open_folder(p)) || open_locations();
    } else if (op == WONDER_PICTURE_UP)
        ok = parent_folder();
    else if (op == WONDER_PICTURE_LOCATIONS)
        ok = open_locations();
    else if (op == WONDER_PICTURE_NEXT) {
        ok = browse.page + 1 < page_count();
        if (ok) {
            ++browse.page;
            discard_preview();
        }
    } else if (op == WONDER_PICTURE_PREVIOUS) {
        ok = browse.page > 0;
        if (ok) {
            --browse.page;
            discard_preview();
        }
    } else if (op != WONDER_PICTURE_LIST)
        return -1;
    if (!ok && op != WONDER_PICTURE_NEXT && op != WONDER_PICTURE_PREVIOUS)
        return -1;
    export_snapshot(out);
    return ok;
}

int wonder_avatar_picker(int op, void *out, unsigned size) {
    /* The renderer and guest may enter their menus from different threads.
       Keep snapshot indices and pending preview state coherent. No GUI or
       rendering callback is run with this lock held. */
#ifdef _WIN32
    static SRWLOCK lock = SRWLOCK_INIT;
    AcquireSRWLockExclusive(&lock);
    const int value = picker_locked(op, out, size);
    ReleaseSRWLockExclusive(&lock);
#else
    static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
    pthread_mutex_lock(&lock);
    const int value = picker_locked(op, out, size);
    pthread_mutex_unlock(&lock);
#endif
    return value;
}
