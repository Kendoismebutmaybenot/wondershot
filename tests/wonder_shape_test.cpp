#include "gpu/vk/wonder_shape_math.h"
#include <cassert>
#include <limits>
#include <cstdio>
using namespace mkwvk::wonder_shape;
int main(){
 assert(classify(0x0b0dfe5b5b2e62a8ull)==Kind::pipe);
 assert(classify(0xb66ea0e64a0939bfull)==Kind::rigid && classify(0)==Kind::unknown);
 assert(!verified_mesh(0xd0fd55add659129dull,4512) && !verified_mesh(0,4512));
 assert(verified_mesh(0x0b0dfe5b5b2e62a8ull,1197) && !verified_mesh(0x0b0dfe5b5b2e62a8ull,4512));
 unsigned l=0;assert(layer(31,l)&&l==31);assert(!layer(32,l)&&!layer(-1,l)&&!layer(.5,l)&&!layer(NAN,l));
 float m[max_bones*12]{},sc[3]={2,3,4},off[3]={1,2,3};
 for(unsigned i=0;i<max_bones;i++){float* b=m+12*i;b[0]=b[5]=b[10]=1;b[3]=i;b[7]=3;b[11]=9;}
 Pose a,b;assert(bake(a,m,max_bones,sc,off,-5)); assert(a.m[0]==2&&a.m[7]==11&&a.m[11]==34&&a.m[12+3]==3);
 assert(compatible(a,a));b=a;b.m[3]+=.25;assert(compatible(a,b));b.m[3]+=3;assert(!compatible(a,b));
 b=a;b.m[0]*=3;assert(!compatible(a,b));b=a;b.n--;assert(!compatible(a,b));
 m[11]=std::numeric_limits<float>::quiet_NaN();assert(!bake(a,m,max_bones,sc,off,0));
 // A stationary object must produce zero precise motion on an unjittered stationary camera.
 float unit[max_bones*12]{},identity[3]={1,1,1},origin[3]={0,0,0};
 for(unsigned k=0;k<2;++k){unit[k*12]=unit[k*12+5]=unit[k*12+10]=1;}
 unit[3]=8;unit[12+3]=12;unit[7]=4;unit[12+7]=6;
 Pose p;assert(bake(p,unit,2,identity,origin,-3));
 const float w=.25f;
 assert(p.m[3]*w+p.m[12+3]*(1.f-w)==11.f);
 assert(p.m[7]*w+p.m[12+7]*(1.f-w)==5.5f);
 assert(p.m[11]*w+p.m[12+11]*(1.f-w)==-3.f);
 assert(!bake(p,unit,0,identity,origin,0));assert(!bake(p,unit,max_bones+1,identity,origin,0));
 assert(!bake(p,unit,2,identity,origin,NAN));assert(!compatible({},{}));
 // A submission outlives mutable game arrays; normalized owned geometry must be independent.
 Recipe r; r.n=3;r.ib=100;r.elem=2;r.count=3;r.base=-1;
 for(unsigned j=0;j<3;j++){r.va[j]=200+100*j;r.stride[j]=j?2:12;r.available[j]=r.stride[j]*4;}
 uint8_t inds[12]={2,0,3,0,4,0}, ws[8]={255,0,255,0,128,127,64,191}, js[8]={0,0,0,0,2,3,9,10};
 float xyz[12]={0,0,0,1,2,3,4,5,6,7,8,10};
 auto read=[&](uint64_t at,void* dst,uint64_t n){
     const uint64_t start[4]={100,200,300,400},len[4]={sizeof inds,sizeof xyz,sizeof ws,sizeof js};
     const void* base[4]={inds,xyz,ws,js};
     for(unsigned i=0;i<4;i++)if(at>=start[i] && at-start[i]<=len[i] && n<=len[i]-(at-start[i])){
         std::memcpy(dst,(const uint8_t*)base[i]+at-start[i],(size_t)n);return true;
     }
     return false;
 };
 Geometry geom;
 // Repeated but legal indices, finite collapsed positions, and collinear mesh bytes have no coverage.
 inds[2]=inds[4]=2;assert(!snapshot(r,read,geom));inds[2]=3;inds[4]=4;
 xyz[11]=9;assert(!snapshot(r,read,geom));xyz[11]=10;
 assert(snapshot(r,read,geom));assert(geom.vertices.size()==3&&geom.indices.size()==3);
 assert(geom.indices[0]==0&&geom.indices[2]==2&&geom.vertices[1].weights[1]==127&&geom.vertices[2].joints[1]==10);
 xyz[3]=11;inds[0]=0xff;assert(geom.vertices[0].xyz[0]==1&&geom.indices[0]==0);
 assert(!snapshot(r,read,geom));inds[0]=2;
 r.available[0]-=1;assert(!snapshot(r,read,geom));r.available[0]++;
 ws[6]=65;assert(!snapshot(r,read,geom));ws[6]=64;
 js[7]=11;assert(!snapshot(r,read,geom));js[7]=10;
 r.ib=UINT64_MAX-1;assert(!snapshot(r,read,geom));r.ib=100;
 r.va[1]=UINT64_MAX-1;assert(!snapshot(r,read,geom));r.va[1]=300;
 r.base=-3;assert(!snapshot(r,read,geom));r.base=-1;
 xyz[3]=NAN;assert(!snapshot(r,read,geom));xyz[3]=11;
 r.n=1;assert(snapshot(r,read,geom)&&geom.vertices[0].weights[0]==255);
 r.n=3;r.elem=4;std::memset(inds,0,sizeof inds); inds[0]=2;inds[4]=3;inds[8]=4;
 assert(snapshot(r,read,geom));inds[10]=1;assert(!snapshot(r,read,geom));

 // Identical allocation/token/pose cannot certify a mutable GPU geometry stream stayed the same.
 // Each pair below is immutable throughout its cached lifetime, just like two real frame snapshots.
 Geometry unchanged=geom, moved=geom, rewelded=geom, reweighted=geom, rebound=geom, truncated=geom, empty;
 moved.vertices[0].xyz[0]+=.125f; std::swap(rewelded.indices[0],rewelded.indices[1]);
 std::swap(reweighted.vertices[1].weights[0],reweighted.vertices[1].weights[1]);
 rebound.vertices[1].joints[1]=10;truncated.vertices.pop_back();
 MeshContinuity same;
 assert(same.matches(geom,unchanged) && same.matches(geom,unchanged) && same.used==1);
 assert(!same.matches(geom,moved) && !same.matches(geom,rewelded));
 assert(!same.matches(geom,reweighted) && !same.matches(geom,rebound));
 assert(!same.matches(geom,truncated) && !same.matches(empty,empty));
 std::array<Geometry,25> too_many;MeshContinuity bounded;
 for(size_t k=0;k<too_many.size();k++){too_many[k]=geom;assert(bounded.matches(geom,too_many[k])==(k<24));}
 assert(bounded.used==24 && bounded.matches(geom,too_many[0]));

 // A failed build never leaves a reusable previous pose. Keep only small, finite, unambiguous handoffs.
 assert(!bake(p,nullptr,1,identity,origin,0)&&p.n==0);
 assert(!bake(p,unit,1,nullptr,origin,0)&&p.n==0);
 assert(!bake(p,unit,1,identity,nullptr,0)&&p.n==0);
 assert(bake(p,unit,1,identity,origin,0));
 Pose prior=p,now=p;now.n=prior.n=max_bones+1;assert(!compatible(now,prior));
 prior=now=p;now.m[0]=-1;assert(!compatible(now,prior));
 now=p;now.m[0]=now.m[1]=now.m[2]=0;assert(!compatible(now,prior));
 now=p;now.m[3]+=2;assert(compatible(now,prior));now.m[3]+=.001f;assert(!compatible(now,prior));
 now=p;now.m[7]=std::numeric_limits<float>::infinity();assert(!compatible(now,prior));
 now=p;now.m[5]=NAN;assert(!compatible(now,prior));
 now=p;now.m[0]=.70710677f;now.m[1]=.70710677f;now.m[4]=-.70710677f;now.m[5]=.70710677f;
 assert(compatible(now,prior));
 puts("Shape identity, per-layer transforms, missing history and recycled/unstable matrices: passed.");
}
