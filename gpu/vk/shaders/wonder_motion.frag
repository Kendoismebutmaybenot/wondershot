#version 450
// The motion of the captured mesh at this pixel, where it is the surface the picture shows: the scene's depth says so. A
// mesh another one covers, or anything drawn differently the second time, writes nothing and keeps the camera's motion.
layout(location=0) in vec4 before;
layout(location=0) out vec2 motion;
#ifdef DEBUG_OUTPUT
layout(location=1) out vec4 visual;
#endif
#ifdef EXACT_OUTPUT
layout(location=1) out vec4 exact;   // (frame generation's: this pixel's motion is a mesh's own)
#endif
layout(push_constant) uniform Params {
    vec2 size; vec2 jitter;
    uint nowAt, beforeAt, first, vertices, beforeFirst, beforeVertices;
    uint nowStride, beforeStride, nowInstances, beforeInstances, nowInstBase, beforeInstBase;
    uint each, linksAt;
} p;
layout(set=0,binding=2) uniform sampler2D visibleDepth;
#ifdef COUNT_PIXELS
layout(set=0,binding=3,std430) buffer Count { uint seen[]; } count;   // one word a pixel
#endif

void main(){
    const float z = texelFetch(visibleDepth, ivec2(gl_FragCoord.xy), 0).r;
    const float off = abs(z - gl_FragCoord.z);
#ifdef COUNT_PIXELS
    // (1: taken. 2: close but not, a hole unless another fragment here is taken. 4: another surface is in front)
    atomicOr(count.seen[uint(gl_FragCoord.y) * uint(p.size.x) + uint(gl_FragCoord.x)],
             off <= 4.0 / 16777215.0 ? 1u : off <= 256.0 / 16777215.0 ? 2u : 4u);
#endif
    // (D24 quantization, not float bit distance)
    if (isnan(z) || off > 4.0 / 16777215.0 || before.w <= 1e-6) discard;
    const vec2 uv = vec2(0.5 + 0.5 * before.x / before.w, 0.5 - 0.5 * before.y / before.w);
    const vec2 mv = uv * p.size - (gl_FragCoord.xy - p.jitter);
    // (more than a quarter of the picture in one frame is a jump, not motion)
    if (any(isnan(mv)) || any(isinf(mv)) || any(greaterThan(abs(mv), p.size * 0.25))) discard;
    motion = mv;
#ifdef EXACT_OUTPUT
    exact = vec4(1.0);
#endif
#ifdef DEBUG_OUTPUT
    // (each mesh in its own flat colour, brighter the faster: what has exact vectors, and where its outline is)
    const float hue = fract(float(p.vertices * 2654435761u + p.first * 40503u) / 4294967296.0);
    const vec3 rgb = clamp(abs(fract(hue + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
    visual = vec4(rgb * (0.55 + min(length(mv) / 20.0, 0.45)), 1.0);
#endif
}
