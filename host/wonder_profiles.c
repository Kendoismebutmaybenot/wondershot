/* Local users (wonder_profiles.h). Plain C with no host headers, so tests/test_wonder_local_profiles.py builds it alone. */
#include "wonder_profiles.h"
#include "wonder_avatar.h"
#ifdef WONDER_WITH_ONLINE
#include "wonder_online/online_ui.h"
#endif

#include <ctype.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <io.h>
#else
#include <fcntl.h>
#include <sys/file.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

#define PATH_CAP 4096
#define ID_CAP 17
#define NAME_CAP 33
#define HEX_CAP 33
/* the save folder of the install's first user (wonder_online/identity.cpp): never moved or given to another */
#define FIRST_SAVE_ID "5a3c9e1f0b7d24680000000000000001"
/* (a Builder asks only a game that holds this text: an older one would take --profiles for its image) */
#define PROFILES_MARK "wondershot-local-profiles-v1"

typedef struct {
    char selected[ID_CAP], next[ID_CAP];
    unsigned long next_from;   /* (the process whose restart next is for: no other start takes it) */
    char ids[HOS_PROFILES_MAX][ID_CAP];   /* (ids[0] is "default") */
    int count;
} Registry;

static char root[PATH_CAP];           /* the user folder */
static char first_online[PATH_CAP];   /* the first user's identity folder */
static char active[ID_CAP];           /* the running game's user */
static char error_text[512];
typedef intptr_t Lock;
#define NO_LOCK ((Lock)-1)
static Lock game_lock = NO_LOCK;

const char *hos_profiles_error(void) { return error_text; }
static int fail(const char *text) {
    snprintf(error_text, sizeof error_text, "%s", text);
    return 0;
}

