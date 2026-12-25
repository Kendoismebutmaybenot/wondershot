/* (Wondershot) The Quit Game button of the game's own pause menus: the course's (under Exit Course) and the world map's Main
   Menu (under Return to Title). https://github.com/Kendoismebutmaybenot/wondershot/issues/76

   The button is the game's: nx2/wonder_quit_button.py gives each menu one more pane of the button's kind and one more entry
   in its table of buttons, made on the player's PC from the game's files (<game folder>/quit_ui). Its look, focus, sounds and
   press are therefore the game's. Here: which files are served, its label, and what a press does. A press writes a result the
   game does not have; it is made the one of the button above, so the game asks with its own dialog. The dialog's text is made
   Quit Game's question, and its OK closes the game (rx_quit_game, PC Settings' Quit Game) in place of leaving the course. */
#include "hos.h"
#include "../gpu/vk/vk_api.h"
#include <windows.h>
#include <stdio.h>
#include <string.h>

int hos_mods_file(const char *rel, char *out, size_t cap);   /* mods.c */
int hos_mods_quit_sized(void);

static char quit_ui_dir[1024], quit_ui_shape[8];   /* ("" : no button, the menus are the game's) */

/* (boot, after the mods and the wide UI) shape: the wide UI's folder, NULL for the game's own 16:9 layouts */
void hos_quit_ui_init(const char *image_path, const char *shape) {
    /* The button is one thing in these: with a mod's file for any of them the others would name a pane or a button that is
       not there, so none is served */
    static const char *const files[] = {"Pack/Bootup.Nin_Ounce_NVN2.pack.zs", "Layout/Pause.Nin_Ounce_NVN2.blarc.zs",
                                        "Layout/MainMenu.Nin_Ounce_NVN2.blarc.zs",
                                        "System/Resource/ResourceSizeTable.Product.110.Nin_Ounce_NVN2.rsizetable.zs"};
    quit_ui_dir[0] = 0;
    const char *slash = strrchr(image_path, '/'), *back = strrchr(image_path, '\\');
    if (back > slash) slash = back;
    char dir[900], path[1024];
    snprintf(dir, sizeof dir, "%.*squit_ui", slash ? (int)(slash - image_path + 1) : 0, image_path);
    snprintf(quit_ui_shape, sizeof quit_ui_shape, "%s", shape ? shape : "16x9");
    snprintf(path, sizeof path, "%s/version.txt", dir);
    FILE *f = fopen(path, "rb");
    int version = 0;
    if (f) version = fgetc(f), fclose(f);
    if (version != '1') {
        hos_log("boot: no Quit Game button in the pause menus (%s)", version ? "another version's files" : "no files");
        return;
    }
    for (size_t i = 0; i < sizeof files / sizeof *files; i++) {
        if (hos_mods_file(files[i], path, sizeof path)) {
            hos_log("boot: no Quit Game button in the pause menus: a mod has %s", files[i]);
            return;
        }
        snprintf(path, sizeof path, i ? "%s/%s/%s" : "%s/%.0s%s", dir, quit_ui_shape, files[i]);
        if (GetFileAttributesA(path) == INVALID_FILE_ATTRIBUTES) {
            hos_log("boot: no Quit Game button in the pause menus: no %s", path);
            return;
        }
    }
    if (!hos_mods_quit_sized()) {
        hos_log("boot: no Quit Game button in the pause menus: the mods' size table has no room for it");
        return;
    }
    snprintf(quit_ui_dir, sizeof quit_ui_dir, "%s", dir);
    hos_log("boot: the pause menus have a Quit Game button (%s)", quit_ui_shape);
}

/* (mods.c) The button's file for a RomFS path */
int hos_quit_ui_romfs(const char *rel, char *out, size_t cap) {
    if (!quit_ui_dir[0]) return 0;
    const int pack = !strncmp(rel, "Pack/", 5);
    const int n = snprintf(out, cap, pack ? "%s/%.0s%s" : "%s/%s/%s", quit_ui_dir, quit_ui_shape, rel);
    return n > 0 && (size_t)n < cap && GetFileAttributesA(out) != INVALID_FILE_ATTRIBUTES;
}

