"""Wondershot live HDR: failure handling, retry gating, recovery and program-variant identity.

No game or GPU: the retry gate and the fallback/install snippets are compiled from the real sources with CPU stubs. Checks:
  - an HDR request the display/driver cannot give (os_off, driver, no_extension) keeps ACTIVE off and the request saved, the
    reason is exposed for the hint, and the failed request is not attempted every frame: only a request/window/size/surface/
    display/Windows-HDR change retries;
  - a failed HDR10 swapchain recreation falls back to SDR with ACTIVE off and reason hdr_sdr_swapchain_failed (or leaves the
    existing swap_resize retry path when SDR also fails), and an SDR install never publishes HDR active;
  - the hdr/ override variant has its own program key, the SDR variant keeps the base key (and the override file name), and
    the picks are cleared when the variant/mode changes; code_key(Program) identifies the game shader for expectations, hooks
    and comparisons (the tone mapper stays recognised with HDR active), while cache/pipeline identities keep Program::key;
  - the hand-edited hdr=1 legacy mode: swapchain HDR10, SDR window textures, no Wonder HDR programs, and mode 3 handover encode
    for live switching (mode 2 unchanged for the float picture).
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]


def function_at(text, start):
    at = text.index(start)
    opening = text.index("{", at)
    depth = 0
    for i in range(opening, len(text)):
        depth += text[i] == "{"
        depth -= text[i] == "}"
        if depth == 0:
            return text[at:i + 1]
    raise SystemExit("unterminated " + start)


def compile_run(cxx, source, tmp, name):
    src = Path(tmp) / (name + ".cpp")
    exe = Path(tmp) / (name + ".exe" if os.name == "nt" else name)
    src.write_text(source, encoding="utf-8")
    subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "clang++"))
    a = p.parse_args()
    cxx = a.cxx
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    main_cpp = (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    shader = (ROOT / "gpu/vk/vk_shader.cpp").read_text(encoding="utf-8")
    shader_h = (ROOT / "gpu/vk/vk_shader.h").read_text(encoding="utf-8")
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")

    # ---- wiring checks ----
    if "if (!dev.hdr) {\n            s.active = 0;" not in main_cpp or "dev.hdr = false;\n    dev.hdr_sdr_why = hdr_sdr_none;" not in main_cpp:
        raise SystemExit("FAIL: create_swapchain / retire_swapchain do not keep HDR inactive until/without an HDR10 chain")
    if "present_wonder_hdr.store(tex && dev.hdr && shown_format == VK_FORMAT_B10G11R11_UFLOAT_PACK32" not in replay:
        raise SystemExit("FAIL: present Wonder HDR is not keyed on the presented texture's format")
    if "present_source_format" in replay:
        raise SystemExit("FAIL: dead thread_local present_source_format is still present")
    if "const bool presented_float = src && present_wonder_hdr.load(std::memory_order_relaxed);" not in replay:
        raise SystemExit("FAIL: presented_float is not derived from the presented content (present_wonder_hdr + src)")
    if "hdr_target == 0 && hdr_st.swap_hdr && src && !presented_float" not in replay:
        raise SystemExit("FAIL: a no-source / float present can still finish an On->Off handover")
    if "const int hdr_mode = wonder_hdr ? 2 : native_pq ? 1 : legacy_hdr ? 0 : 3;" not in replay:
        raise SystemExit("FAIL: present encode modes (2 Wonder, 1 PQ, 0 legacy, 3 plain SDR-in-HDR) are not selected")
    if "if (!hdr_startup_settled()) return -1;" not in replay or \
            "hdr_startup_settled_flag.store(true, std::memory_order_release);" not in main_cpp:
        raise SystemExit("FAIL: HOS_OPT_WONDER_HDR_WINDOW does not answer -1 until startup ACTIVE is settled")
    if "hdr_startup_publish()" not in main_cpp:
        raise SystemExit("FAIL: startup ACTIVE publish is missing")
    if "if (pc.mode >= 2.5)" not in (ROOT / "gpu/vk/shaders/hdr_encode.comp").read_text(encoding="utf-8"):
        raise SystemExit("FAIL: hdr_encode.comp has no plain SDR-in-HDR handover mode")
    if "s.active == 2 && s.swap_hdr" not in replay or "s.active == 2 && s.swap_hdr" not in (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8"):
        raise SystemExit("FAIL: HOS_OPT_HDR_NATIVE / window ask do not follow the ACTIVE snapshot")
    if "texture_window_formats_changed" not in texture or "it->second->key_cls == want_cls" not in texture:
        raise SystemExit("FAIL: window format flip does not drop/ignore old-format cached images")
    win = function_at(texture, "void texture_window_formats_changed(")
    for part in ("if (remade_log_on())", "remade.erase(tex);", "std::erase_if(reuse_gone", "destroy_later(*tex, completed_value);",
                 "forget_gpu(tex);", "rendered_forget(gone);", "if (present_source == tex) present_source = nullptr;"):
        if part not in win:
            raise SystemExit("FAIL: window format drop misses per-Texture* bookkeeping: " + part)
    if "registrations_window_formats" not in (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8"):
        raise SystemExit("FAIL: window format flip does not update registered descriptors in order")

    gate = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    gate_start = gate.index("struct HdrRetryGate {")
    gate = gate[gate_start:gate.index("void present_image_with_trial(", gate_start)]
    with tempfile.TemporaryDirectory(prefix="hdr-live-") as tmp:
        # ---- unsupported HDR: reason and retry gate (no recreate loop) ----
        source = r"""
