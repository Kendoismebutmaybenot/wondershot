// Wonder's ray tracing passes: what they share (docs/dev/reference/wonder-ray-tracing.md). The records are written by
// vk_rt_scene.cpp and vk_rt_passes.cpp (struct Scene, struct Instance: the same layout).
// The shape of the passes (trace, accumulate, filter) follows Longshot's (rt_ao_*, rt_gi_*; MagicBeanDev, GPL-3.0).
#extension GL_EXT_buffer_reference : require
#extension GL_EXT_buffer_reference2 : require
#extension GL_EXT_scalar_block_layout : require
#extension GL_EXT_shader_explicit_arithmetic_types_int64 : require
#extension GL_EXT_nonuniform_qualifier : require

layout(buffer_reference, scalar, buffer_reference_align = 4) readonly buffer Words { uint v[]; };
layout(buffer_reference, scalar, buffer_reference_align = 4) readonly buffer Floats { float v[]; };
layout(buffer_reference, scalar, buffer_reference_align = 4) readonly buffer Points { vec3 v[]; };

const uint kCut = 1u;           // (its alpha texture cuts holes)
const uint kLitOnce = 2u;       // (its material is known: a lit draw of it was seen)
const uint kGlowByW = 4u;       // (its glow is as strong as its surface texture's w)
const uint kNoTexture = 0xffffffffu;
const uint kNoNormal = 0x80008000u;   // (a vertex without one: its triangle's)

struct Instance {
    uint64_t points, before;    // the vertices' places now and in the frame before (its own space)
    uint64_t extra, indices;    // [normal (octahedral, 2 x 16 bit), uv (2 half floats), tangent (15 bits each, its hand)] a vertex; 32-bit indices
    vec4 now[3], then[3];       // its space to the world's, rows (then: the frame before)
    vec3 tint; uint albedo;     // (textures by their place in the frame's table)
    vec3 glow; uint glow_map;
    uint flags, alpha;
    float roughness, cut_at, push, metal;
    uint surface, relief;       // (surface: roughness, metalness and occlusion, a texture; relief: its normal map)
    vec2 uv_u, uv_v, uv_at;     // (its uv: u * uv_u + v * uv_v + uv_at)
    uint history_tag; float before_push;
    vec3 sun; uint sky;         // the light its group of the scene stands in: the sun's colour, its irradiance cube (kNoTexture: none),
    vec3 above, below;          // the light from the sky and from the ground
};
layout(buffer_reference, scalar, buffer_reference_align = 8) readonly buffer Instances { Instance v[]; };

layout(buffer_reference, scalar, buffer_reference_align = 8) readonly buffer Scene {
    mat4 world_of_clip, clip_of_world, clip_before;   // (column-major; clip z as the depth buffer's, 0 to 1)
    Instances instances;
    uint64_t lights;            // the game's local lights (0: none): a tile's count and list, then 64-byte records
    uint width, height;         // the render size
    uint low_width, low_height; // the rays'
    uint scale, frame, parts, reset;
    vec2 jitter, jitter_before; // the picture's shift, pixels
    uint ao_rays, gi_rays, refl_rays, light_rays;
    float ao_reach, gi_reach, sun_spread, sun_reach;
    float bounce, strength, layers, whole;   // (whole: 1 for a place seen from above, whose walls keep the sun out from behind too; strength: 1 the light as it is, more for deeper shade and clearer reflections; layers: how near the layers shade each other, 0 not: wrt_trace.comp)
    vec3 sun_to; uint sky;      // towards the sun; whether the first group's irradiance cube is there
    vec3 sun; uint rr;          // the first group's sun's colour; 1: rays left noisy for DLSS Ray Reconstruction (wonder_rr.h)
    vec3 above; uint spare4;    // the game's light from the sky and from the ground
    vec3 below; uint spare5;
} ;

const uint kAO = 1u, kSun = 2u, kLocal = 4u, kGI = 8u, kReflections = 16u, kEmissive = 32u;
const float kPi = 3.14159265358979;

