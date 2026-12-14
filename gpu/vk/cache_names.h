// (Wondershot) The game folder's caches under Wondershot's names, and the ones an older Wondershot left under Longshot's names.
// No Vulkan: tests/test_cache_names.py compiles this header.
//
// Up to v0.1.1-alpha.99 Wondershot wrote its caches under the names it inherited from Longshot: cache/longshot_programs.bin,
// longshot_vk_pipelines.bin, longshot_pipelines.bin, longshot_prepared.bin and the rest, and the seed longshot_shaders.bin beside
// the game. They are now wondershot_*. A folder an older build used keeps its caches, though: at the renderer's start
// (vk_draw.cpp cache_names_adopt) the old files are copied under the new names when the folder has no Wondershot-named set
// of its own that looks whole, and the game then reads and writes only the new names. The old files are never written,
// moved or deleted: an older build started on the folder again finds them as it left them. Each copy is then checked as the
// file always was (its stamp, its format), so a copy of a stale or foreign file is dropped and made again as it would have
// been under its old name.
//
// Only a Wondershot folder is taken from (wondershot_version.txt beside the game, which every Wondershot build writes): a
// Longshot (Ocarina of Time) folder's caches are never taken for Wonder's.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <functional>
#include <string>
#include <system_error>
#include <vector>

