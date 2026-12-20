// Included in vk_draw.cpp after the definitions of the submitted-memory and draw-state helpers.
static void collect_wonder_shape(const NvnState& s,const Program& p,const DrawArgs& d,const Targets& at,
                                 const BufferRef& ib,const VkViewport& vp,const VkRect2D& sc) {
    using namespace wonder_shape;
    const auto kind=classify(code_key(p));
    if(kind==Kind::unknown || !wonder_active() || !active() || !ib || !at.n || !at.color[0] || !at.depth ||
       at.n!=2 || at.color_format[0]!=VK_FORMAT_B10G11R11_UFLOAT_PACK32 || at.depth_format!=VK_FORMAT_D24_UNORM_S8_UINT ||
       at.depth->samples!=VK_SAMPLE_COUNT_1_BIT || !s.ds.dt || s.ds.dw || s.color.blend_en ||
       s.depth_near!=0.f || s.depth_far!=1.f || d.prim!=NVN_DRAW_PRIMITIVE_TRIANGLES ||
       d.instances!=1 || d.base_instance || d.count<3 || d.count>12000 || d.count%3 || d.itype<1 || d.itype>2 ||
       d.indirect || d.mesh || !d.indexed || p.mesh || p.fallback || at.width<=0 || at.height<=0 ||
       (at.width|(at.height<<16))!=(uint32_t)wonder_render_size() || vp.width!=(float)at.width ||
       vp.height!=-(float)at.height || vp.minDepth!=0.f || vp.maxDepth!=1.f || !sc.extent.width || !sc.extent.height) return;
    const bool pipe=kind==Kind::pipe;
    if(!verified_mesh(code_key(p),d.count))return;
    const auto& shape=s.ubo[0][1];const auto& layerTable=s.ubo[0][4];const auto& skel=s.ubo[0][5];
    if(!shape.addr || shape.size!=256 || !layerTable.addr || layerTable.size!=2304 || s.ubo[0][0].size!=3136 ||
       (pipe && (!skel.addr || skel.size!=528)))return;
    Draw r;
    r.id.program=code_key(p);r.id.ib=d.ibuf;r.id.itype=d.itype;r.id.indices=d.count;r.id.base_vertex=d.base_vertex;
    r.viewport=vp;r.scissor=sc;r.layout.n=pipe?3:1;
    if(ib.size<(uint64_t)d.count*(1u<<d.itype))return;
    Recipe recipe;recipe.ib=d.ibuf;recipe.count=d.count;recipe.elem=1u<<d.itype;recipe.base=d.base_vertex;recipe.n=r.layout.n;
    constexpr unsigned attrs[3]={0,4,6};
    for(unsigned i=0;i<r.layout.n;i++){
        if(attrs[i]>=(unsigned)s.nvattr)return;
        const auto a=*reinterpret_cast<const nvn_va_st*>(&s.vattr[attrs[i]]);
        if(a.stream>=15 || s.vstream[a.stream].divisor)return;
        const auto& stream=s.vbuf[a.stream];const uint32_t stride=s.vstream[a.stream].stride;
        const uint32_t off=a.offset&0x3fff;
        const VkFormat f=supported_vertex_format(vertex_format(a.fmt));
        const bool ok=i==0?(f==VK_FORMAT_R32G32B32_SFLOAT||f==VK_FORMAT_R32G32B32A32_SFLOAT):
                      i==1?(f==VK_FORMAT_R8G8_UNORM||f==VK_FORMAT_R8G8B8A8_UNORM):
                           (f==VK_FORMAT_R8G8_UINT||f==VK_FORMAT_R8G8B8A8_UINT);
        if(!ok || !stream.address || !stream.size || !stride || stride>128 || off>=stride || off>=stream.size)return;
        if(stream.address>UINT64_MAX-off)return;
        r.id.stride[i]=r.layout.stride[i]=stride;r.id.fmt[i]=r.layout.fmt[i]=(uint32_t)f;
        r.id.va[i]=recipe.va[i]=stream.address+off; recipe.stride[i]=stride;recipe.available[i]=stream.size-off;
    }
    // Validate every source before the first submitted read, even on a geometry-cache hit.
    // The complete uniform ranges are small and have already been checked against the audited layouts.
    // Validating the layer table's base and size before doing offset arithmetic excludes wrapping addresses.
    wonder_read::Range inputs[8]={{recipe.ib,(uint64_t)recipe.count*recipe.elem},
                                 {shape.addr,shape.size},{layerTable.addr,layerTable.size}};
    size_t input_count=3;
    if(pipe)inputs[input_count++]={skel.addr,skel.size};
    for(unsigned i=0;i<r.layout.n;i++)inputs[input_count++]={recipe.va[i],recipe.available[i]};
    if(!wonder_motion_cpu_sources(inputs,input_count))return;
    float b[36],scale[3],offset[3],bones[max_bones*12];
    if(!memory_read_as_submitted(shape.addr,b,sizeof b) || bits(b[12])!=(pipe?2u:0u))return;
    unsigned li; if(!layer(b[35],li) || !memory_read_as_submitted(layerTable.addr+1152+16*li,scale,sizeof scale) ||
                                  !memory_read_as_submitted(layerTable.addr+1664+16*li,offset,sizeof offset))return;
    if(pipe && !memory_read_as_submitted(skel.addr,bones,sizeof bones))return;
    if(!bake(r.pose,pipe?bones:b,pipe?max_bones:1,scale,offset,b[32]))return;
    r.id.token=bits(b[19]); if(!r.id.token) return;
    const auto frame=texture_frame_no(),generation=texture_destroy_generation();
    r.mesh=snapshot_once(frame,generation,r.id,recipe,memory_read_as_submitted);
    if(r.mesh)note(frame,generation,at.depth,at.color[0],r);
}
