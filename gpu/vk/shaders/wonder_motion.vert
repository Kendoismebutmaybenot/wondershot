#version 450
// Wonder's object motion (wonder_motion_backend.inc): a captured mesh drawn again from the places its own vertex program
// stored, this frame's to rasterize and the frame before's to measure from.
layout(set=0,binding=0,std430) readonly buffer Now { vec4 v[]; } now;
layout(set=0,binding=1,std430) readonly buffer Before { vec4 v[]; } old;
layout(set=0,binding=4,std430) readonly buffer Links { uint v[]; } links;   // (each piece's number the frame before)
layout(push_constant) uniform Params {
    vec2 size; vec2 jitter;
    uint nowAt, beforeAt, first, vertices, beforeFirst, beforeVertices;
    uint nowStride, beforeStride, nowInstances, beforeInstances, nowInstBase, beforeInstBase;
    uint each, linksAt;   // (a batch whose pieces changed their number: vertices a piece; 0 none)
} p;
layout(location=0) out vec4 before;

void main(){
    // (the overlay draws with first instance 0: gl_InstanceIndex here is the draw's local instance number)
    const uint inst = uint(gl_InstanceIndex);
    const uint v = uint(gl_VertexIndex) - p.first;
    if (inst >= p.nowInstances || v >= p.vertices) {
        gl_Position = vec4(0, 0, 0, -1);
        before = vec4(0);
        return;
    }
    gl_Position = now.v[p.nowAt + inst * p.nowStride + v];
    // (the frame before may have named another vertex range or another instance window of the same mesh: places are indexed
    // by absolute vertex and instance number, and a vertex or instance it did not hold is poisoned)
    const uint absInst = inst + uint(p.nowInstBase);
    const uint wasInst = absInst - uint(p.beforeInstBase);
    uint was = uint(gl_VertexIndex) - p.beforeFirst;
    if (p.each != 0u) {
        const uint piece = links.v[p.linksAt + v / p.each];
        was = piece == ~0u ? ~0u : piece * p.each + v % p.each;
    }
    before = wasInst < p.beforeInstances && was < p.beforeVertices
                 ? old.v[p.beforeAt + wasInst * p.beforeStride + was]
                 : vec4(1e30, 1e30, 1e30, 1e-30);
}