namespace cache_names {

inline constexpr const char* kNew = "wondershot_";
inline constexpr const char* kOld = "longshot_";
/// The program cache's magic words (vk_progcache.cpp kDiskMagic, kDiskMagicZstd: static_asserts there keep them the same)
inline constexpr uint32_t kProgramsMagic = 0x31505348, kProgramsZstdMagic = 0x32505348;

/// The name an older Wondershot wrote for a file named name now (wondershot_x -> longshot_x); "" for a name of neither
inline std::string legacy(const std::string& name) {
    const size_t n = std::strlen(kNew);
    return name.compare(0, n, kNew) ? std::string() : kOld + name.substr(n);
}
/// The name now for a file an older Wondershot wrote (longshot_x -> wondershot_x); "" for a name of neither
inline std::string current(const std::string& name) {
    const size_t n = std::strlen(kOld);
    return name.compare(0, n, kOld) ? std::string() : kNew + name.substr(n);
}

/// The cache files under cache/ that move as one set: what the caches hold and the markers that speak of them (each name's
/// longshot_ form is the older builds'). The state lists the player's play wrote are not here: they are merged, not copied
/// (vk_draw.cpp state_list_adopt). The pipeline cache's play files (wondershot_vk_pipelines_play_<n>.bin) go with the set too:
/// set_files lists them as they are in the folder
inline const std::vector<std::string>& set_names() {
    static const std::vector<std::string> names = {
        // the program cache, its index, and the module identifiers it stands with
        "wondershot_programs.bin", "wondershot_programs.idx", "wondershot_programs.zst.bin", "wondershot_programs.zst.idx",
        "wondershot_module_ids.bin",
        // the pipeline cache and the stamp of what it was made for
        "wondershot_vk_pipelines.stamp", "wondershot_vk_pipelines.bin",
        // the pipelines' notes and their markers
        "wondershot_pipelines.bin", "wondershot_pipelines.bin.predicted", "wondershot_pipelines.bin.predicted_keys",
        "wondershot_computes.bin", "wondershot_compute_variants.bin", "wondershot_textures_drawn.bin",
        "wondershot_driver_faults.txt", "wondershot_driver_env.txt",
        // the preparation's record and the markers last: a set copied in part never has a marker without what it marks
        "wondershot_prepared.bin", "wondershot_prepared.bin.warming", "wondershot_prepare_skipped",
        "wondershot_load_start.txt", "wondershot_load_start.txt.waited", "wondershot_pipelines.bin.running",
        "wondershot_pipelines.bin.predicting", "wondershot_pipelines.bin.built.warming", "wondershot_pipelines.bin.built",
    };
    return names;
}
/// Whether name is a pipeline cache play file of the prefix's: <prefix>vk_pipelines_play_<n>.bin
inline bool is_play_file(const std::string& name, const char* prefix) {
    const std::string pre = std::string(prefix) + "vk_pipelines_play_", suf = ".bin";
    if (name.size() <= pre.size() + suf.size() || name.compare(0, pre.size(), pre) ||
        name.compare(name.size() - suf.size(), suf.size(), suf))
        return false;
    const std::string num = name.substr(pre.size(), name.size() - pre.size() - suf.size());
    return num.size() <= 9 && num.find_first_not_of("0123456789") == std::string::npos;
}
/// The set's files in dir under the prefix's names (kNew or kOld), the play files placed before the markers, as they are now:
/// the names that are there
inline std::vector<std::string> set_files(const std::string& dir, const char* prefix) {
    std::vector<std::string> out, play;
    std::error_code ec;
    for (std::filesystem::directory_iterator it(dir, ec), end; !ec && it != end; it.increment(ec)) {
        std::string name;
        try {
            name = it->path().filename().string();
        } catch (...) {
            continue;
        }
        if (is_play_file(name, prefix)) play.push_back(name);
    }
    std::sort(play.begin(), play.end());
    for (const std::string& n : set_names()) {
        const std::string name = !std::strcmp(prefix, kNew) ? n : legacy(n);
        if (std::filesystem::is_regular_file(dir + name, ec)) out.push_back(name);
        if (n == "wondershot_vk_pipelines.bin") out.insert(out.end(), play.begin(), play.end());
    }
    return out;
}

/// The first bytes of a file (up to n), "" when it cannot be read
inline std::string head(const std::string& path, size_t n) {
    std::string out(n, '\0');
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return {};
    out.resize(std::fread(out.data(), 1, n, f));
    std::fclose(f);
    return out;
}
inline uint32_t u32_at(const std::string& s, size_t at) {
    uint32_t v = 0;
    if (s.size() >= at + 4) std::memcpy(&v, s.data() + at, 4);
    return v;
}
inline uint64_t u64_at(const std::string& s, size_t at) {
    uint64_t v = 0;
    if (s.size() >= at + 8) std::memcpy(&v, s.data() + at, 8);
    return v;
}

/// What a set's main files must look like to count as a set: the program cache's magic, the pipeline stamp's 8 bytes, the
/// notes' record size, the prepare record's size. Only the form: the stamps are checked where each file is opened, as always
struct Forms {
    uint32_t programs_magic = 0, programs_zstd_magic = 0;   // (vk_progcache.cpp kDiskMagic, kDiskMagicZstd)
    uint64_t note_size = 0;                                 // (vk_draw.cpp sizeof(PipeNote): the notes' head's second word)
    size_t prepared_min = 8;                                // (the prepare record: its first word is the translator's stamp)
};
/// Whether dir holds a set under the prefix's names that looks whole: one of its main files there in its form
inline bool set_present(const std::string& dir, const char* prefix, const Forms& forms) {
    const auto name = [prefix](const char* n) { return !std::strcmp(prefix, kNew) ? std::string(n) : legacy(n); };
    const std::string programs = head(dir + name("wondershot_programs.bin"), 16);
    if (programs.size() == 16 && u32_at(programs, 0) == forms.programs_magic) return true;
    const std::string zstd = head(dir + name("wondershot_programs.zst.bin"), 16);
    if (zstd.size() == 16 && u32_at(zstd, 0) == forms.programs_zstd_magic) return true;
    if (head(dir + name("wondershot_vk_pipelines.stamp"), 9).size() == 8) return true;
    const std::string notes = head(dir + name("wondershot_pipelines.bin"), 16);
    if (notes.size() == 16 && u64_at(notes, 8) == forms.note_size) return true;
    return head(dir + name("wondershot_prepared.bin"), forms.prepared_min).size() == forms.prepared_min;
}

/// from copied to to through a temporary beside it, which replaces to only once whole. Never touches from
inline bool copy_file(const std::string& from, const std::string& to, uint64_t* bytes) {
    std::error_code ec;
    const std::string part = to + ".adopting";
    std::filesystem::remove(part, ec);
    if (!std::filesystem::copy_file(from, part, std::filesystem::copy_options::overwrite_existing, ec) || ec) {
        std::filesystem::remove(part, ec);
        return false;
    }
    const uint64_t size = std::filesystem::file_size(part, ec);
    std::filesystem::rename(part, to, ec);
    if (ec) {
        std::filesystem::remove(part, ec);
        return false;
    }
    if (bytes) *bytes += size;
    return true;
}

struct Adopted {
    size_t files = 0;
    uint64_t bytes = 0;
    bool failed = false;   // (a copy did not go through: the copies made are taken back, and the game starts the set anew)
    std::string why;
};
/// The older names' set in dir copied under the new names, when dir has no new set that looks whole and does have an old one
/// (set_present), and wondershot is true (the folder is a Wondershot one). A file of the new set the old one lacks is left
/// out of it (removed: a part of a set that did not look whole). Nothing of the old names' is written or removed
inline Adopted adopt_set(const std::string& dir, bool wondershot, const Forms& forms) {
    Adopted a;
    if (!wondershot || set_present(dir, kNew, forms) || !set_present(dir, kOld, forms)) return a;
    const std::vector<std::string> olds = set_files(dir, kOld);
    std::vector<std::string> made;
    for (const std::string& old : olds) {
        const std::string now = current(old);
        if (!copy_file(dir + old, dir + now, &a.bytes)) {
            a.failed = true, a.why = old;
            break;
        }
        made.push_back(now);
        a.files++;
    }
    std::error_code ec;
    if (a.failed) {
        for (const std::string& n : made) std::filesystem::remove(dir + n, ec);
        a.files = 0, a.bytes = 0;
        return a;
    }
    for (const std::string& n : set_files(dir, kNew))
        if (std::find(made.begin(), made.end(), n) == made.end()) std::filesystem::remove(dir + n, ec);
    return a;
}

/// Whether folder (with its separator) is a Wondershot game folder: wondershot_version.txt is there (nx2/make_wonder.py writes it)
inline bool wondershot_folder(const std::string& folder) {
    std::error_code ec;
    return std::filesystem::is_regular_file(folder + "wondershot_version.txt", ec);
}

/// A file beside the game read under its new name, else (in a Wondershot folder) under the name an older build wrote: the path
/// to open. The seed, longshot_shaders.bin, the Builder writes again under its new name at the next build
inline std::string beside_or_legacy(const std::string& folder, const std::string& name) {
    std::error_code ec;
    if (std::filesystem::exists(folder + name, ec) || !wondershot_folder(folder)) return folder + name;
    const std::string old = legacy(name);
    return !old.empty() && std::filesystem::is_regular_file(folder + old, ec) ? folder + old : folder + name;
}

}   // namespace cache_names