/* ---- files ---- */
static int join(char *out, const char *a, const char *b) {
    const int n = snprintf(out, PATH_CAP, "%s/%s", a, b);
    return n > 0 && n < PATH_CAP;
}
static int make_dir(const char *path) {
#ifdef _WIN32
    return CreateDirectoryA(path, NULL) || GetLastError() == ERROR_ALREADY_EXISTS;
#else
    return !mkdir(path, 0700) || errno == EEXIST;
#endif
}
/* every folder of path, path included */
static int make_dirs(const char *path) {
    char part[PATH_CAP];
    if (snprintf(part, sizeof part, "%s", path) >= PATH_CAP) return 0;
    for (char *p = part + 1; *p; p++)
        if ((*p == '/' || *p == '\\') && p[-1] != ':' && p[-1] != '/' && p[-1] != '\\') {
            const char sep = *p;
            *p = 0;
            make_dir(part);
            *p = sep;
        }
    return make_dir(part);
}
static int exists(const char *path) {
#ifdef _WIN32
    return GetFileAttributesA(path) != INVALID_FILE_ATTRIBUTES;
#else
    struct stat st;
    return !lstat(path, &st);
#endif
}
/* the whole file, NUL ended: 1 read, 0 no file, -1 unreadable or too large */
static int redirected(const char *path) {
#ifdef _WIN32
    DWORD attr = GetFileAttributesA(path);
    if (attr != INVALID_FILE_ATTRIBUTES) return !!(attr & FILE_ATTRIBUTE_REPARSE_POINT);
    return GetLastError() != ERROR_FILE_NOT_FOUND && GetLastError() != ERROR_PATH_NOT_FOUND;
#else
    struct stat st;
    return !lstat(path, &st) ? S_ISLNK(st.st_mode) : errno != ENOENT;
#endif
}
static int read_text(const char *path, char *out, size_t cap) {
    if (redirected(path)) return -1;
    FILE *f = fopen(path, "rb");
    if (!f) return exists(path) ? -1 : 0;
    const size_t n = fread(out, 1, cap - 1, f);
    const int bad = ferror(f) || !feof(f);
    fclose(f);
    out[n] = 0;
    return bad || strlen(out) != n ? -1 : 1;
}
static unsigned long own_pid(void) {
#ifdef _WIN32
    return GetCurrentProcessId();
#else
    return (unsigned long)getpid();
#endif
}
/* whole or not at all */
static int write_text(const char *path, const char *text) {
    char temp[PATH_CAP];
    if (snprintf(temp, sizeof temp, "%s.tmp-%lu", path, own_pid()) >= PATH_CAP) return 0;
    remove(temp);   /* (left by a process killed here: in a container the next one can have its id) */
    FILE *f = fopen(temp, "wbx");
    if (!f) return 0;
    int ok = fputs(text, f) >= 0 && !fflush(f);
#ifdef _WIN32
    ok = ok && !_commit(_fileno(f));
#else
    ok = ok && !fsync(fileno(f));
#endif
    if (fclose(f)) ok = 0;
#ifdef _WIN32
    ok = ok && MoveFileExA(temp, path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
#else
    ok = ok && !rename(temp, path);
#endif
    if (!ok) remove(temp);
    return ok;
}
/* a lock the process holds until unlock or its end; never passed to a child or across a restart */
static Lock lock_file(const char *name, int wait_ms) {
    char folder[PATH_CAP], path[PATH_CAP];
    if (!join(folder, root, "profile-locks") || redirected(folder) || !make_dirs(folder) ||
        !join(path, folder, name) || redirected(path)) return NO_LOCK;
    for (;; wait_ms -= 20) {
#ifdef _WIN32
        const HANDLE h = CreateFileA(path, GENERIC_WRITE, 0, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h != INVALID_HANDLE_VALUE) return (Lock)h;
#else
        const int fd = open(path, O_WRONLY | O_CREAT | O_CLOEXEC, 0600);
        if (fd >= 0) {
            /* (a file system without locks, as some network shares are, is no reason to keep anyone from playing) */
            if (!flock(fd, LOCK_EX | LOCK_NB) || (errno != EWOULDBLOCK && errno != EINTR)) return fd;
            close(fd);
        }
#endif
        if (wait_ms <= 0) return NO_LOCK;
#ifdef _WIN32
        Sleep(20);
#else
        usleep(20000);
#endif
    }
}
static void unlock(Lock lock) {
    if (lock == NO_LOCK) return;
#ifdef _WIN32
    CloseHandle((HANDLE)lock);
#else
    close((int)lock);
#endif
}
static int random_bytes(void *out, unsigned n) {
#ifdef _WIN32
    return BCryptGenRandom(NULL, (PUCHAR)out, n, BCRYPT_USE_SYSTEM_PREFERRED_RNG) >= 0;
#else
    return getrandom(out, n, 0) == (ssize_t)n;
#endif
}
static int random_hex(char *out, unsigned digits) {
    unsigned char b[16];
    if (digits > 32 || !random_bytes(b, digits / 2)) return 0;
    b[0] |= 1;   /* (never all zero: identity.cpp refuses that) */
    for (unsigned i = 0; i < digits / 2; i++) snprintf(out + 2 * i, 3, "%02x", b[i]);
    return 1;
}

/* ---- names, ids ---- */
static int valid_name(const char *s) {   /* (as wonder_online/identity.cpp's: the online name) */
    if (!s || !*s || strlen(s) > 32) return 0;
    int seen = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        if (*p < 32 || *p > 126) return 0;
        if (*p != ' ') seen = 1;
    }
    return seen;
}
static int same_name(const char *a, const char *b) {
    while (*a == ' ') ++a;
    while (*b == ' ') ++b;
    while (*a && *b && tolower((unsigned char)*a) == tolower((unsigned char)*b)) ++a, ++b;
    return !a[strspn(a, " ")] && !b[strspn(b, " ")];
}
static int valid_id(const char *s) {
    if (!strcmp(s, "default")) return 1;
    return strlen(s) == 16 && strspn(s, "0123456789abcdef") == 16;
}

