/* (Wondershot) The title screen's "PC settings" cogwheel, where the game has "Launch Nintendo Switch edition".

   The button and what follows its press are the game's: nx2/wonder_title_button.py, on the player's PC, draws a cog over its
   Switch logo and makes the title's sequence run the game's Options module where it ran the launch confirmation
   (<game folder>/title_ui). Here: which files are served, and what the press tells the Options screen (wonder_pc_menu.c). */
#include "hos.h"
#include <windows.h>
#include <stdio.h>
#include <string.h>

#define TITLE_VTABLE 0x837c2ca0ull   /* (UITitleScreen) */

int hos_mods_file(const char *rel, char *out, size_t cap);   /* mods.c */
int hos_coop_session(void);
void hos_pcm_title_ask(void);   /* (wonder_pc_menu.c) */

static char title_ui_dir[1024], title_ui_shape[8];   /* ("" : the game's own button) */

/* (boot, after the mods and the wide UI) shape: the wide UI's folder, NULL for the game's own 16:9 layouts */
void hos_title_ui_init(const char *image_path, const char *shape) {
    /* These are one thing: with a mod's file for any, none is served (a press must not be told to the Options screen while
       the title still asks to launch the Switch edition, or where the title has no Options screen to open) */
    static char tables[2][128];   /* (the two tables, by the names this copy of the game opens: files.txt) */
    static const char *const files[] = {"Layout/LSwitchBtn.Nin_Ounce_NVN2.blarc.zs", "Pack/PostResident.pack.zs", tables[0], tables[1]};
    title_ui_dir[0] = 0;
    const char *slash = strrchr(image_path, '/'), *back = strrchr(image_path, '\\');
    if (back > slash) slash = back;
    char dir[900], path[1024];
    snprintf(dir, sizeof dir, "%.*stitle_ui", slash ? (int)(slash - image_path + 1) : 0, image_path);
    snprintf(title_ui_shape, sizeof title_ui_shape, "%s", shape ? shape : "16x9");
    snprintf(path, sizeof path, "%s/version.txt", dir);
    FILE *f = fopen(path, "rb");
    int version = 0;
    if (f) version = fgetc(f), fclose(f);
    if (version != '3') {
        hos_log("boot: no PC settings button on the title screen (%s)", version ? "another version's files" : "no files");
        return;
    }
    snprintf(path, sizeof path, "%s/files.txt", dir);
    f = fopen(path, "rb");
    const int listed = f ? fscanf(f, "%127s %127s", tables[0], tables[1]) : 0;
    if (f) fclose(f);
    if (listed != 2) {
        hos_log("boot: no PC settings button on the title screen: no list of its files");
        return;
    }
    for (size_t i = 0; i < sizeof files / sizeof *files; i++) {
        if (hos_mods_file(files[i], path, sizeof path)) {
            hos_log("boot: no PC settings button on the title screen: a mod has %s", files[i]);
            return;
        }
        snprintf(path, sizeof path, i ? "%s/%.0s%s" : "%s/%s/%s", dir, title_ui_shape, files[i]);   /* (only the layout has shapes) */
        if (GetFileAttributesA(path) == INVALID_FILE_ATTRIBUTES) {
            hos_log("boot: no PC settings button on the title screen: no %s", path);
            return;
        }
    }
    snprintf(title_ui_dir, sizeof title_ui_dir, "%s", dir);
    hos_log("boot: the title screen has a PC settings button (%s)", title_ui_shape);
}

/* (mods.c) The button's file for a RomFS path */
int hos_title_ui_romfs(const char *rel, char *out, size_t cap) {
    if (!title_ui_dir[0]) return 0;
    const int layout = !strncmp(rel, "Layout/", 7);
    const int n = snprintf(out, cap, layout ? "%s/%s/%s" : "%s/%.0s%s", title_ui_dir, title_ui_shape, rel);
    return n > 0 && (size_t)n < cap && GetFileAttributesA(out) != INVALID_FILE_ATTRIBUTES;
}

/* (hos_quit_ui_name, f_80834160) A button's result: buf holds its name (64 bytes). The title's "Switch" button is ours */
void hos_title_ui_name(Ctx *c, uint64_t screen, uint64_t buf) {
    if (!title_ui_dir[0] || recomp_load64(c, screen) != TITLE_VTABLE) return;
    char name[8];
    for (size_t i = 0; i < sizeof name; i++)
        if (!(name[i] = (char)recomp_load8(c, buf + i))) break;
    if (memcmp(name, "Switch", 7)) return;
    if (!hos_coop_session()) {
        hos_pcm_title_ask();
        return;
    }
    /* (PC Settings is off in an Online Campaign session, and the stock Options would open on every PC in lockstep: the press
       is made the title's own "back to press a button") */
    const char *back = "BackToDecideKey";
    do recomp_store8(c, buf++, (uint8_t)*back); while (*back++);
}
