// Exercise the production Insert menu module through its registered actions, using in-memory host responses.
#include "menu_model.h"
#include "../host/wonder_online/online_ui.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
namespace mkwvk { bool wonder_hdr_rows_hidden() { return false; } }
namespace menu = mkwvk::menu;
namespace i18n { const char* tr(const char* s) { return s; } }
struct TextField { char text[65]; int len, caret, max; bool (*allow)(char); const char* (*pad_chars)(const TextField&); };
void text_set(TextField& f, const char* name) { std::snprintf(f.text, sizeof f.text, "%s", name); }
std::string saved = "Options";
int state = 1, result = 1, get_count, changes, last_op;
int online_mock(int op, void* data, unsigned size) {
    if (op == WONDER_UI_GET && size == sizeof(WonderOnlineView)) {
        auto* v = static_cast<WonderOnlineView*>(data);
        std::snprintf(v->name, sizeof v->name, "%s", saved.c_str());
        v->enabled = v->privacy = 1;
        return 1;
    }
    if (op != WONDER_UI_NAME || size < 2 || size > 33) return 0;
    ++changes;
    saved = static_cast<char*>(data);
    return 1;
}
int pic_mock(int op, void* data, unsigned size) {
    if (op) assert(data && size); else assert(!data && !size);
    if (!op) { ++get_count; return state; }
    last_op = op;
    if (result == 1 && (op == 1 || op == 2)) state = op == 1 ? 2 : 1;
    return result;
}
using HostCall = int (*)(int, void*, unsigned);
HostCall resolve(const char* key) {
    if (!std::strcmp(key,"wonder_online_ui")) return online_mock;
    if (!std::strcmp(key,"wonder_profile_picture_ui")) return pic_mock;
    return nullptr;
}
#ifdef _WIN32
static void* GetModuleHandleW(const wchar_t*) { return nullptr; }
static HostCall GetProcAddress(void*, const char* key) { return resolve(key); }
#else
static constexpr void* RTLD_DEFAULT = nullptr;
static HostCall dlsym(void*, const char* key) { return resolve(key); }
#endif
struct UserHost { int version; int (*users)(int, int, char*, int); };
static UserHost* host = nullptr;
#include "../host/wonder_online/menu.inc"
MENU_MODULE(core) {
    menu::tab("online", "Online");
    menu::tab("profile", "Profile");
}
int main() {
    menu::build();
    assert(menu::diagnostics().empty());
    const auto profile = menu::layout("profile"), online = menu::layout("online");
    assert(profile.size() == 4);
    assert(!std::strcmp(profile[0].key,"wonder_online_name"));
    for (auto& row : online) assert(std::strcmp(row.key,"wonder_online_name") != 0);
    const auto* playing = menu::find("wonder_playing_as");
    const auto edit = menu::input_key("online", "wonder_edit_profile", menu::Input::Activate);
    assert(edit.taken && edit.open && !std::strcmp(edit.open, "profile"));
    const auto* choose = menu::find("wonder_picture_choose");
    const auto* preview = menu::find("wonder_picture_preview");
    const auto* reset = menu::find("wonder_picture_reset");
    assert(playing && choose && preview && reset && !playing->on_activate && !playing->value);
    assert(playing->text(0) == "Options");
    assert(choose->text(0) == "Default" && !choose->locked() && preview->locked() && reset->locked());
    assert(!menu::input_key("profile", preview->key, menu::Input::Activate).taken);
    const int reads = get_count;
    for (int i = 0; i < 20; ++i) { menu::snapshot("profile"); menu::snapshot("online"); }
    assert(get_count == reads);  // Drawing either menu does not reload the image.
    auto activate = [](const char* key) { return menu::input_key("profile", key, menu::Input::Activate).taken; };
    result = 0;
    assert(activate(choose->key) && last_op == 1 && choose->text(0) == "Default" && !choose->hint(0,-1));
    result = -1;
    assert(activate(choose->key) && choose->hint(0,-1) && preview->locked());
    result = 1;
    assert(activate(choose->key) && !choose->hint(0,-1) && choose->text(0) == "Custom" && !preview->locked() && !reset->locked());
    assert(activate(preview->key) && last_op == 3);
    assert(activate(reset->key) && last_op == 2 && choose->text(0) == "Default" && reset->locked());
    assert(!changes && saved == "Options");   // None of the picture actions changed the name.
    text_set(online_name_field,"Custom");
    assert(!online_name_apply() && saved == "Custom" && changes == 1 && playing->text(0) == saved);
    state = -1; refresh_picture();
    assert(choose->locked() && preview->locked() && reset->locked());
    std::puts("PASS: profile name, local picture, cancel/error/reset, cached state, and read-only online mirror");
}
