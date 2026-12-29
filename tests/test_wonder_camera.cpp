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
// The maps' camera: perspective, its near plane 1 unit off, tilted down, over scenery tens of units away
static SceneBlock map_view(float x, float y, float z, float degrees, bool minus_w=true, bool reversed=false) {
    SceneBlock out{};
    float* b=out.f; float* p=b+0x70/4, *vp=b+0x30/4;
    const float a=degrees*3.14159265f/180, c=std::cos(a), s=std::sin(a), n=reversed ? 10000.f : 1.f, f=reversed ? 1.f : 10000.f;
    b[0]=1; b[5]=c; b[6]=-s; b[9]=s; b[10]=c;
    b[3]=-x; b[7]=-(c*y-s*z); b[11]=-(s*y+c*z);
    p[0]=2.1f; p[5]=3.7f; p[14]=-1;
    p[10]=minus_w ? (f+n)/(n-f) : f/(n-f); p[11]=minus_w ? 2*f*n/(n-f) : f*n/(n-f);
    for(int r=0;r<4;r++) for(int k=0;k<4;k++) {
        vp[4*r+k]=(k==3?p[4*r+3]:0);
        for(int j=0;j<3;j++) vp[4*r+k]+=p[r*4+j]*b[j*4+k];
    }
    b[0x120/4]=1280; b[0x124/4]=720; b[0x128/4]=1.f/1280; b[0x12c/4]=1.f/720;
    return out;
}
static int map_walks() {
    for (int kind=0; kind<4; kind++) {
        const bool minus_w=kind&1, reversed=kind&2;
        wc::Sample was{},now{},away{}; float r[16]{};
        auto a=map_view(10,12,40,15,minus_w,reversed), b=map_view(10.1f,11.8f,40.4f,15.3f,minus_w,reversed), c=map_view(60,12,-20,15,minus_w,reversed);
        CHECK("a map's camera is read", wc::read(a.f,1280,720,minus_w,was,true) && wc::read(b.f,1280,720,minus_w,now,true) &&
                                        wc::read(c.f,1280,720,minus_w,away,true));
        CHECK("a step on a map is motion, not a cut", wc::reprojection(now,was,r));
        CHECK("another place on a map is a cut", !wc::reprojection(away,was,r) && !wc::reprojection(was,away,r));
        // (the wide map's quickest pan and its shortest warp, by what each moves 10 units off: 1.2 and 3.6 of half a screen)
        auto fast=map_view(10,15.2f,40,15,minus_w,reversed), warp=map_view(10,21.7f,40,15,minus_w,reversed);
        CHECK("a quick pan is motion", wc::read(fast.f,1280,720,minus_w,away,true) && wc::reprojection(away,was,r));
        CHECK("a warp is a cut", wc::read(warp.f,1280,720,minus_w,away,true) && !wc::reprojection(away,was,r));
        auto t=map_view(10,12,40,55,minus_w,reversed);
        CHECK("turned away is a cut", wc::read(t.f,1280,720,minus_w,away,true) && !wc::reprojection(away,was,r));
    }
    auto tilt=[](float degrees){ const double a=degrees*3.14159265/180; return wc::side_on(0,-std::sin(a),-std::cos(a)); };
    CHECK("a course is faced squarely", tilt(0)==1 && tilt(2)==1);
    float before=tilt(0);
    for (float d=0; d<=30; d+=.1f) {
        CHECK("no jump in the light on the way", std::abs(tilt(d)-before)<.03f);
        CHECK("a map is a map", d<11 || tilt(d)==0);
        before=tilt(d);
    }
    return 0;
}
int main(){
    if (map_walks()) return 1;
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