/* ---- the registry ---- */
static int find(const Registry *r, const char *id) {
    for (int i = 0; i < r->count; i++)
        if (!strcmp(r->ids[i], id)) return i;
    return -1;
}
static int load_registry(Registry *r) {
    memset(r, 0, sizeof *r);
    strcpy(r->selected, "default");
    strcpy(r->ids[0], "default");
    r->count = 1;
    char path[PATH_CAP], text[2048];
    if (!join(path, root, "profiles.txt")) return fail("The user folder's path is too long.");
    const int got = read_text(path, text, sizeof text);
    if (!got) return 1;
    const char *bad = "The list of users (profiles.txt) cannot be read. Nothing was changed.";
    if (got < 0) return fail(bad);
    int version = 0, selected = 0;
    for (char *line = text; line && *line;) {
        char *end = strchr(line, '\n');
        if (end) *end = 0;
        line[strcspn(line, "\r")] = 0;
        char *value = strchr(line, '=');
        if (value) {
            *value++ = 0;
            if (!strcmp(line, "version") && !version && !strcmp(value, "1")) version = 1;
            else if (!strcmp(line, "selected") && !selected && valid_id(value)) {
                strcpy(r->selected, value);
                selected = 1;
            }
            else if (!strcmp(line, "next") && (!*value || valid_id(value))) strcpy(r->next, value);
            else if (!strcmp(line, "next_from") && *value && strspn(value, "0123456789") == strlen(value))
                r->next_from = strtoul(value, NULL, 10);
            else if (!strcmp(line, "user") && valid_id(value) && find(r, value) < 0 && r->count < HOS_PROFILES_MAX)
                strcpy(r->ids[r->count++], value);
            else return fail(bad);
        } else if (*line) return fail(bad);
        line = end ? end + 1 : NULL;
    }
    if (!version || !selected || find(r, r->selected) < 0) return fail(bad);
    if (r->next[0] && find(r, r->next) < 0) r->next[0] = 0;
    return 1;
}
static int save_registry(const Registry *r) {
    char path[PATH_CAP], text[2048];
    int n = snprintf(text, sizeof text, "version=1\nselected=%s\nnext=%s\nnext_from=%lu\n", r->selected, r->next,
                     r->next_from);
    for (int i = 1; i < r->count; i++) n += snprintf(text + n, sizeof text - n, "user=%s\n", r->ids[i]);
    return (join(path, root, "profiles.txt") && write_text(path, text)) || fail("The list of users could not be saved.");
}

