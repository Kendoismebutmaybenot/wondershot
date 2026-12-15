"""Amiibo folder choice survives restart and rescans immediately, without any real amiibo data."""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]
PROGRAM = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <ctype.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <dirent.h>
#include <sys/stat.h>
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(p) ((void)(p))
#define ReleaseSRWLockExclusive(p) ((void)(p))
#endif
#define NFC_MAX 256
#define TAG_SIZE 540
#define HOS_AF_PATH 1024
static SRWLOCK nfc_lk = SRWLOCK_INIT;
typedef struct { char name[128]; char path[1024]; } NfcFile;
static NfcFile nfc_files[NFC_MAX];
static int nfc_n;
static int64_t nfc_listed_ns;
static int64_t hos_now_ns(void) { return 10; }
static const char *hos_user_dir;
static const char *option_path;
static const char *hos_options_file(void) { return option_path; }
static int hos_af_name(char *out, size_t cap, const char *path, const char *suffix) {
    return (size_t)snprintf(out, cap, "%s%s", path, suffix) < cap;
}
/* The atomic write itself has its own tests; this stub saves the contents for the next process. */
static int hos_atomic_write(const char *path, const void *data, size_t size) {
    FILE *f = fopen(path, "wb");
    if (!f) return 0;
    int ok = fwrite(data, 1, size, f) == size;
    return fclose(f) == 0 && ok;
}
@FOLDER@
@LIST@
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(int argc, char **argv) {
    CHECK(argc == 6);
    option_path = argv[2];
    hos_user_dir = argv[3];
    const char *folder = argv[4], *invalid = argv[5];
    const char *mode = argv[1];
    if (!strcmp(mode, "save")) {
        CHECK(strstr(hos_nfc_dir(), "/nfc"));
        list_files();
        CHECK(nfc_n == 1 && !strcmp(nfc_files[0].name, "default"));
        CHECK(!folder_save(invalid));
        CHECK(nfc_n == 1 && strstr(hos_nfc_dir(), "/nfc"));
        CHECK(folder_save(folder));
    } else if (!strcmp(mode, "reset")) {
        CHECK(!strcmp(hos_nfc_dir(), folder));
        CHECK(folder_save(""));
        list_files();
        CHECK(nfc_n == 1 && !strcmp(nfc_files[0].name, "default"));
        return 0;
    } else if (!strcmp(mode, "default")) {
        list_files();
        CHECK(nfc_n == 1 && !strcmp(nfc_files[0].name, "default"));
        return 0;
    }
    CHECK(!strcmp(hos_nfc_dir(), folder));
    list_files();
    CHECK(nfc_n == 2 && !strcmp(nfc_files[0].name, "Example") && !strcmp(nfc_files[1].name, "not-a-tag"));
    uint8_t loaded[TAG_SIZE];
    CHECK(load_tag(nfc_files[0].path, loaded));
    CHECK(!load_tag(nfc_files[1].path, loaded));
    return 0;
}
'''

def main():
    args = argparse.ArgumentParser()
    args.add_argument("--cc", default="gcc")
    cc = args.parse_args().cc
    src = (ROOT / "host/nn_nfp.c").read_text(encoding="utf-8")
    folder = src[src.index("#define NFC_DIR_CAP"):src.index("#ifdef _WIN32\ntypedef struct { char result")]
    scan = src[src.index("static FILE *open_utf8(const char *path, const char *mode) {"):src.index("/* ---- the application area")]
    with tempfile.TemporaryDirectory(prefix="wonder-nfc-") as tmp:
        t = Path(tmp)
        profile = t / "test profile"
        own = profile / "nfc"
        own.mkdir(parents=True)
        selected = t / "My amiibo (backup)"
        selected.mkdir()
        valid = bytearray(540)
        valid[12:16] = bytes([0xf1, 0x10, 0xff, 0xee])
        valid[0x5b] = 2
        (own / "default.bin").write_bytes(valid)
        (selected / "Example.BIN").write_bytes(valid)
        (selected / "key_retail.bin").write_bytes(valid)
        (selected / "not-a-tag.bin").write_bytes(b"not a tag")
        (selected / "nested.bin").mkdir()
        (selected / "nested.bin" / "skip.bin").write_bytes(valid)
        (selected / "notes.txt").write_text("not an amiibo", encoding="utf-8")
        c = t / "test.c"
        c.write_text(PROGRAM.replace("@FOLDER@", folder).replace("@LIST@", scan), encoding="utf-8")
        exe = t / "check.exe"
        subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
        for mode in ("save", "reload", "reset", "default"):
            subprocess.run([str(exe), mode, str(profile / "wonder_options.ini"), str(profile),
                            str(selected), str(selected / "notes.txt")], check=True)
        assert not (profile / "wonder_options.ini").exists()
        assert (selected / "Example.BIN").read_bytes() == valid
    print("PASS: custom folder selection, immediate scan, valid and invalid tags, persistence and reset")

if __name__ == "__main__":
    main()
