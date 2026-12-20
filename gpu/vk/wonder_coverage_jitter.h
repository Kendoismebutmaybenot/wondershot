// A small rational upscale has only a handful of distinct output-ray subpixel classes.
// Interleave one physical source sample at each class with the ordinary jitter.
#pragma once
#include <cmath>
#include <cstdint>
#include "dlss_math.h"
namespace mkwvk::wonder_coverage_jitter {
inline unsigned divisor(unsigned a, unsigned b) {
    while (b) { unsigned r=a%b; a=b; b=r; }
    return a;
}
inline unsigned pattern(unsigned iw,unsigned ih,unsigned ow,unsigned oh,unsigned n) {
    if (!iw || !ih || iw>=ow || ih>=oh) return 0;
    const unsigned x=divisor(iw,ow),y=divisor(ih,oh),denX=ow/x,denY=oh/y;
    if (denX>4 || denY>4 || 2*denX*denY>n || n>32) return 0;
    return denX|(denY<<4)|(iw/x<<8)|(ih/y<<12);
}
inline float center(unsigned cls,unsigned num,unsigned den,bool positiveTie) {
    const float x=.5f-(float(cls)+.5f)*float(num)/float(den);
    float j=x-std::floor(x+.5f);
    if (j < -.49998f) j=positiveTie?.49998f:-.49998f;
    return j;
}
inline void sample(unsigned frame,unsigned n,unsigned plan,float out[2]) {
    if (plan && n) {
        const unsigned phase=frame%n;
        const unsigned dx=plan&15,dy=(plan>>4)&15, nx=(plan>>8)&15,ny=(plan>>12)&15;
        const unsigned g=dx*dy;
        if (!(phase&1u) && phase/2<g) {
            // A column-major order traverses both dimensions, rather than making
            // a long directional strip. Alternate endpoint signs within the tile.
            const unsigned k=phase/2;
            const unsigned cx=(k/dy+k%dy)%dx,cy=k%dy;
            out[0]=center(cx,nx,dx,(cy&1)!=0);
            out[1]=center(cy,ny,dy,(cx&1)!=0);
            return;
        }
    }
    dlss_jitter_pixels(frame,(int)n,out);
}
} // namespace mkwvk::wonder_coverage_jitter
