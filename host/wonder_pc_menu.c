/* (Wondershot) PC Settings in the game's own Options screen: the hooks the lifted code calls (nx2/oot_patches.py,
   WONDER_PCM_SITES). UIOptionScreen (vtable 0x837b4f40, Switch 2 main module) is the one Options screen of the world map's
   main menu and of a course's pause menu; every hook returns at once for any other screen.

   The screen's layout used here (statically traced, checked at run time): its slide list at +0x690, the
   selected row's parts at +0x698 (a row's stock option index at parts +0x248), the 14 current option values at +0x6a0 and the
   14 values it opened with at +0x6d8, eight input flags at +0x710 (Back, Left, Right, Next, Up, Down, MoveToOk, Default), its
   state machine at +0x718 and the state it asks for at +0x760. A text box: its UTF-16 text at +0xd8, capacity +0x110 and length
   +0x112 (u16), flags +0x114.

   The slide list: its row pages (one part each) at [+0x60], +0x58 of them, each showing position [page+0x38] with its part at
   [page+0x98]; its entries at [+0x70] (+0x68 of room, +0x98 in use), each entry's option at +8 and its icon frame (a float) at
   +0xc. A part that scrolls into view is bound again (f_8144f100), so a part shows any row over time.

   The PC Settings row (nx2/oot_patches.py, WONDER_PCR_EDITS): the list's entries are made with room for PCM_MAX_ROWS, the stock
   options 0..13 move to positions 1..14, and position 0 is option PCM_ROW (14), the host's. hos_pcm_top says the list has it;
   the lifted code's places that name a position read hos_pcm_last and hos_pcm_flower. Its row takes no Left or Right, and A on
   it opens PC Settings.

   PC Settings' pages (the Insert menu's settings, through the Vulkan back end: vk_api.h MkwVkRenderer pc_menu_*) are drawn in
   the same list: the list is filled again with the page's rows (options PCM_ID + their index), each part bound to one gets the
   row's texts, and the screen's own state 4 (as Down from its OK button) shows the list from its top with the cursor on its
   first row. A page is changed from the screen's update (hos_pcm_frame), never from inside its input. B goes back a page, and
   from the category list to the game's own list. hos_pcm_custom is 1 while a page of PC Settings is shown. */
#include "hos.h"
#include "../gpu/vk/vk_api.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* (host/rx_backend.c) */
const char *rx_pc_menu_title(int page);
int rx_pc_menu_item(int page, int index, MkwVkPcItem *out);
int rx_pc_menu_locate(int page, const char *key, int *index);
int rx_pc_menu_input(int page, int index, int input, int *open);
void rx_pc_menu_save(void);
int rx_pc_menu_text(int page, int index, const char *text);
int rx_pc_menu_listen(void);
int rx_pc_menu_ask_restart(void);
extern int hos_plain_texts;   /* nn_applet.c */
int hos_text_input(const char *title, const char *guide, const char *initial, unsigned maximum, int hex, char *out,
                   size_t cap);   /* nn_swkbd.c */

enum { PCM_OPTION_VTABLE = 0x837b4f40u, PCM_ROW = 14, PCM_STOCK_ROWS = 14, PCM_ID = 0x100, PCM_MAX_ROWS = 64 };
enum { PCM_KEY_UP = 0, PCM_KEY_DOWN = 1, PCM_KEY_LEFT = 2, PCM_KEY_RIGHT = 3, PCM_KEY_A = 4, PCM_KEY_B = 5, PCM_KEY_X = 6 };
enum { PCM_STOCK = -1000 };   /* (the page shown: the game's own list) */
enum { PCM_STATE_TOP = 4 };   /* (the screen's state that shows the list from its top, the cursor on its first row) */

/* The game's functions called here */
#define PCM_F_POPULATE 0x8144fb20ull   /* (x0 the screen) the list's entries filled, the list shown from its start */
#define PCM_F_FOCUS 0x823e8940ull      /* (x0 the list, w1 a position, w2 0) the cursor to a row shown now: w0 1, else 0 */
#define PCM_F_INVALIDATE 0x8039aa80ull /* (x0 the list) its pages given up, bound again at its next update (+0xd9) */
#define PCM_F_SCROLL 0x80572130ull     /* (x0 the list, w1 the first position shown, w2 0, w3 0, w4 1) */
#define PCM_F_INVALID 0x813a6bb0ull    /* (x0 a part, w1 1 usable, 0 greyed: its Invalid animation) */
/* The screen's sounds (UI_Option's events, by their names in the game's strings; the screen's virtual +0x290) */
#define PCM_SND_DECIDE 0x82b83c1eull   /* "button_decide" */
#define PCM_SND_BACK 0x82b8c24bull     /* "KEY_B" */
#define PCM_SND_LEFT 0x82c636cfull     /* "button_slide_l" */
#define PCM_SND_RIGHT 0x82bdb007ull    /* "button_slide_r" */
#define PCM_SND_REFUSE 0x82c43295ull   /* "button_noeffect" */
#define PCM_SND_DEFAULT 0x82c0b21bull  /* "KEY_X" */

int hos_pcm_top;               /* (1 while the Options list has the PC Settings row: the lifted code reads it) */
int hos_pcm_custom;            /* (1 while the list shows a page of PC Settings) */
uint32_t hos_pcm_last = 13;    /* (the list's last position) */
uint32_t hos_pcm_flower = 7;   /* (Talking Flower Dialogue's language row's position; none on PC Settings' pages) */

static volatile uint64_t pcm_screen;   /* (the Options screen open now, 0 none) */

/* The page shown (PCM_STOCK, MKWVK_PCM_LIST, a category or a page a row opens), its rows, the pages it was opened from (and the
   row on each), the page asked for (shown at the screen's next update), the row the cursor is to go to once it is shown, and
   the way the cursor last went (a heading is passed over that way) */
static int pcm_page = PCM_STOCK, pcm_count;
static struct { int page, pos, top; } pcm_stack[8];   /* (top: the list's scroll as the page was left, -1 not known) */
static int pcm_depth;
static int pcm_fresh_page;   /* (pcm_switch: another page shown, its row's highlight to be played) */
static int pcm_queued, pcm_go_page, pcm_go_pos, pcm_go_top = -1;   /* (pcm_go_top: the list's scroll kept, -1 none) */
static int pcm_focus_want = -1, pcm_focus_step, pcm_focus_tries;
/* (the list scrolled for a page shown again: the first row it is to show, the cursor put on its row only once it shows it; then
   the row the cursor is to stay on and the frames it is checked for, as the list's rows are its pages, used again while it
   scrolls: a page focused before the scroll ended showed another row once it had) */
static int pcm_focus_top = -1, pcm_hold_row = -1, pcm_hold_frames, pcm_rebind_at_cursor, pcm_skip_calls, pcm_skip_wait;
static int pcm_skip_dir;
/* (the row the cursor is on, by its key and its page index: when rows shown above it change underneath it, as live HDR
   hides or shows them when the handover completes, the cursor follows the row to its new index) */
static char pcm_cursor_key[48];
static int pcm_cursor_at = -1;

/* (not in an Online Campaign session: every PC's Options follow the same presses there, and one player would set all the others'
   PCs. The Insert menu is each PC's own. But the achievements' pages are there: they have the same rows on every PC, and
   nothing on them is set in a session) */
int hos_coop_session(void);
static int pcm_ach_asked, pcm_ach_direct;   /* (the Achievements button pressed; 1 while the screen it opened is open) */
void hos_pcm_ach_ask(void) { pcm_ach_asked = 1; }   /* (wonder_quit_button.c) */
static int pcm_is_options(Ctx *c, uint64_t screen) {
    return screen && (!hos_coop_session() || pcm_ach_direct) && recomp_load64(c, screen) == PCM_OPTION_VTABLE;
}

/* A function of the game's, called from here: x0..x4, its w0/x0 back. The caller's registers are kept */
static uint64_t pcm_call(Ctx *c, uint64_t fn, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
    A64Fn f = fn ? a64_lookup(fn) : 0;
    if (!f) return 0;
    const Ctx saved = *c;
    c->x[0] = a0, c->x[1] = a1, c->x[2] = a2, c->x[3] = a3, c->x[4] = a4;
    c->x[30] = 0;
    f(c);
    const uint64_t r = c->x[0];
    *c = saved;
    return r;
}
static void pcm_sound(Ctx *c, uint64_t screen, uint64_t event) {
    const uint64_t vt = recomp_load64(c, screen);
    if (vt) pcm_call(c, recomp_load64(c, vt + 0x290), screen, event, 0, 0, 0);
}

/* Something opened or pressed: what the game's own OK button plays here, its two events in their order (the button's own, then
   any button's). The second alone, asked of the screen, was another sound than a press in the game's menus */
static void pcm_sound_decide(Ctx *c, uint64_t screen) {
    static const char own[] = "L_CmnBtn_decide";
    static uint64_t name;
    if (!name && (name = hos_sys_alloc(sizeof own, 16)) != 0)
        for (size_t i = 0; i < sizeof own; i++) recomp_store8(c, name + i, (uint8_t)own[i]);
    if (name) pcm_sound(c, screen, name);
    pcm_sound(c, screen, PCM_SND_DECIDE);
}
/* (f_80779ce0: a button's animation event as a sound, "_on" the cursor's move to it) 1: not played. The cursor put on a row by
   the host as it shows a page is no move of the player's: the game's lists open without one */
static int pcm_quiet;   /* (1 from a page shown until the player's Up or Down) */
int hos_pcm_quiet(Ctx *c, uint64_t screen, uint64_t event) {
    if (!pcm_quiet || !event || !pcm_is_options(c, screen)) return 0;
    return recomp_load8(c, event) == '_' && recomp_load8(c, event + 1) == 'o' && recomp_load8(c, event + 2) == 'n' &&
           recomp_load8(c, event + 3) == 0;
}

/* The option of the row the cursor is on, -1 none (the OK button) */
static int pcm_focused_option(Ctx *c, uint64_t screen) {
    const uint64_t part = recomp_load64(c, screen + 0x698);
    return part ? (int)recomp_load32(c, part + 0x248) : -1;
}
/* The rows of a page (at most PCM_MAX_ROWS) */
static int pcm_page_count(int page) {
    MkwVkPcItem it;
    int n = 0;
    while (n < PCM_MAX_ROWS && rx_pc_menu_item(page, n, &it)) n++;
    return n;
}