/* (rx_backend.c) the texts, in the game's language, and PC Settings' Quit Game */
const char *rx_quit_text(int which);
void rx_quit_game(void);
int hos_wonder_coop_pressed(int button);   /* (wonder_coop.c) */
void hos_title_ui_name(Ctx *c, uint64_t screen, uint64_t buf);   /* (wonder_title_button.c) */
/* (wonder_pc_menu.c) */
void hos_pcm_coop_ask(void);
uint64_t hos_pcm_pane(Ctx *c, uint64_t pane, const char *name);
int hos_pcm_ptr_ok(uint64_t p);
void hos_pcm_box_text(Ctx *c, uint64_t box, const char *utf8);

/* The menu whose Quit Game was pressed, until it is asked or the menu takes a key again (0: none); and 1 while the dialog
   that shows is Quit Game's. OK goes by what the dialog shows, never by what was pressed before it */
static uint64_t quit_menu;
static int quit_asking, quit_renamed;
static uint64_t quit_from;   /* (the Main Menu whose last button pressed was Quit Game, until it is shown again) */

static void guest_string(Ctx *c, uint64_t at, char *out, size_t cap) {
    size_t n = 0;
    while (n + 1 < cap && (out[n] = (char)recomp_load8(c, at + n)) != 0) n++;
    out[n] = 0;
}
static void guest_string_set(Ctx *c, uint64_t at, const char *s) {
    do recomp_store8(c, at++, (uint8_t)*s); while (*s++);
}

#ifdef WONDER_WITH_ONLINE
/* (issue #58) The game's Connection Status window (the Main Menu's network button): Nintendo's Simple Online is not here. Its
   button is Online Campaign, whose lobby is a page of the Options screen (wonder_pc_menu.c). The window can only go back to the
   Main Menu, so it does, and there the same network button is pressed once more, which then opens the Options */
void hos_hid_tap(const char *presses);   /* (nn_hid.c) */
int wonder_online_node(void);
#include "wonder_coop_room.h"
static int64_t campaign_until;   /* (the press to come is that one, until then) */
static uint64_t last_cursor;     /* (hos_quit_ui_links) */
static const char *part_name(Ctx *c, uint64_t part, char *name, size_t cap);
/* Game Rooms' two buttons: Nintendo's play with friends is not here either, and Local Wireless goes over the internet
   (nn_wonder_ldn.c). They are the two ways to connect, both of them on to Local Wireless */
static int rooms_seen;
static int64_t rooms_until;   /* (until then the choice is made: its result comes to both calls, as "Local" the second time) */
int wonder_profile_set_privacy(int hidden);
int wonder_profile_set_enabled(int on);
static int campaign_result(Ctx *c, uint64_t buf) {
    char name[32];
    guest_string(c, buf, name, sizeof name);
    const int friends = !strcmp(name, "Friend"), local = !strcmp(name, "Local");
    if (rooms_seen && (friends || local)) {
        if (local && hos_now_ns() < rooms_until) return 1;
        const int kept = wonder_profile_set_enabled(1) && wonder_profile_set_privacy(friends);
        hos_log("wonder-online: Game Rooms: %s chosen%s", friends ? "Private relay" : "Direct connection", kept ? "" : " (could not be saved)");
        if (friends) guest_string_set(c, buf, "Local");
        rooms_until = hos_now_ns() + 1000000000LL;
        return 1;
    }
    if (!strcmp(name, "Connect")) {
        guest_string_set(c, buf, "OK");
        if (hos_coop_session()) return 1;   /* (it is on: the window closes) */
        campaign_until = hos_now_ns() + 5000000000LL;
        hos_hid_tap("1.2:A/100");
        return 1;
    }
    if (strcmp(name, "NetworkSetting") || hos_now_ns() >= campaign_until) return 0;
    campaign_until = 0;
    guest_string_set(c, buf, "Option");
    hos_coop_opened();
    hos_pcm_coop_ask();
    return 1;
}
/* text with a line break where a line gets too long for the window (a wide letter, as Japanese's, counts two). Thai comes with
   its line breaks (gpu/vk/vk_menu.cpp pcs_native_help), in its own letters or on the button icons' font's codes (U+E0C3 on) */