vec2 to_oct(vec3 n) {
    n /= max(abs(n.x) + abs(n.y) + abs(n.z), 1e-9);
    return n.z >= 0.0 ? n.xy : (1.0 - abs(n.yx)) * vec2(n.x >= 0.0 ? 1.0 : -1.0, n.y >= 0.0 ? 1.0 : -1.0);
}
vec3 oct(vec2 e) {
    vec3 n = vec3(e, 1.0 - abs(e.x) - abs(e.y));
    if (n.z < 0.0) n.xy = (1.0 - abs(n.yx)) * vec2(n.x >= 0.0 ? 1.0 : -1.0, n.y >= 0.0 ? 1.0 : -1.0);
    return normalize(n);
}
// (a pixel's surface: the normal its light takes, its triangle's, its roughness)
struct Face { vec3 n, flat_n; float rough; };
uvec2 face_pack(Face f) {
    const uvec2 g = uvec2(clamp(to_oct(f.flat_n) * 0.5 + 0.5, 0.0, 1.0) * 4095.0 + 0.5);
    return uvec2(packSnorm2x16(to_oct(f.n)), g.x | g.y << 12 | uint(clamp(f.rough, 0.0, 1.0) * 255.0 + 0.5) << 24);
}
Face face_of(uvec2 w) {
    return Face(oct(unpackSnorm2x16(w.x)), oct(vec2(w.y & 4095u, w.y >> 12 & 4095u) / 4095.0 * 2.0 - 1.0), float(w.y >> 24) / 255.0);
}
// (which of the three answers the parts on ask for: the others' pictures are a texel each)
bool wanted(uint parts, int i) { return (parts & (i == 0 ? kSun | kAO | kLocal : i == 1 ? kGI | kEmissive : kReflections)) != 0u; }
// (a surface as the frames keep it: its normal; its depth, 24 bits, with the quarters of frames gathered over it)
uvec2 guide_of(vec2 oct, float z, float frames, uint tag) {
    const uvec2 n = uvec2(round(clamp(oct * 0.5 + 0.5, vec2(0), vec2(1)) * 1023.0));
    return uvec2(n.x | (n.y << 10) | ((tag & 4095u) << 20), uint(clamp(z, 0.0, 1.0) * 16777215.0) << 8 | uint(clamp(frames * 4.0 + 0.5, 0.0, 255.0)));
}
vec3 guide_normal(uvec2 g) { return oct(vec2(g.x & 1023u, (g.x >> 10) & 1023u) / 511.5 - 1.0); }
bool guide_surface(uint g, uint tag) {
    return (g >> 20) == tag;
}
float guide_depth(uvec2 g) { return float(g.y >> 8) / 16777215.0; }
float guide_frames(uvec2 g) { return float(g.y & 255u) / 4.0; }

// A surface's depth as the frames keep and compare it: always of its real place, never of where the game's draw order pushed it
// (often hundreds of units off: compared with that, no pushed surface would ever keep what it gathered)
float kept_depth(mat4 clip, vec3 place) {
    const vec4 c = clip * vec4(place, 1.0);
    return c.w > 1e-6 ? clamp(c.z / c.w, 0.0, 1.0) : -1.0;
}

uint hash(uint x) { x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15; x *= 0x846ca68bu; return x ^ (x >> 16); }
uint seed;
float rnd() { seed = seed * 747796405u + 2891336453u; uint w = ((seed >> ((seed >> 28) + 4u)) ^ seed) * 277803737u; return float((w >> 22) ^ w) * (1.0 / 4294967296.0); }
// (a low-discrepancy sequence along a Hilbert curve over the pixels, 12826 of its steps on with each frame: a pixel's own frames
// and its neighbours in one frame are both evenly spread, so that little smoothing takes the noise away)
vec2 pair(uvec2 px, uint n) {
    uint x = px.x & 63u, y = px.y & 63u, at = 0u;
    for (uint side = 32u; side > 0u; side >>= 1) {
        const uint rx = (x & side) != 0u ? 1u : 0u, ry = (y & side) != 0u ? 1u : 0u;
        at += side * side * ((3u * rx) ^ ry);
        if (ry == 0u) {
            if (rx == 1u) x = 63u - x, y = 63u - y;
            const uint t = x;
            x = y, y = t;
        }
    }
    at += 12826u * n;   // (searched for: a pixel's next 8 to 192 frames, and 16 neighbours over 6, all lie well apart)
    return vec2(uvec2(3242174889u, 2447445414u) * at >> 8) / 16777216.0;
}
mat3 basis(vec3 n) {
    const float s = n.z >= 0.0 ? 1.0 : -1.0, a = -1.0 / (s + n.z), b = n.x * n.y * a;
    return mat3(vec3(1.0 + s * n.x * n.x * a, s * b, -s * n.x), vec3(b, s + n.y * n.y * a, -n.y), n);
}
vec3 cosine(vec3 n, vec2 u) {
    const float r = sqrt(u.x), p = 2.0 * kPi * u.y;
    return normalize(basis(n) * vec3(r * cos(p), r * sin(p), sqrt(max(0.0, 1.0 - u.x))));
}
vec3 from_oct(uint w) {
    const vec2 e = unpackSnorm2x16(w);
    vec3 n = vec3(e, 1.0 - abs(e.x) - abs(e.y));
    if (n.z < 0.0) n.xy = (1.0 - abs(n.yx)) * vec2(n.x >= 0.0 ? 1.0 : -1.0, n.y >= 0.0 ? 1.0 : -1.0);
    return normalize(n);
}
vec3 place(vec4 m[3], vec3 p) { return vec3(dot(m[0], vec4(p, 1)), dot(m[1], vec4(p, 1)), dot(m[2], vec4(p, 1))); }
vec3 turn(vec4 m[3], vec3 d) { return vec3(dot(m[0].xyz, d), dot(m[1].xyz, d), dot(m[2].xyz, d)); }
float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
vec3 finite(vec3 c, float most) { return any(isnan(c)) || any(isinf(c)) ? vec3(0) : clamp(c, vec3(0), vec3(most)); }
