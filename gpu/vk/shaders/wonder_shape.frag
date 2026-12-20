#version 450
layout(location=0) in vec4 before;
layout(location=0) out vec2 motion;
#ifdef DEBUG_OUTPUT
layout(location=1) out vec4 visual;
#endif
layout(set=0,binding=0,std430) readonly buffer Scene { vec4 row[]; } s;
layout(set=0,binding=1) uniform sampler2D visibleDepth;
void main(){
    float z=texelFetch(visibleDepth,ivec2(gl_FragCoord.xy),0).r;
    // D24 quantization, not float bit distance: reject other surfaces, even behind an opaque actor.
    if(isnan(z)||abs(z-gl_FragCoord.z)>4.0/16777215.0||before.w<=1e-6) discard;
    vec4 dims=s.row[8]; // render size in xy; current jitter in render pixels, right/down
    vec2 oldUV=vec2(.5+.5*before.x/before.w,.5-.5*before.y/before.w);
    vec2 mv=oldUV*dims.xy-(gl_FragCoord.xy-dims.zw);
    if(any(isnan(mv))||any(isinf(mv))||any(greaterThan(abs(mv),dims.xy*.25))) discard;
    motion=mv;
#ifdef DEBUG_OUTPUT
    visual=vec4(clamp(.18+mv/22.,0.,1.),.18+min(length(mv)/10.,.8),1.);
#endif
}
