// Wonder's gameplay camera is orthographic. FSR's depth reconstruction assumes perspective.
// Adapt the depth *given to FSR*, never the gameplay projection, motion reprojection, or DLSS input.
#pragma once
#include "fsr3_math.h"
#include "wonder_camera.h"

namespace mkwvk::wonder_fsr {
struct Depth {
    fsr3_math::Camera camera{}; // SDK planes, field of view and reversed device-to-view constants
    float near_over_span = 0;
    bool raw_near_one = false, valid = false;
    unsigned flags(bool reversed) const {
        return valid ? 2048u | (raw_near_one ? 4096u : 0u) | (reversed ? 8192u : 0u) : 0u;
    }
};

// The existing motion cut check follows XY. A depth-only frustum change can leave XY
// identical but would reinterpret the depth history of both AMD backends.
inline bool same_projection(const wonder_camera::Sample& a, const wonder_camera::Sample& b) {
    if (!a.valid || !b.valid || a.minus_w!=b.minus_w) return false;
    for (int i : {0,5,10,11}) {
        const float x=a.projection[i], y=b.projection[i];
        if (!(std::abs(x-y) <= 1e-8f + 1e-5f*std::max(std::abs(x),std::abs(y)))) return false;
    }
    return true;
}

inline bool from_camera(const wonder_camera::Sample& scene, Depth& out) {
    out = {};
    if (!scene.valid) return false;
    const float* p = scene.projection; // captured separately from the combined VP by wonder_camera::read
    for (int i=0; i<16; ++i) if (!std::isfinite(p[i])) return false;
    // Jitter or lens shift (p03/p13) is fine. A skewed depth plane or perspective W is not.
    for (int i : {1,2,4,6,8,9,12,13,14}) if (std::abs(p[i])>1e-7f) return false;
    if (!wonder_camera::close(p[15],1) || !(p[0]>0 && p[5]>0) || std::abs(p[10])<1e-8f) return false;
    // View-space distance is -Z: ndc.z = p23 - p22 * distance. The source viewport is [0,1].
    const double d0=(double(p[11])-(scene.minus_w?-1.:0.))/p[10], d1=(double(p[11])-1.)/p[10];
    const double span=std::abs(d1-d0), hh=1./p[5], hw=1./p[0];
    const double first=std::min(d0,d1);
    // Orthographic near may lie at or behind the origin. Only in that case shift the depth
    // origin by a constant so FSR receives positive distances. One measured half-height in
    // front of the near plane gives a stable scale without changing any surface separation.
    const double n=first>0 ? first : hh, f=n+span;
    const double r=n/span, mid=n+.5*span;
    // An ortho frustum has no perspective FOV. Match the real horizontal/vertical footprint
    // at the middle of the clip interval, not an invented stock camera or a VP matrix.
    const double tx=hw/mid, ty=hh/mid;
    Depth d{};
    auto& c=d.camera;
    d.near_over_span=float(r); d.raw_near_one=d1<d0;
    c.near_plane=float(n); c.far_plane=float(f); c.fov_y=float(2.*std::atan(ty)); c.tan_half_fov_x=float(tx);
    // Encoded device depth is a + b/viewDistance (near=1). SDK reconstructs b/(z-a).
    c.device_to_view_depth[0]=float(-r); c.device_to_view_depth[1]=float(n*(1.+r));
    c.device_to_view_depth[2]=float(tx); c.device_to_view_depth[3]=float(ty);
    c.flip_depth=!d.raw_near_one;
    if (!(c.near_plane>0 && c.far_plane>c.near_plane && d.near_over_span>0 && c.fov_y>0 &&
          c.fov_y<3.14159265f && c.tan_half_fov_x>0 && std::isfinite(c.far_plane))) return false;
    for (float v:c.device_to_view_depth) if (!std::isfinite(v)) return false;
    d.valid=true; out=d;
    return true;
}
} // namespace mkwvk::wonder_fsr