/* (f_8144fb20) The number of entries the list is asked for: a page's rows, or 15 when its room was made for the PC Settings
   row (f_8056df80), else the game's 14 */
uint64_t hos_pcm_rows(Ctx *c, uint64_t screen) {
    const uint64_t list = pcm_is_options(c, screen) ? recomp_load64(c, screen + 0x690) : 0;
    const int32_t room = list ? (int32_t)recomp_load32(c, list + 0x68) : 0;
    if (pcm_page != PCM_STOCK && room >= PCM_MAX_ROWS) {
        int n = pcm_page_count(pcm_page);
        if (n < 1) n = 1;
        pcm_count = n, hos_pcm_custom = 1, hos_pcm_top = 0;
        hos_pcm_last = (uint32_t)(n - 1), hos_pcm_flower = 0xffffu;
        return (uint64_t)n;
    }
    pcm_page = PCM_STOCK, hos_pcm_custom = 0;
    hos_pcm_top = room >= PCM_STOCK_ROWS + 1;
    hos_pcm_last = hos_pcm_top ? 14 : 13, hos_pcm_flower = hos_pcm_top ? 8 : 7;
    return hos_pcm_top ? PCM_STOCK_ROWS + 1 : PCM_STOCK_ROWS;
}
/* (f_814500e0, the focus callback, before the select animation) 1 when the newly focused part shows a heading of a PC Settings
   page: no yellow highlight on it (the cursor goes on to the row under it) */
int hos_pcm_heading_part(Ctx *c, uint64_t screen, uint64_t part) {
    if (!hos_pcm_custom || !part || !pcm_is_options(c, screen)) return 0;
    MkwVkPcItem it;
    /* (a page just shown, the cursor not yet put on its row by pcm_cursor: the game's own focus is on the page's first row,
       whose part still has the option of the page before (bound again later), so a heading there was not seen as one and
       flashed yellow, High FPS and latency on Performance) */
    if (pcm_focus_want >= 0 && rx_pc_menu_item(pcm_page, 0, &it) && it.kind == MKWVK_PCM_HEADING) return 1;
    const int option = (int)recomp_load32(c, part + 0x248);
    return option >= PCM_ID && rx_pc_menu_item(pcm_page, option - PCM_ID, &it) && it.kind == MKWVK_PCM_HEADING;
}
/* (hos_pcm_key) Whether the focused row is the list's last: 1 yes, 0 no, -1 the list as the game made it. Down there gives the
   cursor to OK by the screen's event 3 (f_8144e8d0: 0x715), which never comes with the room for 64 rows the PC Settings row
   gives the list (its test, by the list's pages, assumes more rows than pages); the key handler sets the flag itself */
static int hos_pcm_down_last(Ctx *c, uint64_t screen) {
    if ((!hos_pcm_top && !hos_pcm_custom) || !pcm_is_options(c, screen)) return -1;
    const int option = pcm_focused_option(c, screen);
    const int last = hos_pcm_custom ? PCM_ID + pcm_count - 1 : PCM_STOCK_ROWS - 1;   /* (stock: option 13 at position 14) */
    return option == last;
}
/* (f_8144fb20, after its entries are written) A page's rows: options PCM_ID + their index. Else each entry's option and icon
   frame (8 bytes at +8) one position down, and the PC Settings row at position 0 */
void hos_pcm_shift(Ctx *c, uint64_t screen) {
    if (!pcm_is_options(c, screen)) return;
    const uint64_t list = recomp_load64(c, screen + 0x690);
    const uint64_t entries = list ? recomp_load64(c, list + 0x70) : 0;
    if (!entries) return;
    if (hos_pcm_custom) {
        for (int i = 0; i < pcm_count; i++) {
            const uint64_t e = recomp_load64(c, entries + 8ull * (unsigned)i);
            if (!e) return;
            recomp_store32(c, e + 8, PCM_ID + (uint32_t)i);
            recomp_store32(c, e + 0xc, 0x40a00000u);   /* (icon frame 5.0f: a row of the plain kind; its icon drawn blank) */
        }
        return;
    }
    if (!hos_pcm_top) return;
    for (int i = PCM_STOCK_ROWS; i >= 0; i--)
        if (!recomp_load64(c, entries + 8ull * (unsigned)i)) return;   /* (an entry missing: no PC Settings row) */
    for (int i = PCM_STOCK_ROWS; i >= 1; i--) {
        const uint64_t to = recomp_load64(c, entries + 8ull * (unsigned)i);
        const uint64_t from = recomp_load64(c, entries + 8ull * (unsigned)(i - 1));
        recomp_store64(c, to + 8, recomp_load64(c, from + 8));
    }
    const uint64_t top = recomp_load64(c, entries);
    recomp_store32(c, top + 8, PCM_ROW);
    recomp_store32(c, top + 0xc, 0x40a00000u);   /* (icon frame 5.0f: the member list's, a neutral one) */
}

/* A layout's panes (LOptionParts, and the screen's own): the layout's root pane [layout+0x18]; a pane's children are a list
   from [pane+0x28] that ends at pane+0x20, each link 8 into its pane, the next link at [link+8]; a pane's name at +0xb0. A pane's
   visibility is bit 0 of +0x58. */
/* (a guest heap address the game has in use, 8-aligned: what a pane pointer must be before it is read) */
static int pcm_ptr_ok(uint64_t p) {
    return p >= HOS_HEAP_BASE && p + 0x100 <= HOS_HEAP_BASE + hos_heap_size && !(p & 7);
}
static uint64_t pcm_pane(Ctx *c, uint64_t pane, const char *name, int depth) {
    if (!pcm_ptr_ok(pane) || depth > 12) return 0;
    char n[25];
    for (int i = 0; i < 24; i++) n[i] = (char)recomp_load8(c, pane + 0xb0 + (unsigned)i);
    n[24] = 0;
    if (strcmp(n, name) == 0) return pane;
    const uint64_t end = pane + 0x20;
    int guard = 0;
    for (uint64_t link = recomp_load64(c, pane + 0x28); pcm_ptr_ok(link) && link != end && guard < 256; link = recomp_load64(c, link + 8), guard++) {
        const uint64_t found = pcm_pane(c, link - 8, name, depth + 1);
        if (found) return found;
    }
    return 0;
}
static uint64_t pcm_part_pane(Ctx *c, uint64_t part, const char *name) {
    const uint64_t layout = recomp_load64(c, part + 0x20);
    return pcm_ptr_ok(layout) ? pcm_pane(c, recomp_load64(c, layout + 0x18), name, 0) : 0;
}
uint64_t hos_pcm_part_pane(Ctx *c, uint64_t part, const char *name) {   /* (host/wonder_second.c: a life counter's face) */
    return pcm_ptr_ok(part) ? pcm_part_pane(c, part, name) : 0;
}
static void pcm_show(Ctx *c, uint64_t part, const char *name, int shown) {
    const uint64_t pane = pcm_part_pane(c, part, name);
    if (!pane) return;
    const uint32_t flags = (uint32_t)recomp_load8(c, pane + 0x58);
    recomp_store8(c, pane + 0x58, shown ? (flags | 1u) : (flags & ~1u));
}

/* The text boxes given a text here, their glyphs still to be put in the font's texture cache: the game does that for a box its
   own texts are set in (its font frame, f_80089560, gives each box queued there to f_802841e0); a box given a text here is
   handed to f_802841e0 from that frame too (hos_pcm_font_frame), else a letter no text of the game's on screen has is drawn
   blank */
#define PCM_F_GLYPHS 0x802841e0ull   /* (x0 a text box, x1 the font frame's object) its text's glyphs registered */
static uint64_t pcm_glyph_boxes[128];
static int pcm_glyph_n;
static volatile int pcm_glyph_lock;
static void pcm_glyph_lock_take(void) {
    while (__atomic_exchange_n(&pcm_glyph_lock, 1, __ATOMIC_ACQUIRE)) { }
}
static void pcm_glyph_lock_give(void) { __atomic_store_n(&pcm_glyph_lock, 0, __ATOMIC_RELEASE); }
static void pcm_glyph_queue(uint64_t box) {
    pcm_glyph_lock_take();
    int found = 0;
    for (int i = 0; i < pcm_glyph_n && !found; i++) found = pcm_glyph_boxes[i] == box;
    if (!found && pcm_glyph_n < (int)(sizeof pcm_glyph_boxes / sizeof *pcm_glyph_boxes)) pcm_glyph_boxes[pcm_glyph_n++] = box;
    pcm_glyph_lock_give();
}
/* (f_80089560, the font frame: x0 its object) The queued boxes' glyphs registered, as the frame does its own queue's */
void hos_pcm_font_frame(Ctx *c, uint64_t frame) {
    if (!pcm_glyph_n || !pcm_ptr_ok(frame)) return;
    /* (only when the frame itself goes on to its queue: not while it loads, +61, or resets, +62) */
    if (recomp_load8(c, frame + 61) == 1 || recomp_load8(c, frame + 62) == 1) return;
    uint64_t boxes[128];
    pcm_glyph_lock_take();
    const int n = pcm_glyph_n;
    memcpy(boxes, pcm_glyph_boxes, sizeof(uint64_t) * (size_t)n);
    pcm_glyph_n = 0;
    pcm_glyph_lock_give();
    for (int i = 0; i < n; i++)
        if (!recomp_load64(c, boxes[i] + 400)) pcm_call(c, PCM_F_GLYPHS, boxes[i], frame, 0, 0, 0);   /* (one not in the game's queue) */
}

/* A text box's text (f_80283e60: x0 the box, x1 UTF-16, w2 offset, w3 count), then (as the game's own setter, f_80283f50, does
   after the copy) the box's virtual +0x1b0 with 0; its glyphs registered at the next font frame */
