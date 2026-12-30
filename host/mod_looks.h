/* (Wondershot) Whether a mod's file changes only how the game looks: the rules the Builder's converter lists such files by
   (nx2/mod_convert.py native, nx2/mod_models.py only_looks), for a mod put into the mods folder by hand, which has no list.
   Both ways must say the same: tests/test_mod_looks.py compares them.

   - the game's own file again: nothing changes, whatever it is;
   - in Layout/, Model/, Effect/ and Env/: textures and layouts, all of Effect/ and Env/, and a model with the game's bones in
     their places and the game's movements (shapes, materials and which parts show may differ). An archive: each file in it.

   Anything else, a file that cannot be read, and a model the game does not have, changes how it plays. Plain C, no game
   calls; every read is checked against the file's size. */
#ifndef MOD_LOOKS_H
#define MOD_LOOKS_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct { const uint8_t *d; size_t n; } LooksFile;
typedef struct { const uint8_t *s; uint32_t n; } LooksName;
typedef struct { uint32_t at, section; } LooksPointer;   /* a pointer's place, and the section it points into */
typedef struct {
    LooksFile f;
    uint32_t head, end;                /* the first section's size (all but vertices and textures); the pointer table */
    LooksPointer *pointers; size_t npointers;
    uint32_t *starts; size_t nstarts;  /* where the records of the first section begin */
} LooksModel;

static int looks_in(const LooksFile *f, uint64_t at, uint64_t n) { return at <= f->n && n <= f->n - at; }
/* (0 past the end, with *bad set: checked once a step is done) */
static uint64_t looks_u(const LooksFile *f, uint64_t at, int bytes, int *bad) {
    if (!looks_in(f, at, (uint64_t)bytes)) { *bad = 1; return 0; }
    uint64_t v = 0;
    for (int i = 0; i < bytes; i++) v |= (uint64_t)f->d[at + (uint64_t)i] << 8 * i;
    return v;
}
static LooksName looks_text(const LooksFile *f, uint64_t at, int *bad) {
    LooksName s = {NULL, 0};
    if (!at) return s;
    s.n = (uint32_t)looks_u(f, at, 2, bad);
    if (*bad || !looks_in(f, at + 2, s.n)) { *bad = 1; return s; }
    s.s = f->d + at + 2;
    return s;
}
static int looks_named(LooksName a, LooksName b) { return a.n == b.n && !a.s == !b.s && (!a.n || !memcmp(a.s, b.s, a.n)); }

static int looks_by_place(const void *a, const void *b) {
    const uint32_t x = ((const LooksPointer *)a)->at, y = ((const LooksPointer *)b)->at;
    return x < y ? -1 : x > y;
}
static int looks_by_number(const void *a, const void *b) {
    const uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}
static void looks_model_free(LooksModel *m) { free(m->pointers), free(m->starts), m->pointers = NULL, m->starts = NULL; }

