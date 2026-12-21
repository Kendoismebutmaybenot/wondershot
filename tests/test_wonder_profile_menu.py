"""Game-free test of the production Profile/Online menu module. Both native and Insert use these host actions."""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cxx", "{cxx}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    gpu = ROOT / "gpu" / "vk"
    with tempfile.TemporaryDirectory(prefix="wonder-profile-menu-") as testdir:
        exe = Path(testdir) / "profile-menu"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(gpu),
                        str(ROOT / "tests" / "wonder_profile_menu_test.cpp"), str(gpu / "menu_model.cpp"),
                        "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
