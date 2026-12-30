// (Wondershot) The achievements' pages of the game's own Options screen (host/wonder_pc_menu.c, opened by the pause menus'
// Achievements button): their list with what each has of it, and a page for each of their categories. What is unlocked is the
// executable's (host/wonder_achievements.h); the texts are in the language the game runs in, as the menus around them.
#include "../../host/wonder_achievements.h"
using AchCall = int (*)(int, void *, unsigned);
AchCall ach_call() {
#ifdef _WIN32
    static const auto fn = reinterpret_cast<AchCall>(GetProcAddress(GetModuleHandleW(nullptr), "wonder_ach_ui"));
#else
    static const auto fn = reinterpret_cast<AchCall>(dlsym(RTLD_DEFAULT, "wonder_ach_ui"));
#endif
    return fn;
}
struct AchText {
    const char *event, *title, *text;
    int category, points;
    bool secret;
};
constexpr AchText kAch[] = {
#define ACH(id, event, title, description, category, points, type, bonus, secret, target, icon) \
    {event, title, description, ACH_##category, points, secret != 0},
#include "../../host/wonder_achievement_list.h"
};
constexpr const char* kAchCategories[] = {
#define ACH_CAT(id, title, icon) title,
#include "../../host/wonder_achievement_list.h"
};
static_assert(std::size(kAch) == HOS_ACH_COUNT && ach_icon::kCategory == HOS_ACH_COUNT, "a picture for each achievement");
static_assert(ach_icon::kCount <= MKWVK_ACH_TEXTURES, "a texture id for each picture");
static_assert(MKWVK_ACH_TEXTURE + ach_icon::kButton == MKWVK_ACH_BUTTON_TEXTURE, "the host's id of the button's picture");
HosAchItem ach_item(int index) {
    HosAchItem it{};
    it.index = index;
    if (auto fn = ach_call()) fn(HOS_ACH_UI_ITEM, &it, sizeof it);
    return it;
}
bool ach_page(int page) { return page >= MKWVK_PCM_ACH && page <= MKWVK_PCM_ACH + HOS_ACH_CATEGORIES; }
/// The achievements of a category, in the list's order
const std::vector<int>& ach_of(int category) {
    static std::vector<int> of[HOS_ACH_CATEGORIES];
    if (of[0].empty())
        for (int i = 0; i < HOS_ACH_COUNT; i++) of[kAch[i].category].push_back(i);
    return of[category];
}
/// How many rows a page has: always the same, whatever is unlocked (in an online session every PC shows the same page)
int ach_rows(int page) {
    return page == MKWVK_PCM_ACH ? HOS_ACH_CATEGORIES + 2 : (int)ach_of(page - MKWVK_PCM_ACH - 1).size();
}
std::string ach_format(const char* text, ...) {
    char out[256];
    va_list args;
    va_start(args, text);
    vsnprintf(out, sizeof out, text, args);
    va_end(args);
    return out;
}
/// One line: 0 past the last. page MKWVK_PCM_ACH: the whole list's state, the categories, the notice's switch
int ach_line(int page, int index, MkwVkPcItem* out) {
    *out = MkwVkPcItem{};
    if (index < 0 || index >= ach_rows(page)) return 0;
    out->flags = MKWVK_PCM_ACHIEVEMENT;
    int picture;
    if (page == MKWVK_PCM_ACH && index == 0) {
        HosAchTotals t{};
        if (auto fn = ach_call()) fn(HOS_ACH_UI_TOTALS, &t, sizeof t);
        out->kind = MKWVK_PCM_HEADING;   // (the cursor passes over it)
        picture = ach_icon::kSummary;
        pcs_copy(out->label, sizeof out->label, ach_format(i18n::tr_game("%d%% complete"), t.percent));
        pcs_copy(out->note, sizeof out->note, ach_format(i18n::tr_game("%d of %d points"), t.points, t.points_all));
        pcs_copy(out->value, sizeof out->value, ach_format("%d / %d", t.unlocked, t.count));
    } else if (page == MKWVK_PCM_ACH && index <= HOS_ACH_CATEGORIES) {
        const int category = index - 1;
        const std::vector<int>& of = ach_of(category);
        int done = 0;
        for (int i : of) done += ach_item(i).how != HOS_ACH_LOCKED;
        out->kind = MKWVK_PCM_PAGE;
        picture = ach_icon::kCategory + category;
        if (done == (int)of.size()) out->flags |= MKWVK_PCM_DONE;
        pcs_copy(out->key, sizeof out->key, ach_format("ach_category_%d", category));
        pcs_copy(out->label, sizeof out->label, i18n::tr_game(kAchCategories[category]));
        pcs_copy(out->value, sizeof out->value, ach_format("%d / %d", done, (int)of.size()));
    } else if (page == MKWVK_PCM_ACH) {
        int on = -1;
        if (auto fn = ach_call()) fn(HOS_ACH_UI_NOTICES, &on, sizeof on);
        out->kind = MKWVK_PCM_TOGGLE;
        if (menu_coop_session()) out->flags |= MKWVK_PCM_GREY;   // (a press is every PC's there, the switch this player's)
        picture = ach_icon::kNotify;
        pcs_copy(out->key, sizeof out->key, "ach_notices");
        pcs_copy(out->label, sizeof out->label, i18n::tr_game("Unlock notifications"));
        pcs_copy(out->value, sizeof out->value, i18n::tr_game(on > 0 ? "On" : "Off"));
    } else {
        const int i = ach_of(page - MKWVK_PCM_ACH - 1)[(size_t)index];
        const AchText& a = kAch[i];
        const HosAchItem it = ach_item(i);
        const bool done = it.how != HOS_ACH_LOCKED, hidden = a.secret && !done;
        out->kind = MKWVK_PCM_LINE;
        picture = done ? i : (a.secret ? ach_icon::kSecret : ach_icon::kLocked) + ach_icon::tier_index(a.points);
        if (done) out->flags |= MKWVK_PCM_DONE;
        pcs_copy(out->key, sizeof out->key, a.event);
        pcs_copy(out->label, sizeof out->label, i18n::tr_game(hidden ? "Secret achievement" : a.title));
        pcs_copy(out->note, sizeof out->note, i18n::tr_game(hidden ? "Unlock it to find out what it is." : a.text));
        pcs_copy(out->value, sizeof out->value, done ? i18n::tr_game("Unlocked") : hidden || it.want <= 1 ? i18n::tr_game("Locked")
                                                                                 : ach_format("%u / %u", it.have, it.want));
    }
    out->raw = MKWVK_ACH_TEXTURE + picture;
    return 1;
}
int ach_input(int page, int index, int input, int* open) {
    if (page != MKWVK_PCM_ACH) return input == MKWVK_PCM_ACTIVATE ? MKWVK_PCM_DID_REFUSE : 0;
    if (index >= 1 && index <= HOS_ACH_CATEGORIES)
        return input == MKWVK_PCM_ACTIVATE ? *open = MKWVK_PCM_ACH + index, MKWVK_PCM_DID_OPEN : 0;
    if (index != HOS_ACH_CATEGORIES + 1 || input == MKWVK_PCM_RESET) return 0;
    if (menu_coop_session()) return MKWVK_PCM_DID_REFUSE;
    auto fn = ach_call();
    int on = -1;
    if (!fn) return MKWVK_PCM_DID_REFUSE;
    fn(HOS_ACH_UI_NOTICES, &on, sizeof on);
    on = on <= 0;
    fn(HOS_ACH_UI_NOTICES, &on, sizeof on);
    return MKWVK_PCM_DID_CHANGE;
}
const char* ach_title(int page) {
    return pcs_native_text(i18n::tr_game(page == MKWVK_PCM_ACH ? "Achievements" : kAchCategories[page - MKWVK_PCM_ACH - 1]));
}