/* a BFRES file with its pointer table: 0 when it is not one, or it is damaged */
static int looks_model_open(LooksModel *m, LooksFile f) {
    memset(m, 0, sizeof *m);
    m->f = f;
    if (f.n < 0x100 || f.n > UINT32_MAX || memcmp(f.d + 4, "    ", 4) || f.d[12] != 0xff || f.d[13] != 0xfe) return 0;
    int bad = 0;
    m->end = (uint32_t)looks_u(&f, 0x18, 4, &bad);
    if (!looks_in(&f, m->end, 16) || memcmp(f.d + m->end, "_RLT", 4)) return 0;
    const uint32_t sections = (uint32_t)looks_u(&f, m->end + 8ull, 4, &bad);
    if (!sections || sections > 16) return 0;
    const uint64_t entries = m->end + 16ull + 24ull * sections;
    size_t cap = 0;
    for (uint32_t s = 0; s < sections && !bad; s++) {
        const uint64_t at = m->end + 16ull + 24ull * s;
        const uint32_t size = (uint32_t)looks_u(&f, at + 12, 4, &bad), first = (uint32_t)looks_u(&f, at + 16, 4, &bad);
        const uint32_t count = (uint32_t)looks_u(&f, at + 20, 4, &bad);
        if (!s) m->head = size;
        for (uint64_t i = first; i < (uint64_t)first + count && !bad; i++) {
            const uint64_t e = entries + 8 * i;
            const uint32_t from = (uint32_t)looks_u(&f, e, 4, &bad), repeat = (uint32_t)looks_u(&f, e + 4, 2, &bad);
            const uint32_t run = (uint32_t)looks_u(&f, e + 6, 1, &bad), skip = (uint32_t)looks_u(&f, e + 7, 1, &bad);
            for (uint32_t r = 0; r < repeat && run && !bad; r++)
                for (uint32_t k = 0; k < run; k++) {
                    const uint64_t p = from + 8ull * (r * ((uint64_t)run + skip) + k);
                    if (p + 8 > m->end || m->npointers > f.n / 4) { bad = 1; break; }   /* (more than fit: the table repeats itself) */
                    if (m->npointers == cap) {
                        LooksPointer *more = (LooksPointer *)realloc(m->pointers, sizeof *more * (cap = cap ? cap * 2 : 1024));
                        if (!more) { bad = 1; break; }
                        m->pointers = more;
                    }
                    m->pointers[m->npointers++] = (LooksPointer){(uint32_t)p, s};
                }
        }
    }
    if (bad) { looks_model_free(m); return 0; }
    if (m->npointers) qsort(m->pointers, m->npointers, sizeof *m->pointers, looks_by_place);
    for (size_t i = 1; i < m->npointers; i++)
        if (m->pointers[i].at == m->pointers[i - 1].at) { looks_model_free(m); return 0; }   /* (one place named twice) */
    m->starts = (uint32_t *)malloc(sizeof *m->starts * (m->npointers + 1));
    if (!m->starts) { looks_model_free(m); return 0; }
    m->starts[m->nstarts++] = m->head;
    for (size_t i = 0; i < m->npointers; i++)
        if (!m->pointers[i].section) {
            const uint64_t to = looks_u(&f, m->pointers[i].at, 8, &bad);
            if (to > f.n) { looks_model_free(m); return 0; }
            m->starts[m->nstarts++] = (uint32_t)to;
        }
    qsort(m->starts, m->nstarts, sizeof *m->starts, looks_by_number);
    return 1;
}

