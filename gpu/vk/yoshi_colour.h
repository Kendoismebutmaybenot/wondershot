// (Wonder) Custom Yoshi colours: which texels of a Yoshi texture are the body's colour, and what they become. Plain
// arithmetic on decoded RGBA8 (sRGB bytes as stored), no Vulkan, so tests/test_wonder_yoshi_colour.py runs it as the game does.
// vk_texture.cpp finds the textures (yoshi_textures.h) and calls recolour() on their texels at upload; the game's files and
// memory are never changed.
//
// Only the body colour is taken, by hue (and for Red by saturation: the saddle and mouth are a purer red than the body). The
// belly, eyes, shoes, saddle and spikes have other hues. Yellow's one clash is the shoe soles, yellow on every Yoshi: a
// warmer yellow on the models and boards (by hue), a paler one on the standee art (standee_soles), and on the one rendered
// portrait, which shades both alike, two outlines (portrait_sole).
#pragma once
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <vector>

namespace yoshi_colour {

constexpr int kVariants = 4;   // Green, Red, Yellow, Light blue: the game's own order
enum Kind : uint8_t {
    Skin,       // a Yoshi model's colour texture: flat colours, with the nostrils
    Board,      // the board of a standee placed in a course: flat colours, other things drawn on it too
    Standee,    // the standee pictures of the menus, shop and inventory
    Portrait,   // the character select's rendered portrait
    Icon,       // icons without shoes: HUD heads, the egg-shaped markers, the unknown-standee silhouettes
    Glow,       // the shop's glowing silhouette: pale tints of the colour
    Emblem,     // the egg symbol on flags and character blocks: pure colours
    Face,       // a model's face texture: Skin, and the blush
    Plain,      // a standee picture with no soles in it (the Goomba and spiked ball poses)
};
/// Each variant's own body colour (the model texture's): what the menu shows as the default, and what shading is measured from
constexpr uint32_t kDefault[kVariants] = {0x32ad00, 0xd24934, 0xcdba05, 0x3499d0};

// ---- the player's colours: set by the menu (gpu/vk/menu/yoshi.cpp), read by the texture uploads. By Yoshi, not by player ----
constexpr uint32_t kSet = 0x1000000;   // (over 0xRRGGBB: a colour of the player's own; 0: the game's)
inline std::atomic<uint32_t> g_custom[kVariants];
inline std::atomic<uint32_t> g_serial{0};   // (counts the changes: a texture uploaded before one is uploaded again)
/// rgb 0xRRGGBB, or -1 for the game's own colour
inline void set_custom(int variant, int rgb) {
    if (variant < 0 || variant >= kVariants) return;
    const uint32_t v = rgb < 0 ? 0 : kSet | ((uint32_t)rgb & 0xffffff);
    if (g_custom[variant].exchange(v) != v) g_serial.fetch_add(1);
}
inline int custom(int variant) {
    const uint32_t v = g_custom[variant].load();
    return v ? (int)(v & 0xffffff) : -1;
}
/// While playing online: the colours of whoever plays each Yoshi (host/wonder_looks.c), in place of this PC's player's
inline std::atomic<bool> g_shared{false};
inline std::atomic<uint32_t> g_theirs[kVariants];
inline void set_theirs(int variant, int rgb) {
    const uint32_t v = rgb < 0 ? 0 : kSet | ((uint32_t)rgb & 0xffffff);
    if (g_theirs[variant].exchange(v) != v) g_serial.fetch_add(1);
}
inline void set_shared(bool on) { if (g_shared.exchange(on) != on) g_serial.fetch_add(1); }
/// The colour shown
inline int worn(int variant) {
    if (!g_shared.load()) return custom(variant);
    const uint32_t v = g_theirs[variant].load();
    return v ? (int)(v & 0xffffff) : -1;
}

struct Hsv { float h, s, v; };   // h in degrees [0, 360)
inline Hsv to_hsv(int r, int g, int b) {
    const int hi = std::max({r, g, b}), lo = std::min({r, g, b}), d = hi - lo;
    Hsv out{0, hi ? (float)d / hi : 0, hi / 255.0f};
    if (d) {
        float h = hi == r ? (float)(g - b) / d : hi == g ? 2 + (float)(b - r) / d : 4 + (float)(r - g) / d;
        out.h = h < 0 ? h * 60 + 360 : h * 60;
    }
    return out;
}
inline uint32_t to_rgb(Hsv c) {
    const float h = (c.h - 360 * (int)(c.h / 360)) / 60, f = h - (int)h;
    const float v = c.v * 255, p = v * (1 - c.s), q = v * (1 - c.s * f), t = v * (1 - c.s * (1 - f));
    float r, g, b;
    switch ((int)h) {
    case 0: r = v, g = t, b = p; break;
    case 1: r = q, g = v, b = p; break;
    case 2: r = p, g = v, b = t; break;
    case 3: r = p, g = q, b = v; break;
    case 4: r = t, g = p, b = v; break;
    default: r = v, g = p, b = q; break;
    }
    return (uint32_t)(r + 0.5f) << 16 | (uint32_t)(g + 0.5f) << 8 | (uint32_t)(b + 0.5f);
}

/// 0 below a, 1 above b, a line between
inline float ramp(float x, float a, float b) { return x <= a ? 0 : x >= b ? 1 : (x - a) / (b - a); }
/// 1 inside [lo, hi] degrees, fading out over `soft` on each side
inline float band(float h, float lo, float hi, float soft) { return ramp(h, lo - soft, lo) * (1 - ramp(h, hi, hi + soft)); }

/// How much of a texel is the variant's body colour, 0..1
inline float weight(int variant, Kind kind, Hsv c) {
    const bool skin = kind == Skin || kind == Face;
    // (greys, whites and the near-black outlines are no one's colour)
    float w = (kind == Glow ? ramp(c.s, 0.03f, 0.08f) : ramp(c.s, 0.18f, 0.36f)) * ramp(c.v, 0.16f, 0.30f);
    if (w <= 0) return 0;
    switch (variant) {
    case 0: return w * band(c.h, 68, 160, 8);
    case 1: {
        const float h = c.h >= 180 ? c.h - 360 : c.h;   // (red sits on the wheel's seam)
        float red = band(h, -12, 12, 4);
        if (kind == Portrait && c.v > 0.8f && c.s < 0.72f) red = band(h, -12, 19, 3);
        // (the saddle, mouth and tongue are saturated all the way; the emblems are pure colours themselves)
        if (kind != Emblem) red *= 1 - ramp(c.s, 0.89f, 0.95f);
        // (the Goomba some poses show is a dull brown, a little to the orange side of the body)
        if ((kind == Plain || kind == Board) && c.s < 0.6f && c.v < 0.45f) return 0;   // its dark brown boot
        if ((kind == Standee || kind == Plain || kind == Board) && c.s < 0.62f && c.v < 0.78f) red *= 1 - ramp(h, 7, 10);
        // (the nostrils on the model's skin: a dull brown shade of the body)
        if (skin && c.s < 0.62f && c.v < 0.56f) red = std::max(red, band(h, 0, 28, 4));
        return w * red;
    }
    case 2:
        // The shaded patches of Yellow's face are warmer than the body. There are no soles on the face texture.
        if (kind == Face && c.v < 0.65f && c.s > 0.45f) return w * band(c.h, 41, 68, 4);
        // (the model's soles are a warmer yellow, 48 degrees, than the body's 54)
        if (skin || kind == Board) return w * band(c.h, 52.6f, 68, 1.2f);
        return w * band(c.h, kind == Icon || kind == Glow || kind == Emblem ? 36.0f : 39.0f, 66, 4);
    default:
        // (the eyes' navy starts past 215; the model's skin has no eyes, and its nostrils are a bluer shade)
        return w * band(c.h, 180, skin ? 236.0f : 213.0f, 5);
    }
}

// The dark line round an eye is between the body and the white of the eye. Its blue or brown
// also occurs in the iris or on the spikes, so only extend the body colour across that border.
inline bool eye_line(const uint8_t* rgba, int w, int h, int i, int variant) {
    const int x = i % w, y = i / w;
    if (x < 7 || y < 7 || x + 7 >= w || y + 7 >= h) return false;
    bool body = false, white = false;
    for (int step : {1, -1, w, -w, w + 1, w - 1, 1 - w, -1 - w}) {
        for (int d = 1; d <= 7; d++) {
            const uint8_t* p = rgba + 4 * (i + d * step);
            switch (variant) {
            case 0: body |= p[1] > 140 && p[0] < 98 && p[2] < 64; break;
            case 1: body |= p[0] > 178 && p[1] < 108 && p[2] > 32 && p[2] < 99; break;
            // Yellow's shadow extends past the eye in the balloon and spiked ball poses.
            case 2:
                if (p[0] > 180 && p[1] > 162 && p[2] < 15) return true;
                if (p[0] >= 197 && p[0] <= 204 && p[1] >= 179 && p[1] <= 185 && p[2] >= 36 && p[2] <= 42) return true;
                break;
            case 3: body |= p[2] > 180 && p[1] > 130 && p[0] < 100; break;
            }
            white |= p[0] > 176 && p[1] > 176 && p[2] > 176;
            if (body && white) return true;
        }
    }
    return false;
}

// The light flecks in a blue iris touch its navy centre (black on a board).
inline bool near_pupil(const uint8_t* rgba, int w, int h, int i) {
    const int x = i % w, y = i / w;
    if (x < 2 || y < 2 || x + 2 >= w || y + 2 >= h) return false;
    int navy = 0;
    bool white = false;
    for (int dy = -2; dy <= 2; dy++)
        for (int dx = -2; dx <= 2; dx++) {
            const uint8_t* p = rgba + 4 * (i + dy * w + dx);
            white |= p[0] > 170 && p[1] > 170 && p[2] > 170;
            navy += p[0] < 45 && p[1] < 62 && p[2] < 100 && (p[2] > p[1] + 23 || p[2] < 17);
            if (navy >= 2 && white) return true;
        }
    return false;
}

/// Yellow's standee pictures: the soles, a paler yellow than the body, taken out of `mask`. Only patches of it (3 x 3 and
/// more) are soles: the soft line between body and white passes through the same colour
inline void standee_soles(const uint8_t* rgba, int w, int h, std::vector<uint8_t>& mask, bool board = false) {
    const int n = w * h;
    std::vector<uint8_t> pale(n), sole(n, 0);
    for (int i = 0; i < n; i++) {
        const uint8_t* p = rgba + 4 * i;
        const Hsv c = to_hsv(p[0], p[1], p[2]);
        pale[i] = p[3] > 128 && c.h >= 44 && c.h <= 56 && c.s >= 0.72f && c.s <= 0.885f && c.v >= (board ? 0.82f : 0.88f);
    }
    for (int y = 1; y + 1 < h; y++)
        for (int x = 1; x + 1 < w; x++) {
            bool all = true;
            for (int dy = -1; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++) all = all && pale[(y + dy) * w + x + dx];
            // A heel seen edge-on is only two texels wide. It runs right alongside the green shoe.
            const int i = y * w + x;
            if (!all && pale[i]) {
                for (int j : {i - 1, i + 1, i - w, i + w}) {
                    const uint8_t* p = rgba + 4 * j;
                    if (p[1] > 130 && p[1] > p[0] * 2 && p[1] > p[2] * 2) all = true;
                }
            }
            sole[i] = all;
        }
    // (out to the sole's edge and its soft rim: up to 3 texels, through anything that is not plainly the body)
    std::vector<int> grown;
    for (int pass = 0; pass < 3; pass++) {
        grown.clear();
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++) {
                const int i = y * w + x;
                if (sole[i] || (!mask[i] && !pale[i])) continue;
                const uint8_t* p = rgba + 4 * i;
                if (!pale[i] && to_hsv(p[0], p[1], p[2]).s > 0.9f) continue;
                if ((x && sole[i - 1]) || (x + 1 < w && sole[i + 1]) || (y && sole[i - w]) || (y + 1 < h && sole[i + w]))
                    grown.push_back(i);
            }
        for (int i : grown) sole[i] = 1;
    }
    for (int i = 0; i < n; i++)
        if (sole[i]) mask[i] = 0;
}

