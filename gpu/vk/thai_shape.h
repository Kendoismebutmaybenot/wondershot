// Thai text for a text drawer that puts one glyph after another (Dear ImGui's, and the game's with the button icons' font):
// each vowel and tone mark's code changed to the one that is drawn at the right place over or under its consonant. A text
// engine does this from the font's tables; here it is the private codes Thai fonts have long used for it (U+F700 on), which
// scripts/make_thai_font.py makes the glyphs of. A text that is shaped already, or has no Thai letter, stays as it is.
// No Vulkan or ImGui here: tests/test_thai_text.py runs it.
#pragma once

#include <array>
#include <cstddef>
#include <string>
#include <string_view>

namespace mkwvk::thai {

/// The character at s[at] (UTF-8), at moved past it; a broken byte is itself
inline unsigned next(std::string_view s, size_t& at) {
    const unsigned char c = (unsigned char)s[at++];
    const int more = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : 0;
    unsigned u = more == 3 ? c & 7 : more == 2 ? c & 15 : more == 1 ? c & 31 : c;
    for (int k = 0; k < more && at < s.size() && ((unsigned char)s[at] & 0xC0) == 0x80; k++) u = u << 6 | ((unsigned char)s[at++] & 63);
    return u;
}
inline void put(std::string& out, unsigned u) {
    if (u < 0x80) out += (char)u;
    else if (u < 0x800) out += (char)(0xC0 | u >> 6), out += (char)(0x80 | (u & 63));
    else if (u < 0x10000) out += (char)(0xE0 | u >> 12), out += (char)(0x80 | (u >> 6 & 63)), out += (char)(0x80 | (u & 63));
    else out += (char)(0xF0 | u >> 18), out += (char)(0x80 | (u >> 12 & 63)), out += (char)(0x80 | (u >> 6 & 63)), out += (char)(0x80 | (u & 63));
}
constexpr unsigned kBreak = 0x200B;   // (a zero width space: Thai has no spaces between words, the tables mark where a line may break)

inline bool upper(unsigned c) { return c == 0xE31 || (c >= 0xE34 && c <= 0xE37) || c == 0xE47 || c == 0xE4D; }
inline bool below(unsigned c) { return c >= 0xE38 && c <= 0xE3A; }
inline bool tone(unsigned c) { return c >= 0xE48 && c <= 0xE4C; }
/// A mark that is drawn on the letter before it, shaped or not: never parted from it, by a cut or a line's end
inline bool mark(unsigned c) {
    return upper(c) || below(c) || tone(c) || (c >= 0xF701 && c <= 0xF70E) || (c >= 0xF710 && c <= 0xF71A);
}
/// Whether a text has a Thai letter (U+0E00 to U+0E7F: E0 B8 or E0 B9)
inline bool has(std::string_view s) {
    for (size_t i = 0; i + 1 < s.size(); i++)
        if ((unsigned char)s[i] == 0xE0 && ((unsigned char)s[i + 1] == 0xB8 || (unsigned char)s[i + 1] == 0xB9)) return true;
    return false;
}
/// The end of the letter at s[at] with the marks on it
inline size_t letter_end(std::string_view s, size_t at) {
    if (at >= s.size()) return s.size();
    next(s, at);
    for (size_t to = at; at < s.size() && mark(next(s, to)); at = to) {}
    return at;
}

inline std::string shape(std::string_view s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (size_t at = 0; at < s.size();) {
        unsigned base = next(s, at);
        if (base < 0xE01 || base > 0xE2E) {   // (not a consonant: as it is)
            put(out, base);
            continue;
        }
        // (its marks: an upper or a lower vowel, then a tone mark; sara am is a ring over it and a sara aa after)
        unsigned over = 0, under = 0, sign = 0;
        bool am = false;
        for (size_t to = at; at < s.size(); at = to) {
            const unsigned c = next(s, to);
            if (upper(c) && !over) over = c;
            else if (below(c) && !under) under = c;
            else if (tone(c) && !sign) sign = c;
            else if (c == 0xE33 && !over) {
                over = 0xE4D, am = true, at = to;
                break;
            } else break;
        }
        const bool tall = base == 0xE1B || base == 0xE1D || base == 0xE1F, tailed = base == 0xE0E || base == 0xE0F;
        if (under) base = base == 0xE10 ? 0xF700 : base == 0xE0D ? 0xF70F : base == 0xE0E ? 0xF71C : base == 0xE0F ? 0xF71D : base;
        if ((over || sign) && base == 0xE2C) base = 0xF71B;
        put(out, base);
        if (under) put(out, tailed ? 0xF718 + (under - 0xE38) : under);
        if (over) {
            const unsigned left = over == 0xE31 ? 0xF710 : over == 0xE47 ? 0xF712 : over == 0xE4D ? 0xF711 : 0xF701 + (over - 0xE34);
            put(out, tall ? left : over);
        }
        if (sign) put(out, (over ? (tall ? 0xF713 : 0xE48) : tall ? 0xF705 : 0xF70A) + (sign - 0xE48));
        if (am) put(out, 0xE32);
    }
    return out;
}

/// A text with line breaks for a box that is columns letters wide, at a space or a marked break (the game's own boxes break Thai
/// anywhere, in the middle of a word too). A text with no Thai stays as it is
inline std::string lines(std::string_view s, int columns) {
    if (!has(s)) return std::string(s);
    std::string out;
    size_t gap = std::string::npos;   // (the line's last break in out, and whether it is a space)
    bool space = false;
    int wide = 0, since = 0;
    for (size_t at = 0; at < s.size();) {
        const size_t from = at;
        const unsigned c = next(s, at);
        if (c == '\n') wide = since = 0, gap = std::string::npos;
        if (c == ' ' || c == kBreak) gap = out.size(), space = c == ' ', since = 0;
        else if (c != '\n' && !mark(c)) {
            if (wide + 1 > columns && gap != std::string::npos) {
                out.replace(gap, space ? 1 : 3, "\n");   // (kBreak is three bytes)
                wide = since, gap = std::string::npos;
            }
            since++;
        }
        if (c != '\n' && c != kBreak && !mark(c)) wide++;
        out.append(s.substr(from, at - from));
    }
    return out;
}
/// For the game's own text boxes (PC Settings in the game's menus): the marked breaks left out. own: the game draws Thai with its
/// own font, which shapes it; else the letters shaped here, on the codes nx2/wonder_prompt_font.py THAI puts them at in the button
/// icons' font, the one font the game has in every language
inline std::string for_game(std::string_view s, bool own) {
    const std::string shaped = own || !has(s) ? std::string(s) : shape(s);
    std::string out;
    out.reserve(shaped.size());
    for (size_t at = 0; at < shaped.size();) {
        const unsigned c = next(shaped, at);
        if (c == kBreak) continue;
        unsigned to = c;
        if (!own)
            for (const auto& run : {std::array<unsigned, 3>{0x0E01, 0x0E39, 0xE103}, {0x0E40, 0x0E48, 0xE13C}, {0x0E49, 0x0E4D, 0xE147},
                                    {0xF700, 0xF713, 0xE14C}, {0xF714, 0xF71D, 0xE0C3}})
                if (c >= run[0] && c <= run[1]) to = run[2] + (c - run[0]);
        put(out, to);
    }
    return out;
}

}  // namespace mkwvk::thai