static uint64_t pcm_text_buf;
static void pcm_box_text16(Ctx *c, uint64_t box, const uint16_t *units, uint32_t n) {
    A64Fn copy = a64_lookup(0x80283e60ULL);
    if (!box || !copy || !recomp_load64(c, box + 0xd8) || !recomp_load64(c, box + 0xf0)) return;
    if (!pcm_text_buf) pcm_text_buf = hos_sys_alloc(1024, 16);
    if (!pcm_text_buf) return;
    if (n > 510) n = 510;
    for (uint32_t i = 0; i < n; i++) recomp_store16(c, pcm_text_buf + 2ull * i, units[i]);
    recomp_store16(c, pcm_text_buf + 2ull * n, 0);
    const Ctx saved = *c;
    c->x[0] = box, c->x[1] = pcm_text_buf, c->x[2] = 0, c->x[3] = n;
    c->x[30] = 0;
    copy(c);
    const uint64_t vt = recomp_load64(c, box);
    A64Fn update = vt ? a64_lookup(recomp_load64(c, vt + 0x1b0)) : 0;
    if (update) {
        c->x[0] = box, c->x[1] = 0, c->x[30] = 0;
        update(c);
    }
    *c = saved;
    pcm_glyph_queue(box);
}
/* UTF-8 as UTF-16 (at most cap units) */
static uint32_t pcm_utf16(const char *utf8, uint16_t *out, uint32_t cap) {
    uint32_t n = 0;
    for (const unsigned char *p = (const unsigned char *)utf8; *p && n + 2 < cap; ) {
        uint32_t u = *p++;
        if (u >= 0xf0) { u = (u & 7) << 18; for (int k = 0; k < 3 && (*p & 0xc0) == 0x80; k++) u |= (uint32_t)(*p++ & 63) << (12 - 6 * k); }
        else if (u >= 0xe0) { u = (u & 15) << 12; for (int k = 0; k < 2 && (*p & 0xc0) == 0x80; k++) u |= (uint32_t)(*p++ & 63) << (6 - 6 * k); }
        else if (u >= 0xc0) { u = (u & 31) << 6; if ((*p & 0xc0) == 0x80) u |= (uint32_t)(*p++ & 63); }
        if (u >= 0x10000) {   /* (a surrogate pair) */
            u -= 0x10000;
            out[n++] = (uint16_t)(0xd800 | (u >> 10));
            out[n++] = (uint16_t)(0xdc00 | (u & 0x3ff));
        } else out[n++] = (uint16_t)u;
    }
    return n;
}
/* (host/wonder_quit_button.c) A pane under another, and a text box's text */
uint64_t hos_pcm_pane(Ctx *c, uint64_t pane, const char *name) { return pcm_pane(c, pane, name, 0); }
int hos_pcm_ptr_ok(uint64_t p) { return pcm_ptr_ok(p); }
void hos_pcm_box_text(Ctx *c, uint64_t box, const char *utf8) {
    uint16_t u[512];
    pcm_box_text16(c, box, u, pcm_utf16(utf8, u, 512));
}
/* the same, and the windows beside it the layout fits to a text (AdjustToTextOn: an icon's bubble) are fitted to this one, as
   f_80044ae0 does when the layout is made: the text's size is the box's virtual +0x190 (s0 wide, s1 high), and f_801148c0 gives
   a window that size with its margins. Only for the box that shows: a layout has one for each kind of letters */
#define PCM_F_USER_DATA 0x801106c0ull   /* (x0 a pane, x1 a name) that user data of the pane's, or 0 */
#define PCM_F_FIT_WINDOW 0x801148c0ull   /* (x0 a window, s0 and s1 the text's size) */
#define PCM_S_ADJUST 0x82c57469ull   /* "AdjustToTextOn" */
void hos_pcm_box_fit(Ctx *c, uint64_t box, const char *utf8) {
    hos_pcm_box_text(c, box, utf8);
    const uint64_t vt = recomp_load64(c, box), parent = recomp_load64(c, box + 0x18);
    A64Fn size = vt ? a64_lookup(recomp_load64(c, vt + 0x190)) : 0;
    A64Fn data = a64_lookup(PCM_F_USER_DATA), fit = a64_lookup(PCM_F_FIT_WINDOW);
    if (!(recomp_load8(c, box + 0x58) & 1) || !size || !data || !fit || !pcm_ptr_ok(parent)) return;
    const Ctx saved = *c;
    c->x[0] = box, c->x[30] = 0;
    size(c);
    const uint64_t wide = (uint32_t)c->vreg[0][0], high = (uint32_t)c->vreg[1][0];
    int guard = 0;
    for (uint64_t link = recomp_load64(c, parent + 0x28); pcm_ptr_ok(link) && link != parent + 0x20 && guard < 64; link = recomp_load64(c, link + 8), guard++) {
        c->x[0] = link - 8, c->x[1] = PCM_S_ADJUST, c->x[30] = 0;
        data(c);
        if (!c->x[0]) continue;
        c->x[0] = link - 8, c->x[30] = 0;
        c->vreg[0][0] = wide, c->vreg[1][0] = high, c->vreg[0][1] = c->vreg[1][1] = 0;
        fit(c);
    }
    *c = saved;
}
static void pcm_set_text(Ctx *c, uint64_t part, const char *name, const char *utf8) {
    const uint64_t box = pcm_part_pane(c, part, name);
    if (!box) return;
    uint16_t u[512];
    pcm_box_text16(c, box, u, pcm_utf16(utf8, u, 512));
}

/* The screen's title (T_Title in its own layout: looked for once from each of the screen's first pointers, as a layout whose
   root pane is at +0x18): the page's while a page of PC Settings is shown, and the game's own (as it was when the first page
   was opened) back with its list */
static uint16_t pcm_title_saved[128];
static uint32_t pcm_title_saved_n;
static int pcm_title_have;
static uint64_t pcm_title_box(Ctx *c, uint64_t screen) {
    static uint64_t seen_screen, box;
    if (seen_screen == screen) return box;
    seen_screen = screen;
    box = 0;
    for (unsigned off = 8; off < 0x400 && !box; off += 8) {   /* (none found: PC Settings' pages keep the game's title) */
        const uint64_t layout = recomp_load64(c, screen + off);
        if (pcm_ptr_ok(layout)) box = pcm_pane(c, recomp_load64(c, layout + 0x18), "T_Title", 0);
    }
    return box;
}
static void pcm_title(Ctx *c, uint64_t screen, int page) {
    const uint64_t box = pcm_title_box(c, screen);
    if (!box) return;
    if (page == PCM_STOCK) {
        if (pcm_title_have) pcm_box_text16(c, box, pcm_title_saved, pcm_title_saved_n);
        pcm_title_have = 0;
        return;
    }
    if (!pcm_title_have) {
        const uint64_t text = recomp_load64(c, box + 0xd8);
        uint32_t n = (uint32_t)recomp_load16(c, box + 0x112);
        if (n > 127) n = 127;
        for (uint32_t i = 0; i < n; i++) pcm_title_saved[i] = (uint16_t)recomp_load16(c, text + 2ull * i);
        pcm_title_saved_n = n;
        pcm_title_have = 1;
    }
    const char *t = rx_pc_menu_title(page);
    uint16_t u[256];
    pcm_box_text16(c, box, u, pcm_utf16(t && *t ? t : "PC Settings", u, 256));
}

/* The parts that show the host's rows now, and the materials of each one's two icon pictures (P_Icon, P_IconSelect:
   [picture+0xd8]) and the texture they are drawn with (tex): the PC Settings row's the renderer's PC icon, the category
   list's rows their category's icon, a page's rows' blank. PCM_MODE_ROW and
   PCM_MODE_PLAIN parts have no value: their pill and arrows hidden (again each time the screen runs: the row's select animation
   shows them), and shown again when a stock row or a row with a value is bound into the part */
enum { PCM_MODE_NONE, PCM_MODE_ROW, PCM_MODE_VALUE, PCM_MODE_PLAIN };
enum { PCM_PARTS = 16 };
/* (ach, ach_mat, ach_tex, done: a row of the achievements' pages, pcm_ach_fill) */
static struct { uint64_t part; int mode; uint32_t tex; volatile uint64_t mat[2]; int ach, done, pill; uint32_t ach_tex; volatile uint64_t ach_mat; } pcm_parts[PCM_PARTS];
static uint64_t pcm_icon_slot_buf;
static const char *const pcm_value_panes[] = {"N_SelectionBG", "P_SelectionBG", "N_Arrow", "N_ArrowL", "N_ArrowR", "N_ArrowHD"};
static const char *const pcm_label_panes[] = {"T_Subject", "T_SubjectSelect", "T_SubjectHD", "T_SubjectHDSelect"};
static const char *const pcm_value_texts[] = {"T_Selection", "T_SelectionSelect", "T_SelectionHD", "T_SelectionSelectHD",
                                              "T_SelectionJPKRCN", "T_SelectionHDJPKRCN"};

/* (f_821fc110, a picture's first texture bound) The texture slot to bind: the PC icon's (or the blank one) for the host's rows'
   icon pictures (a copy of the slot with its texture id changed; its sampler stays), else the picture's own */
uint32_t hos_quit_ui_texture(Ctx *c, uint64_t material);   /* (wonder_quit_button.c: Achievements' picture in the course's menu, else 0) */
static uint64_t pcm_slot_of(Ctx *c, uint64_t slot, uint32_t texture) {
    if (!pcm_icon_slot_buf) pcm_icon_slot_buf = hos_sys_alloc(16, 16);
    if (!pcm_icon_slot_buf) return slot;
    recomp_store64(c, pcm_icon_slot_buf, recomp_load64(c, slot));
    recomp_store64(c, pcm_icon_slot_buf + 8, recomp_load64(c, slot + 8));
    recomp_store32(c, pcm_icon_slot_buf, texture);
    return pcm_icon_slot_buf;
}
uint64_t hos_pcm_icon_slot(Ctx *c, uint64_t material, uint64_t slot) {
    const uint32_t button = material && slot ? hos_quit_ui_texture(c, material) : 0;
    if (button) return pcm_slot_of(c, slot, button);
    if ((!hos_pcm_top && !hos_pcm_custom) || !material || !slot) return slot;
    for (int i = 0; i < PCM_PARTS; i++)
        if (pcm_parts[i].mode != PCM_MODE_NONE && (pcm_parts[i].mat[0] == material || pcm_parts[i].mat[1] == material ||
                                                   (pcm_parts[i].ach && pcm_parts[i].ach_mat == material)))
            return pcm_slot_of(c, slot, pcm_parts[i].ach && pcm_parts[i].ach_mat == material ? pcm_parts[i].ach_tex : pcm_parts[i].tex);
    return slot;
}

