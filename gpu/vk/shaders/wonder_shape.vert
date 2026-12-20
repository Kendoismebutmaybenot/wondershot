#version 450
layout(location=0) in vec3 position;
#ifdef TWO_WEIGHTS
layout(location=1) in vec2 weights;
layout(location=2) in uvec2 joints;
#endif
layout(set=0,binding=0,std430) readonly buffer Scene { vec4 row[]; } s;
layout(push_constant) uniform Params { uint pose; uint n; uint minusW; uint unused; } p;
layout(location=0) out vec4 before;
vec4 transform4(uint start,vec4 a){return vec4(dot(s.row[start],a),dot(s.row[start+1],a),dot(s.row[start+2],a),dot(s.row[start+3],a));}
vec3 transform3(uint start,vec4 a){return vec3(dot(s.row[start],a),dot(s.row[start+1],a),dot(s.row[start+2],a));}
vec3 world(uint start,vec4 a){
#ifdef TWO_WEIGHTS
    return weights.x*transform3(start+3*joints.x,a)+weights.y*transform3(start+3*joints.y,a);
#else
    return transform3(start,a);
#endif
}
void main(){
#ifdef TWO_WEIGHTS
    if(any(greaterThanEqual(joints,uvec2(p.n))) || abs(weights.x+weights.y-1.0)>.00002){
        gl_Position=vec4(0,0,0,-1);before=vec4(0);return;
    }
#endif
    vec4 a=vec4(position,1.0);
    vec4 clip=transform4(0,vec4(world(p.pose,a),1.));
    before=transform4(4,vec4(world(p.pose+3*p.n,a),1.));
    // The native dynamic viewport is negative-height (top-left output); add current sample jitter in that viewport.
    gl_Position=vec4(clip.xy,p.minusW!=0u?.5*(clip.z+clip.w):clip.z,clip.w);
}
