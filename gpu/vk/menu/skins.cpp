// The Character customisation tab's skins (Wonder): ready-made outfits for Mario, Luigi, Peach, Daisy and Rosalina, or one of the
// player's own colours (Custom: its rows are yoshi.cpp's), off by default. Cosmetic:
// only the textures this PC draws change (gpu/vk/outfit_colour.h). They rest while playing online, the choice kept.
#include "menu_module.h"

#include "../outfit_colour.h"
#include "yoshi.h"

namespace mkwvk {

namespace {
const char* skin_lock() { return menu_wonder_online() ? "Not available while playing online." : nullptr; }
} // namespace

MENU_MODULE(skins) {
    using namespace outfit_colour;
    menu::tab("character")
        .heading("skins", "Character skins")
        .row({.key = "skin_mario",
              .label = "Mario skin",
              .help = "Changes the colours of Mario's outfit. Only you see it. With a power-up, the overalls, letter and shoes change.",
              .kind = menu::Kind::Choice, .value = &g_skin[Mario], .lo = 0, .hi = kSkins[Mario],
              .choices = {"Default", "White", "Blue", "Wario", "Black", "Green", "Custom"},
              .preset_exempt = true, .locked = skin_lock, .on_change = [](int) { skin_chosen(Mario); }})
        .row({.key = "skin_luigi",
              .label = "Luigi skin",
              .help = "Changes the colours of Luigi's outfit. Only you see it. With a power-up, the overalls, letter and shoes change.",
              .kind = menu::Kind::Choice, .value = &g_skin[Luigi], .lo = 0, .hi = kSkins[Luigi],
              .choices = {"Default", "Orange", "Pink", "Light blue", "White", "Waluigi", "Custom"},
              .preset_exempt = true, .locked = skin_lock, .on_change = [](int) { skin_chosen(Luigi); }})
        .row({.key = "skin_peach",
              .label = "Peach skin",
              .help = "Changes the colours of Peach's outfit. Only you see it. With a power-up, the sash and trim change.",
              .kind = menu::Kind::Choice, .value = &g_skin[Peach], .lo = 0, .hi = kSkins[Peach],
              .choices = {"Default", "Daisy", "Red", "Blue", "Green", "White", "Custom"},
              .preset_exempt = true, .locked = skin_lock, .on_change = [](int) { skin_chosen(Peach); }})
        .row({.key = "skin_daisy",
              .label = "Daisy skin",
              .help = "Changes the colours of Daisy's outfit. Only you see it. With a power-up, the sash and trim change.",
              .kind = menu::Kind::Choice, .value = &g_skin[Daisy], .lo = 0, .hi = kSkins[Daisy],
              .choices = {"Default", "Green", "Pink", "Blue", "Red", "Purple", "White", "Black", "Custom"},
              .preset_exempt = true, .locked = skin_lock, .on_change = [](int) { skin_chosen(Daisy); }})
        .row({.key = "skin_rosalina",
              .label = "Rosalina skin",
              .help = "Changes the colours of Rosalina's outfit. Only you see it. With a power-up, the sash and trim change.",
              .kind = menu::Kind::Choice, .value = &g_skin[Rosalina], .lo = 0, .hi = kSkins[Rosalina],
              .choices = {"Default", "Pink", "Yellow", "Green", "Red", "Purple", "Black", "White", "Custom"},
              .preset_exempt = true, .locked = skin_lock, .on_change = [](int) { skin_chosen(Rosalina); }})
        .row({.key = "skin_duplicates",
              .label = "Different colours for duplicates",
              .help = "Local players who share a character each get different colours. Off: they all look the same. Only you see it.",
              .kind = menu::Kind::Toggle, .value = &g_duplicates, .lo = 0, .hi = 1,
              .preset_exempt = true, .locked = skin_lock});
}

} // namespace mkwvk
