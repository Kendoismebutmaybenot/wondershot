"""The game's language: what language.txt's code makes the game ask for (host/nn_applet.c), what the Insert menu saves and
follows (gpu/vk/vk_menu_i18n.cpp), and a game folder without a language's files. Both sources' own functions are compiled into
small programs and run over throwaway game folders. No game. Windows (the compilers: CC and CXX, else clang or gcc on PATH).

Run with: python -I tests/test_game_language.py
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

HOST = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#include "hos_atomic_file.h"
#include "game_language.h"
static const char *folder;
#define hos_log(...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
static DWORD hos_game_path_a(char *out, DWORD size) { return (DWORD)snprintf(out, size, "%s\\wonder.exe", folder); }
const char *hos_romfs_dir;
/* (host/romfs.h, for a direct-read build: the same folder answers in the .nup's place) */
static int from_nup, thai_in_prompts;
int hos_romfs_indexed(const char *path) { (void)path; return from_nup; }
int hos_romfs_stat(const char *path, uint64_t *size) { (void)size; return hos_game_lang_is_dir(path) ? 2 : 0; }
int hos_romfs_list(const char *path, void (*fn)(void *, const char *, int, uint64_t), void *arg) {
    char all[1024];
    WIN32_FIND_DATAA f;
    snprintf(all, sizeof all, "%s/*", path);
    const HANDLE h = FindFirstFileA(all, &f);
    if (h == INVALID_HANDLE_VALUE) return 0;
    do fn(arg, f.cFileName, 0, 0); while (FindNextFileA(h, &f));
    FindClose(h);
    return 1;
}
int hos_prompts_thai(void) { return thai_in_prompts; }
/* FUNCTIONS */
int main(int argc, char **argv) {
    static char romfs[1024];
    folder = argv[1];
    snprintf(romfs, sizeof romfs, "%s/romfs", folder);
    hos_romfs_dir = romfs;
    from_nup = argc > 2 && !strcmp(argv[2], "nup");
    printf("%s\n", desired_language());
    if (argc > 2 && !strcmp(argv[2], "native")) {
        printf("%d", hos_native_thai());
        thai_in_prompts = 1;
        printf("%d", hos_native_thai());
        hos_plain_texts = 1;   /* (a window of the PC's own draws the text) */
        printf("%d\n", hos_native_thai());
    }
    return 0;
}
"""

MENU = r"""
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <utility>
#include <vector>
#include <windows.h>
#undef min
#undef max
#include "menu_i18n.h"
#include "hos_atomic_file.h"
#include "game_language.h"
static const char* folder;
static DWORD game_module_path(char* out, DWORD size) { return (DWORD)snprintf(out, size, "%s\\wonder.exe", folder); }
struct { int menu_lang = 0; } opts;
struct HostStub { int (*lang_installed)(int); };
static const HostStub* host = nullptr;   // (no host: the menu looks in the romfs folder itself)
/* FUNCTIONS */
// menu <folder> <menu_language> [code to choose in the Game language row]
int main(int argc, char** argv) {
    folder = argv[1];
    opts.menu_lang = atoi(argv[2]);
    if (argc > 3 && !set_game_language(hos_game_lang_find(argv[3]))) return 1;
    printf("running=%s\n", game_language().c_str());
    printf("row=%s\n", game_lang_code(game_lang_index()));
    printf("installed=%d\n", (int)game_lang_installed(game_lang_index()));
    printf("menu=%s\n", menu_i18n::kLangs[lang_now()].code);
}
"""


def between(path, start, end):
    src = (ROOT / path).read_text(encoding="utf-8")
    a = src.index(start)
    return src[a:src.index(end, a)]


def compiler(env, names):
    return os.environ.get(env) or next((p for p in map(shutil.which, names) if p), None)