static void wrapped(char *out, size_t cap, const char *text) {
    enum { LINE = 42 };
    if (strstr(text, "\xe0\xb8") || strstr(text, "\xe0\xb9") || strstr(text, "\xee\x84") || strstr(text, "\xee\x85")) {
        snprintf(out, cap, "%s", text);
        return;
    }
    size_t n = 0, space = 0;
    int wide = 0, since = 0;   /* (the line's width, and that since its last space) */
    for (const unsigned char *p = (const unsigned char *)text; *p && n + 6 < cap;) {
        const int bytes = *p < 0x80 ? 1 : *p < 0xe0 ? 2 : *p < 0xf0 ? 3 : 4, w = bytes > 2 ? 2 : 1;
        if (*p == '\n') wide = since = 0, space = 0;
        else if (wide + w > LINE && space) out[space] = '\n', wide = since, space = 0;
        else if (wide + w > LINE && bytes > 2) out[n++] = '\n', wide = since = 0;
        if (*p == ' ') space = n, since = 0;
        else if (*p != '\n') since += w;
        if (*p != '\n') wide += w;
        for (int i = 0; i < bytes && *p; i++) out[n++] = (char)*p++;
    }
    out[n] = 0;
}
/* A text of that window's just set: the button's name, what it says of it, and the state shown without a room */
static int campaign_text(Ctx *c, uint64_t box, const char *name) {
    const int txt = !strcmp(name, "T_Txt"), says = !strcmp(name, "T_Explanation"), state = !strcmp(name, "T_State");
    uint64_t at = box;
    char pane[25];
    for (int up = 0; up < 16; up++) {
        const uint64_t parent = recomp_load64(c, at + 0x18);
        if (!hos_pcm_ptr_ok(parent)) break;
        at = parent;
        guest_string(c, at + 0xb0, pane, sizeof pane);
        if (!strncmp(name, "T_BtnName", 9) && (!strcmp(pane, "L_FriendBtn") || !strcmp(pane, "L_LocalBtn"))) {
            rooms_seen = 1;
            hos_pcm_box_text(c, box, rx_quit_text(pane[2] == 'F' ? MKWVK_ROOMS_RELAY : MKWVK_ROOMS_DIRECT));
            return 1;
        }
        if (!says && !state && !strcmp(pane, "L_WorldMatchBtn00")) {
            hos_pcm_box_text(c, box, rx_quit_text(MKWVK_CAMPAIGN_LABEL));
            return 1;
        }
    }
    const uint64_t button = last_cursor ? recomp_load64(c, last_cursor + 0x58) : 0;
    pane[0] = 0;
    if (hos_pcm_ptr_ok(button)) part_name(c, recomp_load64(c, button + 0x18), pane, sizeof pane);
    if (txt && hos_pcm_pane(c, at, "L_FriendBtn") && hos_pcm_pane(c, at, "L_LocalBtn")) {
        const int direct = !strcmp(pane, "L_LocalBtn");
        char text[512], lines[540];
        snprintf(text, sizeof text, "%s\n%s", rx_quit_text(direct ? MKWVK_ROOMS_DIRECT_BEST : MKWVK_ROOMS_RELAY_BEST),
                 rx_quit_text(direct ? MKWVK_ROOMS_DIRECT_HELP : MKWVK_ROOMS_RELAY_HELP));
        wrapped(lines, sizeof lines, text);
        hos_pcm_box_text(c, box, lines);
        return 1;
    }
    if ((!says && !state) || !hos_pcm_pane(c, at, "L_WorldMatchBtn00")) return 0;
    if (state) {
        WonderCoopView view = {0};   /* (its lobby stays open behind the window) */
        if (hos_coop_session() || (wonder_coop_ui(COOP_UI_VIEW, &view, sizeof view) && view.phase >= COOP_LOBBY)) hos_pcm_box_text(c, box, rx_quit_text(MKWVK_CAMPAIGN_LABEL));
        else if (wonder_online_node() < 0) hos_pcm_box_text(c, box, rx_quit_text(MKWVK_CAMPAIGN_OFF));
        return 1;
    }
    if (!strcmp(pane, "L_WorldMatchBtn00"))
        hos_pcm_box_text(c, box, rx_quit_text(MKWVK_CAMPAIGN_HELP));
    return 1;
}
#endif
/* (f_80834160, nx2/oot_patches.py) A button's result, before the game looks its name up among its own: buf holds it (64
   bytes). Quit Game's becomes the one of the button above it */
