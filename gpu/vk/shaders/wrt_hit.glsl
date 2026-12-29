// A ray's hit on the scene: its surface, and the light that leaves it. Needs `tlas`, `maps`, `skies` and `scene` (Scene).
struct Hit { vec3 at, normal, flat_normal, share; vec2 uv; uvec3 corner; uint which; float far; };

uvec3 corners(Instance i, uint prim) {
    Words w = Words(i.indices);
    return uvec3(w.v[prim * 3u], w.v[prim * 3u + 1u], w.v[prim * 3u + 2u]);
}
vec2 uv_at(Instance i, uvec3 c, vec3 b) {
    Words e = Words(i.extra);
    const vec2 t = unpackHalf2x16(e.v[c.x * 3u + 1u]) * b.x + unpackHalf2x16(e.v[c.y * 3u + 1u]) * b.y + unpackHalf2x16(e.v[c.z * 3u + 1u]) * b.z;
    return t.x * i.uv_u + t.y * i.uv_v + i.uv_at;
}
vec3 bary(vec2 b) { return vec3(1.0 - b.x - b.y, b); }
// A cone is supplied by the caller from the projected receiver footprint.
float cutout_footprint;
float level_of(Instance i, uvec3 c, uint map, float wide);
/// A candidate on a surface with holes: whether it is solid there
bool solid(uint which, uint prim, vec2 b) {
    const Instance i = scene.instances.v[which];
    if ((i.flags & kCut) == 0u || i.alpha == kNoTexture) return true;
    const uint map = i.alpha & 0xffffffu;
    const uvec3 c = corners(i, prim);
    const float lod = cutout_footprint > 0.0 ? level_of(i, c, map, cutout_footprint) : 0.0;
    const vec4 t = textureLod(maps[nonuniformEXT(map)], uv_at(i, c, bary(b)), lod);
    return t[(i.alpha >> 24) & 3u] >= i.cut_at;
}
// (a ray through more holes than this has met enough of them: no pixel may hold the GPU up)
#define PROCEED(q) \
    for (int met = 0; met < 256 && rayQueryProceedEXT(q); met++) \
        if (rayQueryGetIntersectionTypeEXT(q, false) == gl_RayQueryCandidateIntersectionTriangleEXT && \
            solid(rayQueryGetIntersectionInstanceCustomIndexEXT(q, false), rayQueryGetIntersectionPrimitiveIndexEXT(q, false), \
                  rayQueryGetIntersectionBarycentricsEXT(q, false))) \
            rayQueryConfirmIntersectionEXT(q);

