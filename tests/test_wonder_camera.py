"""Compile and exercise Wonder's native Vulkan scene-camera reader, without game data or a GPU."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-camera-") as tmp:
        exe=Path(tmp)/("wonder-camera.exe" if os.name=="nt" else "wonder-camera")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        str(Path(__file__).with_suffix(".cpp")), "-o", str(exe)], check=True)
        subprocess.run([str(exe)],check=True)
if __name__=="__main__":
    main()