/* The icon a page's row shows (MKWVK_PCM_*_TEXTURE): a Yoshi's colour row a square of its colour, any other none */
static uint32_t pcm_row_tex(const MkwVkPcItem *it) {
    static const char *const yoshis[] = {"yoshi_green_hex", "yoshi_red_hex", "yoshi_yellow_hex", "yoshi_blue_hex",
                                         "toad_blue_hex", "toad_yellow_hex", "skin_custom_hex"};
    for (int v = 0; v < 7; v++)
        if (!strcmp(it->key, yoshis[v])) return MKWVK_PCM_SWATCH_TEXTURE + (uint32_t)v;
    return MKWVK_PCM_BLANK_TEXTURE;
}
static uint32_t pcm_fill_tex;   /* (the last row pcm_fill filled: its icon) */

/* A heading's label in its own colour (Screen, HDR on Display): a text box's two text colours (top and bottom, RGBA8) at +0xe8
   and +0xec, between its text id and its font (+0xf0). A part shows any row over time: each box's own colours (kept the first
   time it is seen) back on a row that is not a heading. Set before the text, whose update builds the glyphs with them */
#define PCM_HEADING_RGBA 0xff1a6ee0u   /* (bytes R G B A in memory: #E06E1A, an orange) */
static struct { uint64_t box; uint32_t top, bottom; } pcm_box_colours[64];
static void pcm_label_colour(Ctx *c, uint64_t part, int heading) {
    for (size_t i = 0; i < sizeof pcm_label_panes / sizeof *pcm_label_panes; i++) {
        const uint64_t box = pcm_part_pane(c, part, pcm_label_panes[i]);
        if (!box) continue;
        int k = 0;
        while (k < 64 && pcm_box_colours[k].box && pcm_box_colours[k].box != box) k++;
        if (k == 64) continue;
        if (!pcm_box_colours[k].box) {
            pcm_box_colours[k].box = box;
            pcm_box_colours[k].top = recomp_load32(c, box + 0xe8), pcm_box_colours[k].bottom = recomp_load32(c, box + 0xec);
        }
        recomp_store32(c, box + 0xe8, heading ? PCM_HEADING_RGBA : pcm_box_colours[k].top);
        recomp_store32(c, box + 0xec, heading ? PCM_HEADING_RGBA : pcm_box_colours[k].bottom);
    }
}
/* An achievements' page's row: drawn by the panes nx2/wonder_quit_button.py adds to a row (N_Ach: a picture in its own colours,
   two lines, a value in its pill), the row's own label and value left empty; one with no second line keeps its own label, and
   the notices' switch its value too. 0: the layout has none (a mod's), a plain row */
static int pcm_ach_fill(Ctx *c, uint64_t part, const MkwVkPcItem *it) {
    static const char *const texts[] = {"T_AchTitle", "T_AchTitleSel", "T_AchText", "T_AchTextSel", "T_AchValue", "T_AchValueDone"};
    if (!(it->flags & MKWVK_PCM_ACHIEVEMENT) || !pcm_part_pane(c, part, "N_Ach")) return 0;
    const int two = it->note[0] != 0, pill = it->kind != MKWVK_PCM_TOGGLE;
    for (int i = 0; i < 6; i++) pcm_set_text(c, part, texts[i], i < 4 && !two ? "" : i < 2 ? it->label : i < 4 ? it->note : pill ? it->value : "");
    return 1;
}
/* (each time the screen runs) Its panes as the row is now: under the cursor (the game's own label for that shows) dark on the
   yellow plate, else light on the page; the value in its pill, green once unlocked */
static void pcm_ach_panes(Ctx *c, uint64_t part, int done, int pill) {
    const uint64_t label = pcm_part_pane(c, part, "T_SubjectSelect");
    const int selected = label && (recomp_load8(c, label + 0x58) & 1);
    pcm_show(c, part, "T_AchTitle", !selected), pcm_show(c, part, "T_AchText", !selected);
    pcm_show(c, part, "T_AchTitleSel", selected), pcm_show(c, part, "T_AchTextSel", selected);
    pcm_show(c, part, "P_AchPill", pill && !done && !selected), pcm_show(c, part, "P_AchPillDone", pill && done);
    pcm_show(c, part, "P_AchIcon", 1);
    pcm_show(c, part, "T_AchValue", !done), pcm_show(c, part, "T_AchValueDone", done);
}
static MkwVkPcItem pcm_filled;   /* (the last row pcm_fill filled) */
static int pcm_filled_ach;       /* (... and whether it is drawn as an achievement) */
/* A page's row's texts in a part: its label, its value (none: PCM_MODE_PLAIN), greyed when it cannot be changed now */
static int pcm_fill(Ctx *c, uint64_t part, int index) {
    MkwVkPcItem it;
    memset(&it, 0, sizeof it);
    if (!rx_pc_menu_item(pcm_page, index, &it)) it.kind = MKWVK_PCM_LINE;
    pcm_fill_tex = pcm_row_tex(&it);
    const int has_value = (it.kind == MKWVK_PCM_CHOICE || it.kind == MKWVK_PCM_TOGGLE || it.kind == MKWVK_PCM_SLIDER ||
                           it.kind == MKWVK_PCM_TEXT || it.kind == MKWVK_PCM_BIND || it.kind == MKWVK_PCM_LINE ||
                           it.kind == MKWVK_PCM_ACTION || (it.flags & MKWVK_PCM_ACHIEVEMENT)) && it.value[0];
    pcm_filled = it, pcm_filled_ach = pcm_ach_fill(c, part, &it);
    const int own_value = pcm_filled_ach && it.kind != MKWVK_PCM_TOGGLE;
    pcm_label_colour(c, part, it.kind == MKWVK_PCM_HEADING);
    for (size_t i = 0; i < sizeof pcm_label_panes / sizeof *pcm_label_panes; i++) pcm_set_text(c, part, pcm_label_panes[i], pcm_filled_ach && it.note[0] ? "" : it.label);
    for (size_t i = 0; i < sizeof pcm_value_texts / sizeof *pcm_value_texts; i++)
        pcm_set_text(c, part, pcm_value_texts[i], has_value && !own_value ? it.value : "");
    pcm_set_text(c, part, "T_SubjectHDSub", "");
    pcm_call(c, PCM_F_INVALID, part, (it.flags & MKWVK_PCM_GREY) ? 0 : 1, 0, 0, 0);
    return has_value && !own_value ? PCM_MODE_VALUE : PCM_MODE_PLAIN;
}

/* (f_8144f100, the row bound: before f_8144f670) The PC Settings row's own label, or a page's row's texts; no value, arrows or
   pill on a row without a value. A part that showed one and now shows a stock row gets its panes back */
void hos_pcm_bound(Ctx *c, uint64_t screen, uint64_t part) {
    if (!part || !pcm_is_options(c, screen)) return;
    const int option = (int)recomp_load32(c, part + 0x248);
    int slot = -1, free_slot = -1;
    for (int i = 0; i < PCM_PARTS; i++) {
        if (pcm_parts[i].part == part) slot = i;
        else if (!pcm_parts[i].part && free_slot < 0) free_slot = i;
    }
    const int was = slot >= 0 ? pcm_parts[slot].mode : PCM_MODE_NONE;
    const int mine = hos_pcm_custom ? option >= PCM_ID && option < PCM_ID + pcm_count : hos_pcm_top && option == PCM_ROW;
    if (!mine || !hos_pcm_custom) pcm_label_colour(c, part, 0);   /* (a heading's colour gone: before the game's text is built) */
    if (!mine) {
        if (slot >= 0) {
            if (was == PCM_MODE_ROW || was == PCM_MODE_PLAIN)
                for (size_t i = 0; i < sizeof pcm_value_panes / sizeof *pcm_value_panes; i++) pcm_show(c, part, pcm_value_panes[i], 1);
            if (pcm_parts[slot].ach) pcm_show(c, part, "N_Ach", 0);
            pcm_parts[slot].ach = 0;
            pcm_parts[slot].mat[0] = pcm_parts[slot].mat[1] = 0;
            pcm_parts[slot].mode = PCM_MODE_NONE;
            pcm_parts[slot].part = 0;
        }
        return;
    }
    /* (the keys a stock row left in this part: the part's own refresh would show their text again) */
    for (int k = 0; k < 2; k++) {
        const uint64_t key = recomp_load64(c, part + (k ? 0x2a0 : 0x250));
        if (key >= 0x1000000000ull && key < 0x2000000000ull) recomp_store8(c, key, 0);   /* (a heap pointer, as traced) */
    }
    int mode;
    if (hos_pcm_custom) {
        mode = pcm_fill(c, part, option - PCM_ID);
    } else {
        const char *label = rx_pc_menu_title(MKWVK_PCM_LIST);
        for (size_t i = 0; i < sizeof pcm_label_panes / sizeof *pcm_label_panes; i++)
            pcm_set_text(c, part, pcm_label_panes[i], label && *label ? label : "PC Settings");
        for (size_t i = 0; i < sizeof pcm_value_texts / sizeof *pcm_value_texts; i++) pcm_set_text(c, part, pcm_value_texts[i], "");
        pcm_set_text(c, part, "T_SubjectHDSub", "");
        mode = PCM_MODE_ROW;
    }
    const int hide = mode != PCM_MODE_VALUE;
    if (hide || was == PCM_MODE_ROW || was == PCM_MODE_PLAIN)
        for (size_t i = 0; i < sizeof pcm_value_panes / sizeof *pcm_value_panes; i++) pcm_show(c, part, pcm_value_panes[i], !hide);
    if (slot < 0 && free_slot >= 0) pcm_parts[slot = free_slot].part = part;
    if (slot >= 0) {
        const uint64_t icon = pcm_part_pane(c, part, "P_Icon"), icon_select = pcm_part_pane(c, part, "P_IconSelect");
        pcm_parts[slot].mode = mode;
        /* (its icon: the PC Settings row's own; on the category list, the category's; on a category's page, none) */
        const int line = option - PCM_ID;
        pcm_parts[slot].tex = !hos_pcm_custom ? MKWVK_PCM_ICON_TEXTURE
                            : pcm_page == MKWVK_PCM_LIST && line >= 0 && line < MKWVK_PCM_CATEGORY_TEXTURES
                                ? (uint32_t)(MKWVK_PCM_CATEGORY_TEXTURE + line) : pcm_fill_tex;
        pcm_parts[slot].mat[0] = icon ? recomp_load64(c, icon + 0xd8) : 0;
        pcm_parts[slot].mat[1] = icon_select ? recomp_load64(c, icon_select + 0xd8) : 0;
        const int ach = hos_pcm_custom && pcm_filled_ach;
        if (ach || pcm_parts[slot].ach) pcm_show(c, part, "N_Ach", ach);
        if (ach) {
            const uint64_t picture = pcm_part_pane(c, part, "P_AchIcon");
            pcm_parts[slot].ach_mat = picture ? recomp_load64(c, picture + 0xd8) : 0;
            pcm_parts[slot].ach_tex = (uint32_t)pcm_filled.raw;
            pcm_parts[slot].done = (pcm_filled.flags & MKWVK_PCM_DONE) != 0;
            pcm_parts[slot].pill = pcm_filled.kind != MKWVK_PCM_TOGGLE;
            pcm_ach_panes(c, part, pcm_parts[slot].done, pcm_parts[slot].pill);
        }
        pcm_parts[slot].ach = ach;
    }
}