/// Whether a ray is one: a number that is none, or a way that leads nowhere, may keep the GPU for good
bool a_ray(vec3 from, vec3 to) { return all(lessThan(abs(from), vec3(1e7))) && all(lessThan(abs(to), vec3(1e5))) && dot(to, to) > 1e-8; }
/// 1 when nothing is in the way
float clear_to(vec3 from, vec3 to, float reach) {
    if (!a_ray(from, to) || !(reach > 0.0)) return 1.0;
    rayQueryEXT q;
    rayQueryInitializeEXT(q, tlas, gl_RayFlagsTerminateOnFirstHitEXT | gl_RayFlagsCullBackFacingTrianglesEXT, 1u, from, 0.0, to, reach);
    PROCEED(q)
    return rayQueryGetIntersectionTypeEXT(q, true) == gl_RayQueryCommittedIntersectionNoneEXT ? 1.0 : 0.0;
}
/// The sun's: a shadow fades out with the way to what casts it. The scenery is layers lit each for itself: a wall a screen away
/// that stands in the sun's way in depth is no part of the picture's light
float sunlit(vec3 from, vec3 to) {
    if (!a_ray(from, to)) return 1.0;
    rayQueryEXT q;
    // (a whole place's hollow pieces, as a bridge's sides, close on each other: not a line of light between them)
    rayQueryInitializeEXT(q, tlas, scene.whole > 0.5 ? 0u : gl_RayFlagsCullBackFacingTrianglesEXT, 1u, from, scene.whole > 0.5 ? 0.02 : 0.0, to, scene.sun_reach);
    PROCEED(q)
    if (rayQueryGetIntersectionTypeEXT(q, true) == gl_RayQueryCommittedIntersectionNoneEXT) return 1.0;
    return smoothstep(0.4, 1.0, rayQueryGetIntersectionTEXT(q, true) / scene.sun_reach);
}
bool describe_hit(uint which, uint primitive, vec2 uv, float dist, vec3 to, out Hit h) {
    h.which = which;
    h.far = dist;
    const Instance i = scene.instances.v[h.which];
    const uvec3 c = corners(i, primitive);
    const vec3 b = bary(uv);
    Points p = Points(i.points);
    const vec3 a0 = place(i.now, p.v[c.x]), a1 = place(i.now, p.v[c.y]), a2 = place(i.now, p.v[c.z]);
    h.at = a0 * b.x + a1 * b.y + a2 * b.z;
    Words e = Words(i.extra);
    const vec3 n = from_oct(e.v[c.x * 3u]) * b.x + from_oct(e.v[c.y * 3u]) * b.y + from_oct(e.v[c.z * 3u]) * b.z;
    h.flat_normal = cross(a1 - a0, a2 - a0);
    const float l = length(h.flat_normal);
    h.flat_normal = l > 1e-12 ? h.flat_normal / l : -to;
    if (dot(h.flat_normal, to) > 0.0) h.flat_normal = -h.flat_normal;
    h.normal = e.v[c.x * 3u] == kNoNormal ? vec3(0) : turn(i.now, n);
    h.normal = dot(h.normal, h.normal) > 1e-12 ? normalize(h.normal) : h.flat_normal;
    if (dot(h.normal, h.flat_normal) < 0.0) h.normal = -h.normal;
    h.uv = uv_at(i, c, b), h.corner = c, h.share = b;
    return true;
}

/// (mask 2: what the game drew, for the picture's own surfaces, whichever side)
bool closest_as(uint how, vec3 from, vec3 to, float reach, uint mask, out Hit h) {
    if (!a_ray(from, to) || !(reach > 0.0)) return false;
    rayQueryEXT q;
    rayQueryInitializeEXT(q, tlas, how, mask, from, 0.0, to, reach);
    PROCEED(q)
    if (rayQueryGetIntersectionTypeEXT(q, true) == gl_RayQueryCommittedIntersectionNoneEXT) return false;
    return describe_hit(rayQueryGetIntersectionInstanceCustomIndexEXT(q, true), rayQueryGetIntersectionPrimitiveIndexEXT(q, true),
                        rayQueryGetIntersectionBarycentricsEXT(q, true), rayQueryGetIntersectionTEXT(q, true), to, h);
}

// Recovery for a raster receiver: depth is the center of this search, not
// its far end. A transparent leaf in front of the depth-tested ground is
// not a hit. If raster/texture LODs disagree, trust raster coverage only
// within a subpixel uncertainty of the depth that was actually written.
bool receiver_better(float error, float best, float pixel_slack, bool covered) {
    return error < best && (covered || error <= pixel_slack);
}
bool receiver_near_depth(vec3 seen, vec3 to, float wide, float pixel_slack, out Hit h) {
    vec3 from = seen - to * wide;
    if (!a_ray(from, to)) return false;
    rayQueryEXT q;
    // Report even normally opaque surfaces; confirming a front hit would
    // shorten the ray before the surface closest to the raster depth.
    rayQueryInitializeEXT(q, tlas, gl_RayFlagsNoOpaqueEXT, 2u, from, 0.0, to, 2.0 * wide);
    float best = wide + 1e-5, dist = 0.0;
    uint id = 0u, prim = 0u; vec2 uv = vec2(0); bool found = false;
    for (int met = 0; met < 256 && rayQueryProceedEXT(q); ++met) {
        if (rayQueryGetIntersectionTypeEXT(q, false) != gl_RayQueryCandidateIntersectionTriangleEXT) continue;
        float t = rayQueryGetIntersectionTEXT(q, false), err = abs(t - wide);
        if (err >= best) continue;
        uint i = rayQueryGetIntersectionInstanceCustomIndexEXT(q, false);
        uint p = rayQueryGetIntersectionPrimitiveIndexEXT(q, false);
        vec2 b = rayQueryGetIntersectionBarycentricsEXT(q, false);
        if (!receiver_better(err, best, pixel_slack, solid(i, p, b))) continue;
        best = err; dist = t; id = i; prim = p; uv = b; found = true;
    }
    if (!found) return false;
    return describe_hit(id, prim, uv, dist, to, h);
}

