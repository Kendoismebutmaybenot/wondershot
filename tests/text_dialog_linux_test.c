/* The Linux text window (host/wonder_text_dialog_gtk.inc) in its own process, a scripted controller at it: argv[1] is one
   letter a press (l r u d: a direction, a b s: A, B, Start), argv[2] the text it starts with */
#define _GNU_SOURCE
#include "../host/wonder_avatar_dialog.c"
#include <stdarg.h>
static const char *script = "";
static uint64_t began;
int hos_vcore_away(void) { return 0; }
void hos_vcore_back(void) {}
void hos_log(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); putchar('\n'); }
int hos_binding(int a, int b, int c) { (void)a, (void)b, (void)c; return -1; }
int wonder_avatar_picker(int op, void *out, unsigned size) { (void)op, (void)out, (void)size; return -1; }
int hos_sdl_pads_player(int p, uint64_t *raw, int32_t stick[4]) {
    (void)stick;
    if (!began) began = elapsed_ms();
    const uint64_t t = elapsed_ms() - began;
    if (p || t < 2500) return 0;
    const uint64_t n = (t - 2500) / 100;
    if (n >= strlen(script) || (t - 2500) % 100 > 50) return 0;
    const char k = script[n];
    *raw = 1ull << (k == 'l' ? HOS_PAD_LEFT : k == 'r' ? HOS_PAD_RIGHT : k == 'u' ? HOS_PAD_UP : k == 'd' ? HOS_PAD_DOWN
                    : k == 'a' ? HOS_PAD_EAST : k == 'b' ? HOS_PAD_SOUTH : HOS_PAD_START);
    return 1;
}
int main(int argc, char **argv) {
    const int helper = wonder_avatar_helper_main(argc, argv);
    if (helper >= 0) return helper;
    if (argc > 1) script = argv[1];
    char out[64] = "";
    const int r = hos_text_dialog("Join with a code", "Type the 8 letters and numbers the host sees.", argc > 2 ? argv[2] : "",
                                  "1234567890\nQWERTYUIOP\nASDFGHJKL-\nZXCVBNM_. ", 0, 8, 0, 0, out, sizeof out);
    printf("result %d [%s]\n", r, out);
    return 0;
}
