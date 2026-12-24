/* (Wondershot) Linux's text window: what host/nn_swkbd.c draws on Windows, in a process of its own as the picture browser's
   (wonder_avatar_dialog_gtk.inc, whose GTK, socket and controller code it uses). The child gets a TextAsk and the
   controller's presses over its socket, and answers with the text; nothing typed is logged or put in an argument. */
typedef struct {
    char title[256], guide[1024], text[1024], keys[80];   /* (keys: the grid's rows, split by '\n') */
    unsigned minimum, maximum;
    int masked, numeric;
} TextAsk;
enum { TEXT_KEYS = 64, TEXT_ROWS = 8, TEXT_DELETE = 1, TEXT_OK, TEXT_CANCEL };
typedef struct TextWindow TextWindow;
typedef struct { TextWindow *w; void *button; char text[2]; int act, row; double at; } TextKey;
struct TextWindow {
    TextAsk ask;
    TextKey key[TEXT_KEYS];
    int keys, hot, accepted;
    void *win, *entry;
};
static unsigned text_length(const char *s) {
    unsigned n = 0;
    for (; *s; s++) n += ((unsigned char)*s & 0xc0) != 0x80;
    return n;
}
static int text_valid(const TextAsk *a, const char *s) {
    const unsigned n = text_length(s);
    if (n < a->minimum || n > a->maximum) return 0;
    for (; a->numeric && *s; s++) if (*s < '0' || *s > '9') return 0;
    return 1;
}
static void text_hot(TextWindow *w, int to) {
    gtk_widget_set_name(w->key[w->hot].button, "key");
    gtk_widget_set_name(w->key[to].button, "hot");
    w->hot = to;
}
static void text_changed(void *entry, void *ctx) {
    TextWindow *w = ctx;
    const int ok = text_valid(&w->ask, gtk_entry_get_text(entry));
    for (int i = 0; i < w->keys; i++) if (w->key[i].act == TEXT_OK) gtk_widget_set_sensitive(w->key[i].button, ok);
}
static void text_finish(TextWindow *w, int ok) {
    if (ok && !text_valid(&w->ask, gtk_entry_get_text(w->entry))) return;
    if (ok) snprintf(w->ask.text, sizeof w->ask.text, "%s", gtk_entry_get_text(w->entry));
    w->accepted = ok;
    gtk_main_quit();
}
static void text_press(TextWindow *w, const TextKey *k) {
    if (k->act == TEXT_OK || k->act == TEXT_CANCEL) { text_finish(w, k->act == TEXT_OK); return; }
    char now[1024];
    snprintf(now, sizeof now, "%s", gtk_entry_get_text(w->entry));
    size_t n = strlen(now);
    if (k->act == TEXT_DELETE) {
        while (n && ((unsigned char)now[--n] & 0xc0) == 0x80) {}
        now[n] = 0;
    } else if (text_length(now) < w->ask.maximum && n + 1 < sizeof now) now[n] = k->text[0], now[n + 1] = 0;
    gtk_entry_set_text(w->entry, now);
    gtk_editable_set_position(w->entry, -1);
}
static void text_click(void *button, void *ctx) { (void)button; const TextKey *k = ctx; text_hot(k->w, (int)(k - k->w->key)); text_press(k->w, k); }
static void text_enter(void *entry, void *ctx) { (void)entry; text_finish(ctx, 1); }
static void text_close(void *window, void *ctx) { (void)window; (void)ctx; gtk_main_quit(); }
static int text_escape(void *window, void *event, void *ctx) {
    (void)window;
    if (event_key(event) != 0xff1b) return 0;
    text_finish(ctx, 0);
    return 1;
}
/* One step: along the row, or to the key nearest above or below */
static void text_move(TextWindow *w, int dx, int dy) {
    const TextKey *from = &w->key[w->hot];
    int best = -1;
    double least = 1e9;
    for (int i = 0; i < w->keys; i++) {
        const TextKey *k = &w->key[i];
        if (k->row != from->row + dy || (dx && i != w->hot + dx)) continue;
        const double away = k->at > from->at ? k->at - from->at : from->at - k->at;
        if (away < least) least = away, best = i;
    }
    if (best >= 0) text_hot(w, best);
}
static int text_parent(void *ctx) {
    TextWindow *w = ctx;
    unsigned press;
    ssize_t n;
    while ((n = recv(STDIN_FILENO, &press, sizeof press, 0)) > 0) {
        if (n != sizeof press || !gtk_window_is_active(w->win)) continue;
        if (press >> WMP_LEFT & 1u) text_move(w, -1, 0);
        if (press >> WMP_RIGHT & 1u) text_move(w, 1, 0);
        if (press >> WMP_UP & 1u) text_move(w, 0, -1);
        if (press >> WMP_DOWN & 1u) text_move(w, 0, 1);
        if (press >> WMP_OK & 1u) text_press(w, &w->key[w->hot]);
        if (press >> WMP_BACK & 1u) {
            const TextKey rub = {.act = *gtk_entry_get_text(w->entry) ? TEXT_DELETE : TEXT_CANCEL};
            text_press(w, &rub);
        }
        if (press >> WMP_START & 1u) text_finish(w, 1);
    }
    if (n == 0) text_finish(w, 0);
    return 1;
}
static void text_key(TextWindow *w, void *line, const char *label, char type, int act, int row, double at, int wide) {
    if (w->keys == TEXT_KEYS) return;
    TextKey *k = &w->key[w->keys++];
    *k = (TextKey){w, gtk_button_new_with_label(label), {type, 0}, act, row, at};
    gtk_widget_set_size_request(k->button, wide, 42);
    gtk_widget_set_can_focus(k->button, 0);   /* (what is typed goes to the field) */
    gtk_widget_set_name(k->button, "key");
    g_signal_connect_data(k->button, "clicked", text_click, k, NULL, 0);
    gtk_box_pack_start(line, k->button, 0, 0, 0);
}
static int text_child(void) {
    static TextWindow w;
    if (!start_gtk() || !recv_all(&w.ask, sizeof w.ask)) return 2;
    w.ask.title[sizeof w.ask.title - 1] = w.ask.guide[sizeof w.ask.guide - 1] = w.ask.text[sizeof w.ask.text - 1] = w.ask.keys[sizeof w.ask.keys - 1] = 0;
    if (fcntl(STDIN_FILENO, F_SETFL, O_NONBLOCK) < 0) return 2;
    w.win = gtk_window_new(0);
    gtk_window_set_title(w.win, w.ask.title[0] ? w.ask.title : "Wondershot");
    gtk_window_set_position(w.win, 1);
    gtk_window_set_decorated(w.win, 0);
    gtk_window_set_keep_above(w.win, 1);
    gtk_widget_set_name(w.win, "text_window");
    void *body = gtk_box_new(1, 6);
    gtk_container_set_border_width(body, 18);
    gtk_container_add(w.win, body);
    if (w.ask.title[0]) add_label(body, w.ask.title, "heading");
    if (w.ask.guide[0]) add_label(body, w.ask.guide, NULL);
    w.entry = gtk_entry_new();
    gtk_entry_set_max_length(w.entry, (int)w.ask.maximum);
    gtk_entry_set_text(w.entry, w.ask.text);
    gtk_entry_set_alignment(w.entry, .5f);
    if (w.ask.masked) gtk_entry_set_visibility(w.entry, 0);
    g_signal_connect_data(w.entry, "activate", text_enter, &w, NULL, 0);
    gtk_box_pack_start(body, w.entry, 0, 0, 8);
    int row = 0;
    for (const char *k = w.ask.keys; *k && row < TEXT_ROWS; row++) {
        int n = (int)strcspn(k, "\n");
        void *line = gtk_box_new(0, 6);
        gtk_widget_set_halign(line, 3);
        gtk_box_pack_start(body, line, 0, 0, 0);
        const double left = -(n + (row ? 0 : 2)) / 2.0;   /* (the rows are centred) */
        for (int i = 0; i < n; i++) {
            const char label[2] = {k[i], 0};
            text_key(&w, line, k[i] == ' ' ? "\xe2\x90\xa3" : label, k[i], 0, row, left + i + .5, 44);
        }
        if (!row) text_key(&w, line, "\xe2\x8c\xab", 0, TEXT_DELETE, row, left + n + 1, 88);
        k += n;
        if (*k) k++;
    }
    void *line = gtk_box_new(0, 18);
    gtk_widget_set_halign(line, 3);
    gtk_box_pack_start(body, line, 0, 0, 10);
    text_key(&w, line, "OK", 0, TEXT_OK, row, -1.5, 130);
    text_key(&w, line, "Cancel", 0, TEXT_CANCEL, row, 1.5, 130);
    void *css = gtk_css_provider_new();
    gtk_css_provider_load_from_data(css,
        "#text_window {background:#282a28;border:2px solid #101210;color:#faf6ea;} #heading {font-size:20px;font-weight:bold;padding:6px;}"
        "label {color:#faf6ea;} entry {background:#fcf8ea;color:#3e342a;caret-color:#3e342a;border:2px solid #101210;border-radius:18px;font-size:20px;padding:6px;box-shadow:none;}"
        "button {background-image:none;background:#fcf8ea;border:2px solid #101210;border-radius:14px;text-shadow:none;"
        "box-shadow:none;padding:3px;} button label {color:#3e342a;font-weight:bold;} button:hover {background:#f8e9b9;}"
        "button:disabled {background:#8c8a80;} #hot {background:#ffd426;}", -1, NULL);
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(), css, 701);
    g_object_unref(css);
    g_signal_connect_data(w.win, "destroy", text_close, &w, NULL, 0);
    g_signal_connect_data(w.win, "key-press-event", text_escape, &w, NULL, 0);
    g_signal_connect_data(w.entry, "changed", text_changed, &w, NULL, 0);
    text_hot(&w, 0);
    text_changed(w.entry, &w);
    gtk_widget_show_all(w.win);
    gtk_widget_grab_focus(w.entry);
    g_timeout_add(16, text_parent, &w);
    gtk_main();
    if (!w.accepted) return 1;
    return send_all(STDIN_FILENO, w.ask.text, sizeof w.ask.text) ? 0 : 2;
}
extern void hos_log(const char *, ...);
/* 1 with the text in ask->text, 0 cancelled, -1 no such window here (no GTK 3 or no display) */
static int text_ask_linux(TextAsk *ask) {
    int sock[2], status = 0, got = 0;
    pid_t pid, w;
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, sock)) return -1;
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions)) { close(sock[0]); close(sock[1]); return -1; }
    char *args[] = {(char *)"/proc/self/exe", (char *)"--wonder-text", NULL};
    int error = posix_spawn_file_actions_adddup2(&actions, sock[1], STDIN_FILENO);
    if (!error) error = posix_spawn(&pid, args[0], &actions, NULL, args, environ);
    posix_spawn_file_actions_destroy(&actions);
    close(sock[1]);
    if (error) { close(sock[0]); return -1; }
    int ready = send_all(sock[0], ask, sizeof *ask);
    WonderModalPad pad = {0};
    while ((w = waitpid(pid, &status, WNOHANG)) == 0 || (w < 0 && errno == EINTR)) {
        const unsigned press = wonder_modal_input(&pad, elapsed_ms());
        if (ready && press) ready = send(sock[0], &press, sizeof press, MSG_NOSIGNAL | MSG_DONTWAIT) == sizeof press || errno == EAGAIN;
        if (!ready) shutdown(sock[0], SHUT_WR);
        struct timespec delay = {0, 16000000};
        nanosleep(&delay, NULL);
    }
    if (w == pid && WIFEXITED(status) && !WEXITSTATUS(status))
        got = recv(sock[0], ask->text, sizeof ask->text, MSG_DONTWAIT) == sizeof ask->text;
    close(sock[0]);
    ask->text[sizeof ask->text - 1] = 0;
    for (int i = 0; i < 25 && wonder_modal_raw(); i++) { struct timespec delay = {0, 10000000}; nanosleep(&delay, NULL); }
    return got ? 1 : w == pid && WIFEXITED(status) && WEXITSTATUS(status) == 1 ? 0 : -1;
}
/* (host/nn_swkbd.c) ask for a text: keys is the grid's */
int hos_text_dialog(const char *title, const char *guide, const char *initial, const char *keys, unsigned minimum, unsigned maximum,
                    int masked, int numeric, char *out, size_t cap) {
    static atomic_flag busy = ATOMIC_FLAG_INIT;
    if (atomic_flag_test_and_set(&busy)) return 0;
    TextAsk ask = {.minimum = minimum, .maximum = maximum, .masked = masked, .numeric = numeric};
    snprintf(ask.title, sizeof ask.title, "%s", title ? title : "");
    snprintf(ask.guide, sizeof ask.guide, "%s", guide ? guide : "");
    snprintf(ask.text, sizeof ask.text, "%s", initial ? initial : "");
    snprintf(ask.keys, sizeof ask.keys, "%s", keys);
    const int r = text_ask_linux(&ask);
    if (r > 0) snprintf(out, cap, "%s", ask.text);
    if (r < 0) hos_log("text window: not available (it needs GTK 3 and a display)");
    explicit_bzero(&ask, sizeof ask);
    atomic_flag_clear(&busy);
    return r > 0;
}
