// Included in vk_draw.cpp: what a draw of Wonder's is to the ray tracer (vk_rt.h). Its depth prepass is the scene; at the first
// lit draw over it the light is traced; the lit draws take their programs' copies that read it.
struct RtUse {
    rt::Lit* lit = nullptr;       // (a lit program's draw into the scene)
    Program* program = nullptr;   // (to draw with in the game's place, its pipeline made)
    PipeEntry* pipe = nullptr;
    VkDescriptorSet set = VK_NULL_HANDLE;   // (its second set)
    uint32_t offsets[2]{}, n_offsets = 0;
};

static bool rt_scene_target(const NvnState& s, const Targets& at) {
    return at.n && at.color[0] && at.depth && at.color_format[0] == VK_FORMAT_B10G11R11_UFLOAT_PACK32 &&
           // (the second where the GPU has no 24-bit depth, as AMD's)
           (at.depth_format == VK_FORMAT_D24_UNORM_S8_UINT || at.depth_format == VK_FORMAT_D32_SFLOAT_S8_UINT) && at.samples == VK_SAMPLE_COUNT_1_BIT && !at.depth_level && !at.depth_layer &&
           s.ds.dt && !s.color.blend_en && s.depth_near == 0.f && s.depth_far == 1.f && s.ubo[0][0].addr &&
           s.ubo[0][0].size == wonder_camera::block_size;
}

/// The draw's geometry as it stands bound. false: a kind the scene does not take
static bool rt_mesh_of(const NvnState& s, const DrawArgs& d, rt::Mesh& m) {
    if (d.prim != NVN_DRAW_PRIMITIVE_TRIANGLES || !d.indexed || d.indirect || d.mesh || d.instances > 1 || d.count < 3 || !d.ibuf ||
        d.itype < 1 || d.itype > 2)
        return false;
    const auto attribute = [&](int i, rt::Attribute& a) {
        if (i >= s.nvattr) return;
        const nvn_va_st v = *reinterpret_cast<const nvn_va_st*>(&s.vattr[i]);
        const VkFormat f = vertex_format(v.fmt);
        if (f == VK_FORMAT_UNDEFINED || v.stream >= 15 || !s.vbuf[v.stream].address || s.vstream[v.stream].divisor) return;
        a = {s.vbuf[v.stream].address + (v.offset & 0x3fff), s.vstream[v.stream].stride, f};
    };
    attribute(0, m.place), attribute(1, m.normal), attribute(2, m.tangent), attribute(4, m.weight), attribute(6, m.joint), attribute(8, m.uv);
    if (!m.place.at || !m.place.stride) return false;
    m.two_sided = s.poly.cull != NVN_FACE_FRONT && s.poly.cull != NVN_FACE_BACK;
    m.turned = (s.poly.front == NVN_FRONT_FACE_CW) != (s.poly.cull == NVN_FACE_FRONT);
    m.index = d.ibuf, m.index_size = 1u << d.itype, m.count = (uint32_t)d.count / 3 * 3, m.base_vertex = d.base_vertex;
    m.base_instance = d.base_instance;
    const auto& object = s.ubo[0][1];
    int k = 2;
    while (k < 15 && !(s.ubo[0][k].addr && s.ubo[0][k].size == 0x900)) k++;
    if (k == 15 || !object.addr) return false;
    m.layers = s.ubo[0][k].addr, m.extra = s.ubo[0][k + 1].addr, m.extra_size = s.ubo[0][k + 1].size;
    if (object.size == 0x260) {   // (a batch: small pieces, each with a record)
        m.batch = true;
        return m.normal.at && m.extra && m.extra_size > 96 && m.extra_size <= 0x10000;
    }
    if (object.size != 0x100 || !memory_read_as_submitted(object.addr, m.object, sizeof m.object)) return false;
    const uint32_t influences = rt::word(m.object[12]);
    if (influences > 4) return false;
    if (influences && (!m.extra || m.extra_size < 48 || m.extra_size > 0x4000 || !m.joint.at || (influences > 1 && !m.weight.at))) return false;
    return true;
}

