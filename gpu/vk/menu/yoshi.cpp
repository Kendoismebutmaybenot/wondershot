// The Character customisation tab's Yoshi colours (Wonder): a colour of the player's own for each of the four Yoshis, off by default. Cosmetic
// and local: only the textures this PC draws change (gpu/vk/yoshi_colour.h), so it works online too and nothing is sent. The
// two Toads' cap spots have the same rows (gpu/vk/outfit_colour.h), and the Custom skins' colours one set of them for the part chosen;
// theirs rest while playing online.
#include "menu_module.h"

#include "yoshi.h"

namespace mkwvk {

namespace {
constexpr int kYoshis = kColourPickers;
const char* const kSkinKeys[kSkinParts] = {"skin_colour_mario_hat", "skin_colour_mario_overalls", "skin_colour_luigi_hat", "skin_colour_luigi_overalls",
                                           "skin_colour_peach_dress", "skin_colour_peach_trim", "skin_colour_daisy_dress", "skin_colour_daisy_trim",
                                           "skin_colour_rosalina_dress", "skin_colour_rosalina_trim"};
const char* const kSaveKeys[kSkinPicker] = {"yoshi_colour_green", "yoshi_colour_red", "yoshi_colour_yellow", "yoshi_colour_blue",
                                          "toad_colour_blue", "toad_colour_yellow"};
const char* const kHeadings[kYoshis] = {"Green Yoshi colour", "Red Yoshi colour", "Yellow Yoshi colour",
                                        "Light blue Yoshi colour", "Blue Toad colour", "Yellow Toad colour", "Custom skin colours"};
const char* const kOnIds[kYoshis] = {"yoshi_green_on", "yoshi_red_on", "yoshi_yellow_on", "yoshi_blue_on", "toad_blue_on", "toad_yellow_on", "skin_custom_part"};
const char* const kIds[kYoshis][7] = {   // (the section, then its rows; the preset, shown first, last)
    {"yoshi_green", "yoshi_green_hex", "yoshi_green_hue", "yoshi_green_saturation", "yoshi_green_brightness", "yoshi_green_reset",
     "yoshi_green_preset"},
    {"yoshi_red", "yoshi_red_hex", "yoshi_red_hue", "yoshi_red_saturation", "yoshi_red_brightness", "yoshi_red_reset",
     "yoshi_red_preset"},
    {"yoshi_yellow", "yoshi_yellow_hex", "yoshi_yellow_hue", "yoshi_yellow_saturation", "yoshi_yellow_brightness",
     "yoshi_yellow_reset", "yoshi_yellow_preset"},
    {"yoshi_blue", "yoshi_blue_hex", "yoshi_blue_hue", "yoshi_blue_saturation", "yoshi_blue_brightness", "yoshi_blue_reset",
     "yoshi_blue_preset"},
    {"toad_blue", "toad_blue_hex", "toad_blue_hue", "toad_blue_saturation", "toad_blue_brightness", "toad_blue_reset", "toad_blue_preset"},
    {"toad_yellow", "toad_yellow_hex", "toad_yellow_hue", "toad_yellow_saturation", "toad_yellow_brightness", "toad_yellow_reset", "toad_yellow_preset"},
    {"skin_custom", "skin_custom_hex", "skin_custom_hue", "skin_custom_saturation", "skin_custom_brightness", "skin_custom_reset", "skin_custom_preset"}};
int sliders[kYoshis][3];   // hue 0..359, saturation and brightness 0..100
// the presets: Default (the game's colour), the colours below, and Custom (any other colour: shown, never stepped to)
constexpr uint32_t kPresets[] = {0xff78b4, 0x8a45c8, 0xf08018, 0x2848c8, 0x7c4620, 0x303038, 0xe4e4ec};
constexpr int kCustom = (int)(sizeof kPresets / sizeof kPresets[0]) + 1;
int preset[kYoshis];   // which of them the Yoshi's colour is: made from the colour, never saved
int enabled[kYoshis];  // whether the Yoshi has a colour of the player's own (the On/Off row): made from the colour, never saved
int kept[kYoshis] = {-1, -1, -1, -1, -1, -1, -1};   // the colour turned off last, given back when it is turned on again

/// The preset a Yoshi's colour is
int named(int v) {
    const int own = picker_colour(v);
    if (own < 0) return 0;
    for (int i = 0; i < kCustom - 1; i++)
        if (kPresets[i] == (uint32_t)own) return i + 1;
    return kCustom;
}
/// Left and Right: round the colours and Custom (Default is the On/Off row's Off)
int next_preset(int p, int dir) { return p <= 0 ? (dir > 0 ? 1 : kCustom) : (p - 1 + dir + kCustom) % kCustom + 1; }

/// The sliders as the colour shown: the player's, or the Yoshi's own
void follow(int v) {
    const int own = picker_colour(v);
    const uint32_t rgb = own >= 0 ? (uint32_t)own : picker_default(v);
    const yoshi_colour::Hsv c = yoshi_colour::to_hsv(rgb >> 16, rgb >> 8 & 255, rgb & 255);
    sliders[v][0] = (int)(c.h + 0.5f) % 360, sliders[v][1] = (int)(c.s * 100 + 0.5f), sliders[v][2] = (int)(c.v * 100 + 0.5f);
    preset[v] = named(v);
    enabled[v] = own >= 0;
}
/// The On/Off row: on, the colour turned off last (or the first ready-made one); off, the game's colour
template <int V> void switched(int on) {
    if (on) {
        yoshi_set(V, kept[V] >= 0 ? kept[V] : (int)kPresets[0]);
    } else {
        kept[V] = picker_colour(V);
        yoshi_set(V, -1);
    }
    menu_save_options();
}
template <int V> void picked(int p) {
    if (p < kCustom) {
        yoshi_set(V, p ? (int)kPresets[p - 1] : -1);
    } else {   // (Custom: the colour as it is, now the player's own, its sliders shown)
        const int own = picker_colour(V);
        yoshi_set(V, own >= 0 ? own : (int)picker_default(V));
        preset[V] = kCustom;
    }
}
/// A slider moved: the colour from all three
template <int V> void slid(int) {
    picker_store(V, (int)yoshi_colour::to_rgb({(float)sliders[V][0], sliders[V][1] / 100.0f, sliders[V][2] / 100.0f}));
    preset[V] = named(V);   // (not follow(): the sliders stay where the player put them)
}
template <int V> void reset() {
    yoshi_set(V, -1);
    menu_save_options();
}
std::string degrees(int v) { return std::to_string(v); }
std::string percent(int v) { return menu_text::percent(v); }

const char* toad_lock() { return menu_wonder_online() ? "Not available while playing online." : nullptr; }

/// Some skin is Custom: the picker is on one of those characters' parts
bool skin_custom_shown() {
    using namespace outfit_colour;
    if (skin(g_skin_part / 2) == kSkins[g_skin_part / 2]) return true;
    for (int who = 0; who < kSkinned; who++)
        if (skin(who) == kSkins[who]) return g_skin_part = who * 2, follow(kSkinPicker), true;
    return false;
}
/// Left and Right on the part: round the parts of the characters whose skin is Custom
int next_part(int p, int dir) {
    using namespace outfit_colour;
    for (int i = 0; i < kSkinParts; i++) {
        p = (p + (dir < 0 ? -1 : 1) + kSkinParts) % kSkinParts;
        if (skin(p / 2) == kSkins[p / 2]) break;
    }
    return p;
}
void part_chosen(int) { follow(kSkinPicker); }
void skin_rows(menu::PageBuilder& tab) {
    constexpr int V = kSkinPicker;
    follow(V);
    tab.heading(kIds[V][0], kHeadings[V])
        .row({.key = kOnIds[V], .label = "Part", .help = "Which part of a Custom skin the colour below is for.",
              .kind = menu::Kind::Choice, .value = &g_skin_part,
              .choices = {"Mario's hat and shirt", "Mario's overalls", "Luigi's hat and shirt", "Luigi's overalls", "Peach's dress", "Peach's trim",
                          "Daisy's dress", "Daisy's trim", "Rosalina's dress", "Rosalina's trim"},
              .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .step_fn = next_part, .on_change = part_chosen})
        .row({.key = kIds[V][6], .label = "Colour preset", .help = "Ready-made colours for this part. Left and right to try them.",
              .kind = menu::Kind::Choice, .value = &preset[V],
              .choices = {"Default", "Pink", "Purple", "Orange", "Dark blue", "Brown", "Black", "White", "Custom"},
              .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .step_fn = next_preset, .on_change = picked<V>})
        .row({.key = kIds[V][1], .label = "Hex colour",
              .help = "This part's colour as RRGGBB. Press confirm to type it; leave it empty for the game's own colour. Only you see it.",
              .kind = menu::Kind::Action, .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock})
        .row({.key = kIds[V][2], .label = "Hue", .help = "The shade of this part's colour.", .kind = menu::Kind::Slider,
              .value = &sliders[V][0], .lo = 0, .hi = 359, .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .text = degrees, .on_change = slid<V>})
        .row({.key = kIds[V][3], .label = "Saturation", .help = "How strong the colour is. 0 is grey.", .kind = menu::Kind::Slider,
              .value = &sliders[V][1], .lo = 0, .hi = 100, .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .text = percent, .on_change = slid<V>})
        .row({.key = kIds[V][4], .label = "Brightness", .help = "How light the colour is.", .kind = menu::Kind::Slider,
              .value = &sliders[V][2], .lo = 0, .hi = 100, .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .text = percent, .on_change = slid<V>})
        .row({.key = kIds[V][5], .label = "Reset to default", .help = "This part gets the game's own colour back.",
              .kind = menu::Kind::Action, .preset_exempt = true, .shown = skin_custom_shown, .locked = toad_lock, .on_activate = reset<V>});
}

template <int V> void rows(menu::PageBuilder& tab) {
    follow(V);
    constexpr bool toad = V >= yoshi_colour::kVariants;
    const auto locked = toad ? toad_lock : +[]() -> const char* { return nullptr; };
    // (the colour's rows, its sliders too, only while it is on)
    const auto on = [] { return enabled[V] != 0; };
    tab.heading(kIds[V][0], kHeadings[V])
        .row({.key = kOnIds[V], .label = kHeadings[V], .help = toad ? "A colour of your own for the circles on this Toad's cap. Off: the game's colour."
                           : "A body colour of your own for this Yoshi. Off: the game's colour.",
              .kind = menu::Kind::Toggle, .value = &enabled[V], .choices = {"Off", "On"}, .preset_exempt = true, .locked = locked,
              .on_change = switched<V>})
        .row({.key = kIds[V][6], .label = "Colour preset", .help = toad ? "Ready-made colours for the circles. Left and right to try them."
                           : "Ready-made body colours. Left and right to try them.",
              .kind = menu::Kind::Choice, .value = &preset[V],
              .choices = {"Default", "Pink", "Purple", "Orange", "Dark blue", "Brown", "Black", "White", "Custom"},
              .preset_exempt = true, .shown = on, .locked = locked, .step_fn = next_preset, .on_change = picked<V>})
        .row({.key = kIds[V][1],
              .label = "Hex colour",
              .help = toad ? "The circles' colour as RRGGBB. Press confirm to type it; leave it empty for the game's own colour. Only you see it."
                           : "The body colour as RRGGBB. Press confirm to type it; leave it empty for the game's own colour. Only the "
                             "colour changes, on this PC only.",
              .kind = menu::Kind::Action,
              .preset_exempt = true, .shown = on, .locked = locked})
        .row({.key = kIds[V][2], .label = "Hue", .help = toad ? "The shade of the circles' colour." : "The shade of the body colour.", .kind = menu::Kind::Slider,
              .value = &sliders[V][0], .lo = 0, .hi = 359, .preset_exempt = true, .shown = on, .locked = locked, .text = degrees, .on_change = slid<V>})
        .row({.key = kIds[V][3], .label = "Saturation", .help = "How strong the colour is. 0 is grey.", .kind = menu::Kind::Slider,
              .value = &sliders[V][1], .lo = 0, .hi = 100, .preset_exempt = true, .shown = on, .locked = locked, .text = percent, .on_change = slid<V>})
        .row({.key = kIds[V][4], .label = "Brightness", .help = "How light the colour is.", .kind = menu::Kind::Slider,
              .value = &sliders[V][2], .lo = 0, .hi = 100, .preset_exempt = true, .shown = on, .locked = locked, .text = percent, .on_change = slid<V>})
        .row({.key = kIds[V][5], .label = "Reset to default", .help = toad ? "This Toad gets the game's own colour back." : "This Yoshi gets the game's own colour back.",
              .kind = menu::Kind::Action, .preset_exempt = true, .shown = on, .locked = locked, .on_activate = reset<V>});
}
} // namespace

bool yoshi_transient(const int* value) {
    return (value >= &sliders[0][0] && value <= &sliders[kYoshis - 1][2]) || (value >= preset && value < preset + kYoshis) ||
           (value >= enabled && value < enabled + kYoshis) || value == &g_skin_part;
}
int yoshi_hex_row(const char* key) {
    for (int v = 0; key && v < kYoshis; v++)
        if (!strcmp(key, kIds[v][1])) return v;
    return -1;
}
void yoshi_set(int variant, int rgb) {
    picker_store(variant, rgb);
    follow(variant);
}
bool yoshi_parse(const char* text, int* rgb) {
    if (*text == '#') text++;
    int n = 0, v = 0;
    for (; text[n] && text[n] != '\r' && text[n] != '\n'; n++) {
        const char c = text[n];
        const int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0 || n >= 6) return false;
        v = v * 16 + d;
    }
    if (n != 6) return false;
    *rgb = v;
    return true;
}
bool yoshi_key(const char* key) {
    for (const char* k : kSaveKeys)
        if (!strcmp(key, k)) return true;
    for (const char* k : kSkinKeys)
        if (!strcmp(key, k)) return true;
    return false;
}
bool yoshi_load_line(const char* key, const char* value) {
    for (int p = 0; p < kSkinParts; p++) {
        if (strcmp(key, kSkinKeys[p])) continue;
        int rgb;
        outfit_colour::set_custom(p / 2, p % 2, yoshi_parse(value, &rgb) ? rgb : -1);
        if (p == g_skin_part) follow(kSkinPicker);
        return true;
    }
    for (int v = 0; v < kSkinPicker; v++) {
        if (strcmp(key, kSaveKeys[v])) continue;
        int rgb;
        yoshi_set(v, yoshi_parse(value, &rgb) ? rgb : -1);
        return true;
    }
    return false;
}
void yoshi_save(FILE* f) {
    for (int v = 0; v < kSkinPicker; v++)
        if (picker_colour(v) >= 0) fprintf(f, "%s=#%06X\n", kSaveKeys[v], picker_colour(v));
    for (int p = 0; p < kSkinParts; p++)
        if (const int rgb = outfit_colour::custom(p / 2, p % 2); rgb >= 0) fprintf(f, "%s=#%06X\n", kSkinKeys[p], rgb);
}
void skin_chosen(int who) {
    if (outfit_colour::skin(who) == outfit_colour::kSkins[who]) g_skin_part = who * 2, follow(kSkinPicker);
}

MENU_MODULE(yoshi) {
    menu::PageBuilder tab = menu::tab("character");
    skin_rows(tab);
    rows<0>(tab);
    rows<1>(tab);
    rows<2>(tab);
    rows<3>(tab);
    rows<4>(tab);
    rows<5>(tab);
}

} // namespace mkwvk
