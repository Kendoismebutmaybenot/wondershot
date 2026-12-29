"""Game-free regression for #86. Exercise real mapping, lifted-store gating and
renderer write collection; stand-ins retain sparse-block / dense-chunk bytes.
python -I -B tests/test_new_pool_mirror.py [--cc clang]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compiler_command import parse_compiler
from srccut import between, block

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def fixture():
    import ast
    module = ast.parse(read("nx2/rtgen.py"))
    macros = next(ast.literal_eval(s.value) for s in module.body
                  if isinstance(s, ast.Assign) and isinstance(s.targets[0], ast.Name)
                  and s.targets[0].id == "MARK_NATIVE_64")
    nvdrv = read("host/nvdrv.c")
    mapping = between(nvdrv, "/* ---- the GPU address space", "/* The guest memory the GPU can reach")
    marks, rewind, backend = read("host/mark_bitmap.c"), read("host/wonder_rewind.c"), read("host/rx_backend.c")
    return r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define A64_DIRTY_PAGES 4096
#define A64_WRITE_TRACK 1
#define A64_MARK_BITMAP 1
#define HOS_MARKS_VECTOR 0
enum { HOS_MARK_SEEN = 2, HOS_MARK_OLDER = 4 };
uint8_t a64_dirty[A64_DIRTY_PAGES], a64_gpu_pages[A64_DIRTY_PAGES / 8];
static uint8_t gpu_real[A64_DIRTY_PAGES / 8];
uint8_t hos_rewind_marks[A64_DIRTY_PAGES];
static int hos_rewind_on = 1;
typedef long LONG;
#define InterlockedIncrement(a) (++*(a))
#define LOCK() ((void)0)
#define UNLOCK() ((void)0)
#define hos_log(...) ((void)0)
static int all_bits;   /* (HOS_MARK_BITMAP_ALL, as longshot_env.txt sets it: after the constructors) */
static int env_on(const char *s) { return !strcmp(s, "HOS_MARK_BITMAP_ALL") && all_bits; }
void hos_rewind_marks_lock(int on) { (void)on; }
static int hos_ab_value(const char *s, int fallback) { (void)s; return fallback; }
static uint64_t hos_guest_size(void) { return 4096ull * A64_DIRTY_PAGES; }
''' + "\n".join((macros, block(rewind, "void hos_rewind_gpu_pages("),
                     block(marks, "void hos_gpu_pages_env("), block(marks, "void hos_gpu_pages_set("), mapping,
                     block(backend, "static inline int marks_clear_256("),
                     block(backend, "static int64_t collect_in("),
                     read("tests/new_pool_mirror_cases.c")))


def switch_after_file():
    """HOS_MARK_BITMAP_ALL is looked at once longshot_env.txt was read, wherever that is"""
    main = read("host/hos_main.c")
    calls = main.split("    load_longshot_env();\n")[1:]
    assert len(calls) == 2 and all("hos_gpu_pages_env();" in c[:500] for c in calls), "the switch is read after the file"
    assert "constructor" not in read("host/mark_bitmap.c")


if __name__ == "__main__":
    switch_after_file()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "fixture.c", Path(tmp) / "fixture.exe"
        src.write_text(fixture(), encoding="utf-8")
        subprocess.run([*parse_compiler(parser.parse_args().cc), "-std=gnu11", "-O2", str(src), "-o", str(exe)], check=True)
        for block_pages in (16, 4096):
            for prefilled in (0, 1):
                subprocess.run([str(exe), str(block_pages), str(prefilled)], check=True)
