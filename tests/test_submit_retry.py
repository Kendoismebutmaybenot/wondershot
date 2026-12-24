"""A queue submit the driver refuses for want of memory is made again (gpu/vk/submit_retry.h, vk_replay.cpp
submit_or_retry), not dropped. The cut code over a fake queue that refuses once, twice and always: how often the submit is
made, what is given back between the tries, that the submits reach the queue in the order they were asked for, and that the
memory valves' side (retired_give_back.h refused_lately) is told without a lock of theirs."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


HEAD = r"""
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include "submit_retry.h"
#include "retired_give_back.h"
enum VkResult { VK_SUCCESS = 0, VK_ERROR_OUT_OF_HOST_MEMORY = -1, VK_ERROR_OUT_OF_DEVICE_MEMORY = -2, VK_ERROR_DEVICE_LOST = -4 };
typedef int VkFence;
struct VkSubmitInfo2 { int id; };
struct { int queue = 0; } dev;
static std::string did;        // q<id>: a submit made, w: the queue waited for, m/t: the valves told
static std::vector<int> taken;  // the submits the queue took, in order
static int refuse_next = 0;
static VkResult refusal = VK_ERROR_OUT_OF_DEVICE_MEMORY;
static int vkQueueSubmit2(int, int, const VkSubmitInfo2* si, VkFence) {
    did += 'q', did += std::to_string(si->id);
    if (refuse_next > 0) return refuse_next--, refusal;
    taken.push_back(si->id);
    return VK_SUCCESS;
}
#define vkQueueSubmit2(a, b, c, d) ((VkResult)vkQueueSubmit2(a, b, c, d))
static void vkQueueWaitIdle(int) { did += 'w'; }
static void memory_submit_refused() { did += 'm'; }
static void texture_memory_refused() { did += 't'; }
static int env_retry = 1;
static int env_on_or(const char*, int) { return env_retry; }
static void logf(const char*, ...) {}
"""

TAIL = r"""
static int failed;
static void expect(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s (did %s)\n", what, did.c_str()), failed++;
}
static VkResult go(int id, int refusals) {
    did.clear(), refuse_next = refusals;
    return submit_or_retry(VkSubmitInfo2{id}, 0);
}
int main(int argc, char**) {
    if (argc > 1) {   // (RX_VK_SUBMIT_RETRY=0: read once, so a run of its own)
        env_retry = 0;
        expect(go(1, 1) == VK_ERROR_OUT_OF_DEVICE_MEMORY && did == "q1", "off: a refused submit is still made again or presses");
        return failed != 0;
    }
    expect(go(1, 0) == VK_SUCCESS && did == "q1", "a taken submit does something besides submitting");
    expect(go(2, 1) == VK_SUCCESS && did == "q2wmtq2", "refused once: not made again after the give-back");
    expect(go(3, 2) == VK_SUCCESS && did == "q3wmtq3wmtq3", "refused twice: not made a third time");
    expect(go(4, 100) == VK_ERROR_OUT_OF_DEVICE_MEMORY && did == "q4wmtq4wmtq4mt",
           "refused always: not three tries, or the valves not told of the last");
    expect(go(5, 0) == VK_SUCCESS, "a submit after a dropped one is not taken");
    expect(taken == std::vector<int>({1, 2, 3, 5}), "the queue did not take the submits in the order they were asked for");
    refusal = VK_ERROR_DEVICE_LOST;
    expect(go(6, 1) == VK_ERROR_DEVICE_LOST && did == "q6", "a lost device is retried");
    refusal = VK_ERROR_OUT_OF_HOST_MEMORY;
    expect(go(7, 1) == VK_SUCCESS && did == "q7wmtq7", "host memory is not retried");
    static_assert(!retired_give_back::refused_lately(5000, 0), "never refused");
    static_assert(retired_give_back::refused_lately(5000, 4000), "a refusal a second ago");
    static_assert(retired_give_back::refused_lately(4000, 4001), "a refusal a little after now");
    static_assert(!retired_give_back::refused_lately(30000, 4000), "a refusal long ago");
    return failed != 0;
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    p.add_argument("--source", default=str(ROOT), type=Path, help="the tree to take vk_replay.cpp from")
    args = p.parse_args()
    replay = (args.source / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    for site in ("vk_replay.cpp", "vk_draw.cpp", "vk_texture.cpp"):
        code = (args.source / "gpu/vk" / site).read_text(encoding="utf-8")
        direct = code.count("vkQueueSubmit2(dev.queue,")
        if direct != (site == "vk_replay.cpp"):
            raise SystemExit(f"FAIL: {site} submits to the replay's queue past submit_or_retry")
    cut = "".join(block(replay, m) + "\n" for m in (
        "static bool submit_retry_on() {", "static bool test_submit_refused() {",
        "static void submit_give_back(int tried, VkResult res) {", "VkResult submit_or_retry(const VkSubmitInfo2& si"))
    memory = (args.source / "gpu/vk/vk_memory.cpp").read_text(encoding="utf-8")
    for needle in ("if (mode == Mode::GRACE && high > 0 && submit_refused_lately()) want = ~0ull;",
                   "linux_pressure_shortfall() || submit_refused_lately()) return;"):
        if needle not in memory:
            raise SystemExit("FAIL: vk_memory.cpp does not answer a refused submit: " + needle)
    with tempfile.TemporaryDirectory(prefix="submit-retry-") as tmp:
        src = Path(tmp) / "t.cpp"
        src.write_text(HEAD + cut + TAIL, encoding="utf-8")
        exe = Path(tmp) / "t"
        subprocess.run([args.cxx, "-std=c++20", "-D_CRT_SECURE_NO_WARNINGS", "-I", str(args.source / "gpu/vk"),
                        str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        subprocess.run([str(exe), "off"], check=True)
    print("ok: a refused submit is made again in order, three tries, and the valves are told")


if __name__ == "__main__":
    main()
