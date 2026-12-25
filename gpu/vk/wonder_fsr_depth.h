// Wonder uses both orthographic and perspective scene cameras. FSR expects perspective depth.
// Adapt the depth *given to FSR*, never the gameplay projection, motion reprojection, or DLSS input.
#pragma once
#include "fsr3_math.h"
#include "wonder_camera.h"

namespace mkwvk::wonder_fsr {
struct Depth {
    fsr3_math::Camera camera{}; // SDK planes, field of view and reversed device-to-view constants
    float near_over_span = 0;
    bool raw_near_one = false, valid = false, perspective = false;
    unsigned flags(bool reversed) const {
        if (perspective && valid) return raw_near_one != reversed ? 16384u : 0u; // already projective; flip only if necessary
        return valid ? 2048u | (raw_near_one ? 4096u : 0u) | (reversed ? 8192u : 0u) : 0u;
    }
};

// The existing motion cut check follows XY. A depth-only frustum change can leave XY
// identical but would reinterpret the depth history of both AMD backends.
inline bool same_projection(const wonder_camera::Sample& a, const wonder_camera::Sample& b) {
    if (!a.valid || !b.valid || a.minus_w!=b.minus_w) return false;
    for (int i : {0,5,10,11,14,15}) {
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
    if (wonder_camera::perspective(p)) {
        // Let v=-viewZ. W=v, so raw depth over [0,1] is a+b/v.
        // Off-axis terms p02 and p12 (jitter/lens shift) do not affect depth.
        for (int i : {1,3,4,7,8,9}) if (p[i]!=0.f) return false;
        if (!(p[0]>0.f && p[5]>0.f)) return false;
        const double scale=scene.minus_w?.5:1., bias=scene.minus_w?.5:0.;
        double a=bias-double(p[10])*scale, b=double(p[11])*scale;
        if (b==0.) return false;
        Depth d{};
        d.raw_near_one=b>0.;
        if (!d.raw_near_one) { a=1.-a; b=-b; }
        // With near=1, far=0, a valid frustum has b>0 and a<=0;
        // a==0 is an infinite far plane, not permission to accept a plane behind the eye.
        if (a>0.) return false;
        auto& c=d.camera;
        c.near_plane=float(b/(1.-a)); c.far_plane=a==0.?FLT_MAX:float(-b/a);
        c.device_to_view_depth[0]=float(a==0.?-FLT_EPSILON:a);
        c.device_to_view_depth[1]=float(b);
        c.tan_half_fov_x=c.device_to_view_depth[2]=1.f/p[0];
        c.device_to_view_depth[3]=1.f/p[5];
        c.fov_y=2.f*std::atan(c.device_to_view_depth[3]);
        c.flip_depth=!d.raw_near_one;
        if (!(c.near_plane>0.f && c.far_plane>c.near_plane && std::isfinite(c.far_plane) &&
              c.fov_y>0.f && c.fov_y<3.14159265f)) return false;
        for (float v:c.device_to_view_depth) if (!std::isfinite(v)) return false;
        d.perspective=d.valid=true; out=d; return true;
    }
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
