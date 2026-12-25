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
// NVN's ordinary right-handed perspective projection. Keep this opt-in: a camera
// acceptable for FSR's depth input does not change the existing DLSS motion path.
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
inline bool reprojection(const Sample& current,const Sample& previous,float output[16]) {
    if (!current.valid || !previous.valid || current.minus_w!=previous.minus_w ||
        !dlss_math::reprojection(current.vp,previous.vp,output)) return false;
    // A jump covering a large fraction of the view is a new camera, not motion history.
    for (float x:{-.9f,.9f}) for(float y:{-.9f,.9f}) for(float z:{-1.f,1.f}) {
        float tx=output[0]*x+output[1]*y+output[2]*z+output[3];
        float ty=output[4]*x+output[5]*y+output[6]*z+output[7];
        float w=output[12]*x+output[13]*y+output[14]*z+output[15];
        if (!(w>.01f) || std::abs(tx/w-x)>.45f || std::abs(ty/w-y)>.45f) return false;
    }
    return true;
}
} // namespace mkwvk::wonder_camera