/* where the record that starts at a place ends: where the next one starts */
static uint32_t looks_record_end(const LooksModel *m, uint32_t at) {
    size_t lo = 0, hi = m->nstarts;
    while (lo < hi) {
        const size_t mid = (lo + hi) / 2;
        if (m->starts[mid] <= at) lo = mid + 1;
        else hi = mid;
    }
    return lo < m->nstarts ? m->starts[lo] : at;
}
static size_t looks_first_pointer(const LooksModel *m, uint32_t at) {
    size_t lo = 0, hi = m->npointers;
    while (lo < hi) {
        const size_t mid = (lo + hi) / 2;
        if (m->pointers[mid].at < at) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

/* The two records and all they point to hold the same, wherever each file has them. Two records already compared are not
   looked at again, so records that point at each other end */
typedef struct { uint32_t a, b; } LooksPair;
typedef struct { LooksPair *seen, *todo; size_t cap, n, ntodo, captodo; } LooksPairs;
static int looks_note(LooksPairs *p, uint32_t a, uint32_t b) {   /* 0: no memory */
    if ((p->n + 1) * 2 > p->cap) {
        const size_t old = p->cap;
        LooksPair *was = p->seen;
        p->cap = old ? old * 2 : 4096, p->n = 0;
        p->seen = (LooksPair *)calloc(p->cap, sizeof *p->seen);
        if (!p->seen) { p->seen = was, p->cap = old; return 0; }
        for (size_t i = 0; i < old; i++)
            if (was[i].a | was[i].b) {
                size_t j = (was[i].a * 0x9e3779b97f4a7c15ull ^ was[i].b * 0xc2b2ae3d27d4eb4full) >> 20 & (p->cap - 1);
                while (p->seen[j].a | p->seen[j].b) j = (j + 1) & (p->cap - 1);
                p->seen[j] = was[i], p->n++;
            }
        free(was);
    }
    size_t j = (a * 0x9e3779b97f4a7c15ull ^ b * 0xc2b2ae3d27d4eb4full) >> 20 & (p->cap - 1);
    for (; p->seen[j].a | p->seen[j].b; j = (j + 1) & (p->cap - 1))
        if (p->seen[j].a == a && p->seen[j].b == b) return 1;
    if (p->ntodo == p->captodo) {
        LooksPair *more = (LooksPair *)realloc(p->todo, sizeof *more * (p->captodo ? p->captodo * 2 : 1024));
        if (!more) return 0;
        p->todo = more, p->captodo = p->captodo ? p->captodo * 2 : 1024;
    }
    p->seen[j] = p->todo[p->ntodo++] = (LooksPair){a, b}, p->n++;
    return 1;
}
static int looks_records(const LooksModel *m, const LooksModel *n, uint32_t a, uint32_t b, uint32_t a_end, uint32_t b_end, LooksPairs *p) {
    if (a_end < a || b_end < b || a_end > m->f.n || b_end > n->f.n) return 0;
    size_t i = looks_first_pointer(m, a), j = looks_first_pointer(n, b);
    const uint32_t la = a_end - a, lb = b_end - b;
    for (uint32_t at = 0; at < la || at < lb;) {
        const int pa = i < m->npointers && m->pointers[i].at == a + at && at < la, pb = j < n->npointers && n->pointers[j].at == b + at && at < lb;
        if (pa || pb) {
            int bad = 0;
            const uint64_t to = pa ? looks_u(&m->f, a + at, 8, &bad) : 0, other = pb ? looks_u(&n->f, b + at, 8, &bad) : 0;
            const int goes = to && !m->pointers[i].section, there = other && !n->pointers[j].section;
            if (bad || goes != there || (!pa && at < la && looks_u(&m->f, a + at, 8, &bad)) || (!pb && at < lb && looks_u(&n->f, b + at, 8, &bad)))
                return 0;
            if (goes && !looks_note(p, (uint32_t)to, (uint32_t)other)) return 0;
            i += (size_t)pa, j += (size_t)pb, at += 8;
            continue;
        }
        if ((at < la ? m->f.d[a + at] : 0) != (at < lb ? n->f.d[b + at] : 0)) return 0;   /* (zeros at the end: padding) */
        at++;
    }
    return 1;
}

/* a dictionary's names, in the order of its table's records */
static uint32_t looks_names(const LooksFile *f, uint64_t at, int *bad) {
    const uint32_t n = at ? (uint32_t)looks_u(f, at + 4, 4, bad) : 0;
    if (n && !looks_in(f, at + 0x20, 16ull * n)) *bad = 1;
    return *bad ? 0 : n;
}
static LooksName looks_name(const LooksFile *f, uint64_t at, uint32_t i, int *bad) {
    return looks_text(f, looks_u(f, at + 0x20 + 16ull * i, 8, bad), bad);
}
static int64_t looks_named_in(const LooksFile *f, uint64_t names, uint32_t count, LooksName s, int *bad) {   /* (the last of that name) */
    for (uint32_t i = count; i-- > 0;)
        if (looks_named(looks_name(f, names, i, bad), s)) return i;
    return -1;
}

static float looks_float(const uint8_t *p) { float v; memcpy(&v, p, 4); return v; }
static LooksName looks_bone(const LooksFile *f, uint64_t first, uint32_t i, int *bad) {
    return looks_text(f, looks_u(f, first + 0x58ull * i, 8, bad), bad);
}
static LooksName looks_parent(const LooksFile *f, uint64_t first, uint32_t i, int *bad) {
    const int parent = (int16_t)looks_u(f, first + 0x58ull * i + 0x22, 2, bad);
    const LooksName none = {NULL, 0};
    return parent >= 0 && (uint32_t)parent < i ? looks_bone(f, first, (uint32_t)parent, bad) : none;
}
/* the mod's models have the game's bones in their places */
static int looks_same_bones(const LooksModel *m, const LooksModel *n) {
    int bad = 0;
    const LooksFile *f = &m->f, *g = &n->f;
    const uint64_t table = looks_u(f, 0x28, 8, &bad), names = looks_u(f, 0x30, 8, &bad);
    const uint64_t own_table = looks_u(g, 0x28, 8, &bad), own_names = looks_u(g, 0x30, 8, &bad);
    const uint32_t count = looks_names(f, names, &bad), own_count = looks_names(g, own_names, &bad);
    for (uint32_t i = 0; i < count && !bad; i++) {
        const int64_t k = looks_named_in(g, own_names, own_count, looks_name(f, names, i, &bad), &bad);
        const uint64_t at = table + 0x78ull * i, own = own_table + 0x78ull * (uint64_t)(k < 0 ? 0 : k);
        if (k < 0 || !looks_in(f, at, 0x78) || !looks_in(g, own, 0x78) || memcmp(f->d + at, "FMDL", 4) || memcmp(g->d + own, "FMDL", 4)) return 0;
        const uint64_t bones = looks_u(f, at + 0x18, 8, &bad), own_bones = looks_u(g, own + 0x18, 8, &bad);
        const uint32_t nb = (uint32_t)looks_u(f, bones + 0x38, 2, &bad), no = (uint32_t)looks_u(g, own_bones + 0x38, 2, &bad);
        const uint64_t first = looks_u(f, bones + 0x10, 8, &bad), own_first = looks_u(g, own_bones + 0x10, 8, &bad);
        if (bad || !looks_in(f, first, 0x58ull * nb) || !looks_in(g, own_first, 0x58ull * no)) return 0;
        for (uint32_t b = 0; b < nb && !bad; b++) {
            const LooksName name = looks_bone(f, first, b, &bad);
            int64_t o = no;
            while (--o >= 0 && !looks_named(looks_bone(g, own_first, (uint32_t)o, &bad), name)) {}
            if (o < 0 || !looks_named(looks_parent(f, first, b, &bad), looks_parent(g, own_first, (uint32_t)o, &bad))) return 0;
            for (int v = 0; v < 10; v++) {   /* (its scale, turn and place) */
                const double d = (double)looks_float(f->d + first + 0x58ull * b + 0x30 + 4 * v) -
                                 (double)looks_float(g->d + own_first + 0x58ull * (uint64_t)o + 0x30 + 4 * v);
                if (!(d <= 0.002 && d >= -0.002)) return 0;
            }
        }
    }
    return !bad;
}

/* the mod's model file moves like the game's */
static int looks_model(LooksFile mod, LooksFile own) {
    /* {the kind, the place of its table, of its names, a record's size, the frame count's place when only that counts}: a
       skeleton's movement has to be the same; what a material does and which parts show, only as long */
    static const struct { const char *kind; uint32_t table, names, size, frames; } kinds[] = {
        {"FSKA", 0x58, 0x60, 0x50, 0}, {"FMAA", 0x68, 0x70, 0x70, 0x58}, {"FBVS", 0x78, 0x80, 0x60, 0x50}};
    LooksModel m, n;
    LooksPairs p;
    memset(&p, 0, sizeof p);
    if (!looks_model_open(&m, mod)) return 0;
    if (!looks_model_open(&n, own)) { looks_model_free(&m); return 0; }
    int same = looks_same_bones(&m, &n), bad = 0;
    for (size_t k = 0; same && k < sizeof kinds / sizeof *kinds; k++) {
        const uint64_t table = looks_u(&mod, kinds[k].table, 8, &bad), names = looks_u(&mod, kinds[k].names, 8, &bad);
        const uint64_t own_table = looks_u(&own, kinds[k].table, 8, &bad), own_names = looks_u(&own, kinds[k].names, 8, &bad);
        const uint32_t count = looks_names(&mod, names, &bad), own_count = looks_names(&own, own_names, &bad), size = kinds[k].size;
        for (uint32_t i = 0; same && i < own_count && !bad; i++)
            same = looks_named_in(&mod, names, count, looks_name(&own, own_names, i, &bad), &bad) >= 0;
        for (uint32_t i = 0; same && i < count && !bad; i++) {
            const int64_t o = looks_named_in(&own, own_names, own_count, looks_name(&mod, names, i, &bad), &bad);
            const uint64_t a = table + (uint64_t)size * i, b = own_table + (uint64_t)size * (uint64_t)(o < 0 ? 0 : o);
            if (o < 0 || !looks_in(&mod, a, size) || !looks_in(&own, b, size) || memcmp(mod.d + a, kinds[k].kind, 4) || memcmp(own.d + b, kinds[k].kind, 4))
                same = 0;
            else if (kinds[k].frames) same = !memcmp(mod.d + a + kinds[k].frames, own.d + b + kinds[k].frames, 4);
            else {
                same = looks_records(&m, &n, (uint32_t)a, (uint32_t)b, (uint32_t)a + size, (uint32_t)b + size, &p);
                while (same && p.ntodo) {
                    const LooksPair next = p.todo[--p.ntodo];
                    same = looks_records(&m, &n, next.a, next.b, looks_record_end(&m, next.a), looks_record_end(&n, next.b), &p);
                }
            }
        }
        if (bad) same = 0;
    }
    free(p.seen), free(p.todo);
    looks_model_free(&m), looks_model_free(&n);
    return same;
}

/* a SARC archive's file i: 0 when there is none */
static int looks_member(LooksFile f, uint32_t i, LooksName *name, LooksFile *out) {
    int bad = 0;
    const uint64_t head = looks_u(&f, 4, 2, &bad), data = looks_u(&f, 12, 4, &bad);
    if (bad || !looks_in(&f, head, 12) || memcmp(f.d, "SARC", 4) || memcmp(f.d + head, "SFAT", 4)) return 0;
    const uint32_t count = (uint32_t)looks_u(&f, head + 6, 2, &bad);
    const uint64_t e = head + looks_u(&f, head + 4, 2, &bad) + 16ull * i, texts = head + looks_u(&f, head + 4, 2, &bad) + 16ull * count + 8;
    if (i >= count) return 0;
    const uint64_t s = texts + 4 * (looks_u(&f, e + 4, 4, &bad) & 0xffffff);
    const uint64_t from = data + looks_u(&f, e + 8, 4, &bad), to = data + looks_u(&f, e + 12, 4, &bad);
    if (bad || from > to || to > f.n || s >= f.n) return 0;
    const uint8_t *stop = (const uint8_t *)memchr(f.d + s, 0, f.n - s);
    if (!stop) return 0;
    *name = (LooksName){f.d + s, (uint32_t)(stop - f.d - s)};
    *out = (LooksFile){f.d + from, (size_t)(to - from)};
    return 1;
}
static uint32_t looks_members(LooksFile f) {   /* how many, 0 for a file that is not a whole archive */
    LooksName s;
    LooksFile x;
    int bad = 0;
    if (f.n < 0x20 || memcmp(f.d, "SARC", 4) || f.d[6] != 0xff || f.d[7] != 0xfe) return 0;
    const uint32_t count = (uint32_t)looks_u(&f, looks_u(&f, 4, 2, &bad) + 6, 2, &bad);
    for (uint32_t i = 0; i < count; i++) if (!looks_member(f, i, &s, &x)) return 0;
    return bad ? 0 : count;
}

/* key: the file's RomFS path, lower case. own.d NULL: the game has no such file. Both unpacked (.zs) */
static int mod_looks_in(const char *key, LooksFile mod, LooksFile own, int depth) {
    if (own.d && mod.n == own.n && !memcmp(mod.d, own.d, mod.n)) return 1;
    const int anything = !strncmp(key, "effect/", 7) || !strncmp(key, "env/", 4);
    if (!anything && strncmp(key, "layout/", 7) && strncmp(key, "model/", 6)) return 0;
    if (mod.n >= 4 && !memcmp(mod.d, "SARC", 4)) {
        const uint32_t count = looks_members(mod), theirs = own.d ? looks_members(own) : 0;
        if (!count || depth > 4) return 0;
        for (uint32_t i = 0; i < count; i++) {
            LooksName name, other;
            LooksFile f, g = {NULL, 0};
            if (!looks_member(mod, i, &name, &f)) return 0;
            uint32_t k = 0;
            while (k < theirs && !(looks_member(own, (i + k) % theirs, &other, &g) && looks_named(name, other))) k++;   /* (most often at the same place) */
            if (k == theirs) g = (LooksFile){NULL, 0};
            if (!mod_looks_in(key, f, g, depth + 1)) return 0;
        }
        return 1;
    }
    if (anything) return 1;
    if (mod.n < 4) return 0;
    if (!memcmp(mod.d, "BNTX", 4) || !memcmp(mod.d, "FLYT", 4) || !memcmp(mod.d, "FLAN", 4)) return 1;
    return own.d && looks_model(mod, own);
}
static int mod_looks(const char *key, const uint8_t *mod, size_t mod_n, const uint8_t *own, size_t own_n) {
    return mod && mod_looks_in(key, (LooksFile){mod, mod_n}, (LooksFile){own, own_n}, 0);
}
#endif
