/* The room keyboard and picture browser use the same controller semantics. */
#pragma once
#include "../gpu/vk/vk_api.h"

int hos_sdl_pads_player(int, uint64_t *, int32_t[4]);
int hos_binding(int, int, int);
enum { WMP_LEFT, WMP_RIGHT, WMP_UP, WMP_DOWN, WMP_OK, WMP_BACK, WMP_START, WMP_ZOOM_OUT, WMP_ZOOM_IN, WMP_RESET };
typedef struct { uint64_t held, due, zoom_due; int armed, dir, zoom_dir; } WonderModalPad;
static inline int wonder_modal_mapped(int button, int fallback) {
    int pad = hos_binding(HOS_BIND_PAD, button, 0);
    return pad >= 0 && pad < 32 ? pad : fallback;
}
static inline uint64_t wonder_modal_raw(void) {
    uint64_t raw = 0; int32_t stick[4] = {0};
    for (int p = 0; p < 4; ++p) hos_sdl_pads_player(p, &raw, stick);
    if (stick[0] < -20000) raw |= 1ull << HOS_PAD_LEFT;
    if (stick[0] > 20000) raw |= 1ull << HOS_PAD_RIGHT;
    if (stick[1] > 20000) raw |= 1ull << HOS_PAD_UP;
    if (stick[1] < -20000) raw |= 1ull << HOS_PAD_DOWN;
    return raw & ~(1ull << HOS_PAD_GUIDE);
}
static inline unsigned wonder_modal_input(WonderModalPad *s, uint64_t now) {
    const uint64_t raw = wonder_modal_raw();
    if (!s->armed) {
        s->armed = !raw; s->held = raw; s->dir = -1;
        return 0;
    }
    const uint64_t press = raw & ~s->held;
    s->held = raw;
    unsigned out = 0;
    const int ok = wonder_modal_mapped(HOS_SW_A, HOS_PAD_EAST), back = wonder_modal_mapped(HOS_SW_B, HOS_PAD_SOUTH);
    static const unsigned dirs[] = {HOS_PAD_LEFT, HOS_PAD_RIGHT, HOS_PAD_UP, HOS_PAD_DOWN};
    int dir = -1;
    for (int d = 0; d < 4; ++d) if ((raw >> dirs[d]) & 1u) dir = d;
    if (dir < 0) s->dir = -1;
    else if (dir != s->dir || now >= s->due) {
        s->due = now + (dir != s->dir ? 350u : 90u);
        s->dir = dir;
        out |= 1u << dir;
    }
    if ((press >> ok) & 1u) out |= 1u << WMP_OK;
    if ((press >> back) & 1u) out |= 1u << WMP_BACK;
    if ((press >> HOS_PAD_START) & 1u) out |= 1u << WMP_START;
    const int l = wonder_modal_mapped(HOS_SW_L,HOS_PAD_LSHOULDER), r = wonder_modal_mapped(HOS_SW_R,HOS_PAD_RSHOULDER);
    const int zl = wonder_modal_mapped(HOS_SW_ZL,HOS_PAD_LTRIGGER), zr = wonder_modal_mapped(HOS_SW_ZR,HOS_PAD_RTRIGGER);
    const uint64_t reserved = (1ull << ok) | (1ull << back);
    const uint64_t lo = ((1ull << l) | (1ull << zl)) & ~reserved, hi = ((1ull << r) | (1ull << zr)) & ~reserved;
    const int zoom = !!(raw & hi) - !!(raw & lo);
    if (!zoom) s->zoom_dir=0;
    else if (zoom != s->zoom_dir || now >= s->zoom_due) {
        s->zoom_due=now+(zoom != s->zoom_dir ? 350u : 90u); s->zoom_dir=zoom;
        out |= 1u << (zoom>0 ? WMP_ZOOM_IN : WMP_ZOOM_OUT);
    }
    const int reset = wonder_modal_mapped(HOS_SW_X,HOS_PAD_NORTH);
    if ((press & ~reserved) >> reset & 1u) out |= 1u << WMP_RESET;
    return out;
}
