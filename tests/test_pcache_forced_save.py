"""Two forced saves of the pipeline cache never run at once (vk_draw.cpp pipeline_cache_save, Longshot #3560): the wait for
the save under way claims the flag as it ends. Read, then set, both waiters found it free and both saved, into one file.
The cut wait over a flag that holds each reader until the other has read too, so the race is played every time."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--cxx", default="g++")
    a.add_argument("--source", default=str(ROOT), type=Path)
    args = a.parse_args()
    draw = (args.source / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    start = draw.index("    static std::atomic<bool> busy{false};\n    if (busy.exchange(true)) {")
    cut = draw[start:draw.index("    auto save = [force, between, built] {", start)]
    cut = cut.replace("static std::atomic<bool> busy{false};\n", "")
    source = r"""
#include <atomic>
#include <chrono>
#include <cstdio>
#include <thread>
// (load(): a free flag is reported only once both waiters have seen it, or after 200 ms)
struct Flag {
    std::atomic<bool> v{true};
    std::atomic<int> saw{0};
    bool exchange(bool b) { return v.exchange(b); }
    bool load() {
        const bool was = v.load();
        if (!was) {
            saw++;
            for (int i = 0; i < 200 && saw < 2; i++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        return was;
    }
    Flag& operator=(bool b) { v = b; return *this; }
};
static Flag busy;   // (a save is under way)
static std::atomic<int> saving{0}, pcache_built_since_save{0};
static std::atomic<bool> pcache_save_owed{false};
static void Sleep(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
static void forced_save() {
    const bool between = false, force = true;
    const int built = 0;
""" + cut + r"""
    saving++;
}
int main() {
    std::thread a(forced_save), b(forced_save);
    Sleep(50);
    busy = false;   // (the save under way ends; neither waiter's own ends before the count)
    Sleep(600);
    const int n = saving.load();
    busy = false;
    a.join(), b.join();
    if (n != 1) return std::printf("FAIL: %d forced saves at once\n", n), 1;
    return 0;
}
"""
    with tempfile.TemporaryDirectory(prefix="pcache-forced-") as tmp:
        src = Path(tmp) / "t.cpp"
        src.write_text(source, encoding="utf-8")
        exe = Path(tmp) / "t"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-pthread", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)
    print("ok: one forced save at a time")


if __name__ == "__main__":
    main()