/* The page's rows shown now, their texts again (after a change: a row's value, and what the change locks or unlocks) */
static void pcm_refresh(Ctx *c, uint64_t screen) {
    const uint64_t list = recomp_load64(c, screen + 0x690);
    if (!list) return;
    const int n = (int)recomp_load32(c, list + 0x58);
    const uint64_t pages = recomp_load64(c, list + 0x60);
    for (int i = 0; pages && i < n && i < 32; i++) {
        const uint64_t page = recomp_load64(c, pages + 8ull * (unsigned)i);
        const uint64_t part = page ? recomp_load64(c, page + 0x98) : 0;
        if (part && (int)recomp_load32(c, part + 0x248) >= PCM_ID) hos_pcm_bound(c, screen, part);
    }
}
/* Every part bound again to the row its page shows now (page+56, the logical position): the page shown again with other rows
   (HDR shows or hides some) without the screen's state 4, which binds them, the parts kept their old rows' text and options,
   and Left or Right on one changed the row it showed before (HDR paper white's place: CRT filter) */
static void pcm_rebind_rows(Ctx *c, uint64_t screen) {
    const uint64_t list = recomp_load64(c, screen + 0x690);
    if (!list || !hos_pcm_custom) return;
    const int n = (int)recomp_load32(c, list + 0x58);
    const uint64_t pages = recomp_load64(c, list + 0x60);
    for (int i = 0; pages && i < n && i < 32; i++) {
        const uint64_t page = recomp_load64(c, pages + 8ull * (unsigned)i);
        const uint64_t part = pcm_ptr_ok(page) ? recomp_load64(c, page + 0x98) : 0;
        if (!pcm_ptr_ok(part)) continue;
        const int logical = (int)recomp_load32(c, page + 56);
        if (logical < 0 || logical >= pcm_count) continue;
        recomp_store32(c, part + 0x248, (uint32_t)(PCM_ID + logical));
        hos_pcm_bound(c, screen, part);
    }
}

/* (an External change while a page stays open: the Insert menu can change the same settings over it) A digest of the item
   values of the rows bound to parts now: hos_pcm_frame refreshes the game's text boxes when it changes. */
static uint64_t pcm_items_hash(Ctx *c, uint64_t screen) {
    uint64_t h = 1469598103934665603ull;
    for (int i = 0; i < PCM_PARTS; i++) {
        const uint64_t part = pcm_parts[i].part;
        if (!part || pcm_parts[i].mode == PCM_MODE_NONE) continue;
        const int option = (int)recomp_load32(c, part + 0x248);
        MkwVkPcItem it;
        memset(&it, 0, sizeof it);
        if (option < PCM_ID || !rx_pc_menu_item(pcm_page, option - PCM_ID, &it)) continue;
        const char *fields[] = {it.key, it.label, it.value, it.note};
        const int ints[] = {it.kind, it.flags, it.raw};
        for (size_t f = 0; f < sizeof fields / sizeof *fields; f++)
            for (const unsigned char *p = (const unsigned char *)fields[f]; *p; p++) h = (h ^ *p) * 1099511628211ull;
        for (size_t f = 0; f < sizeof ints / sizeof *ints; f++) {
            uint32_t v = (uint32_t)ints[f];
            for (int b = 0; b < 4; b++) h = (h ^ ((v >> (8 * b)) & 0xffu)) * 1099511628211ull;
        }
    }
    return h;
}
static uint64_t pcm_items_seen;
static int pcm_items_poll;

/* A page asked for: shown at the screen's next update, the cursor then on row pos */
static void pcm_queue(int page, int pos) {
    pcm_queued = 1, pcm_go_page = page, pcm_go_pos = pos;
}
static void pcm_open_page(int page, int from_pos) {
    if (pcm_depth < (int)(sizeof pcm_stack / sizeof *pcm_stack)) {
        pcm_stack[pcm_depth].page = pcm_page, pcm_stack[pcm_depth].pos = from_pos, pcm_stack[pcm_depth].top = -1;
        pcm_depth++;
    }
    pcm_queue(page, 0);
}
static void pcm_back(void) {
    if (pcm_depth <= 0) {
        pcm_queue(PCM_STOCK, 0);
        return;
    }
    pcm_depth--;
    pcm_queue(pcm_stack[pcm_depth].page, pcm_stack[pcm_depth].pos);
    pcm_go_top = pcm_stack[pcm_depth].top;   /* (the list as it was scrolled: Cheats at the bottom of the categories) */
}
/* (the screen's update) The page asked for: the list filled with its rows, the title, and the screen's state that shows the
   list from its top */
static void pcm_switch(Ctx *c, uint64_t screen) {
    const int leaving = pcm_page != PCM_STOCK && pcm_go_page == PCM_STOCK;
    const int again = pcm_page == pcm_go_page && pcm_go_page != PCM_STOCK && pcm_go_top >= 0;   /* (the same page, rows shown or hidden) */
    /* (back to a PC page on a row past its first, Performance on the category list: state 4 scrolls the list to its position
       (f_823e89d0: list+0x40 - list+0x50) and gives the focus back to the node focused before, the page's first row, so the
       cursor showed on Display until pcm_cursor moved it. The list scrolled and the row focused before state 4 runs: it
       restores that row) */
    const int returning = !again && pcm_go_page != PCM_STOCK && pcm_go_pos > 0;
    {   /* (a page opened from this one: the scroll it had, for coming back) */
        const uint64_t was = recomp_load64(c, screen + 0x690);
        if (!again && pcm_depth > 0 && pcm_stack[pcm_depth - 1].page == pcm_page && pcm_go_page != pcm_page && pcm_go_pos == 0 && was)
            pcm_stack[pcm_depth - 1].top = (int)recomp_load32(c, was + 0x9c);
    }
    pcm_page = pcm_go_page;
    pcm_items_seen = 0, pcm_items_poll = 0;
    if (pcm_page == PCM_STOCK) pcm_depth = 0;
    if (!again) pcm_cursor_at = -1, pcm_cursor_key[0] = 0;   /* (the same page refilled: pcm_repage's row kept) */
    pcm_focus_want = pcm_go_pos > 0 ? pcm_go_pos : 0, pcm_focus_step = 0, pcm_focus_tries = 0, pcm_focus_top = -1, pcm_hold_row = -1;
    pcm_skip_dir = 0, pcm_fresh_page = !again;
    if (leaving) rx_pc_menu_save(), rx_pc_menu_ask_restart();
    pcm_quiet = 1;
    pcm_title(c, screen, pcm_page);
    pcm_call(c, PCM_F_POPULATE, screen, 0, 0, 0, 0);
    if (again) {
        /* (the list kept where it was: populate ends scrolled to its start (f_80572130) and the screen's focus restore (state
           4) scrolls to the row focused before; both drawn, the list went to the top and back. Scrolled back at once here,
           in the frame populate ran, and the cursor put on its row by pcm_cursor without state 4) */
        const uint64_t list = recomp_load64(c, screen + 0x690);
        const int rows = list ? (int)recomp_load32(c, list + 0x98) : 0;
        /* (+0x9c is the row the list centres on, two rows either side shown, rows - 3 at its end. Taken for the top row,
           clamped to rows - 5, the list was scrolled two rows short of its end and the cursor's row, the last but one or the
           last (HDR, its sliders just hidden), was not shown: the game put the cursor on the lowest row shown, Fullscreen
           monitor. The cursor's row kept in view too) */
        int top = pcm_go_top;
        if (pcm_go_pos > top + 2) top = pcm_go_pos - 2;
        if (pcm_go_pos < top - 2) top = pcm_go_pos + 2;
        if (top > rows - 3) top = rows - 3;
        if (top < 0) top = 0;
        if (list) pcm_call(c, PCM_F_SCROLL, list, (uint64_t)top, 0, 0, 1);
        pcm_rebind_rows(c, screen);
        /* (the row also asked of the list's update as its pending focus (+0xc0), as a page returned to is: focused once the
           pages are laid out for the scroll, in this frame. By pcm_cursor alone, after the scroll settled, the cursor showed on
           another row for a frame or more each time live HDR showed or hid rows. pcm_cursor still puts it there if not) */
        if (list && pcm_go_pos >= 0 && pcm_go_pos < rows) recomp_store32(c, list + 0xc0, (uint32_t)pcm_go_pos);
        pcm_go_top = -1, pcm_focus_top = top, pcm_focus_step = 1, pcm_rebind_at_cursor = 1;
        /* (the list scrolled at once above: the cursor put on its row in this frame too. Left to pcm_cursor once the scroll
           settled, the game's cursor stayed a frame or more on the part it was on, now another row: Window scaling filter
           with HDR turned off, the rows above HDR back. pcm_cursor still does it when the list will not take it yet) */
        if (list && pcm_go_pos >= 0 && pcm_go_pos < rows && (pcm_call(c, PCM_F_FOCUS, list, (uint64_t)pcm_go_pos, 0, 0, 0) & 1)) {
            pcm_focus_want = -1, pcm_focus_top = -1, pcm_rebind_at_cursor = 0;
            pcm_hold_row = pcm_go_pos, pcm_hold_frames = 30;
        }
    } else {
        /* (a page shown fresh whose first rows are headings: its first other row asked of the list's update as a row returned
           to is, in this frame. Through state 4 and pcm_cursor a few frames later, the part the cursor was on, given to the
           heading, kept its yellow until then: High FPS and latency on Performance) */
        int go = returning, at = pcm_go_pos, headed = 0;
        if (!returning && hos_pcm_custom && pcm_page != PCM_STOCK && pcm_go_pos == 0) {
            MkwVkPcItem h;
            int first = 0;
            while (first < pcm_count && rx_pc_menu_item(pcm_page, first, &h) && h.kind == MKWVK_PCM_HEADING) first++;
            if (first > 0 && first < pcm_count) go = 1, at = first, headed = first <= 2, pcm_go_top = -1, pcm_fresh_page = 0;
        }
        if (go) {
            const uint64_t list = recomp_load64(c, screen + 0x690);
            const int rows = list ? (int)recomp_load32(c, list + 0x98) : 0;
            const int want = at < rows ? at : rows - 1;
            /* (the list's +0x9c is the row it centres on, kept by the game between its least (+0x50) and greatest: the one
               it had, as it was, while it still shows the row; else, by f_80572130's mode 1 (f_823e8b70), the centre for
               the row two above it at the top, which the game keeps in those bounds. Taken for the top row, Graphics (row 1)
               below a centre of 2 went to a centre of 0: two empty rows above Display) */
            const int kept = pcm_go_top >= 0 && want >= pcm_go_top - 2 && want <= pcm_go_top + 2;
            const int top = kept ? pcm_go_top : want > 2 ? want - 2 : 0;
            if (list && want >= 0) {
                /* (as state 4 does, f_81450b40: the pages given up for rebinding (f_8039aa80) and the list scrolled, but to the
                   row's own scroll; then the row asked of the list's update as its pending focus (+0xc0, f_8039b7a0: once the
                   pages are laid out for the scroll, the row's node focused). No state 4, whose focus restore gave the cursor
                   back to the node focused before, the page's first row, for a frame) */
                pcm_call(c, PCM_F_INVALIDATE, list, 0, 0, 0, 0);
                /* (headings first: centred on row 2, the page's own top. By mode 1 the first row that is no heading was the top
                   one shown, and the heading over it was cut off) */
                pcm_call(c, PCM_F_SCROLL, list, (uint64_t)(headed ? 2 : top), 0, kept || headed ? 0 : 1, 1);
                recomp_store32(c, list + 0xc0, (uint32_t)want);
                pcm_focus_want = -1, pcm_hold_row = want, pcm_hold_frames = 30;
            }
        }
        if (!go) recomp_store32(c, screen + 0x760, PCM_STATE_TOP);
    }
}
/* (pcm_cursor: a row just asked for whose node the focus cursor is on already takes its highlight all the same) */
static void pcm_focus_again(Ctx *c, uint64_t list) {
    const uint64_t layer = recomp_load64(c, recomp_load64(c, list + 0x20) + 0x80);
    const uint64_t ctl = pcm_ptr_ok(layer) ? recomp_load64(c, recomp_load64(c, layer + 0x20) + 0x40) : 0;
    const uint64_t cur = pcm_ptr_ok(ctl) ? recomp_load64(c, ctl + 0x28) : 0;
    if (pcm_ptr_ok(cur) && recomp_load64(c, cur + 0x60) == recomp_load64(c, cur + 0x58)) recomp_store64(c, cur + 0x58, 0);
}
static int pcm_coop_was = -1;   /* (Online Campaign shown again with other rows: the row the cursor was on) */
static volatile int pcm_focus_calls;   /* (the screen's focus callbacks so far: pcm_cursor's heading skip waits for one) */
/* (the screen's update, a page shown) The cursor to the row it is to go to once the list shows the page (scrolled to it,
   then on it, its highlight played), and past a heading */
