"""F2I_cbuf with a 64-bit float source reads both constant buffer words.

The fault this guards: only the high word was read and the low word was taken as 0, so the converted integer was wrong.
The real UnpackCbuf is compiled against stand-ins for the IR that evaluate the reads.

python -I -B tests/test_f2i_cbuf_f64.py [--cxx clang++] [--source <floating_point_conversion_integer.cpp>]
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "clang++"]

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "gpu/vk/eden/shader_recompiler/frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="clang++")
    parser.add_argument("--source", default=str(SOURCE), type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("null_pool_fixture", ROOT / "tests/test_nvn_null_pool.py")
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    unpack = helpers.block(args.source.resolve().read_text(encoding="utf-8"), "IR::F64 UnpackCbuf(")
    fixture = r'''#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
using u32 = uint32_t; using u64 = uint64_t; using s64 = int64_t;
template <int P, int B, typename T> struct BitField {
    u64 raw;
    operator T() const { return static_cast<T>(static_cast<s64>(raw << (64 - P - B)) >> (64 - B)); }
};
struct NotImplementedException : std::runtime_error {
    template <class... A> explicit NotImplementedException(const char* m, A&&...) : std::runtime_error(m) {}
};
static u32 words[8] = {0, 0, 0x9abcdef0u, 0x40991234u};   // (the double at byte offset 8)
namespace IR {
using U32 = u32;
using F64 = double;
struct Value { u32 lo, hi; };
}
struct Ir {
    u32 Imm32(u32 v) { return v; }
    u32 GetCbuf(u32, u32 byte_offset) { return words[byte_offset / 4]; }
    IR::Value CompositeConstruct(u32 a, u32 b) { return {a, b}; }
    double PackDouble2x32(IR::Value v) { double d; u64 u = v.lo | (u64)v.hi << 32; std::memcpy(&d, &u, 8); return d; }
};
struct TranslatorVisitor { Ir ir; };
''' + unpack + r'''
int main() {
    TranslatorVisitor v;
    const u64 insn = u64{2} << 20 | u64{1} << 34;   // (binding 1, word offset 2)
    double want;
    std::memcpy(&want, &words[2], 8);
    if (UnpackCbuf(v, insn) != want) return std::puts("FAIL: the low word of the 64-bit value was not read"), 1;
    std::puts("PASS: F2I_cbuf reads both words of a 64-bit float");
}
'''
    cxx = shutil.which(args.cxx)
    if not cxx:
        raise SystemExit("test_f2i_cbuf_f64: no C++ compiler %r (pass --cxx)" % args.cxx)
    with tempfile.TemporaryDirectory(prefix="f2i-") as temp:
        d = Path(temp)
        (d / "fixture.cpp").write_text(fixture, encoding="utf-8")
        exe = d / "fixture.exe"
        subprocess.run([cxx, "-std=c++20", "-w", str(d / "fixture.cpp"), "-o", str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        print(result.stdout, end="")
        if result.returncode:
            raise SystemExit("test_f2i_cbuf_f64: failed (exit %d)" % result.returncode)


if __name__ == "__main__":
    main()