@unittest.skipUnless(os.name == "nt", "the fixtures use the Windows file calls")
class GameLanguage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc, cxx = compiler("CC", ("clang", "gcc")), compiler("CXX", ("clang++", "g++"))
        if not cc or not cxx:
            raise unittest.SkipTest("no C and C++ compiler (set CC and CXX)")
        cls.tmp = tempfile.TemporaryDirectory(prefix="game-language-")
        out = Path(cls.tmp.name)
        host = between("host/nn_applet.c", "static void has_prefix(", "HLE(_ZN2nn2oe18GetDesiredLanguageEv)")
        menu = ("namespace menu_i18n = mkwvk::menu_i18n;\n"
                + between("gpu/vk/vk_menu_i18n.cpp", "namespace {\n/// The names the Language rows showed", "const char* lang_code() {"))
        (out / "host.c").write_text(HOST.replace("/* FUNCTIONS */", host), encoding="utf-8")
        (out / "menu.cpp").write_text(MENU.replace("/* FUNCTIONS */", menu), encoding="utf-8")
        flags = ["-I", str(ROOT / "host"), "-I", str(ROOT / "gpu" / "vk"), "-static"]
        cls.host, cls.menu = out / "host.exe", out / "menu.exe"
        subprocess.run([cc, "-std=gnu11", *flags, str(out / "host.c"), "-o", str(cls.host)], check=True)
        subprocess.run([cxx, "-std=c++20", *flags, str(out / "menu.cpp"), "-o", str(cls.menu)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def folder(self, code=None, assets=("Mals", "Voice", "Thai", "Thai font")):
        """A game folder: language.txt with a code line (None: no file), a romfs with European Portuguese's and Thai's files"""
        d = Path(tempfile.mkdtemp(dir=self.tmp.name))
        if code is not None:
            (d / "language.txt").write_bytes(b"# mine\n\n" + code.encode() + b"\n\n# pt-BR    Portuguese (Brazil)\n")
        if assets is not None:
            (d / "romfs").mkdir()
            if "Mals" in assets:
                (d / "romfs" / "Mals").mkdir()
                (d / "romfs" / "Mals" / "EUpt.Product.120.sarc.zs").write_bytes(b"x")
            if "Voice" in assets:
                (d / "romfs" / "Voice" / "Resource" / "EUpt").mkdir(parents=True)
            for name, path in (("Thai", "Mals/THth.Product.121.sarc.zs"), ("Thai font", "Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs"),
                               ("Switch 1 Thai font", "Font/Font_THth.Nin_NX_NVN.bfarc.zs")):
                if name in assets:
                    (d / "romfs" / path).parent.mkdir(exist_ok=True)
                    (d / "romfs" / path).write_bytes(b"x")
        return d

    def start(self, folder, env=None, *how):
        """What nn::oe::GetDesiredLanguage answers at a start, and the log"""
        clean = {k: v for k, v in os.environ.items() if k != "HOS_LANGUAGE"}
        p = subprocess.run([str(self.host), str(folder), *how], capture_output=True, text=True, check=True, env=clean | (env or {}))
        return p.stdout.strip(), p.stderr

    def look(self, folder, menu_language=0, choose=None):
        clean = {k: v for k, v in os.environ.items() if k != "HOS_LANGUAGE"}
        args = [str(self.menu), str(folder), str(menu_language)] + ([choose] if choose else [])
        p = subprocess.run(args, capture_output=True, text=True, check=True, env=clean)
        return dict(line.split("=", 1) for line in p.stdout.split())

    # ---- mapping
    def test_european_portuguese_is_the_consoles_pt(self):
        for code in ("pt-PT", "PT-pt", "pt"):
            with self.subTest(code=code):
                self.assertEqual(self.start(self.folder(code))[0], "pt")
        self.assertEqual(self.start(self.folder("en-US"), env={"HOS_LANGUAGE": "pt-pt"})[0], "pt")

    def test_every_other_language_answers_its_own_code(self):
        for code in ("en-US", "en-GB", "fr", "fr-CA", "de", "it", "es", "es-419", "pt-BR", "nl", "pl", "ru", "ja", "ko",
                     "zh-Hans", "zh-Hant", "th"):
            with self.subTest(code=code):
                folder = self.folder(code)
                self.assertEqual(self.start(folder)[0], code)
                self.assertEqual(self.look(folder)["row"], code)

    def test_defaults(self):
        self.assertEqual(self.start(self.folder("xx-XX"))[0], "en-US")
        folder = self.folder(None)
        self.assertEqual(self.start(folder)[0], "en-US")
        text = (folder / "language.txt").read_text(encoding="utf-8")
        self.assertIn("\nen-US\n", text)
        self.assertRegex(text, r"# pt-BR +Portuguese \(Brazil\)\n# pt-PT +Portuguese \(Portugal\)\n")
        self.assertRegex(text, r"# th +Thai\n")

    # ---- persistence
    def test_the_menus_choice_is_what_the_next_start_runs(self):
        folder = self.folder("en-US")
        before = (folder / "language.txt").read_bytes()
        for code, system in (("pt-PT", "pt"), ("pt-BR", "pt-BR"), ("th", "th"), ("en-US", "en-US"), ("th", "th"),
                             ("pt-PT", "pt")):
            seen = self.look(folder, choose=code)
            self.assertEqual(seen["row"], code)
            self.assertEqual((folder / "language.txt").read_bytes(), before.replace(b"\nen-US\n", b"\n%s\n" % code.encode()))
            for _ in range(2):   # (and the start after that)
                self.assertEqual(self.start(folder)[0], system)
                self.assertEqual(self.look(folder), {"running": code, "row": code, "installed": "1",
                                                     "menu": "en" if code == "en-US" else code})

    def test_menu_language_follows_the_game_unless_set(self):
        self.assertEqual(self.look(self.folder("pt-PT"))["menu"], "pt-PT")
        self.assertEqual(self.look(self.folder("pt-BR"))["menu"], "pt-BR")
        self.assertEqual(self.look(self.folder("pt-PT"), menu_language=2)["menu"], "pt-BR")
        self.assertEqual(self.look(self.folder("de"), menu_language=15)["menu"], "pt-PT")
        self.assertEqual(self.look(self.folder("th"))["menu"], "th")
        self.assertEqual(self.look(self.folder("th"), menu_language=1)["menu"], "en")
        self.assertEqual(self.look(self.folder("en-US"), menu_language=16)["menu"], "th")

    def test_saved_menu_languages_keep_their_numbers(self):
        """menu_language= in the options file is a number: the ones players have saved mean what they meant"""
        saved = ["en", "pt-BR", "es-419", "es", "fr", "de", "it", "nl", "pl", "ru", "ja", "ko", "zh-Hans", "zh-Hant", "pt-PT", "th"]
        folder = self.folder("en-US")
        for number, code in enumerate(saved, start=1):
            with self.subTest(menu_language=number):
                self.assertEqual(self.look(folder, menu_language=number)["menu"], code)

    # ---- a game folder without the files
    def test_missing_files_fall_back_to_english_and_keep_the_choice(self):
        for assets in ((), ("Mals",), ("Voice",)):
            with self.subTest(assets=assets):
                folder = self.folder("pt-PT", assets=assets)
                before = (folder / "language.txt").read_bytes()
                answer, log = self.start(folder)
                self.assertEqual(answer, "en-US")
                self.assertIn("pt-PT", log)
                self.assertIn("the game's files have no", log)
                self.assertEqual((folder / "language.txt").read_bytes(), before)
                self.assertEqual(self.look(folder), {"running": "pt-PT", "row": "pt-PT", "installed": "0", "menu": "pt-PT"})

    def test_the_games_keep_their_rows(self):
        """The Game language row steps through the table: Thai came after the 17 there were"""
        src = (ROOT / "host" / "game_language.h").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'^    \{"([\w-]+)", "', src, re.M),
                         ["en-US", "en-GB", "fr", "fr-CA", "de", "it", "es", "es-419", "pt-BR", "pt-PT", "nl", "pl", "ru", "ja", "ko",
                          "zh-Hans", "zh-Hant", "th"])

    def test_thai_without_its_files_falls_back_and_keeps_the_choice(self):
        # (it needs its texts and its Switch 2 font. No voices: the game has none in Thai and plays the American English ones)
        for assets, missing in ((("Thai",), "font"), (("Thai font",), "texts"), (("Thai", "Switch 1 Thai font"), "font"),
                                ((), "texts"), (("Thai", "Thai font"), None)):
            for how in ("folder", "nup"):
                with self.subTest(assets=assets, how=how):
                    folder = self.folder("th", assets=assets)
                    before = (folder / "language.txt").read_bytes()
                    answer, log = self.start(folder, None, how)
                    self.assertEqual(answer, "en-US" if missing else "th")
                    if missing:
                        self.assertIn("no %s for it" % missing, log)
                    self.assertEqual((folder / "language.txt").read_bytes(), before)
                    self.assertEqual(self.look(folder), {"running": "th", "row": "th", "installed": "0" if missing else "1", "menu": "th"})

    def test_what_the_games_text_boxes_draw_thai_with(self):
        # (2: the game's own Thai font, in Thai; 1: the button icons' font, once it has our letters; 0: neither)
        self.assertEqual(self.start(self.folder("th"), None, "native")[0].split(), ["th", "220"])
        self.assertEqual(self.start(self.folder("th", assets=()), None, "native")[0].split(), ["en-US", "010"])
        self.assertEqual(self.start(self.folder("ja"), None, "native")[0].split(), ["ja", "010"])

    def test_thai_made_by_the_build(self):
        """A copy with only the game's own Thai: the files nx2/wonder_thai.py made in thai/ stand in for the add-on's"""
        folder = self.folder("th", assets=())
        for name in ("Mals/THth.Product.110.sarc.zs", "Font/Font_THth.Nin_Ounce_NVN2.bfarc.zs"):
            self.assertEqual(self.start(folder)[0], "en-US")
            (Path(folder) / "thai" / name).parent.mkdir(parents=True)
            (Path(folder) / "thai" / name).write_bytes(b"")
        for mode in ([], ["nup"]):
            self.assertEqual(self.start(folder, None, *mode)[0], "th")

    def test_a_romfs_that_cannot_be_looked_into_is_not_refused(self):
        folder = self.folder("pt-PT", assets=None)
        self.assertEqual(self.start(folder)[0], "pt")
        self.assertEqual(self.look(folder)["installed"], "1")

    def test_only_the_later_languages_are_checked(self):
        self.assertEqual(self.start(self.folder("pt-BR", assets=()))[0], "pt-BR")
        self.assertEqual(self.start(self.folder("ko", assets=()), None, "nup")[0], "ko")

    # ---- the overlay's own pt-PT
    def test_pt_pt_is_its_own_translation(self):
        src = (ROOT / "gpu" / "vk" / "menu_i18n.h").read_text(encoding="utf-8")
        tables = {name: dict(re.findall(r'^    \{"((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\},$', body, re.M))
                  for name, body in re.findall(r'inline constexpr Entry (k\w+)\[\] = \{\n(.*?)\n\};', src, re.S)}
        pt, br = tables["kpt_PT"], tables["kpt_BR"]
        self.assertEqual(set(pt), set(br))
        for english, expected in (("Settings", "Definições"), ("Save", "Guardar"), ("Controller", "Comando"),
                                  ("Fullscreen", "Ecrã inteiro"), ("Mouse sensitivity", "Sensibilidade do rato")):
            self.assertEqual(pt[english], expected)
        brazilian = re.compile(r"\b(tela|arquivos?|mouse|usuário|salvar|salvo|você pode|controles?)\b", re.I)
        # (a mouse button is named "Mouse 4"/"Rato 4"; product and file names stay)
        self.assertEqual([v for v in pt.values() if brazilian.search(v)], [])


if __name__ == "__main__":
    unittest.main()
