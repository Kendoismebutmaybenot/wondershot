// gpu/vk/fsr3_math.h: AMD FSR 3.1's camera from the scene's projection (tests/test_fsr3_math.py)
#include "../gpu/vk/fsr3_math.h"
#include "../gpu/vk/dlss_math.h"
#include "../gpu/vk/wonder_fsr_depth.h"
#include "../gpu/vk/wonder_scene_pairs.h"

#include <algorithm>
#include <cmath>
#include <cstdio>

#define CHECK(name, condition) do { if (!(condition)) { std::fprintf(stderr, "FAIL %s at line %d\n", name, __LINE__); return 1; } } while (0)

namespace fm = mkwvk::fsr3_math;

static bool near(double a, double b, double tol) { return std::fabs(a - b) <= tol * std::max(1.0, std::fabs(b)); }

// a perspective projection, row major (clip = p * view position, view z negative in front), clip depth -1..1 (NVN's)
static void perspective(float p[16], double fovy, double aspect, double n, double f, bool reversed) {
    for (int i = 0; i < 16; i++) p[i] = 0.0f;
    const double c = 1.0 / std::tan(fovy / 2);
    p[0] = (float)(c / aspect), p[5] = (float)c, p[14] = -1.0f;
    // ndc z = -p22 + p23 / v (v = -z > 0): -1 at the near plane and 1 at the far one, or the other way round (reversed)
    const double zn = reversed ? 1.0 : -1.0, zf = -zn;
    // -p22 + p23 / n = zn, -p22 + p23 / f = zf (f infinite: -p22 = zf)
    double p23, p22;
    if (std::isinf(f)) p22 = -zf, p23 = (zn + p22) * n;
    else p23 = (zn - zf) / (1.0 / n - 1.0 / f), p22 = p23 / n - zn;
    p[10] = (float)p22, p[11] = (float)p23;
}

// the depth the renderer stores for a view distance: (ndc z + 1) / 2, as fsr3_prep.comp and dlss_prep.comp read it
static double stored(const float p[16], double v) { return ((-(double)p[10] + (double)p[11] / v) + 1.0) * 0.5; }

// The actual UBO reader must validate P*V, yet the planes must come from just P.
static int wonder_ortho_depth() {
    namespace wc = mkwvk::wonder_camera;
    namespace wf = mkwvk::wonder_fsr;
    for (bool gl_clip : {true,false}) for (bool reversed : {true,false}) for (double n : {-200., 2.}) {
        const double f=824., nh=45., nw=80.;
        float b[wc::sample_bytes/4]{};
        float* p=b+0x70/4; float* vp=b+0x30/4;
        const double near_clip=reversed ? 1. : (gl_clip?-1.:0.);
        const double far_clip=reversed ? (gl_clip?-1.:0.) : 1.;
        b[0]=b[5]=b[10]=1; b[3]=17; b[7]=-9; b[11]=123;
        p[0]=float(1./nw); p[5]=float(1./nh); p[10]=float((near_clip-far_clip)/(f-n));
        p[11]=float(near_clip+n*p[10]); p[15]=1;
        for (int i=0;i<4;++i) for (int j=0;j<4;++j) {
            vp[4*i+j]=j==3?p[4*i+3]:0.f;
            for(int k=0;k<3;++k) vp[4*i+j]+=p[4*i+k]*b[4*k+j];
        }
        b[0x120/4]=1280; b[0x124/4]=720; b[0x128/4]=1.f/1280; b[0x12c/4]=1.f/720;
        wc::Sample sample{}; wf::Depth d{};
        CHECK("validated Wonder source", wc::read(b,1280,720,gl_clip,sample) && wf::from_camera(sample,d));
        CHECK("combined VP is not the projection",sample.vp[11]!=sample.projection[11]);
        const double shift=n>0?0.:nh-n; const double near_d=n+shift,far_d=f+shift;
        CHECK("ortho near, far and raw ordering", d.raw_near_one==reversed && near(d.camera.near_plane,near_d,5e-5) &&
              near(d.camera.far_plane,far_d,5e-5));
        CHECK("derived width and height at the reference plane",
              near(d.camera.tan_half_fov_x*(near_d+far_d)*.5,nw,1e-6) &&
              near(std::tan(d.camera.fov_y*.5)*(near_d+far_d)*.5,nh,1e-6));
        for (double t : {0., .125, .5, .998, 1.}) {
            double eye=n+t*(f-n);
            double ndc=-p[10]*eye+p[11];
            double raw=gl_clip?.5*(ndc+1.):ndc;
            double u=d.raw_near_one?1.-raw:raw; double r=d.near_over_span;
            double e3=r*(1.-u)/(r+u), e4=(1.+r)*u/(r+u);
            double d4=near_d*far_d/(far_d-e4*(far_d-near_d));
            CHECK("FSR3 reversed recovers affine distances",near(fm::view_distance(d.camera,float(e3)),eye+shift,5e-5));
            CHECK("FSR4 conventional recovers affine distances",near(d4,eye+shift,5e-5));
        }
        auto next=sample;
        next.vp[3]+=.01f;
        CHECK("ordinary view scroll keeps depth history",wf::same_projection(next,sample));
        next.projection[10]*=1.05f;
        CHECK("a Z-only change drops depth history",!wf::same_projection(next,sample));
        next=sample; next.minus_w=!next.minus_w;
        CHECK("different input clip convention drops history",!wf::same_projection(next,sample));
        sample.projection[8]=.25f;
        CHECK("oblique depth cannot be decoded from Z alone",!wf::from_camera(sample,d) && d.flags(true)==0u);
        sample.projection[8]=0; sample.valid=false;
        CHECK("absent camera does not invent a perspective",!wf::from_camera(sample,d));
    }
    return 0;
}

