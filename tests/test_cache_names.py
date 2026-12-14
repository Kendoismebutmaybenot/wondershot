"""(Wondershot) The caches under Wondershot's names, and an older Wondershot's under Longshot's (gpu/vk/cache_names.h, and
gpu/vk/vk_draw.cpp state_list_adopt, cut from the source):

- a folder an older build left (cache/longshot_programs.bin, longshot_vk_pipelines.*, the play files, the notes and their
  markers, longshot_prepared.bin, ...) has them copied under the new names, byte for byte, and the old files stay as they
  were; nothing is taken in a folder that is not a Wondershot one, nor when a Wondershot-named set that looks whole is there;
- a Wondershot-named set that does not look whole is replaced by the older one, a marker the older set lacks removed;
- a copy that fails takes back every copy made, and leaves the older files as they were;
- the seed beside the game: the new name, else an older build's in a Wondershot folder;
- the player's state lists: an older build's records added to the new list, each once, the new list's first; a list that
  ended in part of a record taken to its last whole one; an unchanged older list not read again; one added to since,
  merged again; a version 1 list kept as the version 1 list. The older file is never written.

No game or GPU required.

python -I -B tests/test_cache_names.py [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

DRIVER = r'''#define _CRT_SECURE_NO_WARNINGS 1
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <unordered_set>
#include <vector>
#include "cache_names.h"
static int fails;
#define CHECK(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); fails++; } } while (0)
static void logf(const char* fmt, ...) {
    std::va_list a;
    va_start(a, fmt);
    std::vprintf(fmt, a);
    va_end(a);
    std::printf("\n");
}
/* RECORDS */
template <class R>
uint64_t state_hash(const R& r) {
    uint64_t h = 0xCBF29CE484222325ull;
    const uint8_t* b = (const uint8_t*)&r;
    for (size_t i = 0; i < sizeof r; i++) h = (h ^ b[i]) * 1099511628211ull;
    return h;
}
/* CUT */
/* ADOPT */

namespace fs = std::filesystem;
static std::string bytes_of(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(f), {});
}
static void put(const std::string& p, const std::string& b) { std::ofstream(p, std::ios::binary) << b; }
static std::string u32(uint32_t v) { return std::string((const char*)&v, 4); }
static std::string u64(uint64_t v) { return std::string((const char*)&v, 8); }
static bool there(const std::string& p) { return fs::exists(p); }

constexpr uint64_t kNote = 200;
static cache_names::Forms forms() {
    cache_names::Forms f;
    f.programs_magic = cache_names::kProgramsMagic, f.programs_zstd_magic = cache_names::kProgramsZstdMagic, f.note_size = kNote;
    return f;
}
/// An older Wondershot's set in dir: what each file holds is its own name, after its head
static std::vector<std::string> older_set(const std::string& dir) {
    const std::vector<std::pair<std::string, std::string>> files = {
        {"longshot_programs.bin", u32(cache_names::kProgramsMagic) + u32(0) + u64(0x1234) + "records"},
        {"longshot_programs.idx", "HPIX index"},
        {"longshot_module_ids.bin", "module ids"},
        {"longshot_vk_pipelines.stamp", u64(0x1234)},
        {"longshot_vk_pipelines.bin", std::string(4096, 'p')},
        {"longshot_vk_pipelines_play_3.bin", "play 3"},
        {"longshot_vk_pipelines_play_12.bin", "play 12"},
        {"longshot_pipelines.bin", u64(0x1234) + u64(kNote) + std::string(kNote, 'n')},
        {"longshot_pipelines.bin.built", u64(0x1234) + u64(1) + u64(0)},
        {"longshot_computes.bin", "computes"},
        {"longshot_textures_drawn.bin", "drawn"},
        {"longshot_prepared.bin", std::string(48, 'r')},
        {"longshot_driver_env.txt", "env"},
    };
    std::vector<std::string> names;
    for (const auto& [n, b] : files) put(dir + n, b), names.push_back(n);
    put(dir + "longshot_vk_pipelines_play_x.bin", "not a play file");   // (not one of the set: left)
    put(dir + "save.bin", "a save");
    return names;
}

static void set_cases(const std::string& root) {
    CHECK(cache_names::legacy("wondershot_programs.bin") == "longshot_programs.bin");
    CHECK(cache_names::current("longshot_vk_pipelines_play_3.bin") == "wondershot_vk_pipelines_play_3.bin");
    CHECK(cache_names::legacy("save.bin").empty() && cache_names::current("wondershot_x").empty());

    // a folder an older build left: everything of its set copied, byte for byte, and its own files as they were
    {
        const std::string dir = root + "/older/";
        fs::create_directories(dir);
        const std::vector<std::string> names = older_set(dir);
        std::vector<std::string> before;
        for (const std::string& n : names) before.push_back(bytes_of(dir + n));
        CHECK(!cache_names::set_present(dir, cache_names::kNew, forms()) && cache_names::set_present(dir, cache_names::kOld, forms()));
        const cache_names::Adopted a = cache_names::adopt_set(dir, true, forms());
        CHECK(!a.failed && a.files == names.size());
        for (size_t i = 0; i < names.size(); i++) {
            CHECK(bytes_of(dir + names[i]) == before[i]);
            CHECK(bytes_of(dir + cache_names::current(names[i])) == before[i]);
        }
        CHECK(!there(dir + "wondershot_vk_pipelines_play_x.bin") && !there(dir + "wondershot_save.bin"));
        for (const auto& e : fs::directory_iterator(dir)) CHECK(e.path().filename().string().find(".adopting") == std::string::npos);
        // the next start: the new set is there, nothing more is taken (an older build that wrote on is not copied over it)
        put(dir + "longshot_vk_pipelines.bin", "the older build played on");
        put(dir + "wondershot_vk_pipelines.bin", "this build played");
        CHECK(cache_names::adopt_set(dir, true, forms()).files == 0);
        CHECK(bytes_of(dir + "wondershot_vk_pipelines.bin") == "this build played");
        CHECK(bytes_of(dir + "longshot_vk_pipelines.bin") == "the older build played on");
    }
    // not a Wondershot folder (a Longshot one): nothing taken
    {
        const std::string dir = root + "/longshot/";
        fs::create_directories(dir);
        older_set(dir);
        CHECK(cache_names::adopt_set(dir, false, forms()).files == 0 && !there(dir + "wondershot_programs.bin"));
    }
    // a new folder: nothing to take, nothing made
    {
        const std::string dir = root + "/new/";
        fs::create_directories(dir);
        put(dir + "save.bin", "a save");
        CHECK(cache_names::adopt_set(dir, true, forms()).files == 0);
        CHECK(std::distance(fs::directory_iterator(dir), fs::directory_iterator()) == 1);
    }
    // a Wondershot-named set that does not look whole (a stamp cut short, no program cache or notes): the older set taken
    // over it, and a marker of the new set the older one lacks removed with it
    {
        const std::string dir = root + "/broken/";
        fs::create_directories(dir);
        older_set(dir);
        put(dir + "wondershot_vk_pipelines.stamp", "abc");
        put(dir + "wondershot_programs.bin", "not a cache");
        put(dir + "wondershot_pipelines.bin.running", "a marker");
        const cache_names::Adopted a = cache_names::adopt_set(dir, true, forms());
        CHECK(!a.failed && a.files == 13);
        CHECK(bytes_of(dir + "wondershot_vk_pipelines.stamp") == u64(0x1234) && !there(dir + "wondershot_pipelines.bin.running"));
        CHECK(bytes_of(dir + "longshot_vk_pipelines.stamp") == u64(0x1234));
    }
    // both there, each whole: the new one is the one used; neither is changed
    {
        const std::string dir = root + "/both/";
        fs::create_directories(dir);
        older_set(dir);
        put(dir + "wondershot_programs.bin", u32(cache_names::kProgramsMagic) + u32(0) + u64(0x5678) + "new records");
        CHECK(cache_names::adopt_set(dir, true, forms()).files == 0);
        CHECK(bytes_of(dir + "wondershot_programs.bin") == u32(cache_names::kProgramsMagic) + u32(0) + u64(0x5678) + "new records");
        CHECK(!there(dir + "wondershot_vk_pipelines.bin") && there(dir + "longshot_vk_pipelines.bin"));
    }
    // a copy that cannot be made (a folder where a file would go): every copy taken back, the older files as they were
    {
        const std::string dir = root + "/fails/";
        fs::create_directories(dir);
        const std::vector<std::string> names = older_set(dir);
        fs::create_directories(dir + "wondershot_prepared.bin");
        const cache_names::Adopted a = cache_names::adopt_set(dir, true, forms());
        CHECK(a.failed && a.files == 0 && a.why == "longshot_prepared.bin");
        for (const std::string& n : names) {
            CHECK(there(dir + n));
            if (n != "longshot_prepared.bin") CHECK(!there(dir + cache_names::current(n)));
        }
    }
    // the seed beside the game
    {
        const std::string game = root + "/game/";
        fs::create_directories(game);
        put(game + "longshot_shaders.bin", "older seed");
        CHECK(cache_names::beside_or_legacy(game, "wondershot_shaders.bin") == game + "wondershot_shaders.bin");   // (not Wondershot's)
        put(game + "wondershot_version.txt", "version=v0.1.1-alpha.99\n");
        CHECK(cache_names::wondershot_folder(game));
        CHECK(cache_names::beside_or_legacy(game, "wondershot_shaders.bin") == game + "longshot_shaders.bin");
        put(game + "wondershot_shaders.bin", "seed");
        CHECK(cache_names::beside_or_legacy(game, "wondershot_shaders.bin") == game + "wondershot_shaders.bin");
    }
}

static std::string rec(uint64_t key) {
    StateRec2 r{};
    r.code[0] = key;
    r.topo = 3;
    return std::string((const char*)&r, sizeof r);
}
static std::string list(std::initializer_list<uint64_t> keys) {
    std::string b(kStateMagic2, 8);
    b += u32(sizeof(StateRec2));
    for (uint64_t k : keys) b += rec(k);
    return b;
}
static std::vector<uint64_t> keys_of(const std::string& path) {
    const std::string b = bytes_of(path);
    std::vector<uint64_t> out;
    if (b.size() < 12 || memcmp(b.data(), kStateMagic2, 8)) return out;
    for (size_t at = 12; at + sizeof(StateRec2) <= b.size(); at += sizeof(StateRec2)) {
        StateRec2 r;
        std::memcpy(&r, b.data() + at, sizeof r);
        out.push_back(r.code[0]);
    }
    return out;
}

static void list_cases(const std::string& root) {
    const std::string dir = root + "/lists/";
    fs::create_directories(dir);
    const std::string old = dir + "longshot_pipeline_states.bin", now = dir + "wondershot_pipeline_states.bin";
    // an older build's list alone: it becomes the new list's first records, a part record at its end left out
    const std::string older = list({1, 2, 3}) + "part";
    put(old, older);
    state_list_adopt(dir);
    CHECK((keys_of(now) == std::vector<uint64_t>{1, 2, 3}) && bytes_of(now).size() == 12 + 3 * sizeof(StateRec2));
    CHECK(bytes_of(old) == older);
    // unchanged: not read again (a record play added to the new list stays the last)
    put(now, list({1, 2, 3, 9}));
    state_list_adopt(dir);
    CHECK((keys_of(now) == std::vector<uint64_t>{1, 2, 3, 9}));
    // the older build played on and added to its list: what it added comes in, each record once, after the new list's
    put(old, list({1, 2, 3, 4, 9, 5, 5}));
    state_list_adopt(dir);
    CHECK((keys_of(now) == std::vector<uint64_t>{1, 2, 3, 9, 4, 5}));
    CHECK(bytes_of(old) == list({1, 2, 3, 4, 9, 5, 5}));
    // a new list that ended in part of a record: cut back before the records are added
    put(now, list({7}) + "xx");
    put(old, list({7, 8}));
    state_list_adopt(dir);
    CHECK((keys_of(now) == std::vector<uint64_t>{7, 8}) && bytes_of(now).size() == 12 + 2 * sizeof(StateRec2));
    // a version 1 list under the old name: kept as the version 1 list when there is none, and never as the main one
    fs::remove(now);
    std::string v1(kStateMagic, 8);
    v1 += u32(sizeof(StateRec)) + std::string(sizeof(StateRec), 'v');
    put(old, v1);
    state_list_adopt(dir);
    CHECK(bytes_of(dir + "wondershot_pipeline_states_v1.bin") == v1 && !there(now) && bytes_of(old) == v1);
    // not a list: left as it is, nothing made
    put(old, "garbage that is not a list");
    state_list_adopt(dir);
    CHECK(!there(now));
}

int main(int, char** argv) {
    const std::string root = argv[1];
    set_cases(root);
    list_cases(root);
    return fails ? 1 : 0;
}
'''


def block(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()
    src = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    records = "\n".join(src[src.index(m):src.index("\n", src.index(m))] for m in ("constexpr char kStateMagic[8]",
                                                                                  "constexpr char kStateMagic2[8]"))
    records += "\n" + block(src, "struct StateRec {") + ";\n" + block(src, "struct StateRec2 {") + ";\n"
    code = (DRIVER.replace("/* RECORDS */", records).replace("/* CUT */", block(src, "static void cut_part_record("))
            .replace("/* ADOPT */", block(src, "void state_list_adopt(const std::string& dir) {")))
    with tempfile.TemporaryDirectory(prefix="cache-names-") as tmp:
        cpp, exe = Path(tmp) / "names.cpp", Path(tmp) / "names.exe"
        cpp.write_text(code, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", str(ROOT / "gpu/vk"),
                        str(cpp), "-o", str(exe)], check=True)
        work = Path(tmp) / "work"
        work.mkdir()
        r = subprocess.run([str(exe), str(work)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit("FAIL: the caches' names:\n" + r.stdout + r.stderr)
    print("PASS: an older Wondershot's caches taken under Wondershot's names (copied, the old files kept), its state list merged "
          "into the new one, the seed's fallback; a Longshot folder's never taken")


if __name__ == "__main__":
    main()
