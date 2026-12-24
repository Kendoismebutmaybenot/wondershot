"""The host's x64 stack walks (crash report, HOS_SAMPLE, HOS_SAMPLE_ALL) end at what they cannot read instead of faulting.

python -I -B tests/test_sampler_stack_walk.py [--cc <x86_64-w64-mingw32 clang>]
The compiled cases need Windows and llvm-mingw; elsewhere the source checks alone run. No game or GPU.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CASES = ("avx_suffix", "avx_native", "plain_return", "ret_imm16", "lea_sib", "fp_epilogue", "fp_tail_jump", "fp_tail_direct",
         "machine_frame", "version3", "bad_chain", "no_access_suffix", "no_access_body", "wrap", "avx_steps", "sampler_lock",
         "suspended_walk_control", "cut_save", "cut_return", "gap_read")


def block(source, marker):
    start = source.index(marker)
    return source[start:start + re.search(r"^}", source[start:], re.M).end()]


def check_source(src):
    assert src.count("RtlVirtualUnwind(") == 1 and "RtlVirtualUnwind(" in block(src, "static int step_frame(")
    step = block(src, "static int unwind_step(CONTEXT *ctx, StackRange s)")
    assert step.index("!walk_guard") < step.index("RtlLookupFunctionEntry(") < step.index("walk_guarded(ctx, s, image, f)")
    fault = block(src, "static LONG CALLBACK walk_fault(")
    assert "code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_IN_PAGE_ERROR" in fault
    start = block(src, "void hos_prof_start(void) {\n    walk_init();")
    assert start.index("walk_init();") < start.index("CreateThread(")
    assert "walk_init();" in block(src, "void hos_commit_init(void) {")
    # the sampled thread is suspended only for its context and its stack's copy: nothing that can fault or take a lock
    sample = block(src, "static int sample_stack(")
    held = sample[sample.index("SuspendThread("):sample.index("ResumeThread(")]
    for call in ("unwind_step(", "copy_step(", "RtlLookupFunctionEntry(", "GetModuleHandle", "hos_log("):
        assert call not in held, call
    assert "ReadProcessMemory(" in held
    for marker in ("static DWORD WINAPI sample_thread(void *p)", "static DWORD WINAPI sample_all_thread(void *p)"):
        body = block(src, marker)
        assert "sample_stack(" in body and "SuspendThread(" not in body and "unwind_step(" not in body, marker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=None)
    args = parser.parse_args()
    src = (ROOT / "host/mkw_glue.c").read_text(encoding="utf-8")
    check_source(src)
    cc = args.cc or shutil.which("x86_64-w64-mingw32-clang")
    if os.name != "nt" or not cc:
        print("PASS: the walks' wiring (the compiled cases need Windows and llvm-mingw: not run)")
        return
    cut = src[src.index("typedef struct { uint64_t lo, hi; } StackRange;"):src.index("static LONG WINAPI report_crash(")]
    cut = cut.replace("#endif", "")
    body = (ROOT / "tests/sampler_stack_walk_test.c").read_text(encoding="utf-8")
    head = "#include <windows.h>\n#include <stdint.h>\n#include <stddef.h>\n"
    tail = "\nint main(int argc, char **argv) { return argc == 2 ? walk_case(argv[1]) : 90; }\n"
    with tempfile.TemporaryDirectory(prefix="stack-walk-") as tmp:
        c, exe = Path(tmp) / "walk.c", Path(tmp) / "walk.exe"
        c.write_text(head + cut + "\n" + body + tail, encoding="utf-8")
        subprocess.run([cc, "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-static", str(c), "-o", str(exe)],
                       check=True)
        failed = []
        for case in CASES:
            try:
                run = subprocess.run([str(exe), case], capture_output=True, text=True, timeout=120)
            except subprocess.TimeoutExpired:
                failed.append(f"{case}: hung")
                continue
            if run.returncode != 0 and not (case == "avx_steps" and run.returncode == 77):
                failed.append(f"{case}: rc {run.returncode}: {run.stdout.strip()[-200:]}")
        assert not failed, "\n".join(failed)
    print(f"PASS: {len(CASES)} stack walk cases, each in its own process")


if __name__ == "__main__":
    main()