bool closest(vec3 from, vec3 to, float reach, uint mask, out Hit h) {
    return closest_as(mask == 2u ? 0u : gl_RayFlagsCullBackFacingTrianglesEXT, from, to, reach, mask, h);
}

/// The level of a texture of n texels where one of them covers `wide` of the world, over the hit's triangle
float level_of(Instance i, uvec3 c, uint map, float wide) {
    Points p = Points(i.points);
    Words e = Words(i.extra);
    const vec3 a0 = place(i.now, p.v[c.x]);
    const float world = length(cross(place(i.now, p.v[c.y]) - a0, place(i.now, p.v[c.z]) - a0));
    const vec2 t0 = unpackHalf2x16(e.v[c.x * 3u + 1u]), t1 = unpackHalf2x16(e.v[c.y * 3u + 1u]) - t0, t2 = unpackHalf2x16(e.v[c.z * 3u + 1u]) - t0;
    const float turned = abs(i.uv_u.x * i.uv_v.y - i.uv_u.y * i.uv_v.x);
    const vec2 n = vec2(textureSize(maps[nonuniformEXT(map)], 0));
    return max(0.5 * log2(max(abs(t1.x * t2.y - t1.y * t2.x) * turned * n.x * n.y / max(world, 1e-12) * wide * wide, 1e-9)), 0.0);
}
/// The hit's normal with its material's relief, as the game's programs have it
vec3 relief_at(Hit h, float wide) {
    const Instance i = scene.instances.v[h.which];
    Words e = Words(i.extra);
    const uvec3 w = uvec3(e.v[h.corner.x * 3u + 2u], e.v[h.corner.y * 3u + 2u], e.v[h.corner.z * 3u + 2u]);
    if (i.relief == kNoTexture || w.x == 0u) return h.normal;
    vec3 t = vec3(0);
    for (int k = 0; k < 3; k++) t += oct(vec2(w[k] & 32767u, w[k] >> 15 & 32767u) / 32767.0 * 2.0 - 1.0) * h.share[k];
    t = turn(i.now, t);
    t -= h.normal * dot(h.normal, t);
    if (dot(t, t) < 1e-10) return h.normal;
    t = normalize(t);
    const vec3 b = cross(h.normal, t) * ((w.x & 1u << 30) != 0u ? -1.0 : 1.0);
    const vec2 r = textureLod(maps[nonuniformEXT(i.relief)], h.uv, level_of(i, h.corner, i.relief, wide)).xy;
    return normalize(t * r.x + b * r.y + h.normal * sqrt(max(1.0 - dot(r, r), 0.0025)));
}

