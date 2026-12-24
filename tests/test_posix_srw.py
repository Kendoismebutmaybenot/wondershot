"""Linux's SRWLOCK as one futex word (#4179, host/posix/windows.h): writers exclude everyone, readers share, a waiting
writer holds new readers back, and condition-variable sleeps with either mode come back holding the lock. Linux only.

    python -I -B tests/test_posix_srw.py [--cc clang]
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cc", "{cc}"]

HARNESS = r'''
#include <windows.h>
#include <assert.h>
static SRWLOCK lock = SRWLOCK_INIT;
static CONDITION_VARIABLE cv = CONDITION_VARIABLE_INIT;
static long writes, a, b, turn;
static void *writer(void *p) {
    (void)p;
    for (int i = 0; i < 100000; i++) {
        AcquireSRWLockExclusive(&lock);
        a++, b++, writes++;
        ReleaseSRWLockExclusive(&lock);
    }
    return 0;
}
static void *reader(void *p) {
    (void)p;
    for (int i = 0; i < 100000; i++) {
        AcquireSRWLockShared(&lock);
        assert(__atomic_load_n(&a, __ATOMIC_RELAXED) == __atomic_load_n(&b, __ATOMIC_RELAXED));
        ReleaseSRWLockShared(&lock);
    }
    return 0;
}
static void *sleeper(void *p) {
    const ULONG flags = p ? CONDITION_VARIABLE_LOCKMODE_SHARED : 0;
    if (flags) AcquireSRWLockShared(&lock);
    else AcquireSRWLockExclusive(&lock);
    while (!turn) SleepConditionVariableSRW(&cv, &lock, INFINITE, flags);
    if (flags) ReleaseSRWLockShared(&lock);
    else ReleaseSRWLockExclusive(&lock);
    return 0;
}
int main(void) {
    assert(sizeof(SRWLOCK) == 4);
    assert(TryAcquireSRWLockShared(&lock) && TryAcquireSRWLockShared(&lock));
    assert(!TryAcquireSRWLockExclusive(&lock));
    ReleaseSRWLockShared(&lock), ReleaseSRWLockShared(&lock);
    assert(TryAcquireSRWLockExclusive(&lock));
    assert(!TryAcquireSRWLockShared(&lock) && !TryAcquireSRWLockExclusive(&lock));
    ReleaseSRWLockExclusive(&lock);
    pthread_t t[8];
    for (int i = 0; i < 8; i++) pthread_create(&t[i], 0, i < 2 ? writer : reader, 0);
    for (int i = 0; i < 8; i++) pthread_join(t[i], 0);
    assert(writes == 200000 && a == b && !(lock.state & ~(uint32_t)(HOS_SRW_P | HOS_SRW_WW)));
    for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, sleeper, (void *)(long)(i & 1));
    usleep(20000);
    AcquireSRWLockExclusive(&lock);
    turn = 1;
    ReleaseSRWLockExclusive(&lock);
    WakeAllConditionVariable(&cv);
    for (int i = 0; i < 4; i++) pthread_join(t[i], 0);
    assert(TryAcquireSRWLockExclusive(&lock));
    puts("PASS: futex SRWLOCK");
    return 0;
}
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default="clang")
    args = ap.parse_args()
    if not sys.platform.startswith("linux"):
        print("SKIP: Linux only")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / "t.c"
        c.write_text(HARNESS, encoding="utf-8")
        exe = Path(tmp) / "t"
        subprocess.run([args.cc, "-std=gnu11", "-O2", "-pthread", "-I" + str(ROOT / "host/posix"), "-o", str(exe), str(c),
                        str(ROOT / "host/posix/win32_posix.c"), "-ldl", "-Wno-everything", "-Wl,--unresolved-symbols=ignore-all"],
                       check=True)
        return subprocess.run([str(exe)], timeout=120).returncode


if __name__ == "__main__":
    sys.exit(main())