/// A program's copy has a second set: the traced light's, or the bent places'
static bool rt_layout(Program& v, VkDescriptorSetLayout second) {
    if (v.layout) return true;
    ensure_layout(v);
    const VkDescriptorSetLayout sets[2] = {v.set_layout, second};
    if (!v.layout || !sets[1]) return false;
    const VkPushConstantRange range{v.push_stages, 0, kPushSize};
    VkPipelineLayoutCreateInfo pi{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    pi.setLayoutCount = 2, pi.pSetLayouts = sets, pi.pushConstantRangeCount = 1, pi.pPushConstantRanges = &range;
    VkPipelineLayout two = VK_NULL_HANDLE;
    vkCreatePipelineLayout(dev.device, &pi, nullptr, &two);
    vkDestroyPipelineLayout(dev.device, v.layout, nullptr);
    v.layout = two;
    return two != VK_NULL_HANDLE;
}
/// Its pipeline for the draw's state, built on a worker: null until it is there (the game's own program draws meanwhile). Not
/// graphics_pipeline: that notes what play meets for the next start, by programs the program cache can give back
static PipeEntry* rt_pipeline(const Program& v, const NvnState& s, const Targets& at, VkPrimitiveTopology topo) {
    static std::unordered_map<uint64_t, std::unique_ptr<PipeEntry>> made;
    auto& e = made[pipeline_key(v, s, at, topo)];
    if (!e) {
        e = std::make_unique<PipeEntry>();
        pcache_init();
        struct Job { PipeEntry* e; const Program* p; NvnState s; Targets at; VkPrimitiveTopology topo; };
        auto job = std::make_shared<Job>(Job{e.get(), &v, s, at, topo});
        jobs_push([job] {
            job->e->pipeline = build_graphics(*job->p, job->s, job->at, job->topo);
            job->e->ready.store(true, std::memory_order_release);
        }, false, &e->ready, [job]() noexcept { job->e->ready.store(true, std::memory_order_release); });
    }
    return e->ready.load(std::memory_order_acquire) && e->pipeline.load(std::memory_order_acquire) ? e.get() : nullptr;
}

static rt::Picture rt_picture(VkImageView view) {
    for (const auto& [v, t] : rt_views.seen)
        if (v == view) return {t, t->image, t->gpu, view};
    return {};
}
static VkImageView rt_view_at(uint32_t binding) {
    for (const VkWriteDescriptorSet& w : dw().writes)
        if (w.dstBinding == binding && w.descriptorType == VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER) return w.pImageInfo[0].imageView;
    return VK_NULL_HANDLE;
}

/// (RX_VK_RT_LOG) Why a frame keeps the game's own light, a line each reason and 600 frames
static void rt_why(const char* why, const float* b = nullptr) {
    static const bool log = env_on("RX_VK_RT_LOG");
    static std::unordered_map<const char*, uint64_t> said;
    if (!log) return;
    uint64_t& last = said[why];
    if (last && texture_frame_no() < last + 600) return;
    last = texture_frame_no();
    logf("vk: rt: frame %llu not traced: %s", (unsigned long long)last, why);
    if (b) logf("vk: rt: its size %g %g, projection %g %g %g %g | %g %g %g %g | %g %g %g %g | %g %g %g %g", b[72], b[73], b[28], b[29], b[30], b[31], b[32],
                b[33], b[34], b[35], b[36], b[37], b[38], b[39], b[40], b[41], b[42], b[43]);
}

static void rt_trace_now(VkCommandBuffer cmd, CmdBound& cb, const NvnState& s, const Targets& at, const rt::Lit& lit) {
    static uint64_t tried_frame = ~0ull;
    if (tried_frame == texture_frame_no()) return;
    tried_frame = texture_frame_no();
    rt::FrameInput in;
    in.depth = at.depth, in.width = at.width, in.height = at.height;
    float block[wonder_camera::sample_bytes / 4];
    if (!memory_read_as_submitted(s.ubo[0][0].addr, block, sizeof block)) return rt_why("its camera is not there");
    if (!wonder_camera::read(block, at.width, at.height, host->depth_minus_w() != 0, in.camera, true)) return rt_why("a camera of another kind", block);
    VkViewport vp{0, 0, (float)at.width, -(float)at.height, 0, 1};
    if (wonder_active()) wonder_jitter(vp, at.width, at.height), in.jitter[0] = vp.x, in.jitter[1] = vp.y;
    const auto& environment = s.ubo[1][lit.environment];
    if (!environment.addr || environment.size < sizeof in.environment ||
        !memory_read_as_submitted(environment.addr, in.environment, sizeof in.environment))
        return rt_why("its environment's light is not there");
    static std::vector<uint8_t> lights;
    if (lit.lights >= 0)
        if (const auto& l = s.ubo[1][lit.lights]; l.addr && l.size >= 8192 + 144 * 256) {
            lights.resize(std::min<size_t>(l.size, 0x10000));
            if (memory_read_as_submitted(l.addr, lights.data(), lights.size())) in.lights = lights.data(), in.lights_size = lights.size();
        }
    // (its irradiance cube: known from the lit draws of the frame before, rt_note)
    in.sky = rt::sky_picture.value;
    end_pass(cmd);
    // (noisy for Ray Reconstruction or gathered and smoothed: chosen here, once a frame)
    in.rr = wonder_rr_choose(at.depth, at.width, at.height);
    if (!rt::trace(cmd, in)) rt_why("the tracer took none of it");
    if (in.rr && !rt::traced_rr(at.depth)) wonder_rr_withdraw();
    descriptors_disturbed();
    cb.reset();
}

/// Before the draw's pipeline is looked up
static RtUse rt_before(VkCommandBuffer cmd, CmdBound& cb, const NvnState& s, const Program& p, const Targets& at, const DrawArgs& d,
                       VkPrimitiveTopology topo) {
    RtUse use;
    if (p.mesh || p.fallback || p.compute) return use;
    if (!at.n && at.depth && s.ds.dw && s.ds.dt && at.width == at.height && s.ubo[0][0].size == wonder_camera::block_size) {
        rt::Mesh m;   // (the sun's shadow map)
        if (rt_mesh_of(s, d, m)) rt::scene_caster(m);
        return use;
    }
    // (Ray Reconstruction is told what was there before anything see-through: kept at the frame's first blended draw)
    const auto opaque = [&] {
        if (at.depth && at.n && s.color.blend_en && rt::opaque_wanted(at.depth, at.color[0])) end_pass(cmd), rt::keep_opaque(cmd, at.color[0]);
    };
    opaque();
    if (rt::view() && at.depth && at.n && s.color.blend_en && rt::traced(at.depth) && at.color[0])   // (diag: over the opaque scene)
        end_pass(cmd), rt::show(cmd, at.color[0]);
    if (!rt_scene_target(s, at)) return use;
    if (s.ds.dw) {   // (the depth prepass)
        rt::Mesh m;
        if (!rt_mesh_of(s, d, m)) return use;
        rt::Bend* b = rt::bend_of(p);
        if (b->state.load(std::memory_order_acquire) == 1 && rt_layout(*b->program, rt::bent_layout()))
            if (PipeEntry* e = rt_pipeline(*b->program, s, at, topo); e && rt::scene_bent(m, use.set, use.offsets))
                use.program = b->program.get(), use.pipe = e, use.n_offsets = 2;
        rt::scene_draw(at.depth, m);
        return use;
    }
    rt::Lit* l = rt::lit_of(p);
    if (l->state.load(std::memory_order_acquire) != 1) return use;
    use.lit = l;
    rt_trace_now(cmd, cb, s, at, *l);
    opaque();   // (the frame's first lit draw may be a blended one)
    if (!rt::traced(at.depth) || !rt_layout(*l->program, rt::light_layout())) return use;
    use.set = rt::light_set();
    if (PipeEntry* e = rt_pipeline(*l->program, s, at, topo)) use.program = l->program.get(), use.pipe = e;
    // (a noisy frame's draw also writes its material's guides, by its other copy once that is there. That copy tests depth and
    // stencil before it shades: not for a draw that writes either and cuts holes. Lit draws here write no depth and do not blend)
    if (rt::traced_rr(at.depth) && !(l->cuts && s.ds.st))
        if (Program* g = rt::lit_guided(*l, p); g && rt_layout(*g, rt::guide_layout()))
            if (PipeEntry* e = rt_pipeline(*g, s, at, topo)) use.program = g, use.pipe = e, use.set = rt::guide_set();
    return use;
}

/// After the draw's descriptors are made: what it says of its mesh
static void rt_note(const NvnState& s, const DrawArgs& d, const Program& p, const rt::Lit& l, bool same_pictures) {
    rt::Mesh m;
    if (!rt_mesh_of(s, d, m)) return;
    // (descriptors kept from the draw before: so are the pictures, when it was this program's)
    static struct { const Program* p = nullptr; bool alone = false; rt::Picture albedo, surface, mask, relief, glow, sky; } last;
    if (same_pictures && last.p != &p) return;
    rt::Material x;
    float w[128];
    const auto& block = s.ubo[1][1];
    if (l.material < 0 || !block.addr || block.size < sizeof w || !memory_read_as_submitted(block.addr, w, sizeof w)) return;
    std::memcpy(x.tint, w + 44, sizeof x.tint);
    // the material's own pictures, by what they are: the first colour one its albedo, the last of several its roughness,
    // metalness and occlusion
    if (!same_pictures) {
    rt::Picture colour[8], mask, relief;
    int n = 0;
    for (const VkWriteDescriptorSet& wr : dw().writes) {
        if (wr.dstBinding <= std::max(l.first_texture, l.sky) || wr.descriptorType != VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER) continue;
        const rt::Picture p = rt_picture(wr.pImageInfo[0].imageView);
        if (!p.texture || p.texture->type != VK_IMAGE_TYPE_2D || p.texture->cube || p.texture->layers != 1 || p.texture->gpu_written ||
            p.texture->samples != VK_SAMPLE_COUNT_1_BIT || !(p.texture->aspect & VK_IMAGE_ASPECT_COLOR_BIT))
            continue;
        switch (p.texture->format) {
        case VK_FORMAT_R8G8B8A8_UNORM: case VK_FORMAT_R8G8B8A8_SRGB: case VK_FORMAT_BC1_RGB_UNORM_BLOCK: case VK_FORMAT_BC1_RGB_SRGB_BLOCK:
        case VK_FORMAT_BC1_RGBA_UNORM_BLOCK: case VK_FORMAT_BC1_RGBA_SRGB_BLOCK: case VK_FORMAT_BC3_UNORM_BLOCK:
        case VK_FORMAT_BC3_SRGB_BLOCK: case VK_FORMAT_BC7_UNORM_BLOCK: case VK_FORMAT_BC7_SRGB_BLOCK:
        case VK_FORMAT_ASTC_4x4_UNORM_BLOCK: case VK_FORMAT_ASTC_4x4_SRGB_BLOCK:
            if (n < 8) colour[n++] = p;
            break;
        case VK_FORMAT_BC5_SNORM_BLOCK: if (!relief.view) relief = p; break;
        case VK_FORMAT_BC4_UNORM_BLOCK: if (!mask.view) mask = p; break;
        default: break;
        }
    }
    last = {&p, n < 2, n ? colour[0] : rt::Picture{}, n > 1 ? colour[n - 1] : rt::Picture{}, mask, relief, {},
            l.sky != ~0u ? rt_picture(rt_view_at(l.sky)) : rt::Picture{}};
    for (const uint32_t b : l.glow.pictures)   // (the first of its glow's that is a colour, not its shape or its strength)
        if (const rt::Picture g = rt_picture(rt_view_at(b)); !last.glow.view && g.view && g.texture->type == VK_IMAGE_TYPE_2D && !g.texture->cube &&
            g.texture->layers == 1 && g.view != relief.view && (!l.glow.by_w || g.view != last.surface.view))
            last.glow = g;
    }
    x.albedo = last.albedo, x.surface = last.surface, x.relief = last.relief, x.sky = last.sky;
    if (x.sky.view) rt::sky_picture.note(texture_frame_no(), x.sky);
    static float environment[224];
    static uint64_t of = 0, of_frame = ~0ull;
    static bool there = false;
    if (const auto& e = s.ubo[1][l.environment]; of != e.addr || of_frame != texture_frame_no()) {
        of = e.addr, of_frame = texture_frame_no();
        const size_t n = std::min<size_t>(e.size, sizeof environment);
        std::memset(environment, 0, sizeof environment);
        there = e.addr && n >= sizeof(rt::FrameInput::environment) && memory_read_as_submitted(e.addr, environment, n);
        if (!there) std::memset(environment, 0, sizeof environment);
    }
    x.grouped = there;
    std::memcpy(x.sun, environment + 20, sizeof x.sun);
    std::memcpy(x.above, environment + 4, sizeof x.above), std::memcpy(x.below, environment + 8, sizeof x.below);
    if (const auto& turn = s.ubo[0][2]; turn.addr && turn.size == 0x270) {
        float t[6];
        bool sane = memory_read_as_submitted(turn.addr, t, sizeof t);
        for (const float v : t) sane &= std::fabs(v) < 4096.f;
        if (sane && (t[0] != 0 || t[1] != 0)) std::memcpy(x.uv, t, sizeof t);
    }
    if (last.alone) x.roughness = 0.8f;
    if (l.cuts) x.cut_at = w[96], x.alpha = last.mask.view ? last.mask : x.albedo, x.alpha_channel = last.mask.view ? 0 : 3;
    for (float& v : x.tint)
        if (!(v >= 0 && v < 64)) v = 0.5f;
    if (l.glow.any) {
        x.glow_map = last.glow, x.glow_by_w = l.glow.by_w;
        for (int i = 0; i < 3; i++) {
            // (a colour that runs to its edge: mostly its middle's)
            float v = l.glow.ramp ? w[56 + i] * 0.75f + w[52 + i] * 0.25f : l.glow.colour ? w[48 + i] : l.glow.pictures.empty() ? 0.f : 1.f;
            if (l.glow.material_gain) v *= w[l.glow.material_gain];
            if (l.glow.frame_gain) v *= environment[l.glow.frame_gain + (l.glow.frame_gain == 188 ? i : 0)];
            x.glow[i] = v * w[108];
        }
        if (l.glow.ramp && !l.glow.frame_gain) x.glow_map = {};
    }
    for (float& v : x.glow)
        if (!(v >= 0 && v < 256)) v = 0;
    static const bool log = env_on("RX_VK_RT_LOG");
    static std::atomic<int> told{0};
    if (log && told < 200 && texture_frame_no() % 600 == 0) {
        told++;
        char line[900];
        int k = snprintf(line, sizeof line, "vk: rt: material %zu x %d words", (size_t)d.count, 128);
        k += snprintf(line + k, sizeof line - k, ", glow %d (%.3g %.3g %.3g) map %d by w %d, uv (%.3g %.3g %.3g %.3g %.3g %.3g):", (int)l.glow.any,
                      x.glow[0], x.glow[1], x.glow[2], (int)(x.glow_map.view != VK_NULL_HANDLE), (int)x.glow_by_w, x.uv[0], x.uv[1], x.uv[2], x.uv[3], x.uv[4], x.uv[5]);
        for (int i = 40; i < 128 && k < 850; i++) k += snprintf(line + k, sizeof line - k, "%s%.3g", i % 4 ? " " : " | ", w[i]);
        logf("%s", line);
    }
    rt::scene_material(m, x);
}
