// Audited Wonder vertex paths. All addresses below are uniform offsets, not game executable addresses.
#pragma once
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <algorithm>
#include <cstddef>
#include <vector>
#include <limits>

namespace mkwvk::wonder_shape {
enum class Kind : uint8_t { unknown, rigid, pipe };
inline Kind classify(uint64_t key) {
    // Only these opaque *colour* shaders have had their full position dependency chain checked.
    switch(key) {
    case 0xb66ea0e64a0939bfull: case 0x5fe2140ee1a57b58ull: return Kind::rigid;
    case 0x0b0dfe5b5b2e62a8ull: return Kind::pipe;
    default: return Kind::unknown;
    }
}
inline bool verified_mesh(uint64_t key, uint32_t count) {
    if(classify(key)==Kind::pipe)return count==3648 || count==1197;
    return classify(key)==Kind::rigid;
}
constexpr unsigned max_bones=11;
struct Pose { unsigned n=0; std::array<float,max_bones*12> m{}; };
inline uint32_t bits(float x) { uint32_t i; std::memcpy(&i,&x,4); return i; }
inline bool layer(float v, unsigned& id) {
    if (!std::isfinite(v) || v<0 || v>=32 || v!=std::floor(v)) return false;
    id=(unsigned)v;return true;
}
// Native VS: skin or shape -> component-wise layer scale + layer offset -> per-shape Z sort -> view/projection.
inline bool bake(Pose& result, const float* matrices, unsigned n, const float* scale, const float* offset, float sort_z) {
    result.n=0;
    if (!matrices || !scale || !offset || !n || n>max_bones || !std::isfinite(sort_z) || std::abs(sort_z)>1e6f) return false;
    for (unsigned c=0;c<3;c++) if (!std::isfinite(scale[c]) || !std::isfinite(offset[c]) ||
        std::abs(scale[c])>1e4f || std::abs(offset[c])>1e6f) return false;
    for (unsigned b=0;b<n;b++) for (unsigned row=0;row<3;row++) for(unsigned col=0;col<4;col++){
        const unsigned ix=b*12+row*4+col;
        const float v=matrices[ix]*scale[row]+(col==3?offset[row]+(row==2?sort_z:0.f):0.f);
        if(!std::isfinite(v)||std::abs(v)>1e7f)return false;
        result.m[ix]=v;
    }
    result.n=n;return true;
}
// A recycled token or camera-target discontinuity must not send a surface to another actor's old pose.
inline bool compatible(const Pose& a,const Pose& b){
    if(!a.n||a.n>max_bones||a.n!=b.n)return false;
    for(unsigned i=0;i<a.n;i++){
        float d2=0;
        for(unsigned row=0;row<3;row++){
            const unsigned j=i*12+row*4;
            const float d=a.m[j+3]-b.m[j+3];d2+=d*d;
            float s0=0,s1=0,dot=0;
            for(unsigned c=0;c<3;c++){s0+=a.m[j+c]*a.m[j+c];s1+=b.m[j+c]*b.m[j+c];dot+=a.m[j+c]*b.m[j+c];}
            // A sudden 90+ degree axis turn/reflection is ambiguous. Leave it to camera/optical history.
            if(!(s0>1e-10f && s1>1e-10f && s0<4.f*s1 && s1<4.f*s0 && dot>0.f))return false;
        }
        if(!(d2<=4.f))return false;
    }
    return true;
}
// Guest bindings may point into another recording's transient ring or an independently evicted mirror.
// Snapshot only the range the original indices actually reference. The replay uses a compact, owned,
// native-endian vertex/index format; it never hands the driver unvalidated game indices or old VkBuffers.
struct Vertex { float xyz[3]; uint8_t weights[2], joints[2]; };
static_assert(sizeof(Vertex)==16 && offsetof(Vertex,weights)==12 && offsetof(Vertex,joints)==14);
struct Geometry { std::vector<Vertex> vertices; std::vector<uint16_t> indices; };
// Model/skeleton motion is exact only if both frames refer to the same local vertices,
// indices and weights. A reused guest allocation can have a plausible ID and affine pose.
struct MeshContinuity {
    struct Pair { const Geometry *now,*before; bool same; };
    std::array<Pair,24> pairs{}; size_t used=0;
    bool matches(const Geometry& now,const Geometry& before) {
        // Geometry is immutable after capture and kept alive by the two frame snapshots.
        for (size_t i=0;i<used;++i)
            if (pairs[i].now==&now && pairs[i].before==&before) return pairs[i].same;
        if (used==pairs.size())return false; // fail closed; never spend unbounded time comparing data
        const bool same=!now.vertices.empty() && !now.indices.empty() &&
            now.vertices.size()==before.vertices.size() && now.indices.size()==before.indices.size() &&
            ( &now==&before ||
              (std::memcmp(now.vertices.data(),before.vertices.data(),now.vertices.size()*sizeof(Vertex))==0 &&
               std::memcmp(now.indices.data(),before.indices.data(),now.indices.size()*sizeof(uint16_t))==0));
        pairs[used++]={&now,&before,same}; return same;
    }
};
struct Recipe {
    uint64_t ib=0,va[3]{},available[3]{};
    uint32_t stride[3]{}, count=0, elem=0, n=0;
    int32_t base=0;
};
template<class Read> bool snapshot(const Recipe& r, Read read, Geometry& out) {
    constexpr unsigned limit_vertices=4096,limit_indices=12000,limit_bytes=256*1024;
    if ((r.n!=1&&r.n!=3)||!r.ib||!r.count||r.count>limit_indices||r.count%3||(r.elem!=2&&r.elem!=4))return false;
    const size_t ibytes=(size_t)r.elem*r.count;
    if(r.ib>std::numeric_limits<uint64_t>::max()-ibytes)return false;
    std::vector<uint8_t> indices(ibytes);
    if(!read(r.ib,indices.data(),indices.size()))return false;
    std::vector<uint32_t> idx(r.count);uint32_t lo=UINT32_MAX,hi=0;
    for(unsigned j=0;j<r.count;j++){
        const auto* p=indices.data()+(size_t)j*r.elem;
        const uint32_t v=(uint32_t)p[0]|((uint32_t)p[1]<<8)|(r.elem==4?(((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24)):0);
        const int64_t local=(int64_t)v+r.base;
        if(local<0 || local>INT32_MAX)return false;
        idx[j]=(uint32_t)local;lo=std::min(lo,idx[j]);hi=std::max(hi,idx[j]);
    }
    const uint64_t nv=(uint64_t)hi-lo+1;
    if(nv>limit_vertices)return false;
    std::vector<uint8_t> streams[3];size_t used=ibytes;
    for(unsigned i=0;i<r.n;i++){
        const unsigned width=i?2:12;
        if(!r.va[i]||r.stride[i]<width||r.stride[i]>128)return false;
        const uint64_t first=(uint64_t)lo*r.stride[i],size=(nv-1)*r.stride[i]+width;
        if(first>r.available[i] || size>r.available[i]-first || first>UINT64_MAX-r.va[i] ||
           size>UINT64_MAX-(r.va[i]+first) || size>limit_bytes-used)return false;
        used+=(size_t)size;streams[i].resize((size_t)size);
        if(!read(r.va[i]+first,streams[i].data(),size))return false;
    }
    Geometry g;g.vertices.resize((size_t)nv);g.indices.resize(r.count);
    for(unsigned j=0;j<r.count;j++)g.indices[j]=(uint16_t)(idx[j]-lo);
    // Unused entries between two indices may lie outside the actor's true data: leave them zero instead
    // of treating them as inputs to the safety checks. Only vertices which the GPU will fetch are copied.
    std::vector<uint8_t> handled((size_t)nv);
    for(const auto j:g.indices){
        if(handled[j])continue;
        handled[j]=1;
        auto& v=g.vertices[j];
        std::memcpy(v.xyz,streams[0].data()+j*r.stride[0],12);
        for(float x:v.xyz)if(!std::isfinite(x)||std::abs(x)>1e6f)return false;
        if(r.n==3){
            std::memcpy(v.weights,streams[1].data()+j*r.stride[1],2);
            std::memcpy(v.joints,streams[2].data()+j*r.stride[2],2);
            if((unsigned)v.weights[0]+v.weights[1]!=255||v.joints[0]>=max_bones||v.joints[1]>=max_bones)return false;
        }else{v.weights[0]=255;v.weights[1]=v.joints[0]=v.joints[1]=0;}
    }
    // An unreadable GPU-owned index stream can look like valid repetitions of vertex zero.
    // Finite positions and valid weights alone do not mean any triangle could rasterize.
    bool has_triangle=false;
    for (size_t i=0;i<g.indices.size();i+=3) {
        const auto *a=g.vertices[g.indices[i]].xyz,*b=g.vertices[g.indices[i+1]].xyz,*c=g.vertices[g.indices[i+2]].xyz;
        const double ab[3]={double(b[0])-a[0],double(b[1])-a[1],double(b[2])-a[2]};
        const double ac[3]={double(c[0])-a[0],double(c[1])-a[1],double(c[2])-a[2]};
        const double n[3]={ab[1]*ac[2]-ab[2]*ac[1],ab[2]*ac[0]-ab[0]*ac[2],ab[0]*ac[1]-ab[1]*ac[0]};
        const double ab2=ab[0]*ab[0]+ab[1]*ab[1]+ab[2]*ab[2],ac2=ac[0]*ac[0]+ac[1]*ac[1]+ac[2]*ac[2];
        if(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]>1e-18*ab2*ac2){has_triangle=true;break;}
    }
    if(!has_triangle)return false;
    out=std::move(g);return true;
}
} // namespace mkwvk::wonder_shape