static void pcm_cursor(Ctx *c, uint64_t screen) {
    const uint64_t list = recomp_load64(c, screen + 0x690);
    if (!list || recomp_load8(c, list + 0xdf) || recomp_load32(c, screen + 0x760) == PCM_STATE_TOP) return;   /* (busy, or the page not shown yet) */
    const int rows = (int)recomp_load32(c, list + 0x98);
    if (pcm_focus_want >= 0) {
        int want = pcm_focus_want < rows ? pcm_focus_want : rows - 1;
        if (hos_pcm_custom) {   /* (a heading: the row under it, at once, not by the skip below after the game's focus came) */
            MkwVkPcItem h;
            while (want + 1 < rows && rx_pc_menu_item(pcm_page, want, &h) && h.kind == MKWVK_PCM_HEADING) want++;
        }
        if (pcm_focus_step == 0) {
            const int kept = pcm_go_top >= 0 && want >= pcm_go_top && want < pcm_go_top + 5;   /* (as it was: not clamped) */
            int top = kept ? pcm_go_top : want - 2;
            pcm_go_top = -1;
            if (!kept && top > rows - 5) top = rows - 5;
            if (top < 0) top = 0;
            if (top > 0) pcm_call(c, PCM_F_SCROLL, list, (uint64_t)top, 0, 0, 1);
            pcm_focus_top = top;
            pcm_focus_step = 1;
            return;
        }
        if (pcm_focus_top >= 0 && (int)recomp_load32(c, list + 0x9c) != pcm_focus_top && ++pcm_focus_tries <= 30) return;   /* (still scrolling) */
        pcm_focus_top = -1;
        if (pcm_rebind_at_cursor) pcm_rebind_at_cursor = 0, pcm_rebind_rows(c, screen);   /* (the scroll settled: its pages' rows) */
        if (pcm_call(c, PCM_F_FOCUS, list, (uint64_t)want, 0, 0, 0) & 1) {
            if (pcm_fresh_page) {
                /* (another page shown, the row asked for the one the focus cursor has: forgotten. The focus controller (the
                   layer's +0x20 +0x40, vt+0x30 f_80962970) puts the entry asked for in its cursor's +0x60; the cursor takes
                   it as a move, with the screen's focus callback and its select animation (the yellow highlight), only when it
                   is not the entry it has at +0x58 (the one before goes to +0x68). A page's first row can be on the node the
                   cursor was on, PC Settings' row then Display: no move, no highlight. Only then: on another entry, a heading
                   at the page's top, the move away from it is what takes its highlight off. Not for the same page shown again) */
                pcm_focus_again(c, list);
                pcm_fresh_page = 0;
            }
            pcm_focus_want = -1;
            pcm_skip_dir = 0;
            pcm_focus_tries = 0;
            pcm_hold_row = want, pcm_hold_frames = 30;
            return;
        }
        if (++pcm_focus_tries > 60) pcm_focus_want = -1;   /* (the row never shown: left where it is) */
        return;
    }
    if (pcm_hold_row >= 0) {   /* (the cursor kept on its row while the list settles: put back when it shows another) */
        const int on = pcm_focused_option(c, screen) - PCM_ID;
        if (--pcm_hold_frames <= 0) pcm_hold_row = -1;
        else if (pcm_hold_frames < 27 && on >= 0 && on != pcm_hold_row && hos_pcm_custom) {   /* (after the focus callback's frames) */
            pcm_call(c, PCM_F_FOCUS, list, (uint64_t)pcm_hold_row, 0, 0, 0);
        } else if (pcm_hold_frames == 24 && pcm_coop_was == pcm_hold_row && pcm_page == MKWVK_PCM_COOP) {
            /* (the same place on the page as before: no move, and its highlight went with the row that was there) */
            if (pcm_call(c, PCM_F_FOCUS, list, (uint64_t)pcm_hold_row, 0, 0, 0) & 1) pcm_focus_again(c, list);
        }
        if (pcm_hold_frames < 24) pcm_coop_was = -1;
    }
    if (!pcm_skip_dir || !hos_pcm_custom) return;
    /* (the focused part read only once the game's focus callback came for the key's move: read before, it was the row the
       cursor left, a heading at a page's top, and the skip took the cursor back over the player's move) */
    if (pcm_focus_calls == pcm_skip_calls && ++pcm_skip_wait < 10) return;
    const int option = pcm_focused_option(c, screen);
    if (option < PCM_ID) return;
    const int at = option - PCM_ID;
    MkwVkPcItem it;
    if (!rx_pc_menu_item(pcm_page, at, &it) || it.kind != MKWVK_PCM_HEADING) {
        pcm_skip_dir = 0;
        return;
    }
    const int to = at + pcm_skip_dir;
    if (to < 0 || to >= pcm_count || !(pcm_call(c, PCM_F_FOCUS, list, (uint64_t)to, 0, 0, 0) & 1)) pcm_skip_dir = 0;
}

/* (a control of the Buttons and Keys page waiting for its new input; frames after it, or after the text window, whose keys are
   still dropped: the press that set it is not the game's) */
static int pcm_listening, pcm_input_quiet;
static int pcm_held_stop;   /* (Left or Right held: no repeat until let go, the row's step having shown or hidden rows) */

/* (the page's shown rows changed: the index the row with key moved to, or the same place clamped when that row is hidden;
   -1 when the page's rows at the cursor did not change) */
static int pcm_follow_row(int page, int at, int old_count, const char *key, int *new_count) {
    int found = -1;
    const int n = rx_pc_menu_locate(page, key && key[0] ? key : NULL, &found);
    *new_count = n;
    if (n <= 0) return -1;   /* (no lines: no backend, or a page this screen has no rows for) */
    if (n == old_count) return found >= 0 && found != at ? found : -1;
    if (found >= 0) return found;
    if (at < 0) return 0;
    return at < n ? at : n - 1;
}
/* (the page again with its rows as they are now, the cursor on row to (was at), the list's scroll shifted by the same
   amount so the visible rows stay put. The cursor's row stays known by its key (key, null for a line with none) through the
   refill: read again by its index after it, the rows above could have moved again by then (the HDR handover completing a
   frame or two after the toggle), and that index named another row, which the cursor then followed) */
static void pcm_repage(Ctx *c, uint64_t screen, int at, int to, int rows, const char *key) {
    const uint64_t list = recomp_load64(c, screen + 0x690);
    const int top = list ? (int)recomp_load32(c, list + 0x9c) : -1;
    pcm_held_stop = 1;
    pcm_queue(pcm_page, to);
    pcm_go_top = top >= 0 ? top + (to - at) : -1;
    if (pcm_go_top < 0 && top >= 0) pcm_go_top = 0;
    pcm_count = rows;
    if (key != pcm_cursor_key) snprintf(pcm_cursor_key, sizeof pcm_cursor_key, "%s", key ? key : "");
    pcm_cursor_at = pcm_cursor_key[0] ? to : -1;
}
/* (the rows shown on the page changed under the cursor: live HDR hides or shows rows above it when the handover completes.
   The cursor follows the row it was on by its key, and the list is filled again with the page as it is now. A remembered
   row now hidden, or a page's own line with no key, keeps its place clamped as before) */
