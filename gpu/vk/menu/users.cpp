// The Insert menu's local users (host/wonder_profiles.c): who plays, on the Gameplay tab above Restart and Quit. A switch or
// a new user takes effect through a restart, so nothing of one user's is read or written as another's. With one user only
// Add user shows. Renaming is the Online tab's name, deleting is the Builder's.
#include "menu_module.h"
#include "menu/users.h"

#ifndef MENU_LAYOUT_ONLY
#include "vk_internal.h"
#endif

namespace mkwvk {

int users_choice = 0;   // (the User row: the chosen user's place in the host's list)

#ifndef MENU_LAYOUT_ONLY
namespace {
// (the host's operations: host/wonder_profiles.h)
enum { kCount, kCurrent, kName, kSwitch, kCreate };
int user_count = 0, user_current = 0;
int ask(int op, int index = 0, char* name = nullptr, int cap = 0) {
    return host && host->version >= 60 && host->users ? host->users(op, index, name, cap) : -1;
}
std::string tx_user(int v) {
    char name[64] = "";
    ask(kName, v, name, sizeof name);
    return name;
}
bool several_users() { return user_count > 1; }
bool another_chosen() { return user_count > 1 && users_choice != user_current; }
bool can_add_user() { return user_count > 0 && user_count < 16; }
void play_as(int index) {
    if (ask(kSwitch, index) == 1) menu_restart_game();
}
void switch_user() { play_as(users_choice); }
void add_user() {
    const int made = ask(kCreate);
    if (made >= 0) play_as(made);
}
} // namespace

void refresh_users(bool keep) {
    const bool chosen = keep && user_count > 0 && users_choice != user_current;
    user_count = std::max(0, ask(kCount));
    user_current = std::max(0, ask(kCurrent));
    if (!chosen || users_choice >= user_count) users_choice = user_current;
    menu_row_top(&users_choice, std::max(0, user_count - 1));
}
#endif

MENU_MODULE(users) {
    menu::tab("gameplay")
        .row({.key = "user_choice",
              .label = "User",
              .help = "Choose who plays. Each user has their own saves, picture and online name.",
              .kind = menu::Kind::Choice,
              .value = &users_choice,
              .lo = 0, .hi = 15,
              .preset_exempt = true,
              .shown = MENU_HOOK(several_users),
              .text = MENU_HOOK(tx_user)}, menu::before("restart").order(910))
        .row({.key = "user_switch",
              .label = "Switch user",
              .help = "Starts the game again as this user. Save your progress first. Press Enter or A twice. Esc or B cancels.",
              .kind = menu::Kind::Action,
              .shown = MENU_HOOK(another_chosen),
              .on_activate = MENU_HOOK(switch_user),
              .confirm = true}, menu::before("restart").order(920))
        .row({.key = "user_add",
              .label = "Add user",
              .help = "Makes a user with new saves and starts the game again as them. Save your progress first. Press Enter or A twice. Esc or B cancels.",
              .kind = menu::Kind::Action,
              .shown = MENU_HOOK(can_add_user),
              .on_activate = MENU_HOOK(add_user),
              .confirm = true}, menu::before("restart").order(930));
}

} // namespace mkwvk