void hos_quit_ui_name(Ctx *c, uint64_t screen, uint64_t buf) {
    static const char *const results[][2] = {{"QuitGameOut", "Out"}, {"QuitGameTitle", "BackToTitle"}};
    char name[32];
    quit_renamed = 0;
#ifdef WONDER_WITH_ONLINE
    if (campaign_result(c, buf)) return;
#endif
    hos_title_ui_name(c, screen, buf);
    if (!quit_ui_dir[0]) return;
    guest_string(c, buf, name, sizeof name);
    if (screen == quit_from) quit_from = 0;
    for (size_t i = 0; i < sizeof results / sizeof *results; i++)
        if (!strcmp(name, results[i][0])) {
            if (i == 1) quit_from = screen;
            guest_string_set(c, buf, results[i][1]);
            quit_menu = screen;
            quit_asking = 0;
            quit_renamed = 1;
        }
}
/* (the same, after it) The result about to be written: the dialog's, or another button's */
void hos_quit_ui_result(Ctx *c, uint64_t buf) {
    char name[32];
#ifdef WONDER_WITH_ONLINE
    if (campaign_result(c, buf)) return;   /* (that window's buttons come only here) */
#endif
    if (!quit_ui_dir[0]) return;
    if (quit_renamed) {
        quit_renamed = 0;
        return;
    }
    quit_menu = 0;
    if (!quit_asking) return;
    quit_asking = 0;
    guest_string(c, buf, name, sizeof name);
    if (strcmp(name, "Choice2")) return;
    guest_string_set(c, buf, "Choice1");   /* (Back: the dialog closes and the course goes on until the game has closed) */
    if (hos_wonder_coop_pressed(0)) rx_quit_game();   /* (in a session, for the player who pressed it alone) */
}

/* (f_808683d0, from hos_pcm_key) A key for a screen: the menu has them again, so its dialog is gone or none came */
void hos_quit_ui_key(uint64_t screen) {
    if (quit_menu && screen == quit_menu) quit_menu = 0;
}

/* (f_803d6080) The game has set a text box's text. The dialog Quit Game opened gets its question. Its label has no text of the
   game's: it is set with the texts either menu sets each time it is made (a button's caption, the heart counter's number).
   A pane's parent is at +0x18, its name at +0xb0 */
void hos_quit_ui_text(Ctx *c, uint64_t box) {
    char name[25];
    if (!hos_pcm_ptr_ok(box)) return;
    guest_string(c, box + 0xb0, name, sizeof name);
#ifdef WONDER_WITH_ONLINE
    if (campaign_text(c, box, name)) return;
#endif
    if (!quit_ui_dir[0]) return;
    if (!strcmp(name, "T_Text")) {
        quit_asking = quit_menu != 0;
        if (!quit_asking) return;
        char text[512];
        snprintf(text, sizeof text, "%s\n\n%s", rx_quit_text(MKWVK_QUIT_ASK), rx_quit_text(MKWVK_QUIT_WARN));
        hos_pcm_box_text(c, box, text);
        return;
    }
    if (strncmp(name, "T_BtnName", 9) && strcmp(name, "T_MMPNum")) return;
    uint64_t root = box;
    for (int up = 0; up < 16; up++) {
        const uint64_t parent = recomp_load64(c, root + 0x18);
        if (!hos_pcm_ptr_ok(parent)) break;
        root = parent;
    }
    const uint64_t quit = hos_pcm_pane(c, root, "L_QuitBtn");
    if (!quit) return;
    static const char *const boxes[] = {"T_BtnName", "T_BtnNameLoop"};   /* (at rest, and selected) */
    for (size_t i = 0; i < sizeof boxes / sizeof *boxes; i++) {
        const uint64_t label = hos_pcm_pane(c, quit, boxes[i]);
        if (label) hos_pcm_box_text(c, label, rx_quit_text(MKWVK_QUIT_LABEL));
    }
}