static void pcm_sync_rows(Ctx *c, uint64_t screen) {
    if (!hos_pcm_custom || pcm_queued || pcm_listening || pcm_focus_want >= 0) return;
    /* (while the cursor is held on the row the host put it on, the focused part can still be the one before for a frame or
       two: taken for a move, the cursor's key became that row's and the cursor followed it. The held row is where it is) */
    const int option = pcm_hold_row >= 0 ? PCM_ID + pcm_hold_row : pcm_focused_option(c, screen);
    const int at = option >= PCM_ID ? option - PCM_ID : -1;
    if (at < 0) {
        pcm_cursor_at = -1, pcm_cursor_key[0] = 0;
        return;
    }
    if (at != pcm_cursor_at) {
        MkwVkPcItem it;
        pcm_cursor_at = at;
        pcm_cursor_key[0] = 0;
        if (rx_pc_menu_item(pcm_page, at, &it) && it.key[0])
            snprintf(pcm_cursor_key, sizeof pcm_cursor_key, "%s", it.key);
    }
    int n = 0;
    /* (Online Campaign: the row pressed is gone, as other rows took the place of all of them: the page from its top) */
    if (pcm_page == MKWVK_PCM_COOP && pcm_cursor_key[0]) {
        int found = -1;
        if (rx_pc_menu_locate(pcm_page, pcm_cursor_key, &found) > 0 && found < 0) {
            pcm_held_stop = 1, pcm_go_top = -1, pcm_coop_was = at;
            pcm_cursor_at = -1, pcm_cursor_key[0] = 0;
            pcm_queue(pcm_page, 0);
            return;
        }
    }
    const int to = pcm_follow_row(pcm_page, at, pcm_count, pcm_cursor_key, &n);
    if (to >= 0) pcm_repage(c, screen, at, to, n, pcm_cursor_key);
}

static int pcm_coop_asked, pcm_coop_direct;
void hos_pcm_coop_ask(void) { pcm_coop_asked = 1; }   /* (wonder_quit_button.c: the screen opens on Online Campaign) */
/* (wonder_title_button.c: the title screen's cogwheel was pressed, so the screen about to open is on PC Settings. Only for
   a few seconds: a press the sequence did not follow must not turn a later Options into this) */
static int64_t pcm_title_until;
static int pcm_title_direct;
void hos_pcm_title_ask(void) { pcm_title_until = hos_now_ns() + 10000000000LL; }
void hos_pcm_open(Ctx *c, uint64_t screen) {
    if (!screen || recomp_load64(c, screen) != PCM_OPTION_VTABLE) return;
    pcm_ach_direct = pcm_ach_asked, pcm_ach_asked = 0;
    if (!pcm_is_options(c, screen)) return;
    pcm_screen = screen;
    pcm_queued = 0, pcm_focus_want = -1, pcm_skip_dir = 0, pcm_listening = 0, pcm_input_quiet = 0, pcm_quiet = 0;
    pcm_cursor_at = -1, pcm_cursor_key[0] = 0;
    if (pcm_page != PCM_STOCK) {   /* (closed on a page of PC Settings: opened again on the game's list) */
        rx_pc_menu_save();
        pcm_page = PCM_STOCK, pcm_depth = 0;
        pcm_title(c, screen, PCM_STOCK);
    }
    pcm_coop_direct = pcm_coop_asked, pcm_coop_asked = 0;
    pcm_title_direct = pcm_title_until && hos_now_ns() < pcm_title_until, pcm_title_until = 0;
    if (pcm_ach_direct) pcm_queue(MKWVK_PCM_ACH, 0);
    else if (pcm_coop_direct) pcm_queue(MKWVK_PCM_COOP, 0);
    else if (pcm_title_direct) pcm_queue(MKWVK_PCM_LIST, 0);
}
void hos_pcm_destroy(Ctx *c, uint64_t screen) {
    void pcm_guide_back(Ctx *c);
    if (screen != pcm_screen) return;
    pcm_guide_back(c);
    pcm_screen = 0;
    pcm_title_direct = 0;
    pcm_ach_direct = 0;
}
/* (f_814510e0, f_81451300: Left and Right on the focused row) 1: the PC Settings row or a page of PC Settings, whose values are
   the host's */
int hos_pcm_no_value(Ctx *c, uint64_t screen) {
    if (!pcm_is_options(c, screen)) return 0;
    return hos_pcm_custom || (hos_pcm_top && pcm_focused_option(c, screen) == PCM_ROW);
}

/* A key on a page of PC Settings: 1 taken */
static int pcm_page_key(Ctx *c, uint64_t screen, uint32_t key) {
    const int option = pcm_focused_option(c, screen);
    const int at = option >= PCM_ID ? option - PCM_ID : -1;
    /* (opened by Online Campaign, by Achievements, or by the title's cogwheel: back to the menu it was opened from) */
    if (key == PCM_KEY_B && !pcm_depth && (pcm_page == MKWVK_PCM_COOP || pcm_page == MKWVK_PCM_ACH || (pcm_title_direct && pcm_page == MKWVK_PCM_LIST))) {
        rx_pc_menu_save();
        return 0;
    }
    if (key == PCM_KEY_B) {
        pcm_sound(c, screen, PCM_SND_BACK);
        pcm_back();
        return 1;
    }
    if (key == PCM_KEY_UP || key == PCM_KEY_DOWN) {
        pcm_skip_dir = key == PCM_KEY_UP ? -1 : 1;
        pcm_skip_calls = pcm_focus_calls, pcm_skip_wait = 0;
        return 0;
    }
    if (key != PCM_KEY_LEFT && key != PCM_KEY_RIGHT && key != PCM_KEY_A && key != PCM_KEY_X) return 0;
    if (at < 0) {   /* (the OK button: A closes the screen as the game's own; the settings saved first) */
        if (key == PCM_KEY_A) {
            rx_pc_menu_save();
            return 0;
        }
        return 1;
    }
    const int input = key == PCM_KEY_LEFT ? MKWVK_PCM_LEFT : key == PCM_KEY_RIGHT ? MKWVK_PCM_RIGHT
                    : key == PCM_KEY_A ? MKWVK_PCM_ACTIVATE : MKWVK_PCM_RESET;
    int open = -1;
    MkwVkPcItem item;
    memset(&item, 0, sizeof item);
    if (input == MKWVK_PCM_ACTIVATE && rx_pc_menu_item(pcm_page, at, &item) && item.kind == MKWVK_PCM_TEXT &&
        !(item.flags & MKWVK_PCM_GREY)) {   /* (a text row: typed in the text window the game's own text entry uses) */
        pcm_sound_decide(c, screen);
        hos_plain_texts = 1;   /* (for the PC's own window, not the game's text boxes) */
        rx_pc_menu_item(pcm_page, at, &item);
        hos_plain_texts = 0;
        char typed[256];
        const int hex = !strncmp(item.key, "yoshi_", 6) || !strncmp(item.key, "toad_", 5);
        const int max_chars = hex ? 7 : !strcmp(item.key, "wonder_online_name") ? 32 : !strcmp(item.key, "coop_code") ? 5 : 64;
        if (hos_text_input(item.label, item.note, item.raw ? item.value : "", max_chars, hex, typed, sizeof typed)) {
            const int did = rx_pc_menu_text(pcm_page, at, typed);
            if (did & MKWVK_PCM_DID_CHANGE) pcm_sound_decide(c, screen);
            else pcm_sound(c, screen, PCM_SND_REFUSE);
            if (pcm_page_count(pcm_page) != pcm_count) pcm_queue(pcm_page, at);
            else pcm_refresh(c, screen);
        }
        pcm_input_quiet = 20;   /* (the Enter or click that closed the window is not the game's) */
        return 1;
    }
    MkwVkPcItem before;   /* (the row's own setting: found again by its key once rows above it are shown or hidden) */
    const int had = rx_pc_menu_item(pcm_page, at, &before);
    const int did = rx_pc_menu_input(pcm_page, at, input, &open);
    if (had && (did & MKWVK_PCM_DID_ACT) &&
        (!strcmp(before.key, "wonder_picture_choose") || !strcmp(before.key, "wonder_picture_preview")))
        pcm_input_quiet = 20;   /* The click/Enter that dismissed the native picture dialog belongs to it. */
    if (did & MKWVK_PCM_DID_OPEN) {
        if (open != pcm_page && pcm_page_count(open) > 0) {
            pcm_sound_decide(c, screen);
            pcm_open_page(open, at);
        } else {
            pcm_sound(c, screen, PCM_SND_REFUSE);   /* (a page this screen has no rows for: the Insert menu's) */
        }
        return 1;
    }
    if (did & MKWVK_PCM_DID_LISTEN) {   /* (a control waiting for its new input: every input is its own until then) */
        pcm_sound_decide(c, screen);
        pcm_listening = 1;
        pcm_refresh(c, screen);
        return 1;
    }
    if (did & MKWVK_PCM_DID_REFUSE || !(did & (MKWVK_PCM_DID_CHANGE | MKWVK_PCM_DID_ASK | MKWVK_PCM_DID_ACT))) {
        pcm_sound(c, screen, PCM_SND_REFUSE);
        return 1;
    }
    /* (a value changed by A sounds as one changed by Right: the game's list plays that for its own) */
    if (key == PCM_KEY_A && !(did & MKWVK_PCM_DID_CHANGE)) pcm_sound_decide(c, screen);
    else pcm_sound(c, screen, key == PCM_KEY_LEFT ? PCM_SND_LEFT : key == PCM_KEY_X ? PCM_SND_DEFAULT : PCM_SND_RIGHT);
    int n = 0;
    const int to = pcm_follow_row(pcm_page, at, pcm_count, had && before.key[0] ? before.key : NULL, &n);
    if (to >= 0) {   /* (rows shown or hidden by the change: the page again, the cursor and the scroll where they were) */
        pcm_repage(c, screen, at, to, n, had && before.key[0] ? before.key : NULL);
    } else {
        pcm_refresh(c, screen);
    }
    return 1;
}

