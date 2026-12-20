#pragma once
#include "wonder_shape_math.h"
#include "wonder_read_guard.h"
#include "wonder_motion_target.h"
#include "vk_internal.h"
#include <array>
#include <tuple>
#include <map>
#include <mutex>
#include <memory>

namespace mkwvk { struct Texture; }
namespace mkwvk::wonder_shape {
struct Layout {
    std::array<uint32_t,3> fmt{},stride{}; uint32_t n=0;
    bool operator<(const Layout& b) const {return std::tie(n,fmt,stride)<std::tie(b.n,b.fmt,b.stride);}
};
struct Id {
    uint64_t program=0,ib=0;
    std::array<uint64_t,3> va{};
    std::array<uint32_t,3> stride{},fmt{};
    uint32_t token=0,indices=0;
    int32_t base_vertex=0,itype=0;
    bool operator<(const Id& b)const{return std::tie(program,ib,va,stride,fmt,token,indices,base_vertex,itype)<
        std::tie(b.program,b.ib,b.va,b.stride,b.fmt,b.token,b.indices,b.base_vertex,b.itype);}
};
struct Draw { Id id{}; Layout layout{}; Pose pose{}; std::shared_ptr<const Geometry> mesh; VkViewport viewport{}; VkRect2D scissor{}; };
// Enable the audited mesh pass only after paired GPU verification. Unknown draws always use image motion.
inline constexpr bool enabled() { return true; }
inline bool active() { return enabled() && targets().supported(); }
struct Entry { Draw draw; const Texture* depth; const Texture* color; bool ambiguous=false; };
using EntryMap=std::map<Id,Entry>;
struct Capture { std::mutex lock; uint64_t frame=~uint64_t(0),gen=0; EntryMap draws; std::map<Id,std::shared_ptr<const Geometry>> meshes; size_t mesh_bytes=0; };
inline Capture& capture(){static Capture c;return c;}
inline void begin_frame(Capture& c,uint64_t f,uint64_t g){
    if(f!=c.frame || g!=c.gen){c.draws.clear();c.meshes.clear();c.mesh_bytes=0;c.frame=f;c.gen=g;}
}
template<class Read> std::shared_ptr<const Geometry> snapshot_once(uint64_t f,uint64_t g,Id key,const Recipe& r,Read read){
    auto& c=capture();std::lock_guard lock(c.lock);begin_frame(c,f,g);key.token=0;
    if(auto it=c.meshes.find(key);it!=c.meshes.end())return it->second;
    if(c.meshes.size()>=12 || c.mesh_bytes>=1024*1024)return {};
    auto& entry=c.meshes[key];auto a=std::make_shared<Geometry>();
    if(!snapshot(r,read,*a))return {}; // cache even rejections for this mesh/frame
    const auto bytes=a->vertices.size()*sizeof(Vertex)+a->indices.size()*sizeof(uint16_t);
    if(bytes>1024*1024-c.mesh_bytes)return {};
    c.mesh_bytes+=bytes;entry=std::move(a);return entry;
}
inline void note(uint64_t f,uint64_t g,const Texture* d,const Texture* col,const Draw& r) {
    auto& c=capture();std::lock_guard lock(c.lock);
    begin_frame(c,f,g);
    if(c.draws.size()>=256 && !c.draws.count(r.id))return;
    auto [it,newly]=c.draws.try_emplace(r.id,Entry{r,d,col,false});
    if(!newly)it->second.ambiguous=true;
}
inline EntryMap take(uint64_t f,uint64_t g){
    auto& c=capture();EntryMap result;std::lock_guard lock(c.lock);
    if(f==c.frame && g==c.gen){result.swap(c.draws);c.meshes.clear();c.mesh_bytes=0;}
    return result;
}
} // namespace mkwvk::wonder_shape
