// (Wondershot) Online Campaign's lobby: the page Online Campaign opens, in the game's own Connection Status window (host/wonder_pc_menu.c, in the game's Options
// screen). The rooms are the game's executable's (host/wonder_coop_room.c); this file only shows and asks.
#include "../wonder_coop_room.h"
#include "coop_lines.h"
using WonderCoopCall = int (*)(int, void *, unsigned);
WonderCoopCall coop_call() {
#ifdef _WIN32
    static const auto fn = reinterpret_cast<WonderCoopCall>(GetProcAddress(GetModuleHandleW(nullptr), "wonder_coop_ui"));
#else
    static const auto fn = reinterpret_cast<WonderCoopCall>(dlsym(RTLD_DEFAULT, "wonder_coop_ui"));
#endif
    return fn;
}
const WonderCoopView& coop_view() {
    static WonderCoopView v{};
    if (auto fn = coop_call()) fn(COOP_UI_VIEW, &v, sizeof v);
    return v;
}
void coop_ask(int action, int number = 0) { if (auto fn = coop_call()) fn(action, &number, sizeof number); }
TextField coop_code_field{{}, 0, 0, COOP_CODE, [](char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); },
                          [](const TextField&) { return COOP_LETTERS; }};   // (the second: a controller's letters)
const char* coop_code_apply() {
    if (!coop_code_field.text[0]) return nullptr;
    for (char* c = coop_code_field.text; *c; c++)
        if (*c >= 'a' && *c <= 'z') *c -= 32;
    auto fn = coop_call();
    if (fn) fn(COOP_UI_JOIN, coop_code_field.text, (unsigned)strlen(coop_code_field.text) + 1);
    return nullptr;   // (it stays in its row: seen to be taken, and easily put right)
}
const char* coop_waiting() {   // (a public room has its code too, but nobody needs it)
    return coop_view().is_public ? "Waiting for players. Anyone can join from the room list." : "Waiting for players. Give them the room code.";
}
const char* coop_status() {
    static const char* const says[COOP_SAYS_N] = {
        nullptr, "The online service could not be reached. Try again shortly.", "No room was found.", "This room is full.",
        "That room uses another Wondershot version. Everyone needs the same one.", "This room is closed.",
        "Your save could not be read. Save in the game first.", "Turn on Online multiplayer in PC Settings first.",
        "The session ended: the host left.", "The session ended: the connection to the other players was lost.",
        "The session ended: the games went out of step.", "Not every player could start. Try again.",
        "A room code has 5 letters.", "No room has that code. Check it with the host."};
    const WonderCoopView& v = coop_view();
    if (v.choosing) return "How do you want to connect to other players?";
    if (v.says > 0 && v.says < COOP_SAYS_N) return says[v.says];
    switch (v.phase) {
    case COOP_BUSY: return "Connecting...";
    case COOP_STARTING: return "Starting. The game restarts for everyone...";
    case COOP_SESSION: return "Playing Online Campaign.";
    case COOP_LOBBY:
        if (!v.is_host) return "Waiting for the host to start.";
        for (int i = 1; i < COOP_SEATS; i++)
            if (v.player[i].here && !v.player[i].same_version) return "A player has another Wondershot version or other mods, and cannot take part.";
        return v.players < 2 ? coop_waiting() : "Ready to start.";
    default: return "Play the campaign together with one shared camera.";
    }
}
bool coop_choosing() { return coop_view().choosing != 0; }
bool coop_idle() { const int p = coop_view().phase; return !coop_choosing() && (p == COOP_IDLE || p == COOP_BUSY); }
bool coop_in_lobby() { const int p = coop_view().phase; return p == COOP_LOBBY || p == COOP_STARTING; }
bool coop_input_shown() { return coop_idle() || coop_view().phase == COOP_LOBBY; }
const char* coop_busy() { return coop_view().phase == COOP_BUSY || coop_view().phase == COOP_STARTING ? "Connecting..." : nullptr; }
template <int N> std::string coop_room_text(int) {
    const auto& r = coop_view().room[N];
    return std::string(r.name) + "  " + std::to_string(r.players) + "/" + std::to_string(r.seats);
}
template <int N> std::string coop_player_text(int) {
    const auto& p = coop_view().player[N];
    return p.here ? std::string(p.name) : std::string("-");
}
template <int N> void coop_room_row(menu::PageBuilder& page, const char* key) {
    menu::Setting r;
    r.key = key, r.label = "Room", r.kind = menu::Kind::Action, r.help = "Join this public room.";
    r.shown = [] { return !coop_choosing() && coop_view().phase == COOP_IDLE && N < coop_view().listed; };
    r.text = coop_room_text<N>, r.on_activate = [] { coop_ask(COOP_UI_JOIN_LISTED, N); };
    page.row(std::move(r));
}
template <int N> void coop_player_row(menu::PageBuilder& page, const char* key, const char* label) {
    menu::Setting r;
    r.key = key, r.label = label, r.kind = menu::Kind::Action, r.shown = coop_in_lobby, r.text = coop_player_text<N>;
    page.row(std::move(r));
}
bool coop_always() { return true; }
std::string coop_says() { return i18n::tr(coop_status()); }
std::string coop_input_about() {
    return i18n::tr(coop_view().waits ? "Best for most PCs, with a small delay at times."
                    : coop_view().delay ? "Adds no delay beyond the room's. If your PC slows down, try Standard."
                    : "No input delay. If your PC slows down, try Standard.");
}
std::string coop_delay_about() {
    return i18n::tr(coop_view().delay == COOP_DELAY_AUTO ? "Each PC adds only the delay the others need." : "Each step adds 17 ms for all, and shortens corrections.");
}
const char* coop_delay_locked() {   // (the room's setting is its host's)
    if (coop_busy()) return coop_busy();
    return coop_in_lobby() && !coop_view().is_host ? "Only the host can change this." : nullptr;
}
/// Headings (pcs_says): their text is their label, over as many rows as it needs
template <std::string (*Text)(), int N, bool (*Shown)()> void coop_heading(menu::PageBuilder& page, const char* key, const char* label) {
    menu::Setting r;
    r.key = key, r.label = label, r.kind = menu::Kind::Action;
    r.shown = [] { return Shown() && (!N || !coop_line(Text(), N).empty()); };
    r.text = [](int) { return coop_line(Text(), N); };
    page.row(std::move(r));
}
// (a row with nothing to do is one that only says something: pcs_kind)
MENU_MODULE(wonder_online_coop) {
    auto page = menu::tab("online");
    auto action = [&](const char* key, const char* label, const char* help, std::function<bool()> shown, std::function<void()> act) {
        menu::Setting r;
        r.key = key, r.label = label, r.help = help, r.kind = menu::Kind::Action;
        r.shown = std::move(shown), r.on_activate = std::move(act), r.locked = coop_busy;
        page.row(std::move(r));
    };
    coop_heading<coop_says, 0, coop_always>(page, "coop_says_1", "Online Campaign");
    coop_heading<coop_says, 1, coop_always>(page, "coop_says_2", "Online Campaign");
    coop_heading<coop_says, 2, coop_always>(page, "coop_says_3", "Online Campaign");
    action("coop_relay", "Private relay (best for public rooms)", "Your IP address stays hidden from other players.", coop_choosing,
           [] { coop_ask(COOP_UI_RELAY); });
    action("coop_direct", "Direct connection (best for private rooms)", "Less delay, but the other players in your room can learn your IP address.", coop_choosing,
           [] { coop_ask(COOP_UI_DIRECT); });
    action("coop_private", "Create a private room", "Friends join with the room's code. Everyone plays your campaign.", coop_idle,
           [] { coop_ask(COOP_UI_HOST, 0); });
    action("coop_public", "Create a public room", "Anyone can find and join this room. Everyone plays your campaign.", coop_idle,
           [] { coop_ask(COOP_UI_HOST, 1); });
    menu::Setting code;
    code.key = "coop_code", code.label = "Join with a code", code.kind = menu::Kind::Action, code.shown = coop_idle, code.locked = coop_busy;
    code.help = "Type the 5 letters the host sees.";
    page.row(std::move(code));
    action("coop_find", "Find public rooms", "Look for rooms anyone can join.", coop_idle, [] { coop_ask(COOP_UI_REFRESH); });
    coop_room_row<0>(page, "coop_room_1"), coop_room_row<1>(page, "coop_room_2"), coop_room_row<2>(page, "coop_room_3"), coop_room_row<3>(page, "coop_room_4");
    coop_room_row<4>(page, "coop_room_5"), coop_room_row<5>(page, "coop_room_6"), coop_room_row<6>(page, "coop_room_7"), coop_room_row<7>(page, "coop_room_8");
    menu::Setting shown;
    shown.key = "coop_shown_code", shown.label = "Room code", shown.kind = menu::Kind::Action, shown.shown = coop_in_lobby;
    shown.text = [](int) { return std::string(coop_view().code); };
    page.row(std::move(shown));
    coop_player_row<0>(page, "coop_player_1", "Player 1"), coop_player_row<1>(page, "coop_player_2", "Player 2");
    coop_player_row<2>(page, "coop_player_3", "Player 3"), coop_player_row<3>(page, "coop_player_4", "Player 4");
    menu::Setting start;
    start.key = "coop_start", start.label = "Start Online Campaign", start.kind = menu::Kind::Action;
    start.help = "The game restarts for everyone, from your last save. Guests' own saves are never changed.";
    start.shown = [] { return coop_in_lobby() && coop_view().is_host; };
    start.locked = []() -> const char* { return coop_busy() ? coop_busy() : coop_view().can_start ? nullptr : coop_waiting(); };
    start.on_activate = [] { coop_ask(COOP_UI_START); };
    page.row(std::move(start));
    action("coop_leave", "Leave the room", nullptr, coop_in_lobby, [] { coop_ask(COOP_UI_LEAVE); });
    menu::Setting connection;
    connection.key = "coop_connection", connection.label = "Connection", connection.kind = menu::Kind::Action, connection.shown = coop_idle, connection.locked = coop_busy;
    connection.text = [](int) { return std::string(i18n::tr(coop_view().direct ? "Direct preferred" : "Private relay")); };
    connection.on_activate = [] { coop_ask(COOP_UI_CONNECTION); };
    page.row(std::move(connection));
    coop_heading<coop_input_about, 0, coop_input_shown>(page, "coop_says_4", "Input response");   // (over the row below: these pages show no help)
    coop_heading<coop_input_about, 1, coop_input_shown>(page, "coop_says_5", "Input response");
    menu::Setting input;
    input.key = "coop_input", input.label = "Input response", input.kind = menu::Kind::Action;
    input.help = "Standard: best for most PCs, with a small delay at times. Rollback (experimental): less delay, but it can stutter and needs a fast PC. Each player can choose their own.";
    input.shown = coop_input_shown;
    input.text = [](int) { return std::string(i18n::tr(coop_view().waits ? "Standard" : "Rollback (experimental)")); };
    input.on_activate = [] { coop_ask(COOP_UI_INPUT); };
    page.row(std::move(input));
    coop_heading<coop_delay_about, 0, coop_input_shown>(page, "coop_says_6", "Input delay");
    coop_heading<coop_delay_about, 1, coop_input_shown>(page, "coop_says_7", "Input delay");
    menu::Setting delay;
    delay.key = "coop_delay", delay.label = "Input delay", delay.kind = menu::Kind::Action;
    delay.help = "Auto gives your controller only as much delay as the other PCs need to correct in time, and changes it as you play. A number is the same for all: each step adds 17 ms.";
    delay.shown = coop_input_shown, delay.locked = coop_delay_locked;
    delay.text = [](int) { return coop_view().delay == COOP_DELAY_AUTO ? std::string(i18n::tr("Auto")) : std::to_string(coop_view().delay); };
    delay.on_activate = [] { coop_ask(COOP_UI_DELAY); };
    page.row(std::move(delay));
}