/* The name of a button's part (its pane's), "" without one */
static const char *part_name(Ctx *c, uint64_t part, char *name, size_t cap) {
    const uint64_t at = hos_pcm_ptr_ok(part) ? recomp_load64(c, part + 0x18) : 0;
    name[0] = 0;
    if (hos_pcm_ptr_ok(at)) guest_string(c, at, name, cap);
    return name;
}

/* (f_80570780, before it picks where a direction leads: f_8056fdb0) A menu's buttons can name their neighbours, and the one named
   is taken before any search by place. The Main Menu's do: Return to Title's Down is the bottom row, whose Up is Return to
   Title, so Quit Game between them was passed over. It is put between them here, each time (the menu may set its own again).
   cursor +0x58: the button it is on; a button: +0x18 its part (name at +0x18), +0x20 the screen, +0x28 its neighbours, up down
   left right; the screen's buttons: a ring at +0x80, linked 8 into each button */
void hos_quit_ui_links(Ctx *c, uint64_t cursor) {
    enum { UP = 0x28, DOWN = 0x30, LEFT = 0x38, RIGHT = 0x40 };
    uint64_t items[64], title = 0, quit = 0;
    int n = 0;
#ifdef WONDER_WITH_ONLINE
    last_cursor = cursor;
#endif
    if (!quit_ui_dir[0]) return;
    const uint64_t at = recomp_load64(c, cursor + 0x58);
    const uint64_t screen = hos_pcm_ptr_ok(at) ? recomp_load64(c, at + 0x20) : 0;
    if (!hos_pcm_ptr_ok(screen)) return;
    for (uint64_t node = recomp_load64(c, screen + 0x88); hos_pcm_ptr_ok(node) && node != screen + 0x80 && n < 64;
         node = recomp_load64(c, node + 8)) {
        char name[16];
        const uint64_t item = node - 8;
        items[n++] = item;
        part_name(c, recomp_load64(c, item + 0x18), name, sizeof name);
        if (!strcmp(name, "L_TitleBtn")) title = item;
        else if (!strcmp(name, "L_QuitBtn")) quit = item;
    }
    if (!title || !quit) return;   /* (the course's menu: its buttons are found by place) */
    const uint64_t below = recomp_load64(c, title + DOWN);
    if (below != quit) {
        recomp_store64(c, quit + DOWN, below);
        recomp_store64(c, title + DOWN, quit);
    }
    recomp_store64(c, quit + UP, title);
    recomp_store64(c, quit + LEFT, recomp_load64(c, title + LEFT));
    recomp_store64(c, quit + RIGHT, recomp_load64(c, title + RIGHT));
    for (int i = 0; i < n; i++)
        if (items[i] != quit && recomp_load64(c, items[i] + UP) == title) recomp_store64(c, items[i] + UP, quit);
}

/* (f_8056f3a0, the Main Menu shown) It puts the cursor on the button of the last result: back from Quit Game's dialog that is
   Return to Title, whose result Quit Game borrowed. x0: the button about to have the cursor, of the screen's (+0x2b0, +0x2a8 of
   them; each: +8 its part) */
void hos_quit_ui_focus(Ctx *c, uint64_t screen) {
    char name[16];
    if (!quit_from || screen != quit_from) return;
    quit_from = 0;
    if (!hos_pcm_ptr_ok(c->x[0]) || strcmp(part_name(c, recomp_load64(c, c->x[0] + 8), name, sizeof name), "L_TitleBtn")) return;
    const uint64_t buttons = recomp_load64(c, screen + 0x2b0);
    const uint32_t n = (uint32_t)recomp_load32(c, screen + 0x2a8);
    for (uint32_t i = 0; hos_pcm_ptr_ok(buttons) && i < n && i < 64; i++) {
        const uint64_t button = recomp_load64(c, buttons + 8 * i);
        if (!hos_pcm_ptr_ok(button) || strcmp(part_name(c, recomp_load64(c, button + 8), name, sizeof name), "L_QuitBtn")) continue;
        c->x[0] = button;
        return;
    }
}
