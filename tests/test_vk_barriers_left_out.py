"""Fewer barriers around the game's dispatches (#4224), game-free: vk_texture.cpp dispatch_start_barrier leaves one out only
after nothing but the game's dispatches since the last full barrier, and records it after all before the renderer's own work
(vk_work.h).

    python -I -B tests/test_vk_barriers_left_out.py [--cxx clang++]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import between  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cxx", "{cxx}"]

HARNESS = r'''
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#define CHECK(x) do { if (!(x)) { printf("FAIL line %%d: %%s\n", __LINE__, #x); return 1; } } while (0)
using VkCommandBuffer = void*;
constexpr VkCommandBuffer VK_NULL_HANDLE = nullptr;
struct Host { int version; int (*ab_value)(const char*, int); }* host = nullptr;
int env_int(const char*, int d) { return d; }
static int barriers = 0;
thread_local uint64_t work_epoch = 0;
thread_local bool other_work_since_barrier = true;
thread_local bool dispatch_barrier_owed = false;
void dispatch_owed_barrier();
%(note_work)s
thread_local VkCommandBuffer last_barrier_cmd = VK_NULL_HANDLE;
thread_local uint64_t last_barrier_epoch = 0;
std::atomic<int64_t> st_barriers_left_out{0};
void full_barrier(VkCommandBuffer cmd, const char*) {
    barriers++, work_epoch++;
    last_barrier_cmd = cmd, last_barrier_epoch = work_epoch;
}
struct DispatchOwedEnd { ~DispatchOwedEnd(); };
struct DispatchArgsRead { const bool owed; DispatchArgsRead(); ~DispatchArgsRead(); };
struct GameDispatch { const bool run; explicit GameDispatch(VkCommandBuffer); ~GameDispatch(); };
%(barriers)s
static void game_dispatch(VkCommandBuffer cmd) {
    dispatch_start_barrier(cmd);
    const DispatchOwedEnd end;
    const GameDispatch game(cmd);
    note_other_work();   // (vkCmdDispatch counts itself)
}
int main() {
    VkCommandBuffer cmd = reinterpret_cast<VkCommandBuffer>(1);
    // a dispatch after a draw pass waits; one after the game's dispatch alone does not
    note_work();
    game_dispatch(cmd);
    CHECK(barriers == 1);
    game_dispatch(cmd);
    game_dispatch(cmd);
    CHECK(barriers == 1);
    // anything recorded between two dispatches brings it back
    note_other_work();
    game_dispatch(cmd);
    CHECK(barriers == 2);
    // the renderer's own work after a left-out barrier gets it first
    dispatch_start_barrier(cmd);
    {
        const DispatchOwedEnd end;
        CHECK(barriers == 2 && dispatch_barrier_owed);
        note_other_work();
        CHECK(barriers == 3 && !dispatch_barrier_owed);
    }
    // the copy of an indirect dispatch's grid does not
    game_dispatch(cmd);
    const int before = barriers;
    dispatch_start_barrier(cmd);
    {
        const DispatchOwedEnd end;
        const DispatchArgsRead read;
        note_other_work();
        CHECK(barriers == before);
    }
    // another command buffer: a barrier
    game_dispatch(cmd);
    const int here = barriers;
    game_dispatch(reinterpret_cast<VkCommandBuffer>(2));
    CHECK(barriers == here + 1);
    puts("PASS: barriers left out around the game's dispatches");
    return 0;
}
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", default="clang++")
    args = ap.parse_args()
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    work = (ROOT / "gpu/vk/vk_work.h").read_text(encoding="utf-8")
    parts = {
        "note_work": between(work, "inline void note_work() {", "/// (vk_gprof.cpp"),
        "barriers": between(texture, "namespace {\nthread_local uint64_t game_dispatch_epoch", "namespace {\nstd::atomic<int64_t> st_pass_relaxed"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        cpp = Path(tmp) / "t.cpp"
        cpp.write_text(HARNESS % parts, encoding="utf-8")
        exe = Path(tmp) / "t.exe"
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-o", str(exe), str(cpp)], check=True)
        return subprocess.run([str(exe)]).returncode


if __name__ == "__main__":
    sys.exit(main())