// A genuine perspective UBO must validate at the draw just like an orthographic one.
// Exercise both NVN clip conventions, both raw depth orderings, finite and infinite far.
static int wonder_perspective_depth() {
    namespace wc=mkwvk::wonder_camera;
    namespace wf=mkwvk::wonder_fsr;
    // Rounded scene projection observed on the World 4 map at both source sizes in the
    // failing session. Use a synthetic translated view, not a captured game UBO.
    for (unsigned width : {960u,1920u}) {
        const unsigned height=width*9/16;
        float buf[wc::sample_bytes/4]{}, *p=buf+0x70/4, *vp=buf+0x30/4;
        p[0]=4.27261f; p[5]=7.59575f; p[10]=-1.0002f; p[11]=-2.0002f; p[14]=-1.f;
        buf[0]=buf[5]=buf[10]=1.f; buf[3]=20.f; buf[7]=-3.f; buf[11]=-50.f;
        for (int i=0;i<4;++i) for (int j=0;j<4;++j) {
            vp[i*4+j]=j==3?p[i*4+3]:0.f;
            for(int k=0;k<3;++k) vp[i*4+j]+=p[i*4+k]*buf[k*4+j];
        }
        buf[0x120/4]=float(width); buf[0x124/4]=float(height); buf[0x128/4]=1.f/width; buf[0x12c/4]=1.f/height;
        wc::Sample sample{}; wf::Depth depth{};
        CHECK("World 4 scaled and native observers see the perspective camera",
              wc::read(buf,width,height,true,sample,true) && wf::from_camera(sample,depth));
        CHECK("World 4 GL planes/FOV and SDK orientation",depth.perspective && !depth.raw_near_one &&
              near(depth.camera.near_plane,1.,1e-4) && near(depth.camera.far_plane,10000.,.002) &&
              near(depth.camera.fov_y,15.*3.141592653589793/180.,.0001) && depth.flags(true)==16384u);
    }
    constexpr double near_d=.5, fovy=.87, aspect=16./9.;
    for (bool gl_clip : {false,true}) for (bool reversed : {false,true})
        for (double far_d : {64.,double(INFINITY)}) {
        float buf[wc::sample_bytes/4]{};
        auto *p=buf+0x70/4, *vp=buf+0x30/4;
        buf[0]=buf[5]=buf[10]=1; buf[3]=4; buf[7]=-8; buf[11]=2;
        perspective(p,fovy,aspect,near_d,far_d,reversed);
        if (!gl_clip) { p[10]=(p[10]-1.f)*.5f; p[11]*=.5f; } // map clip Z from [-W,W] into [0,W]
        p[2]=.0002f; p[6]=-.0004f; // valid off-axis projection
        for (int i=0;i<4;++i) for (int j=0;j<4;++j) {
            vp[4*i+j]=j==3?p[4*i+3]:0.f;
            for(int k=0;k<3;++k) vp[4*i+j]+=p[4*i+k]*buf[4*k+j];
        }
        buf[0x120/4]=1920; buf[0x124/4]=1080; buf[0x128/4]=1.f/1920; buf[0x12c/4]=1.f/1080;
        wc::Sample cam{}; wf::Depth d{};
        CHECK("perspective opt-in does not change DLSS inputs",!wc::read(buf,1920,1080,gl_clip,cam));
        CHECK("matched perspective capture",wc::read(buf,1920,1080,gl_clip,cam,true) && wf::from_camera(cam,d));
        CHECK("perspective near/far/FOV",d.perspective && d.valid && near(d.camera.near_plane,near_d,5e-6) &&
              (std::isinf(far_d) ? d.camera.far_plane==FLT_MAX : near(d.camera.far_plane,far_d,2e-5)) &&
              near(d.camera.fov_y,fovy,5e-6) && near(d.camera.tan_half_fov_x,std::tan(fovy*.5)*aspect,5e-6));
        CHECK("raw ordering and flag match actual shader conversion",d.raw_near_one==reversed &&
              d.flags(true)==(reversed?0u:16384u) && d.flags(false)==(reversed?16384u:0u));
        for (double v : {near_d, 2., 40.}) {
            double ndc=-p[10]+p[11]/v, raw=gl_clip?.5*(1.+ndc):ndc;
            double sdk3=d.flags(true)?1.-raw:raw;
            CHECK("FSR3 reverses only when needed",near(fm::view_distance(d.camera,float(sdk3)),v,1e-4));
            double sdk4=d.flags(false)?1.-raw:raw;
            const double inv=(1.-sdk4)/d.camera.near_plane + sdk4/d.camera.far_plane;
            CHECK("FSR4 conventional perspective depth",near(1./inv,v,1e-4));
        }
        auto other=cam; other.projection[14]=0.f; other.projection[15]=1.f;
        CHECK("projection kind changes reset temporal history",!wf::same_projection(cam,other));
        other=cam; other.projection[8]=.125f;
        CHECK("oblique z fails closed",!wf::from_camera(other,d) && !d.valid);
        other=cam; other.projection[11]=0.f;
        CHECK("degenerate perspective rejects",!wf::from_camera(other,d));
        other=cam; other.projection[10]=gl_clip?-1.1f:-.2f; other.projection[11]=1.f;
        CHECK("negative distance range rejects",!wf::from_camera(other,d));
        vp[7]+=.5f;
        CHECK("unrelated MVP rejected even for FSR",!wc::read(buf,1920,1080,gl_clip,cam,true));
    }
    return 0;
}