/* ---- one user's profile.json (written by wonder_online/identity.cpp) ---- */
static int online_dir(const char *id, char *out) {
    if (!strcmp(id, "default")) return snprintf(out, PATH_CAP, "%s", first_online) < PATH_CAP;
    char parent[PATH_CAP], folder[PATH_CAP];
    return valid_id(id) && join(parent, root, "profiles") && !redirected(parent) &&
           join(folder, parent, id) && !redirected(folder) && join(out, folder, "online") && !redirected(out);
}
static int profile_file(const char *id, const char *file, char *out) {
    char dir[PATH_CAP];
    return online_dir(id, dir) && join(out, dir, file) && !redirected(out);
}
/* where the string value of key starts (after its quote) */
static const char *json_string(const char *text, const char *key) {
    char quoted[40];
    snprintf(quoted, sizeof quoted, "\"%s\"", key);
    const char *p = strstr(text, quoted);
    if (!p) return NULL;
    p += strlen(quoted);
    while (isspace((unsigned char)*p)) p++;
    if (*p++ != ':') return NULL;
    while (isspace((unsigned char)*p)) p++;
    return *p == '"' ? p + 1 : NULL;
}
/* decodes it; its closing quote, or NULL. A name holds printable ASCII alone, so \" \\ \/ are the escapes there are */
static const char *json_value(const char *p, char *out, size_t cap) {
    size_t n = 0;
    for (; p && *p && *p != '"'; p++) {
        if (*p == '\\' && !*++p) return NULL;
        if (n + 1 >= cap) return NULL;
        out[n++] = *p;
    }
    out[n] = 0;
    return p && *p == '"' ? p : NULL;
}
static void json_escape(const char *s, char *out, size_t cap) {
    size_t n = 0;
    for (; *s && n + 7 < cap; s++) {
        const unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') out[n++] = '\\', out[n++] = (char)c;
        else if (c < 32) n += (size_t)snprintf(out + n, cap - n, "\\u%04x", c);
        else out[n++] = (char)c;
    }
    out[n] = 0;
}
static int read_id(const char *text, const char *key, char *out) {
    return json_value(json_string(text, key), out, HEX_CAP) && strlen(out) == 32 && strspn(out, "0123456789abcdef") == 32 &&
           strspn(out, "0") != 32;
}
/* 1 whole, 0 none yet, -1 damaged */
static int read_profile(const char *id, char *name, char *save_id) {
    char path[PATH_CAP], text[4096], network[HEX_CAP], save[HEX_CAP];
    strcpy(name, "Player");
    if (save_id) strcpy(save_id, FIRST_SAVE_ID);
    if (!profile_file(id, "profile.json", path)) return -1;
    const int got = read_text(path, text, sizeof text);
    if (got <= 0) return got;
    const char *end = text + strlen(text);
    while (end > text && isspace((unsigned char)end[-1])) end--;
    if (text[0] != '{' || end == text || end[-1] != '}' || !read_id(text, "network_id", network) || !read_id(text, "save_id", save))
        return -1;
    char saved[NAME_CAP];
    if (json_value(json_string(text, "name"), saved, sizeof saved) && valid_name(saved)) strcpy(name, saved);
    if (save_id) strcpy(save_id, save);
    return 1;
}
static int new_profile_file(const char *id, const char *name, const char *save_id) {
    char dir[PATH_CAP], path[PATH_CAP], network[HEX_CAP], escaped[80], text[512];
    if (!online_dir(id, dir) || !make_dirs(dir) || !join(path, dir, "profile.json") || !random_hex(network, 32)) return 0;
    json_escape(name, escaped, sizeof escaped);
    snprintf(text, sizeof text,
             "{\n  \"connection_chosen\": 0,\n  \"enabled\": 1,\n  \"hide_ip\": 1,\n  \"name\": \"%s\",\n"
             "  \"network_id\": \"%s\",\n  \"save_id\": \"%s\",\n  \"version\": 1\n}\n",
             escaped, network, save_id);
    return write_text(path, text);
}
static int name_taken(const Registry *r, const char *name, int except) {
    char other[NAME_CAP];
    for (int i = 0; i < r->count; i++)
        if (i != except && read_profile(r->ids[i], other, NULL) >= 0 && same_name(other, name)) return 1;
    return 0;
}
static int rename_user(const Registry *r, int i, const char *name) {
    char old[NAME_CAP], save[HEX_CAP], path[PATH_CAP], text[4096], out[4200], escaped[80];
    if (!valid_name(name)) return fail("Use 1 to 32 letters, numbers, spaces or punctuation (English keyboard characters).");
    if (name_taken(r, name, i)) return fail("Another user already has that name.");
    const int got = read_profile(r->ids[i], old, save);
    if (got < 0) return fail("This user's profile.json is damaged, so it was left as it is.");
    if (!got) return new_profile_file(r->ids[i], name, save) || fail("The name could not be saved.");
    if (!profile_file(r->ids[i], "profile.json", path) || read_text(path, text, sizeof text) != 1)
        return fail("The name could not be read.");
    json_escape(name, escaped, sizeof escaped);
    const char *value = json_string(text, "name");
    const char *close = value;
    while (close && *close && *close != '"') close += *close == '\\' && close[1] ? 2 : 1;
    if (value && close && *close) snprintf(out, sizeof out, "%.*s%s%s", (int)(value - text), text, escaped, close);
    else snprintf(out, sizeof out, "{\n  \"name\": \"%s\",%s", escaped, text + 1);
    return write_text(path, out) || fail("The name could not be saved.");
}
static int create_user(Registry *r, const char *name, int *index) {
    char id[ID_CAP], save[HEX_CAP], chosen[NAME_CAP];
    if (r->count >= HOS_PROFILES_MAX) return fail("There is no room for another user.");
    if (!name) {
        for (int n = 2;; n++) {
            snprintf(chosen, sizeof chosen, "Player %d", n);
            if (!name_taken(r, chosen, -1)) break;
        }
        name = chosen;
    }
    if (!valid_name(name)) return fail("Use 1 to 32 letters, numbers, spaces or punctuation (English keyboard characters).");
    if (name_taken(r, name, -1)) return fail("Another user already has that name.");
    char dir[PATH_CAP], saves[PATH_CAP], slot[PATH_CAP];
    if (!random_hex(id, 16) || find(r, id) >= 0 || !online_dir(id, dir) || exists(dir) ||
        !random_hex(save, 32) || !join(saves, root, "save") || !join(slot, saves, save) || exists(slot) ||
        !new_profile_file(id, name, save))
        return fail("The new user could not be saved.");
    strcpy(r->ids[r->count], id);
    if (index) *index = r->count;
    r->count++;
    return save_registry(r);
}
static int running(const char *id) {
    const Lock lock = lock_file(id, 0);
    if (lock == NO_LOCK) return 1;
    unlock(lock);
    return 0;
}
static void set_env(const char *name, const char *value) {   /* ("": unset) */
#ifdef _WIN32
    _putenv_s(name, value);
    SetEnvironmentVariableA(name, *value ? value : NULL);
#else
    if (*value) setenv(name, value, 1);
    else unsetenv(name);
#endif
}
/* The user's folders are set aside in <user>/profiles-deleted, not erased */
static int delete_user(Registry *r, int i) {
    char id[ID_CAP], name[NAME_CAP], save[HEX_CAP], other_save[HEX_CAP], from[PATH_CAP], to[PATH_CAP], aside[PATH_CAP];
    strcpy(id, r->ids[i]);
    if (!i) return fail("The first user cannot be deleted.");
    int own_save = read_profile(id, name, save) == 1 && strcmp(save, FIRST_SAVE_ID);
    for (int k = 0; k < r->count && own_save; k++)
        if (k != i && read_profile(r->ids[k], name, other_save) >= 0 && !strcmp(save, other_save)) own_save = 0;
    memmove(r->ids[i], r->ids[i + 1], (size_t)(r->count - i - 1) * sizeof r->ids[0]);
    r->count--;
    if (!strcmp(r->selected, id)) strcpy(r->selected, "default");
    if (!strcmp(r->next, id)) r->next[0] = 0;
    if (!save_registry(r)) return 0;
    if (!join(aside, root, "profiles-deleted") || redirected(aside) || !make_dirs(aside) ||
        !join(to, aside, id) || exists(to) || redirected(to))
        return 1;
    if (!online_dir(id, from) || snprintf(from, sizeof from, "%s/profiles/%s", root, id) >= PATH_CAP ||
        rename(from, to) || !join(aside, root, "save") || redirected(aside)) return 1;
    /* (the saves under their folder's own name, so putting them back is a move) */
    if (own_save && snprintf(aside, sizeof aside, "%s/save", to) < PATH_CAP && !redirected(aside) && !exists(aside) && make_dirs(aside) &&
        snprintf(from, sizeof from, "%s/save/%s", root, save) < PATH_CAP && snprintf(to, sizeof to, "%s/%s", aside, save) < PATH_CAP)
        rename(from, to);
    return 1;
}

