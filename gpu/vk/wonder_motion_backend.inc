// Included in vk_temporal.cpp after the existing Vulkan helpers. Draws the frame's captured meshes (wonder_motion_draw.inc)
// over the camera's motion, from their own places. No game object or guest memory is read.
namespace {
struct WonderMotionVK {
    VkPipeline pipelines[8]{};   // (debug, count, exact)
    bool failed[8]{};
    VkDescriptorSetLayout descriptors = VK_NULL_HANDLE;
    VkPipelineLayout layout = VK_NULL_HANDLE;
    VkBuffer counted = VK_NULL_HANDLE;   // (RX_VK_WONDER_MV=count: one frame in 600, a word a pixel)
    VmaAllocation counted_memory = nullptr;
    uint32_t* counted_map = nullptr;
    uint64_t counted_at = 0, told = 0;
    size_t counted_pixels = 0, sampled = 0;
} wmv;
Image wmv_exact;                     // (R8: the pixels of the last pass that took a mesh's own motion)
uint64_t wmv_exact_frame = ~0ull;    // (the frame it is of)
void wonder_motion_drop() {
    auto s = wmv;
    wmv = {};
    drop_image(wmv_exact);
    wmv_exact_frame = ~0ull;
    if (s.layout || s.descriptors || s.counted)
        later([s] {
            for (VkPipeline p : s.pipelines)
                if (p) vkDestroyPipeline(dev.device, p, nullptr);
            if (s.layout) vkDestroyPipelineLayout(dev.device, s.layout, nullptr);
            if (s.descriptors) vkDestroyDescriptorSetLayout(dev.device, s.descriptors, nullptr);
            if (s.counted) destroy_buffer(s.counted, s.counted_memory);
        });
    auto& st = wonder_motion::state();
    std::lock_guard lock(st.lock);
    st.tracker.forget(), st.movement.forget(), st.known.clear();
}
VkPipeline wonder_motion_pipeline(bool debug, bool count, bool exact) {
    const int which = (debug ? 1 : 0) | (count ? 2 : 0) | (exact ? 4 : 0);
    auto& out = wmv.pipelines[which];
    if (out || wmv.failed[which]) return out;
    wmv.failed[which] = true;   // (until it is made: a failure stays, and the frame keeps the camera's motion)
    if (!wmv.layout) {
        const VkShaderStageFlags V = VK_SHADER_STAGE_VERTEX_BIT, F = VK_SHADER_STAGE_FRAGMENT_BIT;
        const VkDescriptorSetLayoutBinding b[] = {{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, V, nullptr},
                                                  {1, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, V, nullptr},
                                                  {2, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, F, nullptr},
                                                  {3, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, F, nullptr}};
        VkDescriptorSetLayoutCreateInfo dl{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dl.flags = VK_DESCRIPTOR_SET_LAYOUT_CREATE_PUSH_DESCRIPTOR_BIT_KHR, dl.bindingCount = 4, dl.pBindings = b;
        if (!wmv.descriptors && vkCreateDescriptorSetLayout(dev.device, &dl, nullptr, &wmv.descriptors) != VK_SUCCESS) return out;
        const VkPushConstantRange pr{V | F, 0, 32};
        VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pi.setLayoutCount = 1, pi.pSetLayouts = &wmv.descriptors, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &pr;
        if (vkCreatePipelineLayout(dev.device, &pi, nullptr, &wmv.layout) != VK_SUCCESS) return out;
    }
    const BuiltinSpv code[2] = {BUILTIN_SPV(WONDER_MOTION_VERT_SPV),
                                count ? BUILTIN_SPV(WONDER_MOTION_COUNT_FRAG_SPV)
                                : debug ? BUILTIN_SPV(WONDER_MOTION_DEBUG_FRAG_SPV)
                                : exact ? BUILTIN_SPV(WONDER_MOTION_EXACT_FRAG_SPV) : BUILTIN_SPV(WONDER_MOTION_FRAG_SPV)};
    VkShaderModule mod[2]{};
    IntelDriverGate gate;
    for (int i = 0; i < 2; i++) {
        VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        ci.pCode = code[i].code, ci.codeSize = code[i].size;
        if (extern_guarded_shader_module(&ci, &mod[i]) != VK_SUCCESS) {
            if (i) vkDestroyShaderModule(dev.device, mod[0], nullptr);
            return out;
        }
    }
    VkPipelineShaderStageCreateInfo sh[2]{};
    for (int i = 0; i < 2; i++) {
        sh[i] = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
        sh[i].stage = i ? VK_SHADER_STAGE_FRAGMENT_BIT : VK_SHADER_STAGE_VERTEX_BIT, sh[i].pName = "main", sh[i].module = mod[i];
    }
    VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
    VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
    ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
    vp.viewportCount = vp.scissorCount = 1;
    VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
    rs.polygonMode = VK_POLYGON_MODE_FILL, rs.cullMode = VK_CULL_MODE_NONE, rs.lineWidth = 1.f;
    VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
    ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
    VkPipelineColorBlendAttachmentState ba[2]{};
    ba[0].colorWriteMask = ba[1].colorWriteMask = 15;   // (identical: no independentBlend needed. RG output ignores B/A)
    VkPipelineColorBlendStateCreateInfo cb{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
    cb.attachmentCount = debug || exact ? 2 : 1, cb.pAttachments = ba;
    const VkDynamicState ds[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
    VkPipelineDynamicStateCreateInfo di{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
    di.dynamicStateCount = 2, di.pDynamicStates = ds;
    const VkFormat fmts[] = {VK_FORMAT_R16G16_SFLOAT, exact ? VK_FORMAT_R8_UNORM : VK_FORMAT_R16G16B16A16_SFLOAT};
    VkPipelineRenderingCreateInfo ri{VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
    ri.colorAttachmentCount = cb.attachmentCount, ri.pColorAttachmentFormats = fmts;
    VkGraphicsPipelineCreateInfo g{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
    g.pNext = &ri, g.stageCount = 2, g.pStages = sh, g.pVertexInputState = &vi, g.pInputAssemblyState = &ia;
    g.pViewportState = &vp, g.pRasterizationState = &rs, g.pMultisampleState = &ms, g.pColorBlendState = &cb;
    g.pDynamicState = &di, g.layout = wmv.layout;
    if (extern_guarded_graphics(VK_NULL_HANDLE, &g, &out) != VK_SUCCESS) out = VK_NULL_HANDLE;
    for (auto m : mod) vkDestroyShaderModule(dev.device, m, nullptr);
    wmv.failed[which] = !out;
    return out;
}
// Prewarm must be able to clear every Wonder input. Only the color and motion images can also be
// replay attachments. The normal gameplay pass can reuse either set of images without reallocating.
bool make_wonder_target(VkCommandBuffer cmd, Image& im, VkFormat format, uint32_t w, uint32_t h,
                               bool overlay_target, VkImageUsageFlags required = 0) {
    auto usage = [required](bool overlay) -> VkImageUsageFlags {
        return required | (overlay ? VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT : 0u);
    };
    return wonder_shape::targets().prepare(overlay_target, im,
        [&](const Image& live, bool overlay) {
            return live.image && live.format == format && live.width == w && live.height == h &&
                   (usage(overlay) & ~live.extra) == 0;
        },
        [&](Image& replacement, bool overlay) {
            return make_image(cmd, replacement, format, w, h, usage(overlay));
        },
        [](Image& old) { drop_image(old); });
}
/// The motion of this frame's captured meshes into the motion image (and in debug its picture). history: the camera's
/// motion of the frame before is known (no cut, no gap)
int wonder_motion_overlay(VkCommandBuffer cmd, const Texture* depth, VkImageView dv, unsigned w, unsigned h, const float* jitter,
                          bool history, bool debug) {
    using namespace wonder_motion;
    if (!wonder_shape::targets().supported() || !depth) return 0;
    const CpuTime spent;
    auto& s = st();
    auto& m = state();
    std::lock_guard lock(m.lock);
    const uint64_t frame = texture_frame_no();
    if (m.tracker.frame != frame) return 0;   // (nothing captured this frame)
    Slot& now = m.slot[frame % 3];
    const Slot& old = m.slot[(frame + 2) % 3];
    const bool count = asked("count");
    struct Draw { const Item* item; uint32_t before; };
    static std::vector<Draw> draws;
    static std::vector<VkBufferCopy> copies;
    draws.clear(), copies.clear();
    for (const auto& [key, held] : m.tracker.now) {
        const Item& i = held.item;
        if (i.rt_at != kNoRt) copies.push_back({i.rt_at, (VkDeviceSize)i.capture.at * 16, (VkDeviceSize)(i.capture.vertices + 1) * 16});
        Refusal why = Refusal::none;
        const auto* prev = m.tracker.pair(key, held, why, [](const Item& a, const Item& b) { return compare(a.capture, b.capture); });
        if (!prev) {
            m.refused[(size_t)why]++;
            continue;
        }
        if (!history || old.frame + 1 != frame || i.depth != depth->image || i.viewport.width != (float)w ||
            i.viewport.height != -(float)h || std::abs(i.viewport.x - jitter[0]) > .01f ||
            std::abs(i.viewport.y - ((float)h + jitter[1])) > .01f)
            continue;
        draws.push_back({&i, prev->item.capture.at});
    }
    // (the ray tracer's captures, kept here too: its own are written over next frame)
    if (!copies.empty() && now.places && rt::bent_buffer()) {
        full_barrier(cmd);
        vkCmdCopyBuffer(cmd, rt::bent_buffer(), now.places, (uint32_t)copies.size(), copies.data());
        m.copied += (uint32_t)copies.size();
    }
    if (asked("log") && frame >= wmv.told + 600) {
        wmv.told = frame;
        logf("vk: wonder motion: %u captured, %u drawn last frame; over 600 frames %u still, %u no room, refused new %u twice %u "
             "shape %u jumped %u", m.captured, (unsigned)draws.size(), m.still, m.full, m.refused[1], m.refused[2], m.refused[3],
             m.refused[4]);
        logf("vk: wonder motion: %.3f ms of the render thread a frame", CpuTime::ns / 600e6);
        CpuTime::ns = 0;
        m.still = m.full = 0;
        for (auto& r : m.refused) r = 0;
    }
    m.captured = 0;
    // (read a few frames after the sampled one, when the GPU is done with it)
    if (wmv.sampled && frame >= wmv.counted_at + 8) {
        invalidate_mapped(wmv.counted_memory, wmv.sampled * 4);
        size_t exact = 0, holes = 0;
        for (size_t i = 0; i < wmv.sampled; i++) {
            const uint32_t seen = wmv.counted_map[i];
            exact += seen & 1, holes += (seen & 3) == 2;
        }
        logf("vk: wonder motion: of a frame's %zu visible mesh pixels %zu exact, %zu left on image motion", exact + holes, exact, holes);
        wmv.sampled = 0;
    }
    if (draws.empty() || !now.places || !old.places) return 0;
    const size_t pixels = (size_t)w * h;
    if (count && wmv.counted_pixels < pixels) {
        if (wmv.counted) later([b = wmv.counted, mem = wmv.counted_memory] { destroy_buffer(b, mem); });
        wmv.counted = VK_NULL_HANDLE, wmv.counted_map = nullptr, wmv.counted_pixels = wmv.sampled = 0;
        void* map = nullptr;
        if (create_buffer_cached(pixels * 4, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT, wmv.counted,
                                 wmv.counted_memory, &map))
            wmv.counted_map = (uint32_t*)map, wmv.counted_pixels = pixels;
    }
    const bool sample = count && !debug && wmv.counted_map && !wmv.sampled && frame >= wmv.counted_at + 600;
    // (frame generation asks which pixels have a mesh's own motion: wonder_fg_motion.comp)
    const bool exact = !debug && !sample && wonder_fg::capture_active() &&
                       make_image(cmd, wmv_exact, VK_FORMAT_R8_UNORM, w, h, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT);
    const VkPipeline pipeline = wonder_motion_pipeline(debug, sample, exact);
    if (!pipeline) return 0;
    if (sample) {
        vkCmdFillBuffer(cmd, wmv.counted, 0, pixels * 4, 0);
        wmv.sampled = pixels, wmv.counted_at = frame;
    }
    full_barrier(cmd);
    GprofSpan timed(cmd, "wonder motion");   // (RX_VK_PASS_TIMING=1)
    VkRenderingAttachmentInfo a[2]{};
    const uint32_t targets = debug || exact ? 2 : 1;
    for (uint32_t i = 0; i < targets; i++) {
        a[i] = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
        a[i].imageView = !i ? s.motion.view : exact ? wmv_exact.view : s.color.view;
        a[i].imageLayout = VK_IMAGE_LAYOUT_GENERAL, a[i].loadOp = i && exact ? VK_ATTACHMENT_LOAD_OP_CLEAR : VK_ATTACHMENT_LOAD_OP_LOAD, a[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    }
    VkRenderingInfo ri{VK_STRUCTURE_TYPE_RENDERING_INFO};
    ri.renderArea = {{0, 0}, {w, h}}, ri.layerCount = 1, ri.colorAttachmentCount = targets, ri.pColorAttachments = a;
    vkCmdBeginRendering(cmd, &ri);
    const VkDescriptorBufferInfo bn{now.places, 0, VK_WHOLE_SIZE}, bo{old.places, 0, VK_WHOLE_SIZE},
        bc{wmv.counted ? wmv.counted : now.places, 0, VK_WHOLE_SIZE};
    const VkDescriptorImageInfo ii{s.point, dv, VK_IMAGE_LAYOUT_GENERAL};
    VkWriteDescriptorSet writes[4]{};
    for (int i = 0; i < 4; i++) {
        writes[i] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        writes[i].dstBinding = i, writes[i].descriptorCount = 1, writes[i].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    }
    writes[0].pBufferInfo = &bn, writes[1].pBufferInfo = &bo, writes[3].pBufferInfo = &bc;
    writes[2].descriptorType = VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, writes[2].pImageInfo = &ii;
    vkCmdPushDescriptorSetKHR(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, wmv.layout, 0, sample ? 4 : 3, writes);
    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline);
    for (const Draw& d : draws) {
        const Item& i = *d.item;
        vkCmdSetViewport(cmd, 0, 1, &i.viewport);
        vkCmdSetScissor(cmd, 0, 1, &i.scissor);
        vkCmdBindIndexBuffer(cmd, m.indices, i.indices_at, i.index_size == 4 ? VK_INDEX_TYPE_UINT32 : VK_INDEX_TYPE_UINT16);
        const struct { float size[2], jitter[2]; uint32_t now, before, first, vertices; } push{
            {(float)w, (float)h}, {jitter[0], jitter[1]}, i.capture.at, d.before, i.capture.first, i.capture.vertices};
        static_assert(sizeof push == 32);
        vkCmdPushConstants(cmd, wmv.layout, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof push, &push);
        vkCmdDrawIndexed(cmd, i.count, 1, 0, i.base, 0);
    }
    vkCmdEndRendering(cmd);
    full_barrier(cmd);
    descriptors_disturbed();
    if (exact) wmv_exact_frame = frame;
    static bool told;
    if (!told) told = true, logf("vk: Wonder object motion active (%u meshes)", (unsigned)draws.size());
    return (int)draws.size();
}
/// This frame's pixels with a mesh's own motion; null: none was drawn
VkImageView wonder_motion_exact() { return wmv_exact_frame == texture_frame_no() ? wmv_exact.view : VK_NULL_HANDLE; }
} // namespace
