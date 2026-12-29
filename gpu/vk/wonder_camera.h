// Wonder's course scene camera, from the vertex block bound to the actual colour/depth draw.
// Explicitly reject other layouts/views rather than applying gameplay motion to a menu or shadow pass.
#pragma once
#include "dlss_math.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace mkwvk::wonder_camera {
constexpr unsigned block_size = 3136, sample_bytes = 0x140;
struct Sample { float vp[16]{}, projection[16]{}; bool valid = false; bool minus_w = true; };
inline bool close(float a, float b) {
    return std::isfinite(a) && std::isfinite(b) && std::abs(a-b) <= .00015f*(1.f+std::max(std::abs(a),std::abs(b)));
}
// NVN's ordinary right-handed perspective projection: the maps'. Opt-in, for scene draws alone.
inline bool perspective(const float* p) {
    return p[12]==0.f && p[13]==0.f && p[14]==-1.f && p[15]==0.f;
}
inline bool read(const float* b, unsigned width, unsigned height, bool minus_w, Sample& out,
                 bool allow_perspective=false) {
    out = {};
    if (!b || !width || !height || b[0x120/4] != float(width) || b[0x124/4] != float(height) ||
        !(std::abs(b[0x128/4]*width-1.f) < .0005f) || !(std::abs(b[0x12c/4]*height-1.f) < .0005f)) return false;
    const float* v=b; const float* vp=b+0x30/4; const float* p=b+0x70/4;
    const bool ortho = close(p[12],0) && close(p[13],0) && close(p[14],0) && close(p[15],1);
    if (!(p[0]>.0001f && p[5]>.0001f) ||
        !(ortho ? std::abs(p[10])>1e-7f : allow_perspective && perspective(p) && std::abs(p[11])>1e-12f)) return false;
    for (int row=0; row<4; ++row) for (int col=0; col<4; ++col) {
        float projected = col==3 ? p[4*row+3] : 0.f;
        for(int k=0;k<3;k++) projected += p[4*row+k]*v[4*k+col];
        if (!close(vp[row*4+col], projected)) return false;
    }
    std::memcpy(out.projection,p,sizeof out.projection);
    std::memcpy(out.vp,vp,sizeof out.vp); out.minus_w=minus_w;out.valid=true;return true;
}
inline bool compatible(const Sample& a,const Sample& b) {
    if(!a.valid || !b.valid || a.minus_w!=b.minus_w)return false;
    for(int k=0;k<16;++k)if(!close(a.vp[k],b.vp[k]))return false;
    return true;
}
/// The two clip depths a cut is judged at. A flat (orthographic) camera moves every depth alike: its box's ends. A
/// perspective one (the maps') moves what is at its near plane by screens at every step of a walk, and nothing is there:
/// judged there, each frame of the walk was a cut and every upscaler began again. Fifty times as far, about where
/// the maps' scenery is: their fastest pan is half of a cut there at 23 frames a second, and a warp is more than one.
struct Depths { float front, back; };
inline Depths cut_depths(const Sample& s) {
    const float* p=s.projection;
    if (!perspective(p)) return {-1.f,1.f};
    const float low=s.minus_w ? -1.f : 0.f;   // (depth d's clip z is p11/d - p10)
    const float a=p[11]/(p[10]+low), b=p[11]/(p[10]+1.f);
    const bool reversed = !(a>0.f) || (b>0.f && b<a);
    const float plane = reversed ? b : a;
    if (!(plane>0.f) || !std::isfinite(plane)) return {-1.f,1.f};
    return {p[11]/(50.f*plane)-p[10], reversed ? low : 1.f};
}
/// How squarely the view (its clip z row's direction) faces the playfield: 1 a course, 0 a map, seen from above by 14 to 25
/// degrees. By degrees between 3 and 10, clear of both: a map's camera tilts on the way, and a switch there was a jump in light.
inline float side_on(double x, double y, double z) {
    const double across=std::sqrt(x*x+y*y+z*z);
    return across>0 ? std::clamp((float(std::abs(z)/across)-.985f)/.0135f,0.f,1.f) : 1.f;
}
inline bool reprojection(const Sample& current,const Sample& previous,float output[16]) {
    if (!current.valid || !previous.valid || current.minus_w!=previous.minus_w ||
        !dlss_math::reprojection(current.vp,previous.vp,output)) return false;
    // A jump covering a large fraction of the view is a new camera, not motion history.
    const Depths depths = cut_depths(current);
    for (float x:{-.9f,.9f}) for(float y:{-.9f,.9f}) for(float z:{depths.front,depths.back}) {
        float tx=output[0]*x+output[1]*y+output[2]*z+output[3];
        float ty=output[4]*x+output[5]*y+output[6]*z+output[7];
        float w=output[12]*x+output[13]*y+output[14]*z+output[15];
        if (!(w>.01f) || std::abs(tx/w-x)>.45f || std::abs(ty/w-y)>.45f) return false;
    }
    return true;
}
} // namespace mkwvk::wonder_camera