/* ---- the running game's and the commands' ---- */
static int set_folders(const char *user_dir) {
    static int first_known;
    if (!first_known) {   /* (before hos_profiles_start points WONDER_PROFILE_DIR elsewhere) */
        const char *ours = getenv("HOS_PROFILE_ENV");
        if (ours && *ours) {   /* (inherited from a game playing another user: not this start's) */
            set_env("WONDER_PROFILE_DIR", "");
            set_env("HOS_PROFILE_SAVE_ID", "");
            set_env("HOS_PROFILE_ENV", "");
        }
        const char *p = getenv("WONDER_PROFILE_DIR");
        snprintf(first_online, sizeof first_online, "%s", p && *p ? p : "user/online");
        first_known = 1;
    }
    error_text[0] = 0;
    return (user_dir && *user_dir && snprintf(root, sizeof root, "%s", user_dir) < PATH_CAP) ||
           fail("The user folder's path is too long.");
}

/* 1 when no other user's saves are id's */
static int own_saves(const Registry *r, const char *id, const char *save) {
    char name[NAME_CAP], other[HEX_CAP], saves[PATH_CAP], slot[PATH_CAP];
    if (!join(saves, root, "save") || !join(slot, saves, save) || redirected(slot)) return 0;
    if (strcmp(id, "default") && !strcmp(save, FIRST_SAVE_ID)) return 0;
    for (int k = 0; k < r->count; k++)
        if (strcmp(r->ids[k], id) && read_profile(r->ids[k], name, other) >= 0 && !strcmp(save, other)) return 0;
    return 1;
}