/// The character select portrait's two soles, in thousandths of the picture: x, y pairs round each (no shoe colour or body
/// inside but the soles' own yellow)
inline bool portrait_sole(float x, float y) {
    static constexpr float poly[2][16] = {
        {220, 690, 307, 685, 346, 780, 374, 833, 430, 853, 423, 900, 240, 900, 218, 757},
        {763, 697, 767, 757, 697, 873, 570, 880, 540, 833, 590, 833, 677, 840, 733, 767},
    };
    for (const auto& p : poly) {
        bool in = false;
        for (int i = 0, j = 7; i < 8; j = i++)
            if ((p[2 * i + 1] > y) != (p[2 * j + 1] > y) &&
                x < (p[2 * j] - p[2 * i]) * (y - p[2 * i + 1]) / (p[2 * j + 1] - p[2 * i + 1]) + p[2 * i])
                in = !in;
        if (in) return true;
    }
    return false;
}

/// The face's blush: a gradient from the body colour to the spikes' orange. A texel on that line keeps its place on it, the
/// body end moved to the new colour
inline bool blush(uint8_t* p, uint32_t own, uint32_t rgb) {
    const int a[3] = {(int)(own >> 16), (int)(own >> 8 & 255), (int)(own & 255)}, orange[3] = {245, 106, 0};
    float dot = 0, len = 0, off = 0;
    for (int k = 0; k < 3; k++) dot += (float)(p[k] - a[k]) * (orange[k] - a[k]), len += (float)(orange[k] - a[k]) * (orange[k] - a[k]);
    const float t = dot / len;
    if (t <= 0.04f || t >= 0.96f) return false;
    for (int k = 0; k < 3; k++) {
        const float d = p[k] - (a[k] + t * (orange[k] - a[k]));
        off += d * d;
    }
    if (off > 18 * 18) return false;
    for (int k = 0; k < 3; k++)
        p[k] = (uint8_t)std::clamp((int)(p[k] + (1 - t) * ((int)(rgb >> (16 - 8 * k) & 255) - a[k]) + 0.5f), 0, 255);
    return true;
}

