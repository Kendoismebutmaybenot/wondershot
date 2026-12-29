#include "../wonder_avatar_dialog.h"

using WonderOnlineCall = int (*)(int, void *, unsigned);
WonderOnlineCall online_call() {
#ifdef _WIN32
    return (WonderOnlineCall)GetProcAddress(GetModuleHandleW(nullptr), "wonder_online_ui");
#else
    return reinterpret_cast<WonderOnlineCall>(dlsym(RTLD_DEFAULT, "wonder_online_ui"));
#endif
}
// The name uses the existing online profile. The picture API is strictly local.
WonderOnlineCall picture_call() {
#ifdef _WIN32
    return reinterpret_cast<WonderOnlineCall>(GetProcAddress(GetModuleHandleW(nullptr), "wonder_profile_picture_ui"));
#else
    return reinterpret_cast<WonderOnlineCall>(dlsym(RTLD_DEFAULT, "wonder_profile_picture_ui"));
#endif
}
int online_enabled = 1, online_direct = 0;
int picture_state = -1;
bool picture_failed = false;
void refresh_picture() {
    const auto fn = picture_call();
    picture_state = fn ? fn(0, nullptr, 0) : -1;
}
void picture_action(int op) {
    const auto fn = picture_call();
    // Pass the active menu language to the host modal. Only translated UI strings, no filesystem data.
    WonderPictureLabels labels{
        i18n::tr("Choose profile picture"), i18n::tr("Preview picture"), i18n::tr("Locations"), i18n::tr("Parent folder"),
        i18n::tr("No pictures in this folder."), i18n::tr("More files in this folder."), i18n::tr("Open"), i18n::tr("Use picture"),
        i18n::tr("Back"), i18n::tr("Close"), i18n::tr("Only visible on this PC."), i18n::tr("Could not change the profile picture."),
        i18n::tr("Pictures"), i18n::tr("Downloads"), i18n::tr("Home"), i18n::tr("File system"), i18n::tr("Previous"), i18n::tr("Next"), i18n::tr("Adjust crop"),
        i18n::tr("Move: D-pad, stick, arrows or drag"), i18n::tr("Zoom: L/R, +/− or mouse wheel"), i18n::tr("Reset crop"),
        i18n::tr("Reset: X or Home")};
    picture_failed = !fn || fn(op, &labels, sizeof labels) < 0;   // cancel is not an error
    refresh_picture();
}
const char* picture_hint(int, int variant) {
    return variant < 0 && picture_failed ? "Could not change the profile picture." : nullptr;
}
const char* picture_custom_only() {
    return picture_state == 2 ? nullptr : (picture_state == 1 ? "Default" : "Unavailable");
}
/// The rows' values as they are now: Game Rooms and Online Campaign ask how to connect too (a row's shown())
bool online_as_it_is() {
    WonderOnlineView view{};
    if (auto fn = online_call(); fn && fn(WONDER_UI_GET, &view, sizeof view)) online_enabled = view.enabled, online_direct = !view.privacy;
    return true;
}
TextField online_name_field{{}, 0, 0, 32, nullptr, nullptr};
void online_profile_show() {
    refresh_picture();
    WonderOnlineView view{};
    if (auto fn = online_call(); fn && fn(WONDER_UI_GET, &view, sizeof view)) {
        online_enabled = view.enabled; online_direct = !view.privacy;
        text_set(online_name_field, view.name);
    }
}
const char *online_name_apply() {
    auto fn = online_call();
    const bool saved = host && host->version >= 60 && host->users
        ? host->users(5, 0, online_name_field.text, sizeof online_name_field.text) == 1
        : fn && fn(WONDER_UI_NAME, online_name_field.text, (unsigned)strlen(online_name_field.text) + 1);
    if (!saved)
        return "Enter a name with 1 to 32 printable characters. The profile must be writable.";
    return nullptr;
}
std::string online_status_text() {
    WonderOnlineView view{}; auto fn = online_call();
    if (!fn || !fn(WONDER_UI_GET, &view, sizeof view)) return "Online support is unavailable in this executable.";
    return view.status;
}
MENU_MODULE(wonder_online) {
    online_profile_show();
    auto page = menu::tab("online");
    menu::Setting enabled;
    enabled.key = "wonder_online_enabled"; enabled.label = "Online multiplayer";
    enabled.help = "Use the network button in the game's Main Menu to create or find online rooms. Leave the current room before changing connection settings.";
    enabled.kind = menu::Kind::Toggle; enabled.value = &online_enabled; enabled.lo = 0; enabled.hi = 1;
    enabled.on_change = [](int v) { if (auto fn = online_call()) fn(WONDER_UI_ENABLE, &v, sizeof v); };
    enabled.shown = online_as_it_is;
    page.row(std::move(enabled));
    menu::Setting name;
    auto profile = menu::tab("profile");
    name.key = "wonder_online_name"; name.label = "Display name";
    name.help = "Your name shown to other players. Enter edits; Enter saves and Escape cancels. Applies when you create or join the next room.";
    name.kind = menu::Kind::Action; profile.row(std::move(name));
    menu::Setting choose;
    choose.key = "wonder_picture_choose"; choose.label = "Choose profile picture";
    choose.help = "Only visible on this PC."; choose.hint = picture_hint;
    choose.kind = menu::Kind::Action; choose.text = [](int) { return picture_state == 2 ? "Custom" : picture_state == 1 ? "Default" : "Unavailable"; };
    choose.locked = []() -> const char* { return picture_state < 0 ? "Unavailable" : nullptr; };
    choose.on_activate = [] { picture_action(1); };
    profile.row(std::move(choose));
    menu::Setting preview;
    preview.key = "wonder_picture_preview"; preview.label = "Preview picture";
    preview.kind = menu::Kind::Action; preview.help = "Only visible on this PC."; preview.hint = picture_hint;
    preview.locked = picture_custom_only; preview.on_activate = [] { picture_action(3); };
    profile.row(std::move(preview));
    menu::Setting reset;
    reset.key = "wonder_picture_reset"; reset.label = "Reset picture";
    reset.kind = menu::Kind::Action; reset.help = "Only visible on this PC."; reset.hint = picture_hint;
    reset.locked = picture_custom_only; reset.on_activate = [] { picture_action(2); };
    profile.row(std::move(reset));
    menu::Setting playing;
    playing.key = "wonder_playing_as"; playing.label = "Playing as";
    playing.kind = menu::Kind::Action; playing.text = [](int) { return std::string(online_name_field.text); };
    page.row(std::move(playing));
    menu::Setting edit;
    edit.key = "wonder_edit_profile"; edit.label = "Edit profile";
    // Each presenter opens its own Profile page, preserving its navigation and controls.
    edit.kind = menu::Kind::Page; edit.opens = "profile";
    page.row(std::move(edit));
    menu::Setting connection;
    connection.key = "wonder_online_direct"; connection.label = "Connection";
    connection.help = "Private relay hides your IP address from other players. Direct preferred tries P2P for lower latency and falls back to TURN; every player in your room can learn your IP. The room list never shows it. Applies to the next room.";
    connection.kind = menu::Kind::Choice; connection.value = &online_direct; connection.lo = 0; connection.hi = 1;
    connection.choices = {"Private relay", "Direct preferred"};
    connection.on_change = [](int v) { int privacy = !v; if (auto fn = online_call()) fn(WONDER_UI_PRIVACY, &privacy, sizeof privacy); };
    connection.shown = online_as_it_is;
    page.row(std::move(connection));
    menu::Setting status;
    status.key = "wonder_online_status"; status.label = "Connection status";
    status.help = "Your random network identity is saved automatically and stays the same when you change your name. Existing save folders are preserved.";
    status.kind = menu::Kind::Action; status.text = [](int) { return online_status_text(); };
    // (the whole status under the help too: the value's cell is too narrow for it in any language)
    status.hint = [](int, int variant) -> const char * {
        static std::string said;
        if (variant >= 0) return nullptr;
        said = online_status_text();
        return said.c_str();
    };
    page.row(std::move(status));
}