int hos_profiles_start(const char *user_dir, const char *requested, unsigned long restarted_from) {
    if (!set_folders(user_dir)) return 0;
    if (!requested || !*requested) requested = getenv("WONDERSHOT_PROFILE");
    if (!make_dirs(root)) return fail("The user folder cannot be made.");
    Registry r;
    const Lock guard = lock_file("registry", 5000);
    if (guard == NO_LOCK) return fail("The users cannot be locked: another window is changing them, or the user folder cannot be written.");
    int ok = load_registry(&r);
    if (!ok) goto done;
    const int switched = r.next[0] && restarted_from && r.next_from == restarted_from;
    const int explicitly = !switched && requested && *requested;
    const char *id = switched ? r.next : explicitly ? requested : r.selected;
    if (find(&r, id) < 0) {
        ok = fail("That user does not exist any more.");
        goto done;
    }
    snprintf(active, sizeof active, "%s", id);
    char name[NAME_CAP], save[HEX_CAP], dir[PATH_CAP];
    const int got = read_profile(active, name, save);
    if (strcmp(active, "default")) {
#ifndef WONDER_WITH_ONLINE
        ok = fail("This build has no local users (it was built without the online runtime).");
#else
        /* (a damaged one must not fall back to the first user's saves) */
        if (got != 1 || !online_dir(active, dir)) ok = fail("This user's profile.json is missing or damaged.");
        else if (!own_saves(&r, active, save)) ok = fail("This user's save folder is also another user's, so it was not opened.");
        else {
            set_env("WONDER_PROFILE_DIR", dir);
            set_env("HOS_PROFILE_SAVE_ID", save);
            set_env("HOS_PROFILE_ENV", "1");
        }
#endif
    }
    if (!ok) goto done;
    if (game_lock == NO_LOCK) game_lock = lock_file(active, 0);
    if (game_lock == NO_LOCK) {
        ok = fail("This user is already playing in another Wondershot window.");
        goto done;
    }
    const int remember = explicitly && strcmp(r.selected, active);
    if (remember) snprintf(r.selected, sizeof r.selected, "%s", active);
    if (remember || r.next[0]) {   /* (a switch is taken once) */
        r.next[0] = 0;
        r.next_from = 0;
        ok = save_registry(&r);
    }
done:
    unlock(guard);
    return ok;
}

void hos_profiles_restarting(void) {
    if (!root[0] || !active[0]) return;
    const Lock guard = lock_file("registry", 2000);
    Registry r;
    if (guard != NO_LOCK && load_registry(&r) && r.count > 1 && !(r.next[0] && r.next_from == own_pid())) {
        snprintf(r.next, sizeof r.next, "%s", active);
        r.next_from = own_pid();
        save_registry(&r);
    }
    unlock(guard);
}

static void print_users(const Registry *r, FILE *out) {
    fprintf(out, "@@profiles {\"format\":\"" PROFILES_MARK "\",\"selected\":\"%s\",\"users\":[", r->selected);
    for (int i = 0; i < r->count; i++) {
        char name[NAME_CAP], picture[PATH_CAP], whole[PATH_CAP], n[200], p[2 * PATH_CAP];
        const int got = read_profile(r->ids[i], name, NULL);
        whole[0] = 0;
        if (profile_file(r->ids[i], "portrait.jpg", picture) && exists(picture)) {
#ifdef _WIN32
            const DWORD len = GetFullPathNameA(picture, PATH_CAP, whole, NULL);
            if (!len || len >= PATH_CAP) whole[0] = 0;
#else
            char *full = realpath(picture, NULL);
            if (full) snprintf(whole, sizeof whole, "%s", full), free(full);
#endif
        }
        json_escape(name, n, sizeof n);
        json_escape(whole, p, sizeof p);
        fprintf(out, "%s{\"id\":\"%s\",\"name\":\"%s\",\"picture\":\"%s\",\"selected\":%s,\"running\":%s,\"damaged\":%s}",
                i ? "," : "", r->ids[i], n, p, strcmp(r->selected, r->ids[i]) ? "false" : "true",
                running(r->ids[i]) ? "true" : "false", got < 0 || (i && !got) ? "true" : "false");
    }
    fputs("]}\n", out);
}

static int set_picture(const char *id, const char *source) {
    char dir[PATH_CAP];
    if (!online_dir(id, dir) || !make_dirs(dir)) return fail("The picture could not be saved.");
    set_env("WONDER_PROFILE_DIR", dir);
    if (!source) return wonder_avatar_reset() || fail("The picture could not be removed.");
    WonderPortrait picture;
    if (!wonder_avatar_import(source, &picture)) return fail("That is not a PNG or JPEG picture this can use (up to 4096 pixels, 8 MB).");
    unsigned char *square = malloc(3 * WONDER_AVATAR_SIDE * WONDER_AVATAR_SIDE);
    const int ok = square && wonder_avatar_crop(&picture, square) && wonder_avatar_save(square);
    free(square);
    free(picture.rgb);
    return ok || fail("The picture could not be saved.");
}