/* (f_808683d0) 1: the key is the host's (the dispatcher returns with w0 1, handled) */
void hos_quit_ui_key(uint64_t screen);   /* wonder_quit_button.c */
int hos_pcm_key(Ctx *c, uint64_t screen, uint32_t key) {
    hos_quit_ui_key(screen);
    if (!pcm_is_options(c, screen)) return 0;
    if (pcm_queued || pcm_listening || pcm_input_quiet) {   /* (a page about to be shown, or an input being set: dropped) */
        c->x[0] = 1;
        return 1;
    }
    pcm_hold_row = -1;
    if (key == PCM_KEY_UP || key == PCM_KEY_DOWN) pcm_quiet = 0;   /* (the player's move) */
    /* (Up or Down before the host placed the cursor on a page just shown: the game's focus moves it whatever this returns
       (this dispatcher is the prompts'), and the placing would take it back. Left where the player put it) */
    if ((key == PCM_KEY_UP || key == PCM_KEY_DOWN) && pcm_focus_want >= 0) {
        pcm_focus_want = -1, pcm_focus_top = -1;
    }
    /* (Down on the last row: the cursor to OK. The game's event for it (3, f_8144e8d0: 0x715) never comes with the PC Settings
       row's list; the flag it sets set here, the screen's state handler (f_81450b40) gives OK the focus) */
    if (key == PCM_KEY_DOWN && hos_pcm_down_last(c, screen) == 1) {
        recomp_store8(c, screen + 0x715, 1);
        pcm_skip_dir = 0;
        c->x[0] = 1;
        return 1;
    }
    if (hos_pcm_custom && (key == PCM_KEY_UP || key == PCM_KEY_DOWN)) {
        /* (a heading next: the cursor put on it now, before the game's own move (which comes after this dispatcher) takes it
           on to the row past it in the same input. Skipped after the move (pcm_skip_dir), the cursor stopped on the heading
           for a frame or more and the list scrolled twice) */
        const uint64_t list = recomp_load64(c, screen + 0x690);
        const int at = pcm_focused_option(c, screen) - PCM_ID, next = at + (key == PCM_KEY_UP ? -1 : 1);
        MkwVkPcItem h;
        if (list && at >= 0 && next >= 0 && next < pcm_count && rx_pc_menu_item(pcm_page, next, &h) && h.kind == MKWVK_PCM_HEADING) {
            const int ok = (int)(pcm_call(c, PCM_F_FOCUS, list, (uint64_t)next, 0, 0, 0) & 1);
        }
    }
    if (hos_pcm_custom) {
        if (!pcm_page_key(c, screen, key)) return 0;
        c->x[0] = 1;
        return 1;
    }
    if (!hos_pcm_top || pcm_focused_option(c, screen) != PCM_ROW) return 0;
    if (key == PCM_KEY_LEFT || key == PCM_KEY_RIGHT) {   /* (the row has no value: the game's would write option 0's) */
        c->x[0] = 1;
        return 1;
    }
    if (key == PCM_KEY_A) {
        pcm_sound_decide(c, screen);
        pcm_open_page(MKWVK_PCM_LIST, 0);
        c->x[0] = 1;
        return 1;
    }
    return 0;
}
void hos_pcm_focus(Ctx *c, uint64_t screen, uint64_t arg) {   /* (the screen's focus callback, f_814500e0: counted) */
    (void)c, (void)screen, (void)arg;
    pcm_focus_calls++;
}
/* (the select animation of a row without a value shows its arrows again: hidden again each time the screen runs) */
static void pcm_hide_row_values(Ctx *c, uint64_t screen) {
    if ((!hos_pcm_top && !hos_pcm_custom) || !pcm_is_options(c, screen)) return;
    for (int i = 0; i < PCM_PARTS; i++)
        if (pcm_parts[i].part && (pcm_parts[i].mode == PCM_MODE_ROW || pcm_parts[i].mode == PCM_MODE_PLAIN))
            for (size_t k = 0; k < sizeof pcm_value_panes / sizeof *pcm_value_panes; k++)
                pcm_show(c, pcm_parts[i].part, pcm_value_panes[k], 0);
    for (int i = 0; i < PCM_PARTS; i++)
        if (pcm_parts[i].part && pcm_parts[i].ach) pcm_ach_panes(c, pcm_parts[i].part, pcm_parts[i].done, pcm_parts[i].pill);
}
/* (f_8144fed0) The screen's update each frame */
/* (a slider or a list of a PC Settings page, Left or Right held: the step again, as the Insert menu's sliders do, quicker the longer it
   is held) The frames held so far, 0 none */
extern volatile uint32_t hos_hid_lr_held;   /* (nn_hid.c) */
static int pcm_held_frames, pcm_held_dir;
static void pcm_slider_repeat(Ctx *c, uint64_t screen) {
    const uint32_t lr = __atomic_load_n(&hos_hid_lr_held, __ATOMIC_RELAXED);
    const int left = (lr & 0x55u) != 0, right = (lr & 0xAAu) != 0;
    const int dir = left == right ? 0 : left ? -1 : 1;
    if (!dir) pcm_held_stop = 0;   /* (let go: the next hold repeats again) */
    if (!dir || dir != pcm_held_dir || !hos_pcm_custom || pcm_queued || pcm_focus_want >= 0 || pcm_held_stop) {
        pcm_held_dir = dir, pcm_held_frames = 0;
        return;
    }
    const int held = ++pcm_held_frames;
    /* (the press itself is the game's key; from a third of a second, a step every 4 frames, from 1.3 s every frame) */
    if (held < 20 || (held < 80 && (held - 20) % 4)) return;
    const int option = pcm_focused_option(c, screen);
    MkwVkPcItem it;
    if (option < PCM_ID || !rx_pc_menu_item(pcm_page, option - PCM_ID, &it) ||
        (it.kind != MKWVK_PCM_SLIDER && it.kind != MKWVK_PCM_CHOICE) || (it.flags & MKWVK_PCM_GREY))
        return;
    pcm_page_key(c, screen, dir < 0 ? PCM_KEY_LEFT : PCM_KEY_RIGHT);
    if (pcm_queued) pcm_held_stop = 1;   /* (the step showed or hid rows, HDR: one step a hold, not on and off over and over) */
}
/* The key guide's Switch and Default Settings (the parts L_KeyGuide00 and 01, left of Back) have nothing to do on the achievements'
   pages: hidden while one is shown. The guide is a layout every screen shares, so each part is known by the text the game sets in
   it (hos_pcm_guide_text, which also shows it again: the next screen's text), and looked at before it is written */
static struct { uint64_t pane; int hidden; } pcm_guide[2];
static void pcm_guide_show(Ctx *c, int i, int shown) {
    const uint64_t pane = pcm_guide[i].pane;
    static const char name[] = "L_KeyGuide0";
    /* (hidden is looked at again each frame: the game can show a part after its text is set) */
    if (!pcm_ptr_ok(pane) || (shown && !pcm_guide[i].hidden)) return;
    for (unsigned k = 0; k < sizeof name - 1; k++)
        if (recomp_load8(c, pane + 0xb0 + k) != (uint8_t)name[k]) { pcm_guide[i].pane = 0, pcm_guide[i].hidden = 0; return; }
    const uint32_t flags = (uint32_t)recomp_load8(c, pane + 0x58);
    if (!shown && !(flags & 1)) return;   /* (the game's own hiding is not ours to undo) */
    recomp_store8(c, pane + 0x58, shown ? flags | 1u : flags & ~1u);
    pcm_guide[i].hidden = !shown;
}
void hos_pcm_guide_text(Ctx *c, uint64_t box) {   /* (wonder_quit_button.c: the text of a T_Function box was set) */
    uint64_t pane = box;
    for (int up = 0; up < 5; up++) {
        pane = recomp_load64(c, pane + 0x18);
        if (!pcm_ptr_ok(pane)) return;
        char n[13];
        for (unsigned k = 0; k < 13; k++) n[k] = (char)recomp_load8(c, pane + 0xb0 + k);
        if (n[12] || strncmp(n, "L_KeyGuide0", 11) || (n[11] != '0' && n[11] != '1')) continue;
        const uint64_t parent = recomp_load64(c, pane + 0x18);
        if (!pcm_ptr_ok(parent) || recomp_load32(c, parent + 0xb0) != 0x42525f41u /* A_RB */) return;
        const int i = n[11] - '0';
        pcm_guide_show(c, i, 1);
        pcm_guide[i].pane = pane, pcm_guide[i].hidden = 0;
        return;
    }
}
void pcm_guide_back(Ctx *c) { pcm_guide_show(c, 0, 1), pcm_guide_show(c, 1, 1); }
static void pcm_ach_guide(Ctx *c) {
    const int shown = !hos_pcm_custom || pcm_page < MKWVK_PCM_ACH;
    pcm_guide_show(c, 0, shown), pcm_guide_show(c, 1, shown);
}
void hos_pcm_frame(Ctx *c, uint64_t screen) {
    if (!pcm_is_options(c, screen)) return;
    pcm_ach_guide(c);
    if (pcm_queued) {
        pcm_queued = 0;
        pcm_switch(c, screen);
    } else {
        pcm_sync_rows(c, screen);
        if (!pcm_queued && (hos_pcm_custom || pcm_focus_want >= 0)) pcm_cursor(c, screen);
    }
    if (pcm_listening && !rx_pc_menu_listen()) {
        pcm_listening = 0;
        pcm_input_quiet = 20;
        pcm_sound_decide(c, screen);
        pcm_refresh(c, screen);
    } else if (!pcm_listening && pcm_input_quiet) {
        pcm_input_quiet--;
    }
    pcm_slider_repeat(c, screen);
    /* (the Insert menu changed a shown value over this page: refresh the game's own row texts, every few frames) */
    if (hos_pcm_custom && !pcm_queued && !pcm_listening && pcm_focus_want < 0) {
        if (++pcm_items_poll >= 6) {
            pcm_items_poll = 0;
            const uint64_t h = pcm_items_hash(c, screen);
            if (pcm_items_seen && h != pcm_items_seen) pcm_refresh(c, screen);
            pcm_items_seen = h;
        }
    } else {
        pcm_items_poll = 0;
    }
    pcm_hide_row_values(c, screen);
}
void hos_pcm_state(Ctx *c, uint64_t self) {
    pcm_hide_row_values(c, self);
}
