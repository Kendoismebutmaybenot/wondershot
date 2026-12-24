/* The runtime's .nup reader (host/romfs.c, host/romfs_index.c), driven by tests/test_wonder_nup_index.py.

     romfs_test serve                      commands on stdin, one a line, fields separated by tabs (paths UTF-8):
       M root index          mount            -> "ok" or why
       S path                stat             -> "kind size"
       L path                list             -> "count", then "name<TAB>is_dir<TAB>size" lines
       R path off n          read at offset   -> "got", then the bytes
       H path n              the first bytes  -> "got size", then the bytes
     romfs_test compare <index> <folder>   every folder and file of the index against an extracted copy of the same dump:
                                           listings, sizes, whole contents, partial reads, reads past the end, and the same
                                           from several threads at once */
#include "romfs.h"
#include "romfs_index.h"
#include <dirent.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

/* (host/nn_fs.c's in the game: here a refused read of the game's data is only said) */
void hos_romfs_unreadable(uint64_t at, uint64_t n, unsigned long error) {
    fprintf(stderr, "unreadable: %llu bytes at %llu (error %lu)\n", (unsigned long long)n, (unsigned long long)at, error);
}
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

void hos_log(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

static int next_rand(unsigned *s) { return (int)((*s = *s * 1103515245u + 12345u) >> 1); }

typedef struct { char *name; int is_dir; uint64_t size; } Item;
typedef struct { Item *item; int n, cap; } List;
static void add(List *l, const char *name, int is_dir, uint64_t size) {
    if (l->n == l->cap) l->item = realloc(l->item, (l->cap = l->cap * 2 + 64) * sizeof *l->item);
    l->item[l->n++] = (Item){strdup(name), is_dir, is_dir ? 0 : size};
}
static void visit(void *arg, const char *name, int is_dir, uint64_t size) { add(arg, name, is_dir, size); }
static int by_name(const void *a, const void *b) { return strcmp(((const Item *)a)->name, ((const Item *)b)->name); }
static void drop(List *l) {
    for (int i = 0; i < l->n; i++) free(l->item[i].name);
    free(l->item);
}

static int serve(void) {
    char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        char *field[4] = {0}, *p = line;
        line[strcspn(line, "\r\n")] = 0;
        for (int i = 0; i < 4 && p; i++) {
            field[i] = p;
            if ((p = strchr(p, '\t'))) *p++ = 0;
        }
        const char op = field[0][0];
        if (op == 'M') {
            char why[2000] = "";
            printf("%s\n", hos_romfs_mount(field[1], field[2], why, sizeof why) ? "ok" : why);
            if (why[0]) printf(".\n");
        } else if (op == 'S') {
            uint64_t size = 0;
            const int kind = hos_romfs_stat(field[1], &size);
            printf("%d %llu\n", kind, (unsigned long long)size);
        } else if (op == 'L') {
            List l = {0};
            const int n = hos_romfs_list(field[1], visit, &l);
            qsort(l.item, l.n, sizeof *l.item, by_name);
            printf("%d\n", n);
            for (int i = 0; i < l.n; i++) printf("%s\t%d\t%llu\n", l.item[i].name, l.item[i].is_dir, (unsigned long long)l.item[i].size);
            drop(&l);
        } else if (op == 'R') {
            HosRomfsFile *f = hos_romfs_open(field[1]);
            const uint64_t n = strtoull(field[3], NULL, 10);
            uint8_t *buf = malloc(n + 1);
            const int64_t got = f ? hos_romfs_file_read(f, strtoull(field[2], NULL, 10), buf, n) : -1;
            printf("%lld\n", (long long)got);
            if (got > 0) fwrite(buf, 1, (size_t)got, stdout);
            free(buf);
            hos_romfs_file_close(f);
        } else if (op == 'H') {
            const size_t n = (size_t)strtoull(field[2], NULL, 10);
            uint8_t *buf = malloc(n + 1);
            uint64_t size = 0;
            const int64_t got = hos_romfs_head(field[1], buf, n, &size);
            printf("%lld %llu\n", (long long)got, (unsigned long long)size);
            if (got > 0) fwrite(buf, 1, (size_t)got, stdout);
            free(buf);
        }
        fflush(stdout);
    }
    hos_romfs_unmount_all();
    return 0;
}

/* ---- compare */
#define ROOT "/virtual/romfs"
static const char *folder;
static const HosRomfsIndex *plain;   /* (a second reading of the index, to count how the files are stored) */
static List files;                   /* (every file's path under the root) */
static unsigned long long folders, raw_files, packed_files, bytes, partials, failures;

static void bad(const char *what, const char *path) {
    if (failures++ < 20) fprintf(stderr, "MISMATCH %s: %s\n", what, path);
}

static uint8_t *disk(const char *rel, uint64_t off, uint64_t n) {
    char path[2048];
    snprintf(path, sizeof path, "%s/%s", folder, rel);
    FILE *f = fopen(path, "rb");
    uint8_t *b = malloc(n + 1);
    if (!f || fseeko(f, (off_t)off, SEEK_SET) || fread(b, 1, n, f) != n) bad("disk read", rel);
    if (f) fclose(f);
    return b;
}

static void check_range(HosRomfsFile *f, const char *rel, uint64_t size, uint64_t off, uint64_t n) {
    uint8_t *got = malloc(n + 1);
    const uint64_t want = off >= size ? 0 : n < size - off ? n : size - off;
    if (hos_romfs_file_read(f, off, got, n) != (int64_t)want) bad("length of a partial read", rel);
    else if (want) {
        uint8_t *real = disk(rel, off, want);
        if (memcmp(got, real, want)) bad("partial read", rel);
        free(real);
    }
    free(got);
    __atomic_add_fetch(&partials, 1, __ATOMIC_RELAXED);
}

