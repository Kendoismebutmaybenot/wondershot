"""A lost device's VK_EXT_device_fault report is said when the driver answers VK_INCOMPLETE (Longshot #3972).

vk_draw.cpp device_fault_report, cut out of the source and compiled against a stand-in vkGetDeviceFaultInfoEXT
(tests/fault_report_test.cpp): partial reports (vendor binary data, or more entries than counted) are said and marked partial,
a query that genuinely fails is said with its result and nothing else is read, only the entries written are said, and a
description that fills its array is read no further. Each guard has a mutant that must fail the fixture.
No game or GPU. python -I -B tests/test_fault_report.py --headers <Vulkan-Headers/include> [--cxx clang++]
"""
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [
    ("a second fault query that answers VK_INCOMPLETE is dropped", "r != VK_SUCCESS && r != VK_INCOMPLETE", "r != VK_SUCCESS"),
    ("the addresses the driver did not write are said",
     "addrs.resize(std::min<size_t>(addrs.size(), counts.addressInfoCount));", ""),
    ("the vendor entries the driver did not write are said",
     "vendor.resize(std::min<size_t>(vendor.size(), counts.vendorInfoCount));", ""),
    ("a report answered VK_INCOMPLETE is said as whole", "const char* part = r != VK_INCOMPLETE ?", "const char* part = true ?"),
    ("the fault description is read past its 256 bytes",
     '"vk: device fault: %.*s%s", (int)sizeof info.description, info.description', '"vk: device fault: %s%s", info.description'),
    ("the second fault query is given the vendor binary data's size", "counts.vendorBinarySize = 0;", ""),
]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def run(cxx, headers, folder, body):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fault_report.inc").write_text(body, encoding="utf-8")
    exe = folder / "fault.exe"
    built = subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-I" + str(folder), "-I" + str(headers),
                            str(ROOT / "tests/fault_report_test.cpp"), "-o", str(exe)], capture_output=True, text=True)
    if built.returncode:
        return 2, built.stdout + built.stderr
    # (errors="replace": a mutant may print an uninitialised buffer, not UTF-8)
    ran = subprocess.run([str(exe)], capture_output=True, text=True, errors="replace", timeout=60)
    return ran.returncode, ran.stdout + ran.stderr


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    ap.add_argument("--headers", required=True)
    args = ap.parse_args()
    body = block((ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8"), "void device_fault_report() {")
    with tempfile.TemporaryDirectory(prefix="fault-report-") as tmp:
        code, out = run(args.cxx, args.headers, Path(tmp) / "real", body)
        if code:
            raise SystemExit("device_fault_report:\n" + out)
        survived = []
        for i, (name, old, new) in enumerate(MUTANTS):
            if body.count(old) != 1:
                raise SystemExit("mutant '%s': its text is not in device_fault_report once" % name)
            if run(args.cxx, args.headers, Path(tmp) / ("m%d" % i), body.replace(old, new))[0] == 0:
                survived.append(name)
        if survived:
            raise SystemExit("mutants not caught: " + "; ".join(survived))
    print("fault report: ok (%d mutants caught)" % len(MUTANTS))


if __name__ == "__main__":
    main()
