#include "gpu/vk/wonder_read_guard.h"
#include <map>
#include <cassert>
using mkwvk::wonder_read::Range;using mkwvk::wonder_read::covered_cpu_only;
struct P{uint64_t lo,hi;bool gpu_only=false,gpu_written=false;uint64_t direct_write_epoch=0;bool inherit_pending=false,inherit_lost=false;};
int main(){
 std::map<uint64_t,P> m;auto safe=[&](Range r){return covered_cpu_only(m,r,[](uint64_t,uint64_t){return false;});};
 assert(!safe({16,4}));m[8]={8,40};assert(safe({16,4}));assert(!safe({38,4}));
 assert(!safe({0,4})&&!safe({16,0})&&!safe({(1ull<<40)-1,2})&&!safe({1ull<<40,4})&&!safe({16,262145}));
 m[13]={13,18};m[10]={10,30};m[10].gpu_only=true;assert(!safe({16,4}));m[10].gpu_only=false;
 m[13].gpu_written=true;assert(!safe({16,4}));m[13].gpu_written=false;assert(safe({18,4}));
 m[8].direct_write_epoch=7;assert(!safe({16,4}));m[8].direct_write_epoch=0;m[8].inherit_pending=true;assert(!safe({16,4}));
 m[8].inherit_pending=false;m[8].inherit_lost=true;assert(!safe({16,4}));m[8].inherit_lost=false;assert(safe({16,4}));
 m[24]={24,31,true};assert(safe({20,4}));assert(!safe({20,5}));
}
