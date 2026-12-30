#version 450
// Wonder's object motion (wonder_motion_backend.inc): a captured mesh drawn again from the places its own vertex program
// stored, this frame's to rasterize and the frame before's to measure from.
layout(set=0,binding=0,std430) readonly buffer Now { vec4 v[]; } now;
layout(set=0,binding=1,std430) readonly buffer Before { vec4 v[]; } old;
layout(push_constant) uniform Params { vec2 size; vec2 jitter; uint nowAt; uint beforeAt; uint first; uint vertices; } p;
layout(location=0) out vec4 before;

void main(){
    const uint v = uint(gl_VertexIndex) - p.first;
    if (v >= p.vertices) {
        gl_Position = vec4(0, 0, 0, -1);
        before = vec4(0);
        return;
    }
    gl_Position = now.v[p.nowAt + v];
    before = old.v[p.beforeAt + v];
}
