"""What Online Campaign's lobby says fits the game's own rows (host/wonder_online/coop_lines.h): a row holds 52 letters. Every
sentence it can say, in every language of the menu, over at most the rows there are for it, and nothing of it lost."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]
MAIN = r'''
#include "coop_lines.h"
#include <cstdio>
#include <iostream>
int main() {
    std::string text;
    while (std::getline(std::cin, text)) {
        for (const std::string& l : coop_lines(text)) std::printf("%s\t", l.c_str());
        std::printf("\n");
    }
}
'''


BREAK = "\u200b"   # (where a Thai line may break: not drawn)


def plain(text):
    return text.replace(" ", "").replace(BREAK, "")


def whole_words(text, lines):
    """Whether each line of a Thai text ends at a space or a marked break"""
    if not any("\u0e00" <= c < "\u0e80" for c in text):
        return True
    at = 0
    for line in lines[:-1]:
        at = text.index(line, at) + len(line)
        if text[at] not in (" ", BREAK) and line[-1] != BREAK:
            return False
    return True


def width(text):
    return sum(0 if c == BREAK else 1 if "\u0e00" <= c < "\u0e80" else 2 if len(c.encode("utf-8")) > 2 else 1 for c in text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="clang++")
    args = parser.parse_args()
    menu = (ROOT / "host/wonder_online/coop_menu.inc").read_text(encoding="utf-8")
    start = menu.index("const char* coop_status()")
    status = re.findall(r'"((?:[^"\\]|\\.)+)"', menu[start:menu.index("bool coop_choosing()")])
    start = menu.index("std::string coop_input_about()")
    about = re.findall(r'"((?:[^"\\]|\\.)+)"', menu[start:menu.index("std::string coop_delay_about()")])
    start = menu.index("std::string coop_delay_about()")
    delay = re.findall(r'"((?:[^"\\]|\\.)+)"', menu[start:menu.index("const char* coop_delay_locked()", start)])
    assert len(status) > 12 and len(about) == 3 and len(delay) == 2
    table = {}
    for a, b in re.findall(r'^    \{"((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)"\},$', (ROOT / "gpu/vk/menu_i18n.h").read_text(encoding="utf-8"), re.M):
        table.setdefault(a, []).append(b)
    said = [(t, 3 if s in status else 2) for s in status + about + delay for t in [s, *table.get(s, [])]]
    said += [("x" * 120, 3)]   # (one word longer than a row)
    with tempfile.TemporaryDirectory(prefix="coop-lines-") as temp:
        src, exe = Path(temp) / "t.cpp", Path(temp) / "t.exe"
        src.write_text(MAIN, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "host/wonder_online"), str(src), "-o", str(exe)], check=True)
        out = subprocess.run([str(exe)], input="\n".join(t for t, _ in said).encode(), capture_output=True, check=True).stdout.decode()
    bad = []
    for (text, most), row in zip(said, out.replace("\r", "").split("\n")):
        lines = row.split("\t")[:-1]
        if len(lines) > most or any(width(l) > 54 or len(l.replace(BREAK, "")) > 52 for l in lines) or plain("".join(lines)) != plain(text) or not whole_words(text, lines):
            bad.append((len(lines), text, lines))
    for b in bad:
        print("FAIL:", b)
    if bad:
        raise SystemExit(1)
    print("PASS: %d sentences fit their rows" % len(said))


if __name__ == "__main__":
    main()