#include <cassert>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <string>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); return 1; } } while (0)
enum HdrSdrWhy : int { hdr_sdr_none, hdr_sdr_no_extension, hdr_sdr_os_off, hdr_sdr_driver, hdr_sdr_unknown, hdr_sdr_swapchain_failed, hdr_sdr_count };
struct { struct { uint32_t width = 1280, height = 720; } swap_extent; std::atomic<uint64_t> swap_resize{0}; uint64_t surface = 7; } dev;
static uint64_t window_id = 1;
static int system_state = 0;        // 0 HDR off in Windows
static std::string display_name = "Screen A";
uint64_t hdr_window_id() { return window_id; }
int hdr_system_state(std::string* display) { if (display) *display = display_name; return system_state; }
static int64_t presents = 0;
GATE
int main() {
    HdrRetryGate g;
    // (first try on request On; Windows HDR off, driver lists nothing)
    CHECK(hdr_retry_allowed(g, 2, presents++));
    // (next frames: the same failed state does not retry)
    for (int i = 0; i < 200; i++) CHECK(!hdr_retry_allowed(g, 2, presents + i));
    presents += 200;
    // (the 60-present check asks Windows again; still off: no retry)
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    // (Windows HDR turns on: asked again at the next one-second check; retry once, then quiet)
    system_state = 1;
    presents += 60;
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    // (the display changes: retry once at the next check)
    display_name = "Screen B";
    presents += 60;
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    // (window resize to a new size: retry once; the same resize republished does not loop)
    dev.swap_resize.store((uint64_t)1920 << 32 | 1080);
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    dev.swap_resize.store(0);
    dev.swap_extent.width = 1920, dev.swap_extent.height = 1080;
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    // (another window/surface: retry once)
    window_id = 2;
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    dev.surface = 99;
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    // (request stays On; Off->On after a decline is a request change: retry once)
    g.requested = 0;
    CHECK(hdr_retry_allowed(g, 2, presents++));
    CHECK(!hdr_retry_allowed(g, 2, presents++));
    std::puts("PASS: failed HDR request retries only on request/window/size/surface/display/Windows-HDR change");
    return 0;
}
"""
        source = source.replace("GATE", gate)
        compile_run(cxx, source, tmp, "gate")

        # ---- failed HDR create falls back to SDR with ACTIVE off ----
        lam = function_at(main_cpp, "auto failed_hdr_fallback = [&]() -> bool {") + ";"
        if "hdr_want == -1" in lam or "logf(" in lam:
            raise SystemExit("FAIL: failed_hdr_fallback keeps the dead -1 check or logs a second contradictory line")
        source = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
enum HdrSdrWhy : int { hdr_sdr_none, hdr_sdr_no_extension, hdr_sdr_os_off, hdr_sdr_driver, hdr_sdr_unknown, hdr_sdr_swapchain_failed, hdr_sdr_count };
struct HdrSwapState { int active = 2; bool swap_hdr = true; HdrSdrWhy sdr_why = hdr_sdr_none; };
static HdrSwapState state{2, true, hdr_sdr_none};
static bool sdr_ok = true, hdr_fallback_called = false;
static int want = 2;
struct { bool hdr = true; HdrSdrWhy hdr_sdr_why = hdr_sdr_none; } dev;
static uint32_t width = 1280, height = 720;
static int logs = 0;
void logf(const char*, ...) { logs++; }
HdrSwapState hdr_swap_state_load() { return state; }
void hdr_swap_state_publish(HdrSwapState s) { state = s; }
void hdr_swapchain_set_want(int v) { want = v; }
bool create_swapchain(uint32_t w, uint32_t h) {
    assert(w == width && h == height);
    assert(want == 0);                  // only the SDR fallback is asked for, never HDR again
    hdr_fallback_called = true;
    if (!sdr_ok) return false;
    dev.hdr = false, dev.hdr_sdr_why = hdr_sdr_none;
    state = {0, false, hdr_sdr_none};   // (what an SDR install publishes: no HDR active)
    return true;
}
bool run() {
    const int hdr_want = want;
    LAMBDA
    return failed_hdr_fallback();
}
int main() {
    // (HDR create failed, SDR fallback succeeds: ACTIVE 0, swap_hdr false, reason exposed, SDR running)
    assert(run());
    assert(hdr_fallback_called && want == 0 && !dev.hdr);
    assert(state.active == 0 && !state.swap_hdr && state.sdr_why == hdr_sdr_swapchain_failed);
    assert(dev.hdr_sdr_why == hdr_sdr_swapchain_failed);
    assert(!state.swap_hdr);
    // (SDR fallback also fails: no HDR active reported, request fallback returns false for swap_resize retry path)
    hdr_fallback_called = false; sdr_ok = false; want = 2; logs = 0;
    assert(!run());
    assert(hdr_fallback_called && want == 0);
    assert(state.active == 0 && !state.swap_hdr && state.sdr_why == hdr_sdr_swapchain_failed);
    // (HDR off request never enters the HDR fallback)
    want = 0; sdr_ok = true; logs = 0; hdr_fallback_called = false;
    assert(!run() && !hdr_fallback_called && logs == 0);
    std::puts("PASS: failed HDR10 creation falls back to SDR with ACTIVE off and hdr_sdr_swapchain_failed");
    return 0;
}
"""
        source = source.replace("LAMBDA", lam)
        compile_run(cxx, source, tmp, "fallback")

        # ---- program identity: both HDR variants coexist ----
        hb = function_at(shader, "uint64_t hash_bytes(const void* p, size_t n, uint64_t h =")
        hv = function_at(shader, "uint64_t hdr_variant_key(uint64_t base_key, bool hdr_variant) {")
        source = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <unordered_map>
