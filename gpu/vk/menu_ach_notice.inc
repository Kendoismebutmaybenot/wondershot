// (Wondershot) The notice of an achievement just unlocked, over the lower right of the game's picture: its icon and its title,
// in the game's own lettering and slant, four seconds, one at a time. What there is to show, and whether (the notifications'
// switch, a launcher that shows its own), is the executable's: host/wonder_achievements.h hos_ach_notice_next.
namespace ach_notice {
constexpr int64_t kLasts = 4000000000LL, kAsk = 250000000LL;   // (ns)
int shown = -1;
int64_t from = 0, ask_at = 0;
float game[4] = {};   // (where the game's picture is in the window: x, y, w, h; no width, all of it)
ImTextureData* icon[2] = {};   // (whole, and at half its size where the tile is small)

/// Whether there is one now, taking the next: only with nothing of ours over the picture
bool wanted(bool covered) {
    const int64_t now = prof_now();
    if (shown >= 0 && now - from < kLasts) return true;
    shown = -1;
    if (covered || now < ask_at) return false;
    ask_at = now + kAsk;
    auto fn = ach_call();
    const int next = fn ? fn(HOS_ACH_UI_NOTICE_NEXT, nullptr, 0) : -1;
    if (next < 0 || next >= HOS_ACH_COUNT) return false;
    shown = next, from = now;
    ui::native_font_for(i18n::game_language().c_str());
    return true;
}
/// The shown one's picture (after ui::begin): made on the first, written over by the next
ImTextureData* picture(bool small) {
    static int holds[2] = {-1, -1};
    ImTextureData*& t = icon[small];
    const int n = (int)(small ? ach_icon::kHalf : ach_icon::kSize);
    if (!t) t = ui::new_picture(n);
    if (holds[small] != shown) {
        holds[small] = shown;
        static uint8_t rgba[ach_icon::kSize * ach_icon::kSize * 4];
        ach_icon::decode(shown, rgba);
        if (small) ach_icon::half(rgba);
        memcpy(t->GetPixels(), rgba, (size_t)n * n * 4);
        if (t->Status != ImTextureStatus_WantCreate) {
            t->Updates.resize(0);
            t->UpdateRect = {0, 0, (unsigned short)n, (unsigned short)n};
            t->Updates.push_back(t->UpdateRect);
            t->SetStatus(ImTextureStatus_WantUpdates);
        }
    }
    return t;
}
struct At { float x, y, alpha; };
/// Where it is t ms in, off its place (in 1080 lines), and how opaque: in past its place and back, held, out
At at(float t) {
    const auto mix = [](float a, float b, float f) { return a + (b - a) * f; };
    const auto out3 = [](float f) { return 1 - (1 - f) * (1 - f) * (1 - f); };
    const auto out2 = [](float f) { return 1 - (1 - f) * (1 - f); };
    if (t < 190) { const float f = out3(t / 190); return {mix(96, -9, f), mix(12, -3, f), f}; }
    if (t < 300) { const float f = out2((t - 190) / 110); return {mix(-9, 0, f), mix(-3, 0, f), 1}; }
    if (t < 3720) return {0, 0, 1};
    if (t < 3800) return {mix(0, -5, out2((t - 3720) / 80)), 0, 1};
    const float f = std::min(1.0f, (t - 3800) / 200), g = f * f * f;
    return {mix(-5, 84, g), mix(0, 8, g), 1 - g};
}
/// The plate (w by h, in 1080 lines): the game's own menus' dark green with its tilted checks, seen through, in their
/// buttons' cut corners and light edge. x, y and s: where it is and how large a line is
void plate(ui::Ctx& c, float x, float y, float s, float w, float h, float alpha) {
    constexpr float kCut = 16, kTilt = -0.055f, kThrough = 0.78f;   // (kTilt: the checks' slope in the game's own menus)
    const auto tone = [&](int r, int g, int b, float a) { return ui::rgba(r, g, b, (int)(alpha * a * 255 + 0.5f)); };
    const auto corners = [&](float e, ImVec2* to) {   // (the outline e lines further out)
        const float k = kCut + e * 0.586f, l = -e, t = -e, r = w + e, b = h + e;
        const ImVec2 at[8] = {{l + k, t}, {r - k, t}, {r, t + k}, {r, b - k}, {r - k, b}, {l + k, b}, {l, b - k}, {l, t + k}};
        for (int i = 0; i < 8; i++) to[i] = {x + at[i].x * s, y + at[i].y * s};
    };
    ImVec2 edge[8], line[8];
    corners(0, edge);
    c.d->AddConvexPolyFilled(edge, 8, tone(53, 66, 53, kThrough));
    // A square of the pattern, kept inside the plate: thin white over the plate is the game's lighter green (64, 77, 64)
    const auto check = [&](float left, float top, float size) {
        ImVec2 in[16], out[16];
        int n = 4;
        const ImVec2 q[4] = {{left, top}, {left + size, top}, {left + size, top + size}, {left, top + size}};
        for (int i = 0; i < 4; i++) in[i] = {x + (q[i].x - q[i].y * kTilt) * s, y + (q[i].y + q[i].x * kTilt) * s};
        for (int e = 0; e < 8 && n; e++) {
            const ImVec2 a = edge[e], b = edge[(e + 1) % 8];
            const auto side = [&](ImVec2 p) { return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x); };
            int m = 0;
            for (int i = 0; i < n; i++) {
                const ImVec2 p = in[i], o = in[(i + 1) % n];
                const float f = side(p), g = side(o);
                if (f >= 0) out[m++] = p;
                if ((f >= 0) != (g >= 0)) out[m++] = {p.x + (o.x - p.x) * f / (f - g), p.y + (o.y - p.y) * f / (f - g)};
            }
            n = m;
            std::copy(out, out + n, in);
        }
        if (n > 2) c.d->AddConvexPolyFilled(in, n, tone(255, 255, 255, 0.06f));
    };
    // (checks of three sizes and a plain field, from the right edge, so that they stay put however wide the plate is)
    static constexpr struct { float right, top, size; int across, down; } kChecks[] = {
        {150, 40, 190, 1, 1}, {268, 46, 39, 3, 3}, {404, -6, 20, 6, 4}, {470, 92, 39, 3, 2}, {590, 20, 10, 8, 8}, {700, 30, 39, 3, 3}};
    for (const auto& k : kChecks)
        for (int j = 0; j < k.down; j++)
            for (int i = j & 1; i < k.across; i += 2)
                check(w - k.right + (float)i * k.size, k.top - w * kTilt * 0.5f + (float)j * k.size, k.size);
    corners(6.5f, line);
    c.d->AddPolyline(line, 8, tone(28, 34, 28, 1), 4 * s, ImDrawFlags_Closed);
    corners(2.5f, line);
    c.d->AddPolyline(line, 8, tone(255, 252, 241, 1), 5 * s, ImDrawFlags_Closed);
}
void draw(ui::Ctx& c) {
    if (shown < 0) return;
    const At a = at((float)((double)(prof_now() - from) / 1e6));
    const float gx = game[2] > 0 ? game[0] : 0, gy = game[2] > 0 ? game[1] : 0;
    const float gw = game[2] > 0 ? game[2] : c.w, gh = game[2] > 0 ? game[3] : c.h;
    const float s = std::min(gw / 1920, gh / 1080) * 0.85f;   // (every size below at this much of its own)
    ImFont* font = ui::native_font();
    if (!font || s <= 0) return;
    const char* texts[2] = {i18n::tr_game("Achievement Unlocked"), i18n::tr_game(kAch[shown].title)};
    std::string lines[3];
    lines[0] = thai::has(texts[0]) ? thai::shape(texts[0]) : texts[0];
    lines[1] = thai::has(texts[1]) ? thai::shape(texts[1]) : texts[1];
    const auto width = [&](const std::string& t, float px) { return font->CalcTextSizeA(px * s, FLT_MAX, 0, t.c_str(), t.c_str() + t.size()).x / s; };
    // (the plate grows to the left first, then the letters shrink, then the title takes two lines)
    float px[2] = {26, 35}, room = 250;
    for (int i = 0; i < 2; i++) room = std::max(room, std::min(566.0f, width(lines[i], px[i])));
    if (const float w = width(lines[0], 26); w > room) px[0] = std::max(21.0f, 26 * room / w);
    if (const float w = width(lines[1], 35); w > room) px[1] = std::max(27.0f, 35 * room / w);
    int count = 2;
    if (width(lines[1], px[1]) > room) {
        const char *t = lines[1].c_str(), *end = t + lines[1].size();
        const char* cut = ui::line_cut(font, px[1] * s, t, end, room * s);
        if (cut > t && cut < end) {
            const char* rest = cut;
            while (rest < end && *rest == ' ') rest++;
            lines[2].assign(rest, end), lines[1].assign(t, cut);
            count = 3;
        }
    }
    const float w = room + 166, h = 132;
    const float x = gx + gw + (a.x - 80 - w) * s, y = gy + gh + (a.y - 78 - h) * s;
    const auto tone = [&](int r, int g, int b) { return ui::rgba(r, g, b, (int)(a.alpha * 255 + 0.5f)); };
    plate(c, x, y, s, w, h, a.alpha);
    c.d->AddImage(picture(100 * s <= 110)->GetTexRef(), ImVec2(x + 16 * s, y + 16 * s), ImVec2(x + 116 * s, y + 116 * s), ImVec2(0, 0),
                  ImVec2(1, 1), tone(255, 255, 255));
    const float step[3] = {px[0] * 34 / 26, count == 3 ? 30.0f : px[1] * 43 / 35, 30};
    float all = 0, top = y;
    for (int i = 0; i < count; i++) all += step[i];
    top += (h - all) / 2 * s;
    for (int i = 0; i < count; i++) {
        const float size = px[i ? 1 : 0] * s, line = step[i] * s;
        const ImVec2 where(x + 132 * s, top + (line - size) / 2);
        const int first = c.d->VtxBuffer.Size;
        c.d->AddText(font, size, where, i ? tone(255, 252, 241) : tone(255, 211, 0), lines[i].c_str(), lines[i].c_str() + lines[i].size());
        for (int v = first; v < c.d->VtxBuffer.Size; v++)   // (the slant of the game's own buttons)
            c.d->VtxBuffer[v].pos.x += (where.y + size * 0.8f - c.d->VtxBuffer[v].pos.y) * 0.16f;
        top += line;
    }
}
}   // namespace ach_notice
/// Where the game's picture is in the window (vk_replay.cpp, before menu_record: black bars beside it, or none)
void menu_game_rect(float x, float y, float w, float h) {
    ach_notice::game[0] = x, ach_notice::game[1] = y, ach_notice::game[2] = w, ach_notice::game[3] = h;
}
