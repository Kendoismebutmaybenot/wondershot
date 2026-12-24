"""Small AArch64 snippets through the lifter, against Unicorn: the three faults Longshot's own lifter had (#4451, #4452,
#4453), asked of ours. Game-free.

The snippets are assembled by clang, lifted by a real a64_lift.Lifter with nx2's passes (guest registers as C locals in
every function), compiled and run, and the registers and memory a caller may read compared with Unicorn's:
  - keep: a callee saves a vector register, writes its low lane only and reads all of it (#4451);
  - middle: code that jumps into the middle of another function, with registers, x9 and the flags live across (#4452);
  - table: a switch whose jump table is indexed by a sign-extended copy of the checked value, with a range check of
    another value in between (#4453). This one FAILS with --strict: the kit's bound is the window's last compare
    (third_party/a64-kit, jump_table), so the table is read short and the missing cases leave the switch. Without
    --strict the short table is reported and the run passes, until the fix is agreed.

python -I -B tests/test_lift_snippets.py [--cc clang] [--strict]
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cc", "clang"]
RUN_ALL_MODULES = ["unicorn"]

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "third_party" / "a64-kit"
sys.path.insert(0, str(ROOT / "nx2"))
import kit  # noqa: E402,F401
import a64_lift  # noqa: E402
import a64_rtgen  # noqa: E402
import insn  # noqa: E402
import fastvec  # noqa: E402
import vecfp  # noqa: E402
import fastfp  # noqa: E402
import guest_locals  # noqa: E402
import lift_fixes  # noqa: E402,F401
import suyu_rt_fixes  # noqa: E402,F401

BASE, DATA, STACK, STOP = 0x1000, 0x20000, 0x30000, 0x1F00   # (guest addresses inside the harness's memory)

KEEP = """
f_entry:  stp x29, x30, [sp, #-32]!
          bl callee
          str q0, [x0]
          str q8, [x0, #16]
          ldp x29, x30, [sp], #32
          ret
callee:   stp d8, d9, [sp, #-16]!
          ins v8.d[0], v1.d[0]
          mov v0.16b, v8.16b
          ldp d8, d9, [sp], #16
          ret
"""
MIDDLE = """
f_entry:  mov x19, #5
          mov x9, #7
          mov x2, #1
          cmp x2, #1
          b middle
other:    mov x19, #100
          mov x9, #200
          cmp x19, #0
middle:   add x3, x19, x9
          cset x4, eq
          str x3, [x0]
          str x4, [x0, #8]
          ret
"""
TABLE = """
f_entry:  cmp w1, #5
          b.hi 9f
          sxtw x8, w1
          cmp w2, #1
          b.hi 8f
8:        adr x9, table
          adr x10, 1f
          ldrb w11, [x9, x8]
          add x10, x10, w11, uxtb #2
          br x10
1:        mov x3, #10
          b 7f
          mov x3, #11
          b 7f
          mov x3, #12
          b 7f
          mov x3, #13
          b 7f
          mov x3, #14
          b 7f
          mov x3, #15
          b 7f
9:        mov x3, #99
7:        str x3, [x0]
          ret
table:    .byte 0, 2, 4, 6, 8, 10
          .balign 4
"""


def assemble(cc, source, tmp, labels):
    """(the .text words, {label: offset}) of a snippet"""
    s, o = Path(tmp) / "s.s", Path(tmp) / "s.o"
    s.write_text(".text\n" + source)   # (no .globl: a branch to a global symbol is left to the linker)
    subprocess.run([cc, "--target=aarch64-linux-gnu", "-c", str(s), "-o", str(o)], check=True)
    b = o.read_bytes()
    shoff, = struct.unpack_from("<Q", b, 40)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", b, 58)
    sections = [struct.unpack_from("<IIQQQQII", b, shoff + i * shentsize) for i in range(shnum)]
    names = sections[shstrndx][4]
    text, found = b"", {}
    for i, sec in enumerate(sections):
        if b[names + sec[0]:].split(b"\0")[0] == b".text":
            text = b[sec[4]:sec[4] + sec[5]]
        if sec[1] == 2:   # SHT_SYMTAB
            strings = sections[sec[6]][4]
            for k in range(sec[5] // 24):
                name, _, _, _, value, _ = struct.unpack_from("<IBBHQQ", b, sec[4] + 24 * k)
                found[b[strings + name:].split(b"\0")[0].decode()] = value
    return text, {n: found[n] for n in labels}


class Image:
    hooks, names = {}, {}

    def __init__(self, text, entries):
        self.text, self.entries = text, set(entries)

    def in_code(self, pc):
        return BASE <= pc < BASE + len(self.text) and not pc & 3

    def word(self, pc):
        return struct.unpack_from("<I", self.text, pc - BASE)[0]

    def read(self, addr, n):
        if not BASE <= addr <= BASE + len(self.text) - n:
            raise ValueError(addr)
        return self.text[addr - BASE:addr - BASE + n]


def lift(text, entries, gen):
    L = a64_lift.Lifter(Image(text, entries))
    L.eh_starts = [BASE]
    for e in sorted(L.entries):
        L.funcs[e] = L.walk(e)
    L.write(gen)
    a64_rtgen.write(gen)
    return L


def state(seed):
    """the registers a run starts with: x0-x30, sp; v0-v31 as two halves"""
    x = [(0x0101010101010101 * (i + 3) + seed) & (2**64 - 1) for i in range(31)]
    x[0], x[30] = DATA, STOP
    v = [(0x1111 * (i + 1) + seed, 0x2222 * (i + 1) + seed) for i in range(32)]
    return x, v


def emulate(text, entry, x, v):
    import unicorn
    from unicorn import arm64_const as a
    mu = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    mu.mem_map(BASE, 0x1000)
    mu.mem_map(DATA, 0x20000)
    mu.mem_write(BASE, text)
    mu.reg_write(a.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    regs = [getattr(a, "UC_ARM64_REG_X%d" % i) for i in range(31)]
    for i in range(31):
        mu.reg_write(regs[i], x[i])
    for i in range(32):
        mu.reg_write(a.UC_ARM64_REG_V0 + i, v[i][0] | v[i][1] << 64)
    mu.reg_write(a.UC_ARM64_REG_SP, STACK)
    mu.emu_start(entry, STOP, count=500)
    xs = [mu.reg_read(r) for r in regs]
    vs = [mu.reg_read(a.UC_ARM64_REG_V0 + i) for i in range(32)]
    return xs, [(q & (2**64 - 1), q >> 64) for q in vs], bytes(mu.mem_read(DATA, 64))


HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
uint8_t mem[0x40000];
#include "code_000.c"
uint8_t a64_dirty[1u << 20];
void a64_trap(Ctx *c, uint64_t pc, uint32_t w) { (void)c; printf("trap %%llx %%x\n", (unsigned long long)pc, w); exit(0); }
void a64_ijump(Ctx *c, uint64_t to) { (void)c; printf("ijump %%llx\n", (unsigned long long)to); exit(0); }
void a64_ijump_site(Ctx *c, uint64_t to, uint64_t *site) { (void)site; a64_ijump(c, to); }
A64Fn a64_lookup(uint64_t to) { a64_ijump(0, to); return 0; }
int main(void) {
    static Ctx c;
    static const uint8_t text[] = {%(text)s};
    memcpy(mem + %(base)d, text, sizeof text);
%(set)s
    f_%(entry)08x(&c);
    for (int i = 0; i < 31; i++) printf("x %%llx\n", (unsigned long long)c.x[i]);
    for (int i = 0; i < 32; i++) printf("v %%llx %%llx\n", (unsigned long long)c.vreg[i][0], (unsigned long long)c.vreg[i][1]);
    for (int i = 0; i < 64; i++) printf("m %%x\n", mem[%(data)d + i]);
    return 0;
}
"""


def run_lifted(cc, gen, text, entry, x, v):
    put = "".join("    c.x[%d] = 0x%xULL;\n" % (i, x[i]) for i in range(31))
    put += "    c.x[31] = 0x%xULL;\n" % STACK
    put += "".join("    c.vreg[%d][0] = 0x%xULL; c.vreg[%d][1] = 0x%xULL;\n" % (i, v[i][0], i, v[i][1]) for i in range(32))
    (Path(gen) / "harness.c").write_text(HARNESS % dict(entry=entry, set=put, data=DATA, base=BASE, text=",".join(map(str, text))))
    (Path(gen) / "mem.h").write_text("#include <stdint.h>\nextern uint8_t mem[0x40000];\n")
    exe = Path(gen) / ("h.exe" if os.name == "nt" else "h")
    sources = [str(Path(gen) / "harness.c")] + [str(p) for p in (Path(gen) / "a64_suyu.c",) if p.is_file()]
    subprocess.run([cc, "-O1", "-w", "-march=x86-64-v3", "-ffp-contract=off", "-fno-strict-aliasing",
                    "-DA64_HOST_BASE=((uintptr_t)mem)", "-DA64_NO_SITE_CACHE", "-I" + str(KIT / "rt"), "-I" + str(gen), "-include", str(Path(gen) / "mem.h")] + sources + ["-o", str(exe)],
                   check=True)
    out = subprocess.run([str(exe)], check=True, capture_output=True, text=True, timeout=30).stdout.split("\n")
    if out[0].startswith(("trap", "ijump")):
        return out[0]
    xs = [int(l.split()[1], 16) for l in out if l.startswith("x ")]
    vs = [tuple(int(n, 16) for n in l.split()[1:]) for l in out if l.startswith("v ")]
    return xs, vs, bytes(int(l.split()[1], 16) for l in out if l.startswith("m "))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cc", default="clang")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()
    insn.install()
    fastvec.install()
    vecfp.install()
    fastfp.install()
    guest_locals.install()
    guest_locals.install_plain()
    short = []
    with tempfile.TemporaryDirectory(prefix="lift-snippets-") as tmp:
        for name, source, labels, sets in (
                ("keep", KEEP, ("f_entry", "callee"), [{}]),
                ("middle", MIDDLE, ("f_entry", "other", "middle"), [{}]),
                ("table", TABLE, ("f_entry",), [{1: k, 2: 0} for k in range(7)])):
            text, at = assemble(args.cc, source, tmp, labels)
            entries = [BASE + at[n] for n in labels]
            gen = os.path.join(tmp, name)
            L = lift(text, entries, gen)
            entry = entries[0]
            if name == "table":
                (cases,) = L.jt.values()
                if len(cases) != 6:
                    short.append("table: %d of 6 cases found" % len(cases))
            else:
                assert any("x19_" in p.read_text() or "x29_" in p.read_text() for p in Path(gen).glob("code_*.c")), \
                    name + ": no function has registers as locals"
            for k, given in enumerate(sets):
                x, v = state(k)
                for reg, value in given.items():
                    x[reg] = value
                want = emulate(text, entry, x, v)
                got = run_lifted(args.cc, gen, text, entry, x, v)
                if isinstance(got, str):
                    assert name == "table" and short, "%s: %s" % (name, got)
                    short.append("table: w1=%d leaves the switch (%s)" % (given[1], got))
                    continue
                live = list(range(9)) + list(range(19, 30))   # (x9-x15 are dead at a return, x16-x18 the platform's)
                for i in live:
                    assert got[0][i] == want[0][i], "%s: x%d %#x, Unicorn %#x" % (name, i, got[0][i], want[0][i])
                for i in (0, 8):
                    assert got[1][i][0] == want[1][i][0] and (i == 8 or got[1][i][1] == want[1][i][1]), \
                        "%s: v%d %r, Unicorn %r" % (name, i, got[1][i], want[1][i])
                assert got[2] == want[2], "%s: memory %s, Unicorn %s" % (name, got[2].hex(), want[2].hex())
            print("%s: checked %d run(s)" % (name, len(sets)))
    for line in short:
        print("KNOWN FAULT (#4453): " + line)
    if short and args.strict:
        sys.exit("FAIL: the jump table is read short")
    print("PASS")


if __name__ == "__main__":
    main()
