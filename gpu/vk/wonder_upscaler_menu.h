// Persistent Wonder renderer IDs and the choices both settings menus can offer.
// ID 2 existed in early builds as a dedicated DLAA renderer. Never reuse or display it.
#pragma once
namespace mkwvk::wonder_menu {
inline constexpr int off = 0, dlss = 1, legacy_dlaa = 2, fsr3 = 3, fsr4 = 4, xess = 5, native_aa = 5;
template<class Available>
constexpr bool selectable(int id, Available available) {
    return id == off || ((id == dlss || id == fsr3 || id == fsr4 || id == xess) && available(id, -1));
}
template<class Pred>
constexpr int next(int from, int dir, int count, Pred allowed) {
    for (int n = 0, v = from; n < count; ++n) {
        v = (v + (dir < 0 ? -1 : 1) + count) % count;
        if (allowed(v)) return v;
    }
    return from;
}
template<class Available>
constexpr int quality_for(int renderer, int current, Available available) {
    if (renderer == off || !selectable(renderer, available) || available(renderer, current)) return current;
    // Prefer Quality on changing to a provider that does not implement the previous mode.
    return next(0, 1, native_aa + 1, [&](int q) { return available(renderer, q); });
}
} // namespace mkwvk::wonder_menu
