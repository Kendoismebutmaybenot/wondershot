"""The cursor stays on its row when rows above it are shown or hidden (live HDR).

The Insert menu keeps its selection as a place among a tab's shown rows (tab_selected); PC Settings does the same in the
game's own list, with the host keeping the focused row's index. Live HDR hides or shows the rows above HDR frames after the
toggle, when the swapchain handover completes, so both menus must follow their row by identity instead of leaving the index
on another row.

No game or GPU: the Insert menu's remember/sync functions, the host's pcm_follow_row (with a stub page) and the renderer's
pc_menu_locate are compiled from the real sources with stubs and run.

    python -I -B tests/test_menu_cursor_follow.py [--cxx g++]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from srccut import block  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

INSERT_FIXTURE = r"""
#include <algorithm>
#include <cstdio>
#include <vector>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum { TAB_FPS_DEV = 2 };
int tab_selected[TAB_FPS_DEV + 1] = {};
int tab_selected_row[TAB_FPS_DEV + 1] = {-1, -1, -1};
float scroll_at[TAB_FPS_DEV + 1], scroll_want[TAB_FPS_DEV + 1];
int scrolled_to[TAB_FPS_DEV + 1] = {-1, -1, -1};
static std::vector<int> order = {0, 1, 2, 3, 4, 5, 6, 7};
static bool shown[8] = {true, true, true, true, true, true, true, true};
const std::vector<int>& row_order(int) { return order; }
bool row_shown(int i) { return shown[i]; }
@@TAB_COUNT@@
@@TAB_ROW_TO_GLOBAL@@
@@REMEMBER@@
@@SYNC@@
int main() {
    // (rows 1..3 sit above HDR row 5 on the tab's list; rows 0 and 4 are kept headings/rows)
    tab_selected[0] = 5;
    remember_tab_selection(0);
    scroll_at[0] = scroll_want[0] = 4.0f;   // (row 4 is the first row shown)
    scrolled_to[0] = 5;
    // (HDR starts rendering a few frames after the toggle: rows above it disappear)
    shown[1] = shown[2] = shown[3] = false;
    sync_tab_selection(0);
    CHECK(tab_row_to_global(0, tab_selected[0]) == 5);
    CHECK(tab_selected[0] == 2);
    // (the list's top stays on the same row: global row 4 is still the first shown, now local row 1)
    CHECK((int)scroll_at[0] == 1 && (int)scroll_want[0] == 1 && scrolled_to[0] == 2);
    // (HDR turns off again: the rows above come back; the cursor stays on HDR row 5, the top back on row 4)
    shown[1] = shown[2] = shown[3] = true;
    sync_tab_selection(0);
    CHECK(tab_row_to_global(0, tab_selected[0]) == 5 && tab_selected[0] == 5);
    CHECK((int)scroll_at[0] == 4 && (int)scroll_want[0] == 4 && scrolled_to[0] == 5);
    // (rows hidden below the selection do not move it or the scroll)
    shown[7] = false;
    sync_tab_selection(0);
    CHECK(tab_selected[0] == 5 && (int)scroll_at[0] == 4);
    // (the remembered row itself hidden: the current behaviour is kept, it is not moved to another row)
    shown[5] = false;
    sync_tab_selection(0);
    CHECK(tab_selected[0] == 5);
    std::puts("PASS: Insert menu cursor follows its row when rows above it hide/show");
    return 0;
}
"""

HOST_FIXTURE = r"""
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <vector>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
static std::vector<const char*> page_keys;
int rx_pc_menu_locate(int page, const char* key, int* index) {
    (void)page;
    if (index) {
        *index = -1;
        if (key && *key)
            for (size_t i = 0; i < page_keys.size(); i++)
                if (!std::strcmp(page_keys[i], key)) { *index = (int)i; break; }
    }
    return (int)page_keys.size();
}
@@FOLLOW@@
int main() {
    // (Display page: Window scaling filter, CRT filter and CRT lines above HDR)
    page_keys = {"screen", "upscaling", "crt_filter", "crt_lines", "hdr", "hdr_paper_white"};
    int count = (int)page_keys.size(), at = 4;   // (the cursor is on HDR)
    const char* remembered = "hdr";
    // (HDR active: the three rows above HDR hide a few frames later)
    page_keys = {"screen", "hdr", "hdr_paper_white"};
    int n = 0;
    int to = pcm_follow_row(-1, at, count, remembered, &n);
    CHECK(to == 1 && n == 3);
    at = to, count = n;
    CHECK(!std::strcmp(page_keys[(size_t)at], "hdr"));
    // (HDR off again: they come back, the cursor follows HDR to its new index)
    page_keys = {"screen", "upscaling", "crt_filter", "crt_lines", "hdr", "hdr_paper_white"};
    to = pcm_follow_row(-1, at, count, remembered, &n);
    CHECK(to == 4 && n == 6);
    at = to, count = n;
    CHECK(!std::strcmp(page_keys[(size_t)at], "hdr"));
    // (unchanged: nothing to do)
    to = pcm_follow_row(-1, at, count, remembered, &n);
    CHECK(to == -1 && n == count);
    // (remembered row hidden: keep the current place, clamped to the page)
    page_keys = {"screen", "other"};
    to = pcm_follow_row(-1, 1, count, remembered, &n);
    CHECK(to == 1 && n == 2);
    to = pcm_follow_row(-1, 5, count, remembered, &n);
    CHECK(to == 1 && n == 2);
    std::puts("PASS: PC Settings cursor follows HDR by key when rows above it hide/show");
    return 0;
}
"""

VK_LOCATE_FIXTURE = r"""
#include <cstdio>
#include <cstring>
#include <mutex>
#include <vector>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
@@PCS_LINE@@;
struct RowStub { const char* key; };
static RowStub fake_rows[8];
struct RowsStub { RowStub& operator[](int i) { return fake_rows[i]; } };
static RowsStub rows;
static std::mutex menu_mu;
static void bridge_probe_first() {}
static std::vector<PcsLine> fake_lines;
static std::vector<PcsLine> pcs_lines(int) { return fake_lines; }
struct MkwVkPcItem { const char* key; };
static bool ach_page(int page) { return page == 110; }   // (the achievements' pages have their own lines)
static int ach_rows(int) { return 2; }
static bool ach_line(int, int i, MkwVkPcItem* out) {
    if (i < 2) out->key = i ? "ach_story" : "ach_summary";
    return i < 2;
}
static const char* pcs_key(const RowStub& r) { return r.key; }
@@LOCATE@@
int main() {
    fake_rows[0].key = "screen";
    fake_rows[1].key = "upscaling";
    fake_rows[2].key = "hdr";
    // (heading, Screen, Window scaling filter, HDR, HDR paper white)
    fake_lines = {{0, -1, "HDR", -1}, {1, 0, nullptr, -1}, {1, 1, nullptr, -1}, {1, 2, nullptr, -1}, {1, 3, nullptr, -1}};
    fake_rows[3].key = "hdr_paper_white";
    int index = -2;
    CHECK(pc_menu_locate(-1, "hdr", &index) == 5 && index == 3);
    // (upscaling hidden: HDR moves up one index; headings stay without a row key)
    fake_lines = {{0, -1, "HDR", -1}, {1, 0, nullptr, -1}, {1, 2, nullptr, -1}, {1, 3, nullptr, -1}};
    CHECK(pc_menu_locate(-1, "hdr", &index) == 4 && index == 2);
    // (missing or empty key: -1)
    CHECK(pc_menu_locate(-1, "upscaling", &index) == 4 && index == -1);
    CHECK(pc_menu_locate(-1, "", &index) == 4 && index == -1);
    CHECK(pc_menu_locate(-1, nullptr, &index) == 4 && index == -1);
    CHECK(pc_menu_locate(110, "ach_story", &index) == 2 && index == 1);
    CHECK(pc_menu_locate(110, "hdr", &index) == 2 && index == -1);
    std::puts("PASS: pc_menu_locate reports the current line count and a row key's index");
    return 0;
}
"""


ROWS_HIDDEN_FIXTURE = r"""
#include <cstdio>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum HdrSdrWhy : int { hdr_sdr_none, hdr_sdr_no_extension, hdr_sdr_os_off };
struct HdrSwapState { int active = 0; bool swap_hdr = false; HdrSdrWhy sdr_why = hdr_sdr_none; };
static int requested = 0;
static HdrSwapState state;
static int menu_hdr_requested() { return requested; }
static HdrSwapState hdr_swap_state_load() { return state; }
@@HIDDEN@@
int main() {
    // (the 8-bit scale rows go with the press, with the HDR rows: on asked, before the handover completes)
    requested = 2, state = {};
    CHECK(wonder_hdr_rows_hidden());
    state = {2, true, hdr_sdr_none};
    CHECK(wonder_hdr_rows_hidden());
    // (off asked: shown at once, while the handover still renders HDR)
    requested = 0;
    CHECK(!wonder_hdr_rows_hidden());
    // (refused, Windows HDR off: shown, HDR is not rendering)
    requested = 2, state = {0, false, hdr_sdr_os_off};
    CHECK(!wonder_hdr_rows_hidden());
    // (a hand-edited 1: as before, not Wonder's HDR)
    requested = 1, state = {};
    CHECK(!wonder_hdr_rows_hidden());
    std::puts("PASS: the 8-bit scale rows hide with the HDR request unless HDR is refused");
    return 0;
}
"""
def compile_run(cxx, source, tmp, name):
    src = Path(tmp) / (name + ".cpp")
    exe = Path(tmp) / (name + ".exe" if os.name == "nt" else name)
    src.write_text(source, encoding="utf-8")
    subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


def need(ok, what):
    if not ok:
        raise SystemExit("FAIL: " + what)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    a = p.parse_args()
    menu = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
    host = (ROOT / "host/wonder_pc_menu.c").read_text(encoding="utf-8")
    api = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
    header = (ROOT / "gpu/vk/vk_menu.h").read_text(encoding="utf-8")
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    backend = (ROOT / "host/rx_backend.c").read_text(encoding="utf-8")
    version = int(re.search(r"#define MKWVK_API_VERSION (\d+)", api).group(1))
    need(version >= 51 and "int (*pc_menu_locate)(int page, const char *key, int *index);" in api,
         "vk_api.h: the PC Settings locate call is missing (API version 51)")
    need("int pc_menu_locate(int page, const char* key, int* index);" in header, "vk_menu.h: no pc_menu_locate")
    need("t.pc_menu_locate = pc_menu_locate;" in replay, "vk_replay.cpp: pc_menu_locate is not given to the host")
    need("int rx_pc_menu_locate(int page, const char *key, int *index)" in backend and
         "vk->pc_menu_locate(page, key, index)" in backend, "host/rx_backend.c: no rx_pc_menu_locate bridge")
    need("rx_pc_menu_locate(" in host and "pcm_follow_row(" in host and "pcm_sync_rows(c, screen)" in host,
         "host/wonder_pc_menu.c: PC Settings does not follow the cursor when its rows change")
    # (the row stays known by its key through the refill: read again by index after it, the HDR handover could have moved the
    # rows above once more, and the cursor followed whatever row had come to that index, Window scaling filter or Paper white)
    repage = block(host, "static void pcm_repage(")
    need("const char *key" in repage and "pcm_cursor_key[0] = 0;" not in repage and "pcm_cursor_at = pcm_cursor_key[0] ? to" in repage,
         "host/wonder_pc_menu.c: pcm_repage forgets the cursor's row key")
    need("if (!again) pcm_cursor_at = -1, pcm_cursor_key[0] = 0;" in block(host, "static void pcm_switch("),
         "host/wonder_pc_menu.c: refilling the same page forgets the cursor's row key")
    switch = block(host, "static void pcm_switch(")
    # (the refill's scroll is the row the list centres on: clamped as a top row, rows - 5, the cursor's row near the end was
    # off the list and the game put the cursor on Fullscreen monitor; and the cursor goes on its row in the refill's frame)
    need("if (top > rows - 3) top = rows - 3;" in switch and "if (top > rows - 5)" not in switch and
         "pcm_call(c, PCM_F_FOCUS, list, (uint64_t)pcm_go_pos" in switch,
         "host/wonder_pc_menu.c: the same page refilled scrolls its centre as a top row or leaves the cursor for later")
    need("pcm_hold_row >= 0 ? PCM_ID + pcm_hold_row : pcm_focused_option(c, screen)" in block(host, "static void pcm_sync_rows("),
         "host/wonder_pc_menu.c: a held cursor's stale focused part is taken for a move")
    need("sync_tab_selection(cur_tab);" in block(menu, "void draw_options(") and
         "sync_tab_selection(cur_tab);" in block(menu, "void menu_tick() {") and
         "remember_tab_selection(cur_tab);" in block(menu, "void menu_tick() {"),
         "vk_menu.cpp: the Insert menu does not sync/remember its selected row")

    with tempfile.TemporaryDirectory(prefix="menu-cursor-follow-") as tmp:
        insert = INSERT_FIXTURE
        for marker, source in {
            "@@TAB_COUNT@@": block(menu, "int tab_row_count(int t) {"),
            "@@TAB_ROW_TO_GLOBAL@@": block(menu, "int tab_row_to_global(int t, int local_idx) {"),
            "@@REMEMBER@@": block(menu, "void remember_tab_selection(int t) {"),
            "@@SYNC@@": block(menu, "void sync_tab_selection(int t) {"),
        }.items():
            insert = insert.replace(marker, source)
        compile_run(a.cxx, insert, tmp, "insert")

        host_fixture = HOST_FIXTURE.replace("@@FOLLOW@@", block(host, "static int pcm_follow_row("))
        compile_run(a.cxx, host_fixture, tmp, "host")

        locate = VK_LOCATE_FIXTURE.replace("@@PCS_LINE@@", block(menu, "struct PcsLine {")).replace(
            "@@LOCATE@@", block(menu, "int pc_menu_locate(int page, const char* key, int* index) {"))
        compile_run(a.cxx, locate, tmp, "locate")

        rows_hidden = ROWS_HIDDEN_FIXTURE.replace("@@HIDDEN@@", block(menu, "bool wonder_hdr_rows_hidden() {"))
        compile_run(a.cxx, rows_hidden, tmp, "rows_hidden")

    print("PASS: the Insert menu and PC Settings keep the cursor on HDR when rows above it hide and show")


if __name__ == "__main__":
    main()