// ---- the game's local lights (its forward shaders' tiles: 16 x 9 over the picture, each a count and a list of record numbers) ----
struct Lamp { vec3 colour, to; float far; };
bool lamp_at(uint record, vec3 p, vec3 n, out Lamp l) {
    Floats f = Floats(scene.lights);
    const uint o = record * 16u;
    const vec3 d = vec3(f.v[o + 4u], f.v[o + 5u], f.v[o + 6u]) - p;
    const vec3 flat_d = vec3(d.xy, d.z * (1.0 - f.v[o + 7u]));   // (its reach squashed in depth, as the game has it)
    const float r = length(flat_d);
    l.to = normalize(flat_d);
    const float cone = clamp(dot(-l.to, vec3(f.v[o + 8u], f.v[o + 9u], f.v[o + 10u])) * f.v[o + 14u] + f.v[o + 15u], 0.0, 1.0);
    const float fall = clamp(r * f.v[o + 12u] + f.v[o + 13u], 0.0, 1.0);
    const float deep = clamp(6.0 - abs(d.z) * 0.05, 0.0, 1.0);
    const float size = f.v[o + 11u];
    const float at = cone * cone * (3.0 - 2.0 * cone) * fall * fall * (3.0 - 2.0 * fall) * deep;
    const float near = 1.4 / (r / max(size, 1e-6) + 1.4);
    l.colour = vec3(f.v[o], f.v[o + 1u], f.v[o + 2u]) * at * near * near * max(dot(n, l.to), 0.0);
    l.far = length(d);
    l.to = d / max(l.far, 1e-6);
    return at > 0.0 && l.far > 1e-4;
}
/// One light of the tile's, chosen by what it gives the surface: with `all` its share is what is seen of them all (the choice's
/// expectation of its visibility is exactly shadowed over unshadowed)
bool pick_lamp(uvec2 px, vec3 p, vec3 n, out Lamp got, out float all) {
    all = 0.0;
    if (scene.lights == 0ul) return false;
    Words w = Words(scene.lights);
    const uvec2 t = min(px * uvec2(16u, 9u) / uvec2(scene.width, scene.height), uvec2(15u, 8u));
    const uint tile = (t.x + t.y * 16u) * 64u;   // (256 bytes a tile, in words)
    const uint n_lamps = min(w.v[tile + 2049u], 60u);
    bool any_got = false;
    for (uint k = 0u; k < n_lamps; k++) {
        Lamp l;
        if (!lamp_at(w.v[tile + k * 4u + 2048u], p, n, l)) continue;
        const float weight = luma(l.colour);
        if (weight <= 0.0) continue;
        all += weight;
        if (rnd() * all < weight) got = l, any_got = true;
    }
    return any_got;
}

vec3 albedo_of(Instance i, Hit h) {
    if (i.albedo == kNoTexture) return i.tint;
    // (a bounced ray stands for a wide cone: what it hits needs no fine detail)
    return clamp(textureLod(maps[nonuniformEXT(i.albedo)], h.uv, level_of(i, h.corner, i.albedo, 0.02 + h.far * 0.1)).rgb * i.tint, vec3(0), vec3(0.95));
}
vec3 glow_at(Instance i, Hit h) {
    vec3 g = i.glow;
    if (g == vec3(0)) return g;
    const float wide = 0.02 + h.far * 0.05;
    if (i.glow_map != kNoTexture) g *= textureLod(maps[nonuniformEXT(i.glow_map)], h.uv, level_of(i, h.corner, i.glow_map, wide)).rgb;
    if ((i.flags & kGlowByW) != 0u) g *= textureLod(maps[nonuniformEXT(i.surface)], h.uv, level_of(i, h.corner, i.surface, wide)).a;
    return g;
}
/// The light around a surface, as its own group of the scene has it (terrain, characters, objects and backdrops each have theirs)
vec3 around(Instance i, vec3 n) {
    vec3 light = mix(i.below, i.above, n.y * 0.5 + 0.5) / kPi;
    if (i.sky != kNoTexture) light += max(textureLod(skies[nonuniformEXT(i.sky)], vec3(n.x, n.y, -n.z), 0.0).rgb, vec3(0));
    return light;
}
/// The light leaving a hit towards the ray's start: the sun and one local light, both shadowed, the game's ambient light, its glow
vec3 leaving(uvec2 px, Hit h) {
    const Instance i = scene.instances.v[h.which];
    const vec3 from = h.at + h.flat_normal * 0.01;
    vec3 light = vec3(0);
    const float d = dot(h.normal, scene.sun_to);
    if (d > 0.0 && dot(h.flat_normal, scene.sun_to) > 0.0) light += i.sun * d / kPi * sunlit(from, scene.sun_to);
    light += around(i, h.normal);
    Lamp l;
    float all;
    if (pick_lamp(px, h.at, h.normal, l, all)) light += l.colour * all / max(luma(l.colour), 1e-6) / kPi * clear_to(from, l.to, l.far - 0.02);
    vec3 c = albedo_of(i, h) * light;
    if ((scene.parts & kEmissive) != 0u) {
        c += glow_at(i, h);
    }
    return finite(c, 32.0);
}