// The renderer may interleave a depth-writing scene with auxiliary passes and
// retire unrelated textures before tone mapping. Never carry a stale or different
// depth attachment just because a camera was available on that attachment.
static int wonder_fsr_scene_pairs() {
    namespace wf=mkwvk::wonder_fsr;
    struct Identity {
        unsigned address=0, generation=0;
        bool operator==(const Identity&) const = default;
    };
    struct CameraState { int sample=0; bool conflict=false; };
    constexpr Identity scene{10,1}, depth{20,1}, auxiliary{30,1}, aux_depth{40,1};
    constexpr Identity new_depth{20,2}, new_color{10,2};
    wf::ScenePairs<Identity,CameraState,4> pairs;
    CHECK("fresh tracker has no camera",!pairs.latest(0,scene));
    auto* a=pairs.write(0,scene,depth,100);
    CHECK("first real depth writer",a && !a->sample);
    a->sample=17;
    auto* b=pairs.write(0,auxiliary,aux_depth,101);
    CHECK("auxiliary writer has separate state",b && !b->sample);
    b->sample=42;
    auto* latest=pairs.latest(0,scene);
    CHECK("tone selects scene, not auxiliary",latest && latest->depth==depth && latest->state.sample==17);
    CHECK("unrelated texture retirement does not reset the real scene",pairs.write(0,scene,depth,102)==a && a->sample==17);
    latest=pairs.latest(0,scene);
    CHECK("identity survived while global generation advanced",latest && latest->generation==102);
    auto* next=pairs.write(0,scene,new_depth,103);
    CHECK("same GPU address with new instance has no stale camera",next && !next->sample);
    latest=pairs.latest(0,scene);
    CHECK("latest real depth writer chosen even without usable camera",latest && latest->depth==new_depth && !latest->state.sample);
    CHECK("same address reused by color is a different scene",!pairs.latest(0,new_color));
    CHECK("interleaved revisit returns prior exact pair",pairs.write(0,scene,depth,104)==a);
    latest=pairs.latest(0,scene);
    CHECK("last actual writer wins, not insertion order",latest && latest->depth==depth && latest->state.sample==17);
    a->conflict=true;
    CHECK("same-pair view conflict must persist through auxiliaries",pairs.write(0,scene,depth,105)->conflict);
    CHECK("future and old queries never borrow prior frames",!pairs.latest(1,scene));
    CHECK("fourth pair allowed",pairs.write(0,new_color,depth,106));
    CHECK("fifth pair overflows bounded storage",!pairs.write(0,new_color,new_depth,107));
    CHECK("overflow fails closed for all pairs in that frame",!pairs.latest(0,scene) && !pairs.write(0,scene,depth,108));
    auto* fresh=pairs.write(1,scene,depth,109);
    CHECK("new frame clears overflow and state",fresh && !fresh->sample && !fresh->conflict);
    CHECK("late prior-frame write cannot disturb new state",!pairs.write(0,scene,depth,110) && pairs.latest(1,scene));
    CHECK("prior-frame lookup never returns newer state",!pairs.latest(0,scene));
    return 0;
}

