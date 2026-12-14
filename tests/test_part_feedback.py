"""RX_VK_PART_ADAPTIVE=feedback's rule (gpu/vk/part_feedback.h, Longshot #3903, adapted): the switch's parsing (unset: the
fixed thresholds, Wondershot's default), the three part lengths, and PartFeedback::choose's hysteresis (grow at 3 and 5
outstanding recordings, shrink below 4 and 2), one choice per recording, the third part at most the middle, a counter ahead
of the last submit read as an empty queue, and a failed read giving the conservative middle. No game or GPU.
python -I -B tests/test_part_feedback.py [--cxx clang++]
"""
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r"""
#include "part_feedback.h"
#include <cstdio>
namespace pf = mkwvk::part_feedback;
static int fails = 0;
#define CHECK(x) do { if (!(x)) std::printf("FAIL:%d %s\n", __LINE__, #x), fails++; } while (0)
int main() {
    CHECK(pf::parse_mode(nullptr) == 0 && pf::parse_mode("") == 0 && pf::parse_mode("  ") == 0);
    CHECK(pf::parse_mode("5") == 5 && pf::parse_mode(" Feedback ") == 5 && pf::parse_mode("FEEDBACK") == 5);
    CHECK(pf::parse_mode("1") == 0 && pf::parse_mode("0") == 0 && pf::parse_mode("check") == 0 && pf::parse_mode("feedbackx") == 0);
    CHECK(pf::threshold(1, 120, 512) == 120 && pf::threshold(2, 120, 512) == 240 && pf::threshold(3, 120, 512) == 512);
    CHECK(pf::threshold(2, 300, 512) == 512 && pf::threshold(1, 600, 512) == 512);   // (RX_VK_PART_MIN past half the ceiling)
    pf::PartFeedback f;
    int reads = 0;
    uint64_t backlog = 2;
    auto sample = [&](uint64_t& sent, uint64_t& done) { ++reads, sent = 10 + backlog, done = 10; return true; };
    CHECK(f.choose(1, 0, sample) == 0);
    CHECK(f.choose(2, 1, sample) == 1);
    CHECK(reads == 0);                      // (the first two parts: no sample)
    CHECK(f.choose(3, 2, sample) == 1);     // (2 outstanding from level 1: stays)
    backlog = 3;
    CHECK(f.choose(3, 2, sample) == 1);     // (one choice per recording)
    CHECK(reads == 1);
    CHECK(f.choose(4, 3, sample) == 2);     // (grow at 3)
    backlog = 4;
    CHECK(f.choose(5, 4, sample) == 2);     // (4 from level 2: stays)
    backlog = 5;
    CHECK(f.choose(6, 5, sample) == 3);     // (grow at 5)
    backlog = 4;
    CHECK(f.choose(7, 6, sample) == 3);     // (4 from level 3: stays)
    backlog = 2;
    CHECK(f.choose(8, 7, sample) == 2);     // (shrink below 4)
    CHECK(f.choose(11, 2, sample) == 1);    // (a gap in recordings: from level 1 again)
    backlog = 5;
    CHECK(f.choose(14, 2, sample) == 2);    // (the third part: at most the middle)
    CHECK(f.choose(15, 3, [](uint64_t&, uint64_t& done) { done = 1; return true; }) == 1);   // (done ahead of sent: empty)
    CHECK(f.choose(16, 4, [](uint64_t&, uint64_t&) { return false; }) == 2);              // (a failed read: the middle)
    if (fails) return std::printf("%d checks failed\n", fails), 1;
    std::puts("part feedback: ok");
    return 0;
}
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    args = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="part-feedback-") as tmp:
        cpp, exe = Path(tmp) / "t.cpp", Path(tmp) / "t.exe"
        cpp.write_text(FIXTURE, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + str(ROOT / "gpu/vk"), str(cpp), "-o", str(exe)],
                       check=True)
        subprocess.run([str(exe)], check=True, timeout=30)


if __name__ == "__main__":
    main()
