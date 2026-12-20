#include "../gpu/vk/wonder_camera.h"
#include <cmath>
#include <cstdio>
#include <limits>

namespace wc = mkwvk::wonder_camera;
#define CHECK(message, condition) do { if (!(condition)) { std::fprintf(stderr,"%s (line %d)\n",message,__LINE__); return 1; } } while (0)

struct SceneBlock { float f[wc::sample_bytes / sizeof(float)]{}; };
static SceneBlock make(float x, float y) {
    SceneBlock out{};
    float* b=out.f;
    float* p=b+0x70/4, *vp=b+0x30/4;
    b[0]=b[5]=b[10]=1; b[3]=-x; b[7]=-y;
    p[0]=1.f/80; p[5]=1.f/45; p[10]=-.002f; p[11]=-.5f; p[15]=1;
    for(int r=0;r<4;r++) for(int c=0;c<4;c++) {
        vp[4*r+c]=(c==3?p[4*r+3]:0);
        for(int k=0;k<3;k++) vp[4*r+c]+=p[r*4+k]*b[k*4+c];
    }
    b[0x120/4]=1280; b[0x124/4]=720; b[0x128/4]=1.f/1280; b[0x12c/4]=1.f/720;
    return out;
}
int main(){
    auto a=make(40,4), b=make(40.5f,4.25f);
    wc::Sample prev{},curr{},other{}; float r[16]{};
    CHECK("recognized same-target orthographic block", wc::read(a.f,1280,720,true,prev));
    CHECK("next submitted view",wc::read(b.f,1280,720,true,curr));
    CHECK("same pass camera",wc::compatible(curr,curr));
    CHECK("different view is not the same pass camera",!wc::compatible(curr,prev));
    CHECK("reprojection exists",wc::reprojection(curr,prev,r));
    CHECK("matches view scrolling in render pixels",std::abs(r[3]*640.f-4.f)<.0001f && std::abs(-r[7]*360.f+2.f)<.0001f);
    CHECK("missing prior falls back",!wc::reprojection(curr,other,r));
    auto far=make(440,4); CHECK("cut never inherits far-away history", wc::read(far.f,1280,720,true,other) && !wc::reprojection(curr,other,r));
    CHECK("depth convention switch rejects history", wc::read(a.f,1280,720,false,other) && !wc::reprojection(curr,other,r));
    CHECK("other render-target dimensions rejected",!wc::read(a.f,1920,1080,true,other) && !other.valid);
    a.f[0x128/4]*=.95f;
    CHECK("wrong texel size rejected",!wc::read(a.f,1280,720,true,other));
    a=make(40,4); a.f[0x30/4+3]+=.01f;
    CHECK("unrelated view-projection rejected",!wc::read(a.f,1280,720,true,other));
    a=make(40,4); a.f[0x70/4+15]=0; a.f[0x70/4+14]=-1;
    CHECK("perspective/unknown layouts do not claim course depth",!wc::read(a.f,1280,720,true,other));
    a=make(40,4); a.f[3]=std::numeric_limits<float>::infinity();
    CHECK("corrupt values rejected",!wc::read(a.f,1280,720,true,other));
    CHECK("null source rejected",!wc::read(nullptr,1280,720,true,other));
    std::puts("Wonder course camera: all reprojection, identity, dimensions and cut cases passed.");
}
