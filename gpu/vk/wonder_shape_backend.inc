// Included in vk_temporal.cpp after the existing Vulkan helpers. No game object or guest memory is modified.
namespace {
struct WonderShapeVK {
    using Key=std::pair<wonder_shape::Layout,bool>;
    std::map<Key,VkPipeline> pipelines;
    VkDescriptorSetLayout descriptors=VK_NULL_HANDLE; VkPipelineLayout layout=VK_NULL_HANDLE;
    struct Old { wonder_shape::Pose pose; std::shared_ptr<const wonder_shape::Geometry> mesh; };
    std::map<wonder_shape::Id,Old> previous;
    uint64_t frame=~uint64_t(0),generation=0;
    const Texture *depth=nullptr,*color=nullptr;
};
WonderShapeVK& wshape(){static WonderShapeVK x;return x;}
void wonder_shape_drop(){
    auto& s=wshape();auto pipes=std::move(s.pipelines);auto layout=s.layout;auto set=s.descriptors;
    s.layout=VK_NULL_HANDLE;s.descriptors=VK_NULL_HANDLE;s.frame=~uint64_t(0);s.previous.clear();
    if(layout||set||!pipes.empty())later([pipes=std::move(pipes),layout,set]{
        for(auto& it:pipes)if(it.second)vkDestroyPipeline(dev.device,it.second,nullptr);
        if(layout)vkDestroyPipelineLayout(dev.device,layout,nullptr);
        if(set)vkDestroyDescriptorSetLayout(dev.device,set,nullptr);
    });
}
VkPipeline shape_pipeline(const wonder_shape::Layout& layout,bool debug){
    auto& s=wshape();auto key=WonderShapeVK::Key{layout,debug};
    if(auto i=s.pipelines.find(key);i!=s.pipelines.end())return i->second;
    if(s.pipelines.size()>=24)return {};
    auto& out=s.pipelines[key]; // Failure is cached; the frame stays on camera/optical flow.
    if(!s.layout){
        const VkShaderStageFlags VF=VK_SHADER_STAGE_VERTEX_BIT|VK_SHADER_STAGE_FRAGMENT_BIT;
        const VkDescriptorSetLayoutBinding b[]={{0,VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1,VF,nullptr},
          {1,VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER,1,VK_SHADER_STAGE_FRAGMENT_BIT,nullptr}};
        VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dl.flags=VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR;dl.bindingCount=2;dl.pBindings=b;
        if(!s.descriptors&&vkCreateDescriptorSetLayout(dev.device,&dl,nullptr,&s.descriptors)!=VK_SUCCESS)return {};
        VkPushConstantRange pr{VK_SHADER_STAGE_VERTEX_BIT,0,16};
        VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pi.setLayoutCount=1;pi.pSetLayouts=&s.descriptors;pi.pushConstantRangeCount=1;pi.pPushConstantRanges=&pr;
        if(vkCreatePipelineLayout(dev.device,&pi,nullptr,&s.layout)!=VK_SUCCESS)return {};
    }
    const auto v=layout.n==3?BUILTIN_SPV(WONDER_SHAPE_SKIN_VERT_SPV):BUILTIN_SPV(WONDER_SHAPE_RIGID_VERT_SPV);
    const auto f=debug?BUILTIN_SPV(WONDER_SHAPE_DEBUG_FRAG_SPV):BUILTIN_SPV(WONDER_SHAPE_FRAG_SPV);
    VkShaderModule mod[2]{};const BuiltinSpv code[]={v,f};IntelDriverGate gate;
    for(int i=0;i<2;i++){
        VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        ci.pCode=code[i].code;ci.codeSize=code[i].size;
        if(extern_guarded_shader_module(&ci,&mod[i])!=VK_SUCCESS){if(i)vkDestroyShaderModule(dev.device,mod[0],nullptr);return {};}
    }
    VkPipelineShaderStageCreateInfo sh[2]{};
    for(int i=0;i<2;i++){sh[i]={VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};sh[i].stage=i?VK_SHADER_STAGE_FRAGMENT_BIT:VK_SHADER_STAGE_VERTEX_BIT;sh[i].pName="main";sh[i].module=mod[i];}
    VkVertexInputBindingDescription bind{0,sizeof(wonder_shape::Vertex),VK_VERTEX_INPUT_RATE_VERTEX};
    const VkVertexInputAttributeDescription attr[]={{0,0,VK_FORMAT_R32G32B32_SFLOAT,0},{1,0,VK_FORMAT_R8G8_UNORM,12},
        {2,0,VK_FORMAT_R8G8_UINT,14}};
    VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    vi.vertexBindingDescriptionCount=1;vi.vertexAttributeDescriptionCount=layout.n;vi.pVertexBindingDescriptions=&bind;vi.pVertexAttributeDescriptions=attr;
    VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};ia.topology=VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};vp.viewportCount=vp.scissorCount=1;
    VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode=VK_POLYGON_MODE_FILL;rs.cullMode=VK_CULL_MODE_NONE;rs.lineWidth=1.;
    VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};ms.rasterizationSamples=VK_SAMPLE_COUNT_1_BIT;
    VkPipelineColorBlendAttachmentState ba[2]{};
    // Identical masks avoid requiring independentBlend on devices without it. RG output ignores B/A.
    ba[0].colorWriteMask=ba[1].colorWriteMask=15;
    VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};cb.attachmentCount=debug?2:1;cb.pAttachments=ba;
    const VkDynamicState ds[]={VK_DYNAMIC_STATE_VIEWPORT,VK_DYNAMIC_STATE_SCISSOR};VkPipelineDynamicStateCreateInfo di{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};di.dynamicStateCount=2;di.pDynamicStates=ds;
    const VkFormat fmts[]={VK_FORMAT_R16G16_SFLOAT,VK_FORMAT_R16G16B16A16_SFLOAT};VkPipelineRenderingCreateInfo ri{VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
    ri.colorAttachmentCount=cb.attachmentCount;ri.pColorAttachmentFormats=fmts;
    VkGraphicsPipelineCreateInfo g{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};g.pNext=&ri;g.stageCount=2;g.pStages=sh;g.pVertexInputState=&vi;
    g.pInputAssemblyState=&ia;g.pViewportState=&vp;g.pRasterizationState=&rs;g.pMultisampleState=&ms;g.pColorBlendState=&cb;g.pDynamicState=&di;g.layout=s.layout;
    if(extern_guarded_graphics(VK_NULL_HANDLE,&g,&out)!=VK_SUCCESS)out=VK_NULL_HANDLE;
    for(auto m:mod)vkDestroyShaderModule(dev.device,m,nullptr);
    return out;
}
// Prewarm must be able to clear every Wonder input. Only the color and motion images can also be
// replay attachments. The normal gameplay pass can reuse either set of images without reallocating.
bool make_wonder_target(VkCommandBuffer cmd, Image& im, VkFormat format, uint32_t w, uint32_t h,
                               bool overlay_target, VkImageUsageFlags required = 0) {
    auto usage = [required](bool overlay) -> VkImageUsageFlags {
        return required | (overlay ? VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT : 0u);
    };
    return wonder_shape::targets().prepare(overlay_target && wonder_shape::enabled(), im,
        [&](const Image& live, bool overlay) {
            return live.image && live.format == format && live.width == w && live.height == h &&
                   (usage(overlay) & ~live.extra) == 0;
        },
        [&](Image& replacement, bool overlay) {
            return make_image(cmd, replacement, format, w, h, usage(overlay));
        },
        [](Image& old) { drop_image(old); });
}
int wonder_shape_overlay(VkCommandBuffer cmd,const Texture* depth,const Texture* scene,VkImageView dv,unsigned w,unsigned h,
                         const wonder_camera::Sample& nowCam,const wonder_camera::Sample& oldCam,const float* jitter,
                         bool canUseHistory,bool debug) {
    if(!wonder_shape::active())return 0;
    auto& s=wshape();auto& t=st();const auto frame=texture_frame_no(),gen=texture_destroy_generation();
    auto entries=wonder_shape::take(frame,gen);
    const bool ok=canUseHistory && nowCam.valid && oldCam.valid && nowCam.minus_w==oldCam.minus_w &&
                  s.frame+1==frame && s.generation==gen && s.color==scene && s.depth==depth;
    auto previous=std::move(s.previous);s.previous.clear();s.frame=frame;s.generation=gen;s.depth=depth;s.color=scene;
    if(!nowCam.valid || !scene || !depth)return 0;
    std::vector<float> data(36,0);std::memcpy(data.data(),nowCam.vp,64);std::memcpy(data.data()+16,oldCam.vp,64);
    data[32]=(float)w;data[33]=(float)h;data[34]=jitter[0];data[35]=jitter[1];
    struct Upload {BufferRef vb{},ib{};}; std::map<const wonder_shape::Geometry*,Upload> uploaded;
    struct Item {const wonder_shape::Draw* draw;unsigned offset;VkPipeline pipeline;Upload geometry;};
    wonder_shape::MeshContinuity meshHistory;
    std::vector<Item> items;
    for(auto& [id,e]:entries){
        const auto& d=e.draw;
        if(e.ambiguous || !d.mesh || e.depth!=depth || e.color!=scene || d.viewport.width!=(float)w || d.viewport.height!=-(float)h ||
           std::abs(d.viewport.x-jitter[0])>.01f || std::abs(d.viewport.y-((float)h+jitter[1]))>.01f)continue;
        const auto& a=d.pose;s.previous.emplace(id,WonderShapeVK::Old{a,d.mesh});
        auto it=previous.find(id);
        if(!ok || it==previous.end() || !wonder_shape::compatible(a,it->second.pose) ||
           !it->second.mesh || !meshHistory.matches(*d.mesh,*it->second.mesh))continue;
        const VkPipeline pl=shape_pipeline(d.layout,debug);if(!pl)continue;
        auto [ui,newMesh]=uploaded.try_emplace(d.mesh.get());
        if(newMesh){
            auto& u=ui->second;const auto& mesh=*d.mesh;
            if(mesh.vertices.empty()||mesh.indices.size()!=id.indices)continue;
            u.vb=stream_copy(mesh.vertices.data(),mesh.vertices.size()*sizeof(wonder_shape::Vertex));
            u.ib=stream_copy(mesh.indices.data(),mesh.indices.size()*sizeof(uint16_t));
        }
        const auto& upload=ui->second;
        if(!upload.vb||!upload.ib||upload.vb.size<d.mesh->vertices.size()*sizeof(wonder_shape::Vertex)||
           upload.ib.size<d.mesh->indices.size()*sizeof(uint16_t)||(upload.ib.offset&1u)||(upload.vb.offset&3u))continue;
        const auto offset=(unsigned)data.size()/4;
        data.insert(data.end(),a.m.begin(),a.m.begin()+a.n*12);
        data.insert(data.end(),it->second.pose.m.begin(),it->second.pose.m.begin()+a.n*12);
        items.push_back({&d,offset,pl,upload});
    }
    if(items.empty())return 0;
    const BufferRef buffer=stream_copy(data.data(),data.size()*sizeof(float));if(!buffer)return 0;
    full_barrier(cmd);
    VkRenderingAttachmentInfo a[2]{};for(int i=0;i<(debug?2:1);i++){
        a[i]={VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};a[i].imageView=i?t.color.view:t.motion.view;
        a[i].imageLayout=VK_IMAGE_LAYOUT_GENERAL;a[i].loadOp=VK_ATTACHMENT_LOAD_OP_LOAD;a[i].storeOp=VK_ATTACHMENT_STORE_OP_STORE;
    }
    VkRenderingInfo ri{VK_STRUCTURE_TYPE_RENDERING_INFO};ri.renderArea={{0,0},{w,h}};ri.layerCount=1;ri.colorAttachmentCount=debug?2:1;ri.pColorAttachments=a;
    vkCmdBeginRendering(cmd,&ri);
    VkDescriptorBufferInfo bi{buffer.buffer,buffer.offset,buffer.size};VkDescriptorImageInfo ii{t.point,dv,VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet writes[2]{};
    for(int i=0;i<2;i++){writes[i]={VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};writes[i].dstBinding=i;writes[i].descriptorCount=1;}
    writes[0].descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;writes[0].pBufferInfo=&bi;
    writes[1].descriptorType=VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER;writes[1].pImageInfo=&ii;
    vkCmdPushDescriptorSetKHR(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,s.layout,0,2,writes);
    VkPipeline bound=VK_NULL_HANDLE;
    for (auto& it:items){
        const auto& r=*it.draw;
        if(bound!=it.pipeline){bound=it.pipeline;vkCmdBindPipeline(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,bound);}
        vkCmdSetViewport(cmd,0,1,&r.viewport);vkCmdSetScissor(cmd,0,1,&r.scissor);
        vkCmdBindVertexBuffers2(cmd,0,1,&it.geometry.vb.buffer,&it.geometry.vb.offset,&it.geometry.vb.size,nullptr);
        vkCmdBindIndexBuffer(cmd,it.geometry.ib.buffer,it.geometry.ib.offset,VK_INDEX_TYPE_UINT16);
        const uint32_t push[4]={it.offset,r.pose.n,nowCam.minus_w?1u:0u,0};
        vkCmdPushConstants(cmd,s.layout,VK_SHADER_STAGE_VERTEX_BIT,0,sizeof push,push);
        vkCmdDrawIndexed(cmd,r.id.indices,1,0,0,0);
    }
    vkCmdEndRendering(cmd);full_barrier(cmd);descriptors_disturbed();
    // Once per type, not per frame: lets a gameplay report distinguish real native vectors
    // from the valid camera/image fallback on an unsupported format, title or draw.
    static bool logged[2]{};
    if (!logged[0] || !logged[1]) for (const auto& item : items) {
        const bool skinned = item.draw->pose.n > 1;
        if (!logged[skinned]) {
            logf("vk: Wonder DLSS native %s object motion active", skinned ? "skinned" : "rigid");
            logged[skinned] = true;
        }
    }
    return (int)items.size();
}
} // namespace
