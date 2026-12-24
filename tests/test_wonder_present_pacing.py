"""Compile and run the standalone Longshot pacing and FIFO policy checks in Wondershot CI."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]


def wiring():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    vi = (ROOT / "host/nn_vi.c").read_text(encoding="utf-8")
    native = (ROOT / "host/nvn_native.c").read_text(encoding="utf-8")
    api = (ROOT / "gpu/vk/vk_api.h").read_text(encoding="utf-8")
    assert "(*native_present_period_ns)(void)" in api
    assert native.index("hos_vi_native_present_begin();") < native.index(
        "rx_nvn_present_trial(win_tex(o, i), o->crop, preview);")
    assert "host->version >= 53 && host->native_present_period_ns" in replay
    assert "j.present_at = game_at, j.present_period = period;" in replay
    assert "j.present_at, j.present_wait, j.present_period);" in replay
    assert "held_present.present_at, held_present.present_wait, held_present.present_period);" in replay
    assert "use_period(moments ? -present_budget : present_budget, fifo, refresh, framegen_on())" in replay
    assert "host->version >= 55 && host->native_present_shows_ago_ns" in replay
    assert "period < 0 ? present_pace::shown(line, now, game_at)" in replay
    assert "realtime_step(now, step_shown && cap < FPS_UNCAPPED ? shown : now, cap);" in vi


def main():
    wiring()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-present-pacing-") as folder:
        for name in ("present_pace_test", "present_depth_test"):
            exe = Path(folder) / (name + (".exe" if os.name == "nt" else ""))
            source = ROOT / "tests" / (name + ".cpp")
            subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(exe)],
                           check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
