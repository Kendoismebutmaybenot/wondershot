/* The game's languages, one table for the host (nn_applet.c: language.txt, nn::oe::GetDesiredLanguage) and the Insert menu
   (gpu/vk/vk_menu_i18n.cpp: the Game language row). The one answer to GetDesiredLanguage picks the game's texts
   (Mals/<texts>.*) and its voices (Voice/Resource/<voices>), so a language is chosen once for both. Polish and Thai have no
   voices of their own: the game picks another language's for them. New languages go at the end.
   Needs <windows.h> (or host/posix's) included before it. C and C++. */
#ifndef HOS_GAME_LANGUAGE_H
#define HOS_GAME_LANGUAGE_H
#include <ctype.h>
#include <stdio.h>

typedef struct {
    const char *code;     /* language.txt's, and what the menu calls it */
    const char *system;   /* what GetDesiredLanguage answers (nn::settings::LanguageCode): the console calls European Portuguese "pt" */
    const char *name;     /* in English, for language.txt's comments */
    const char *native;   /* its own name, for the menu's row */
    /* The names of its files, checked before the game is told this language (hos_game_lang_check). 0: not checked, or none */
    const char *texts;    /* Mals/<texts>.* */
    const char *voices;   /* Voice/Resource/<voices> */
    const char *font;     /* Font/Font_<font>.Nin_Ounce_NVN2.*: the game stops at its start without it. Thai's came with a later
                             version of the add-on content than its texts did with the game's, so a copy can have one alone */
} HosGameLang;

static const HosGameLang hos_game_langs[] = {
    {"en-US", "en-US", "English (US)", "English (US)", 0, 0, 0},
    {"en-GB", "en-GB", "English (UK)", "English (UK)", 0, 0, 0},
    {"fr", "fr", "French (France)", "Français (France)", 0, 0, 0},
    {"fr-CA", "fr-CA", "French (Canada)", "Français (Canada)", 0, 0, 0},
    {"de", "de", "German", "Deutsch", 0, 0, 0},
    {"it", "it", "Italian", "Italiano", 0, 0, 0},
    {"es", "es", "Spanish (Spain)", "Español (España)", 0, 0, 0},
    {"es-419", "es-419", "Spanish (Latin America)", "Español (Latinoamérica)", 0, 0, 0},
    {"pt-BR", "pt-BR", "Portuguese (Brazil)", "Português (Brasil)", 0, 0, 0},
    {"pt-PT", "pt", "Portuguese (Portugal)", "Português (Portugal)", "EUpt", "EUpt", 0},
    {"nl", "nl", "Dutch", "Nederlands", 0, 0, 0},
    {"pl", "pl", "Polish", "Polski", 0, 0, 0},
    {"ru", "ru", "Russian", "Русский", 0, 0, 0},
    {"ja", "ja", "Japanese", "日本語", 0, 0, 0},
    {"ko", "ko", "Korean", "한국어", 0, 0, 0},
    {"zh-Hans", "zh-Hans", "Chinese (Simplified)", "简体中文", 0, 0, 0},
    {"zh-Hant", "zh-Hant", "Chinese (Traditional)", "繁體中文", 0, 0, 0},
    {"th", "th", "Thai", "ไทย", "THth", 0, "THth"},
};
enum { HOS_GAME_LANG_COUNT = sizeof hos_game_langs / sizeof hos_game_langs[0] };

static inline int hos_game_lang_same(const char *a, const char *b) {
    while (*a && tolower((unsigned char)*a) == tolower((unsigned char)*b)) a++, b++;
    return !*a && !*b;
}
/* The language a code names, in any case, by language.txt's code or the console's ("pt" is pt-PT); -1: none the game has */
static inline int hos_game_lang_find(const char *code) {
    for (int i = 0; i < HOS_GAME_LANG_COUNT; i++)
        if (hos_game_lang_same(code, hos_game_langs[i].code) || hos_game_lang_same(code, hos_game_langs[i].system)) return i;
    return -1;
}
static inline int hos_game_lang_is_dir(const char *path) {
    const DWORD a = GetFileAttributesA(path);
    return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY);
}
/* Asked of the game's files: whether folder is there (prefix 0), or holds a file whose name starts with prefix */
typedef int (*HosGameLangLook)(const char *folder, const char *prefix);
static inline int hos_game_lang_on_disk(const char *folder, const char *prefix) {
    char path[1024];
    if (!prefix) return hos_game_lang_is_dir(folder);
    snprintf(path, sizeof path, "%s/%s*", folder, prefix);
    WIN32_FIND_DATAA found;
    const HANDLE h = FindFirstFileA(path, &found);
    if (h == INVALID_HANDLE_VALUE) return 0;
    FindClose(h);
    return 1;
}
/* The language's files the game would ask for and not find: "texts", "voices" or "font"; 0 when they are all there. 0 as well
   when there is no telling: a language that is not checked, or a romfs folder that is not at that path (--romfs elsewhere, a
   path the ANSI calls cannot name). A language is only refused when the romfs is there and its files are not in it.
   romfs: the one the game reads, with the add-on content's files over the game's (nx2/make_wonder.py layers them) */
static inline const char *hos_game_lang_check(int index, const char *romfs, HosGameLangLook look) {
    char folder[1024], prefix[64];
    if (index < 0 || index >= HOS_GAME_LANG_COUNT || !romfs || !look(romfs, 0)) return 0;
    const HosGameLang *g = &hos_game_langs[index];
    if (g->voices) {
        snprintf(folder, sizeof folder, "%s/Voice/Resource/%s", romfs, g->voices);
        if (!look(folder, 0)) return "voices";
    }
    if (g->texts) {
        snprintf(prefix, sizeof prefix, "%s.", g->texts);
        snprintf(folder, sizeof folder, "%s/Mals", romfs);
        if (!look(folder, prefix)) return "texts";
    }
    if (g->font) {
        snprintf(prefix, sizeof prefix, "Font_%s.Nin_Ounce_NVN2.", g->font);
        snprintf(folder, sizeof folder, "%s/Font", romfs);
        if (!look(folder, prefix)) return "font";
    }
    return 0;
}
/* hos_game_lang_check on a folder on the disk */
static inline int hos_game_lang_installed(int index, const char *romfs) {
    return !hos_game_lang_check(index, romfs, hos_game_lang_on_disk);
}
#endif