static void check_file(const char *rel, uint64_t size, unsigned *seed) {
    char path[2048];
    snprintf(path, sizeof path, ROOT "/%s", rel);
    uint64_t got_size = 0;
    if (hos_romfs_stat(path, &got_size) != 1 || got_size != size) bad("stat", rel);
    uint8_t head[18];
    const uint64_t h = size < sizeof head ? size : sizeof head;
    uint64_t head_size = 0;
    if (hos_romfs_head(path, head, sizeof head, &head_size) != (int64_t)h || head_size != size) bad("head length", rel);
    else if (h) {
        uint8_t *real = disk(rel, 0, h);
        if (memcmp(head, real, h)) bad("head", rel);
        free(real);
    }
    HosRomfsFile *f = hos_romfs_open(path);
    if (!f || hos_romfs_file_size(f) != size) {
        bad("open or size", rel);
        hos_romfs_file_close(f);
        return;
    }
    for (uint64_t off = 0; off < size; off += 4u << 20) check_range(f, rel, size, off, 4u << 20);   /* (the whole file) */
    for (int i = 0; i < 3 && size; i++) {
        const uint64_t off = ((uint64_t)next_rand(seed) * 4099u) % size;
        check_range(f, rel, size, off, 1 + next_rand(seed) % 70000);
    }
    check_range(f, rel, size, size, 16);
    check_range(f, rel, size, size + 1000, 16);
    if (size > 5) check_range(f, rel, size, size - 5, 64);
    hos_romfs_file_close(f);
}

static void walk(const char *rel) {
    char path[2048], real[2048];
    snprintf(path, sizeof path, *rel ? ROOT "/%s" : ROOT, rel);
    snprintf(real, sizeof real, *rel ? "%s/%s" : "%s", folder, rel);
    List ix = {0}, on_disk = {0};
    if (hos_romfs_list(path, visit, &ix) < 0) bad("list", rel);
    DIR *d = opendir(real);
    for (struct dirent *e; d && (e = readdir(d));) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        char one[2400];
        struct stat st;
        snprintf(one, sizeof one, "%s/%s", real, e->d_name);
        if (!stat(one, &st)) add(&on_disk, e->d_name, S_ISDIR(st.st_mode), (uint64_t)st.st_size);
    }
    if (d) closedir(d);
    qsort(ix.item, ix.n, sizeof *ix.item, by_name);
    qsort(on_disk.item, on_disk.n, sizeof *on_disk.item, by_name);
    if (ix.n != on_disk.n) bad("entry count", rel);
    for (int i = 0; i < ix.n && i < on_disk.n; i++) {
        const Item *a = &ix.item[i], *b = &on_disk.item[i];
        if (strcmp(a->name, b->name) || a->is_dir != b->is_dir || a->size != b->size) {
            bad("listing entry", a->name);
            break;
        }
        char child[2048];
        snprintf(child, sizeof child, *rel ? "%s/%s" : "%s%s", rel, a->name);
        if (a->is_dir) folders++, walk(child);
        else {
            add(&files, child, 0, a->size);
            HosRomfsEntry e;
            if (hos_romfs_index_find(plain, child, &e) == 1) e.zstd ? packed_files++ : raw_files++;
            bytes += a->size;
        }
    }
    drop(&ix), drop(&on_disk);
}

static void *many(void *arg) {   /* (random files, read at once by several threads) */
    unsigned seed = (unsigned)(uintptr_t)arg * 7919u + 1;
    for (int i = 0; i < 400; i++) {
        const Item *it = &files.item[(unsigned)next_rand(&seed) % (unsigned)files.n];
        if (it->size < (8u << 20)) check_file(it->name, it->size, &seed);
    }
    return NULL;
}

static int compare(const char *index, const char *dir) {
    char why[2000] = "";
    folder = dir;
    plain = hos_romfs_index_open(index, why, sizeof why);
    if (!plain || !hos_romfs_mount(ROOT, index, why, sizeof why)) return fprintf(stderr, "%s\n", why), 2;
    walk("");
    unsigned seed = 1;
    for (int i = 0; i < files.n; i++) check_file(files.item[i].name, files.item[i].size, &seed);
    pthread_t t[8];
    for (int i = 0; i < 8 && files.n; i++) pthread_create(&t[i], NULL, many, (void *)(uintptr_t)i);
    for (int i = 0; i < 8 && files.n; i++) pthread_join(t[i], NULL);
    printf("files %d (stored raw %llu, stored zstd %llu), folders %llu, bytes %llu, range reads %llu, index entries %u, "
           "decoded in memory %llu MB, mismatches %llu\n",
           files.n, raw_files, packed_files, folders, bytes, partials, hos_romfs_index_count(plain),
           (unsigned long long)(hos_romfs_decoded_bytes() >> 20), failures);
    return failures || (uint32_t)files.n != hos_romfs_index_count(plain);
}

int main(int argc, char **argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    if (argc == 2 && !strcmp(argv[1], "serve")) return serve();
    if (argc == 4 && !strcmp(argv[1], "compare")) return compare(argv[2], argv[3]);
    fprintf(stderr, "usage: romfs_test serve | compare <index> <folder>\n");
    return 2;
}