int hos_profiles_command(const char *user_dir, int argc, char **argv, FILE *out) {
    const char *verb = argc > 0 ? argv[0] : "";
    Registry r;
    Lock guard = NO_LOCK, user = NO_LOCK;
    int ok = 0;
#ifndef WONDER_WITH_ONLINE
    fail("This build has no local users (it was built without the online runtime).");
    goto done;
#endif
    if (!set_folders(user_dir) || !make_dirs(root)) goto done;
    guard = lock_file("registry", 5000);
    if (guard == NO_LOCK) {
        fail("The users are being changed by another window. Try again.");
        goto done;
    }
    if (!load_registry(&r)) goto done;
    if (!strcmp(verb, "list") && argc == 1) ok = 1;
    else if (!strcmp(verb, "create") && argc == 2) ok = create_user(&r, argv[1], NULL);
    else if (argc >= 2 && find(&r, argv[1]) >= 0) {
        const int i = find(&r, argv[1]);
        if (!strcmp(verb, "select") && argc == 2) {
            strcpy(r.selected, r.ids[i]);
            r.next[0] = 0;
            ok = save_registry(&r);
        } else {
            /* (a running game keeps its identity in memory and would write over these) */
            user = lock_file(r.ids[i], 0);
            if (user == NO_LOCK) fail("Close the game this user is playing first.");
            else if (!strcmp(verb, "rename") && argc == 3) ok = rename_user(&r, i, argv[2]);
            else if (!strcmp(verb, "picture") && argc == 3) ok = set_picture(r.ids[i], argv[2]);
            else if (!strcmp(verb, "remove-picture") && argc == 2) ok = set_picture(r.ids[i], NULL);
            else if (!strcmp(verb, "delete") && argc == 4 && !strcmp(argv[2], "--confirm") && !strcmp(argv[3], argv[1])) {
                unlock(user);
                user = NO_LOCK;
                ok = delete_user(&r, i);
            } else fail("Unknown users command.");
        }
    } else fail("Unknown user or users command.");
done:
    if (ok) print_users(&r, out);
    else fprintf(out, "@@error %s\n", error_text);
    unlock(user);
    unlock(guard);
    fflush(out);
    return ok ? 0 : 1;
}

int hos_profiles_menu(int op, int index, char *name, int cap) {
#ifndef WONDER_WITH_ONLINE
    (void)op, (void)index, (void)name, (void)cap;
    return -1;
#else
    if (!root[0] || !active[0]) return -1;
    Registry r;
    const Lock guard = lock_file("registry", 500);
    if (guard == NO_LOCK) return -1;
    int result = -1;
    if (load_registry(&r)) {
        if (op == HOS_PROFILES_COUNT) result = r.count;
        else if (op == HOS_PROFILES_CURRENT) result = find(&r, active);
        else if (op == HOS_PROFILES_RENAME) {
            const int current = find(&r, active);
            if (current >= 0 && valid_name(name) && !name_taken(&r, name, current))
                result = wonder_profile_set_name(name);
        }
        else if (op == HOS_PROFILES_CREATE) {
            int made = -1;
            if (create_user(&r, NULL, &made)) result = made;
        } else if (index >= 0 && index < r.count) {
            char own[NAME_CAP];
            if (op == HOS_PROFILES_NAME && name && cap > 0) {
                read_profile(r.ids[index], own, NULL);
                snprintf(name, (size_t)cap, "%s", own);
                result = 1;
            } else if (op == HOS_PROFILES_SWITCH) {
                if (strcmp(r.ids[index], active) && running(r.ids[index])) {
                    unlock(guard);
                    return -1;
                }
                strcpy(r.selected, r.ids[index]);
                strcpy(r.next, r.ids[index]);
                r.next_from = own_pid();
                if (save_registry(&r)) result = 1;
            }
        }
    }
    unlock(guard);
    return result;
#endif
}