HB
HV
int main() {
    const uint64_t base = 0x9c39b1dd1e1bad88ull;
    const uint64_t hdr = hdr_variant_key(base, true);
    assert(hdr != base && hdr_variant_key(base, false) == base);
    // (both variants kept by the one programs table, each key found again)
    std::unordered_map<uint64_t, int> programs;
    programs[base] = 1; programs[hdr] = 2;
    assert(programs.at(hdr_variant_key(base, false)) == 1 && programs.at(hdr_variant_key(base, true)) == 2);
    // (a different code/input key gives another base and another hdr key)
    assert(hdr_variant_key(base ^ 1, true) != hdr);
    std::puts("PASS: SDR and hdr/ override variants have distinct program keys and coexist");
    return 0;
}
"""
        source = source.replace("HB", hb).replace("HV", hv)
        compile_run(cxx, source, tmp, "variant")

        # ---- code identity: the hdr/ variant still identifies the game shader (the tone mapper and hooks) ----
        draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
        helper = next((line.strip() for line in shader_h.splitlines()
                       if line.strip().startswith("inline uint64_t code_key(const Program& p)")), None)
        if helper != "inline uint64_t code_key(const Program& p) { return p.key_base ? p.key_base : p.key; }":
            raise SystemExit("FAIL: vk_shader.h has no code_key(Program) helper")
        tone_lines = [line.strip() for line in draw.splitlines() if "const bool tone =" in line]
        tone_line = "const bool tone = code_key(p) == 0x9c39b1dd1e1bad88ULL && !wonder_menu_sdr_now();"
        if tone_lines != [tone_line]:
            raise SystemExit("FAIL: vk_draw.cpp's tone mapper identification is not by code_key")
        source = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
struct Program { uint64_t key = 0; uint64_t key_base = 0; };
HELPER
HB
HV
static bool sdr_menu = false;
bool wonder_menu_sdr_now() { return sdr_menu; }
bool tone_of(const Program& p) {
    TONE_LINE
    return tone;
}
int main() {
    const uint64_t base = 0x9c39b1dd1e1bad88ULL;
    const Program sdr{base, base};
    const Program hdr{hdr_variant_key(base, true), base};
    const Program unset{base, 0};
    const Program other{hdr_variant_key(base ^ 1, true), base ^ 1};
    assert(hdr.key != base && sdr.key == base);
    assert(code_key(sdr) == base && code_key(hdr) == base && code_key(unset) == base && code_key(other) != base);
    // (with HDR active the tone mapper is still recognised, and not while the SDR menu is shown)
    assert(tone_of(sdr) && tone_of(hdr) && !tone_of(other));
    sdr_menu = true;
    assert(!tone_of(sdr) && !tone_of(hdr));
    std::puts("PASS: the hdr/ variant's program key still identifies the tone mapper by its code key");
    return 0;
}
"""
        source = source.replace("HELPER", helper).replace("HB", hb).replace("HV", hv).replace("TONE_LINE", tone_line)
        compile_run(cxx, source, tmp, "code_identity")

        # ---- the hdr/ override directory is listed once, not fopen'd on every pick ----
        hk = function_at(shader, "std::unordered_set<uint64_t> hdr_override_keys() {")
        hf = function_at(shader, "bool frag_override_file_hdr(uint64_t key) {")
        if "fopen" in hf:
            raise SystemExit("FAIL: frag_override_file_hdr still opens a file on every pick")
        cwd = Path(tmp) / "override_cwd"
        (cwd / "shader_overrides/hdr").mkdir(parents=True)
        (cwd / "shader_overrides/hdr/00000000000000ab.frag.spv").write_bytes(b"x")
        (cwd / "shader_overrides/hdr/00000000000000CD.frag.spv").write_bytes(b"x")
        (cwd / "shader_overrides/hdr/not-a-key.frag.spv").write_bytes(b"x")
        source = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <string>