int main() {
    if (wonder_ortho_depth() || wonder_perspective_depth() || wonder_fsr_scene_pairs()) return 1;
    const double fov = 2.0 * std::atan(0.41421356), aspect = 16.0 / 9.0;
    for (int reversed = 0; reversed < 2; reversed++)
        for (double far_plane : {20000.0, (double)INFINITY}) {
            float p[16];
            perspective(p, fov, aspect, 1.0, far_plane, reversed != 0);
            fm::Camera c;
            CHECK("a perspective projection is a camera", fm::camera_from_projection(p, c));
            CHECK("the depth FSR is given is reversed: flipped where the game's is not", c.flip_depth == !reversed);
            CHECK("the near plane", near(c.near_plane, 1.0, 1e-3));
            CHECK("the far plane", std::isinf(far_plane) ? c.far_plane > 1e30f : near(c.far_plane, far_plane, 1e-2));
            CHECK("the field of view", near(c.fov_y, fov, 1e-5) && near(c.tan_half_fov_x, 0.41421356 * aspect, 1e-5));
            CHECK("the SDK's x and y factors", near(c.device_to_view_depth[2], 0.41421356 * aspect, 1e-5) &&
                                                   near(c.device_to_view_depth[3], 0.41421356, 1e-5));
            // FSR's own view distance (GetViewSpaceDepth) for the depth it is given gives the distance back
            for (double v : {1.0, 3.0, 50.0, 1000.0, 15000.0}) {
                if (v >= far_plane) continue;
                double d = stored(p, v);
                if (c.flip_depth) d = 1.0 - d;
                CHECK("FSR's view distance is the camera's", near(fm::view_distance(c, (float)d), v, 2e-2));
            }
            CHECK("the far end stays finite and positive (GetMaxDistanceInMeters)",
                  fm::view_distance(c, 0.0f) > 0.0f && std::isfinite(fm::view_distance(c, 0.0f)));
            CHECK("1 is the near plane", near(fm::view_distance(c, 1.0f), 1.0, 1e-3));
        }
    {   // the jitter on the projection (nx2/oot_jitter.py) moves neither the planes nor the field of view, once taken off
        float p[16], q[16];
        perspective(p, fov, aspect, 1.0, INFINITY, false);
        for (int i = 0; i < 16; i++) q[i] = p[i];
        q[2] += 0.0004f, q[6] -= 0.0007f;   // (P[0][2], P[1][2] as the host adds them)
        const float clip[2] = {-q[2], -q[6]};   // (the jitter as vk_fsr3_inputs.cpp reads it back: -P[0][2], -P[1][2])
        mkwvk::dlss_math::unjitter(q, clip);
        fm::Camera a, b;
        CHECK("jittered projection", fm::camera_from_projection(p, a) && fm::camera_from_projection(q, b));
        CHECK("same camera without its jitter", near(a.near_plane, b.near_plane, 1e-6) && near(a.fov_y, b.fov_y, 1e-6) &&
                                                    std::fabs(q[2]) < 1e-9f && std::fabs(q[6]) < 1e-9f);
        float px[2];
        mkwvk::dlss_math::jitter_to_pixels(clip, 1536, 864, px);
        CHECK("its jitter in FSR's render pixels: x right, y down", near(px[0], -0.0004 * 768, 1e-4) && near(px[1], -0.0007 * 432, 1e-4));
    }
    {   // what is not a scene's projection
        float p[16];
        perspective(p, fov, aspect, 1.0, 20000.0, false);
        fm::Camera c;
        float o[16];
        for (int i = 0; i < 16; i++) o[i] = p[i];
        o[14] = 0.0f, o[15] = 1.0f;   // (orthographic: a shadow map's, the HUD's)
        CHECK("not orthographic", !fm::camera_from_projection(o, c));
        for (int i = 0; i < 16; i++) o[i] = p[i];
        o[11] = 0.0f;   // (no depth range)
        CHECK("not without a depth range", !fm::camera_from_projection(o, c));
        for (int i = 0; i < 16; i++) o[i] = p[i];
        o[5] = NAN;
        CHECK("not a NaN field of view", !fm::camera_from_projection(o, c));
    }
    std::printf("fsr3 math: all checks passed\n");
    return 0;
}
