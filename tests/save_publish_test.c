/* Exercise the actual save helpers with real Linux handles, without a game dump. */
#include <assert.h>
#include <signal.h>
#include <sys/wait.h>
int hos_rewind_on;   /* (no online co-op session) */
#include "../host/nn_fs.c"
void hos_ach_play_open(const char *p) { (void)p; }
void hos_ach_play_saved(void) {}

void hos_log(const char *fmt, ...) { (void)fmt; }

static const char path[] = "game_data.sav";

static HANDLE original(void) {
    HANDLE src = CreateFileA(path, GENERIC_READ | GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
    assert(src != INVALID_HANDLE_VALUE);
    return src;
}

static Handle update(const char *data) {
    Handle file = {0};
    file.h = save_write_open(path, original(), &file.save);
    assert(file.h != INVALID_HANDLE_VALUE);
    ++save_writes_open;
    DWORD n;
    assert(WriteFile(file.h, data, strlen(data), &n, NULL) && n == strlen(data));
    file.save->dirty = 1;
    return file;
}

static void expect(const char *expected) {
    char data[32] = {0};
    FILE *f = fopen(path, "rb");
    assert(f && fread(data, 1, sizeof data, f) == strlen(expected));
    assert(!fclose(f) && !strcmp(data, expected));
}

/* Both processes have copied the same generation before either can publish. */
static void competing_processes(void) {
    int ready[2], start[2];
    assert(!pipe(ready) && !pipe(start));
    pid_t child = fork();
    assert(child >= 0);
    char token;
    if (!child) {
        Handle file = update("child123");
        assert(write(ready[1], "r", 1) == 1 && read(start[0], &token, 1) == 1);
        save_write_close(&file);
        _exit(save_write_failed);
    }
    Handle file = update("parent12");
    assert(read(ready[0], &token, 1) == 1 && write(start[1], "s", 1) == 1);
    save_write_close(&file);
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status));
    assert(WEXITSTATUS(status) + save_write_failed == 1);
    expect(save_write_failed ? "child123" : "parent12");
    close(ready[0]);
    close(ready[1]);
    close(start[0]);
    close(start[1]);
}

int main(void) {
    assert(hos_atomic_write(path, "original", 8));
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        update("half");
        kill(getpid(), SIGKILL);
        _exit(1);
    }
    int status;
    assert(waitpid(child, &status, 0) == child && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    expect("original");

    /* The pathname changes after OpenFile gets its handle, before the copy starts. */
    HANDLE stale = original();
    assert(hos_atomic_write(path, "replaced", 8));
    SaveWrite *save = NULL;
    assert(save_write_open(path, stale, &save) == INVALID_HANDLE_VALUE && !save);
    CloseHandle(stale);
    expect("replaced");

    Handle first = update("first123"), second = update("second12");
    save_write_close(&second);
    assert(!save_write_failed);
    save_write_close(&first);
    assert(save_write_failed);
    expect("second12");

    save_write_failed = 0;
    Handle removed = update("obsolete");
    assert(!unlink(path));
    assert(hos_atomic_write(path, "new-file", 8));
    save_write_close(&removed);
    assert(save_write_failed);
    expect("new-file");

    Handle failed = update("half");
    failed.save->failed = 1;
    save_write_close(&failed);
    expect("new-file");
    save_write_failed = 0;
    Handle partial = update("old");
    save_write_close(&partial);
    assert(!save_write_failed && !save_writes_open);
    expect("old-file");
    competing_processes();
    puts("PASS: interrupted, replaced, competing, recreated, failed, partial and cross-process saves");
    return 0;
}