#include <unordered_set>
HK
HF
int main() {
    assert(frag_override_file_hdr(0xabull));
    assert(frag_override_file_hdr(0xcdull));
    assert(!frag_override_file_hdr(0x1234ull));
    // (the directory was listed once: removing the file afterward leaves the cached answer)
    std::filesystem::remove("shader_overrides/hdr/00000000000000ab.frag.spv");
    assert(frag_override_file_hdr(0xabull));
    std::puts("PASS: hdr/ override keys are cached (one directory listing, no per-pick fopen)");
    return 0;
}
"""
        source = source.replace("HK", hk).replace("HF", hf)
        src = Path(tmp) / "override_cache.cpp"
        exe = Path(tmp) / ("override_cache.exe" if os.name == "nt" else "override_cache")
        src.write_text(source, encoding="utf-8")
        subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], cwd=cwd, check=True)

    if "p->key_base = base_key;" not in shader or "p->hdr_variant = hdr_override;" not in shader or \
            "frag_override(code_key(p), p.hdr_variant, fspirv)" not in shader or \
            "wonder_pause_clip_program(code_key(p))" not in shader:
        raise SystemExit("FAIL: Program does not remember its base key / hdr override variant for file lookup")
    # (every program path sets key_base: pick, mesh, seed, seed variant; cache reads; the answers-only stand-ins need no key)
    progcache = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    if shader.count("p->key_base = key;") != 2 or "p->key_base = cs->key;" not in shader or "p->key_base = p->key;" not in shader or \
            progcache.count("p->key_base = key;") != 2 or "p.key_base = key;" not in progcache:
        raise SystemExit("FAIL: a Program construction/load path does not set key_base")
    if "wonder_hdr_programs_on() ? 2 : 0" not in shader or 'wonderhdr' not in shader:
        raise SystemExit("FAIL: program picks are not cleared/selected on the live HDR mode change")
    if "if (p.hdr_push) return;" not in progcache:
        raise SystemExit("FAIL: hdr/ override programs are not kept out of the program cache")
    # (no game-shader comparison by Program::key remains in gpu/vk: constant compares and switches use code_key)
    compare = re.compile(r"(?:\b[A-Za-z_]\w*\s*(?:\.|->)\s*key)\s*(?:==|!=)\s*0x[0-9a-fA-F]{8,}")
    switching = re.compile(r"switch\s*\(\s*\w+\s*(?:\.|->)\s*key\s*\)")
    offenders = []
    for path in sorted((ROOT / "gpu/vk").rglob("*")):
        if path.suffix not in (".cpp", ".h"):
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if compare.search(line) or switching.search(line):
                offenders.append("%s:%d" % (path.relative_to(ROOT), n))
    if offenders:
        raise SystemExit("FAIL: Program key constant comparison left in gpu/vk: " + ", ".join(offenders))
    for bad in ("wonder_pause_clip_program(p.key)", "gameplay_network(p.key)", "gameplay_network(cp->key)",
                "taau_key(p.key)", "texture_watch_prog(p.key)", "texture_watch_prog(cp->key)",
                "temporal_pre_bloom(cmd, p.key"):
        if bad in draw:
            raise SystemExit("FAIL: vk_draw.cpp still identifies a game program by Program::key: " + bad)
    print("PASS: live HDR failure handling, retry gating, recovery, program variants and handover mode wiring")


if __name__ == "__main__":
    main()
