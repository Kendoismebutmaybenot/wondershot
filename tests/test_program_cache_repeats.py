"""A program is kept once in the program cache, and made once from a cache that has it more often (Longshot #3870).

The production save, read and load (vk_progcache.cpp: program_cache_save, program_cache_read, program_cache_load), cut out of
the source and compiled with tests/program_cache_one_variant_test.cpp's made-up Vulkan, run with the SPIR-V in the records and
in the shader store:

- the same program saved twice in one run is kept once; distinct variants (other answers, other code in any stage, another
  key) are each kept and made;
- a cache that already holds a program several times (older builds) stays readable: each distinct variant is made once, the
  copies passed over, no wipe needed;
- a variant translated in this run is not made again from its record;
- a Wonder shader_overrides/hdr/ program is never kept and does not hide the cached program of the same key and answers.
Mutants of the four guards (the kept-id check, record_repeats, the save's code hash, the per-stage compare) must fail it.
Synthetic data only. python -I -B tests/test_program_cache_repeats.py [--cxx <compiler>]
"""
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [
    ("a program the cache has already kept again", "    if (!kept_id_add(id)) return;   // (in the cache already: kept_ids)\n", ""),
    ("a record of a program read already made again", "if (record_repeats(r, n, *p, variants)) {", "if (false) {"),
    ("a stage translated this run keeps no code hash",
     "        st.code_hash_a = h.a, st.code_hash_b = h.b;   // (a record of it read later in this run is passed over: record_repeats)\n",
     ""),
    ("a record told apart by its first stage alone", "for (size_t k = 0; all && k < code.size(); k++) {",
     "for (size_t k = 0; all && k < 1; k++) {"),
]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def cut(cache, shader, cache_h, header):
    structs = "\n".join(block(header, m) + ";" for m in ("struct Stage {", "struct Program {"))
    structs += "\n" + block(cache_h, "struct DiskRecord {") + ";"
    functions = "#include <unordered_set>\n"
    functions += "\n".join(block(shader, m) for m in ("VkShaderModule make_module(", "uint64_t answers_hash(", "bool answers_fit("))
    functions += "\n" + block(cache, "void idx_put(")
    functions += "\n" + block(cache_h, "struct Reader {") + ";\n"
    functions += cache[cache.index("void put_bytes("):cache.index("void program_cache_save(")]
    functions += block(cache, "void program_cache_save(") + "\n" + block(cache, "bool program_cache_payload(") + "\n"
    functions += block(cache, "void program_cache_read(") + "\n"
    functions += cache[cache.index("namespace {\nstd::mutex light_mu;"):cache.index("/// (shader_mu held) the kept variants of key go to its list")]
    functions += block(cache, "void program_cache_load(").replace("bool keep) {", "bool keep = false) {")
    return structs, functions


def build_and_run(cxx, folder, cache, shader, cache_h, header):
    structs, functions = cut(cache, shader, cache_h, header)
    (folder / "cache_types.inc").write_text(structs, encoding="utf-8")
    (folder / "cache_functions.inc").write_text(functions, encoding="utf-8")
    base = (ROOT / "tests/program_cache_one_variant_test.cpp").read_text(encoding="utf-8")
    base = base[:base.index("#undef fread\n") + len("#undef fread\n")]
    src = folder / "repeats.cpp"
    src.write_text(base + (ROOT / "tests/program_cache_repeats_test.cpp").read_text(encoding="utf-8"), encoding="utf-8")
    exe = folder / "repeats.exe"
    built = subprocess.run([cxx, "-std=c++20", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                            "-Wno-unused-variable", "-D_CRT_SECURE_NO_WARNINGS", "-I" + str(folder), "-I" + str(ROOT / "tests"),
                            str(src), "-o", str(exe)], cwd=folder, capture_output=True, text=True)
    if built.returncode:
        raise SystemExit("compile failed:\n" + built.stdout + built.stderr)
    out = []
    for store in (None, folder / "store"):
        for f in folder.glob("fixture-repeats.bin"):
            f.unlink()
        ran = subprocess.run([str(exe)] + ([str(store)] if store else []), cwd=folder, capture_output=True, text=True, timeout=60)
        out.append((ran.returncode, ran.stdout + ran.stderr))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    args = ap.parse_args()
    cache = (ROOT / "gpu/vk/vk_progcache.cpp").read_text(encoding="utf-8")
    shader = (ROOT / "gpu/vk/vk_shader.cpp").read_text(encoding="utf-8")
    cache_h = (ROOT / "gpu/vk/vk_progcache.h").read_text(encoding="utf-8")
    header = (ROOT / "gpu/vk/vk_shader.h").read_text(encoding="utf-8")
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    if "if (p.hdr_push) return;" not in block(cache, "void program_cache_save("):
        raise SystemExit("program_cache_save keeps Wonder's HDR override programs")
    if "variants_missed" not in block(draw, "void state_list_prepare("):
        raise SystemExit("state_list_prepare no longer counts the variants that did not match their records")
    with tempfile.TemporaryDirectory(prefix="wonder-repeats-") as tmp:
        folder = Path(tmp).resolve()
        for code, text in build_and_run(args.cxx, folder, cache, shader, cache_h, header):
            if code:
                raise SystemExit("repeats failed:\n" + text)
        survived = []
        for name, old, new in MUTANTS:
            if cache.count(old) != 1:
                raise SystemExit("mutant '%s': its text is not in vk_progcache.cpp once" % name)
            sub = folder / ("m%d" % len(survived + [0]))
            sub.mkdir(exist_ok=True)
            if all(code == 0 for code, _ in build_and_run(args.cxx, sub, cache.replace(old, new), shader, cache_h, header)):
                survived.append(name)
        if survived:
            raise SystemExit("mutants not caught: " + "; ".join(survived))
    print("program cache repeats: ok (records and shader store; %d mutants caught)" % len(MUTANTS))


if __name__ == "__main__":
    main()