/// One channel (saturation or value) moved so the variant's own level lands on the target's, 0 staying put: the texture's
/// shading stays in order. Towards a lower level it is a plain scale (the pictures are brighter and purer than the model's
/// skin the levels are measured from: their texels above it must darken too, or black comes out light). Towards a higher
/// one, what is above the own level keeps its place below 1
inline float remap(float x, float from, float to) {
    if (to <= from || x <= from || from > 0.99f) return std::min(1.0f, x * to / from);
    return to + (x - from) * (1 - to) / (1 - from);
}

/// The texels of a w x h RGBA8 image recoloured to `rgb` (0xRRGGBB). Alpha is untouched; so is every texel that is not the
/// variant's body colour
inline void recolour(uint8_t* rgba, int w, int h, int variant, Kind kind, uint32_t rgb) {
    if (variant < 0 || variant >= kVariants || w <= 0 || h <= 0) return;
    const int n = w * h;
    std::vector<uint8_t> mask(n);
    // The ball form's face, eyelids and body use a warmer yellow. None of them contain shoes.
    const bool yellow_ball = variant == 2 && (kind == Skin || kind == Face) &&
                             rgba[0] > 190 && rgba[0] < 215 && rgba[1] > 165 && rgba[2] > 25 && rgba[2] < 60;
    // The HUD head has white between its eyes. The bridge marker of the same size has none.
    const bool blue_hud = variant == 3 && kind == Icon && rgba[4 * ((h * 5 / 16) * w + w * 45 / 100)] > 230;
    // Both Jump forms have a turquoise detail in the top left and a red mouth in the centre.
    // These are shared by every colour and overlap Light blue's and Red's body hues.
    const uint8_t* centre = rgba + 4 * ((h / 2) * w + w / 2);
    const bool jump = kind == Skin && (variant == 1 || variant == 3) &&
                      rgba[0] < 50 && rgba[1] > 140 && rgba[2] > rgba[1] &&
                      centre[0] > 2 * centre[1] && centre[0] > 2 * centre[2];
    for (int i = 0; i < n; i++) {
        const uint8_t* p = rgba + 4 * i;
        const Hsv c = to_hsv(p[0], p[1], p[2]);
        if (blue_hud && c.h >= 200) continue;
        if (jump && variant == 3 && i / w < h / 2 && c.h < 193) continue;
        if (jump && variant == 1 && c.v < 0.6f && i / w < 3 * h / 4 && i % w > w / 3 && i % w < 2 * w / 3) continue;
        mask[i] = (uint8_t)(weight(variant, kind, c) * 255 + 0.5f);
        if (yellow_ball && c.h >= 41 && c.h <= 68 && c.s > 0.4f && c.v > 0.3f) mask[i] = 255;
        if (kind == Portrait) {
            const float x = (i % w + 0.5f) * 300 / w, y = (i / w + 0.5f) * 300 / h;
            // The shadow of the brow can be almost black. Keep the dark irises out of the mask.
            if (variant == 0 && x > 116 && x < 171 && y > 48 && y < 88 && c.h >= 70 && c.h <= 170 && c.s > 0.16f) mask[i] = 255;
            if (variant == 1 && x > 163 && x < 216 && y > 45 && y < 84 && (c.h < 28 || c.h > 345) && c.s > 0.15f) {
                if (!((x > 175 && x < 187 && y > 63 && y < 80) || (x > 193 && x < 205 && y > 60 && y < 73 && c.s < 0.42f))) mask[i] = 255;
                else mask[i] = 0;
            }
            if (variant == 2 && x > 121 && x < 173 && y > 38 && y < 87 && c.h > 30 && c.h < 70 && c.s > 0.15f) mask[i] = 255;
            if (variant == 3 && x > 122 && x < 173 && y > 55 && y < 94) {
                if ((x > 142 && x < 153 && y > 77) || (x > 160 && x < 169 && y > 74 && y < 84 && c.h >= 208)) mask[i] = 0;
                else if (c.h > 180 && c.h <= 250 && c.s > 0.15f) mask[i] = 255;
            }
        }
        if (kind == Standee || kind == Board || kind == Plain) {
            // The shell's cyan lower eyelids sit below the purple brim.
            if (variant == 3 && i / w > 4 * h / 5 && c.h < 200) mask[i] = 0;
            if (variant == 3 && c.h >= 200 && c.h <= 245 && c.s > 0.27f && (c.h > 213 || c.v < 0.72f)) {
                if (c.v < (kind == Board ? 0.38f : 0.6f) || near_pupil(rgba, w, h, i)) mask[i] = 0;
                else if (c.h > 213 && eye_line(rgba, w, h, i, variant)) mask[i] = 255;
            }
            const bool brow = (variant == 1 && c.h <= 33 && c.s > 0.22f && c.s < 0.78f && c.v > 0.24f && c.v < 0.78f) ||
                              (variant == 0 && c.h >= 75 && c.h <= 155 && c.s > 0.25f && c.v < 0.32f) ||
                              (variant == 2 && c.h >= 32 && c.h < 53 && c.s > 0.27f && c.v < (kind == Board ? 0.92f : 0.8f));
            if (brow && eye_line(rgba, w, h, i, variant)) mask[i] = 255;
        }
    }
    if (variant == 2 && (kind == Standee || kind == Board)) standee_soles(rgba, w, h, mask, kind == Board);
    if (variant == 2 && kind == Portrait)
        for (int i = 0; i < n; i++)
            if (portrait_sole((i % w + 0.5f) * 1000 / w, (i / w + 0.5f) * 1000 / h)) mask[i] = 0;
    const uint32_t own = kDefault[variant];
    const Hsv from = to_hsv(own >> 16, own >> 8 & 255, own & 255), to = to_hsv(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255);
    for (int i = 0; i < n; i++) {
        uint8_t* p = rgba + 4 * i;
        if (kind == Face && blush(p, own, rgb)) continue;
        // The pale shine on the nose otherwise keeps a hard dot of the old colour.
        // Fade towards white here, leaving the eyes and belly alone.
        bool shine = false, body_shine = false;
        if (kind == Portrait) {
            static constexpr int nose[kVariants][2] = {{177, 92}, {223, 93}, {196, 79}, {186, 106}};
            const float x = (i % w + 0.5f) * 300 / w, y = (i / w + 0.5f) * 300 / h;
            const float dx = x - nose[variant][0], dy = y - nose[variant][1];
            shine = dx * dx + dy * dy < 12 * 12;
            if (variant == 1) {
                // Warm highlights on Red's tail, thigh, arms and fingers, clear of the mouth and shoes.
                if ((x > 83 && x < 173 && y > 104 && y < 187) || (x > 185 && y > 166 && y < 208)) {
                    const Hsv c = to_hsv(p[0], p[1], p[2]);
                    body_shine = c.s > 0.045f && (c.h < 24 || c.h > 345);
                }
            }
            if (variant == 2 && y > 133 && y < 213 && x > 90) {
                const Hsv c = to_hsv(p[0], p[1], p[2]);
                body_shine = c.h > 40 && c.h < 68 && c.s > 0.045f;
            }
        }
        if (!mask[i] && !shine && !body_shine) continue;
        const Hsv c = to_hsv(p[0], p[1], p[2]);
        const uint32_t out = to_rgb({to.h, remap(c.s, from.s, to.s), remap(c.v, from.v, to.v)});
        int m = mask[i];
        if ((shine || body_shine) && c.v > 0.75f && c.s < 0.55f) {
            m = (int)(255 * (body_shine ? 0.55f + 0.45f * ramp(c.s, 0.04f, 0.55f) : ramp(c.s, 0.04f, 0.55f)) + 0.5f);
            p[0] = p[1] = p[2] = (uint8_t)(c.v * 255 + 0.5f);
        }
        for (int k = 0; k < 3; k++) p[k] = (uint8_t)((p[k] * (255 - m) + (int)(out >> (16 - 8 * k) & 255) * m + 127) / 255);
    }
}

} // namespace yoshi_colour
