// Included in vk_draw.cpp after wonder_rt_draw.inc (its targets, layouts and pipelines). A draw that writes Wonder's scene
// depth with a mesh that moves is made with a copy of its own vertex program that also stores where each vertex came to
// (rt_patch::patch_places); the motion pass (wonder_motion_backend.inc) draws those places again, this frame's and the
// frame before's. No layout of the game's is guessed, and nothing runs without an upscaler or frame generation.
struct WonderMotionUse {
    Program* program = nullptr;   // (to draw with in the game's place)
    PipeEntry* pipe = nullptr;
    VkDescriptorSet set = VK_NULL_HANDLE;
    uint32_t offsets[2]{};
};
namespace {
/// The draw waiting for its viewport: wonder_motion_drawn takes it
struct WonderPending {
    bool on = false;
    wonder_motion::Key key;
    wonder_motion::Item item;
} thread_local wonder_pending;

bool wonder_motion_wanted() {
    static const bool off = wonder_motion::asked("off");
    return !off && dev.features.vertexPipelineStoresAndAtomics && (wonder_active() || wonder_fg::capture_active());
}

bool wonder_motion_slot(wonder_motion::State& st, wonder_motion::Slot& f, uint64_t frame) {
    using namespace wonder_motion;
    if (f.frame == frame) return f.set != VK_NULL_HANDLE;
    if (f.value > vk_timeline_completed()) return false;   // (the GPU is not past it: image motion this frame)
    f.frame = frame, f.used = f.spans_used = 0;
    if (f.set) return true;
    const VkDescriptorSetLayout l = rt::bent_layout();
    void* map = nullptr;
    if (!l || !create_device_buffer(kRoom + kMesh, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT, f.places,
                                    f.places_memory) ||
        !create_buffer(kSpanStep * kSpans, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, true, f.spans, f.spans_memory, &map) || !map)
        return false;
    f.spans_map = (uint8_t*)map;
    const VkDescriptorPoolSize ps[2] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 1}, {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC, 1}};
    VkDescriptorPoolCreateInfo pi{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    pi.maxSets = 1, pi.poolSizeCount = 2, pi.pPoolSizes = ps;
    VkDescriptorSetAllocateInfo ai{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    ai.descriptorSetCount = 1, ai.pSetLayouts = &l;
    if (vkCreateDescriptorPool(dev.device, &pi, nullptr, &f.pool) != VK_SUCCESS) return false;
    ai.descriptorPool = f.pool;
    if (vkAllocateDescriptorSets(dev.device, &ai, &f.set) != VK_SUCCESS) return f.set = VK_NULL_HANDLE, false;
    const VkDescriptorBufferInfo bi[2] = {{f.spans, 0, 16}, {f.places, 0, kMesh}};
    VkWriteDescriptorSet w[2]{{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}, {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET}};
    for (int i = 0; i < 2; i++) w[i].dstSet = f.set, w[i].dstBinding = i, w[i].descriptorCount = 1, w[i].pBufferInfo = &bi[i];
    w[0].descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, w[1].descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER_DYNAMIC;
    vkUpdateDescriptorSets(dev.device, 2, w, 0, nullptr);
    return true;
}

/// The draw's indices kept in a buffer of the renderer's, and the vertices they name. Read again only when four places of
/// them no longer say the same (memory used again)
bool wonder_motion_indices(wonder_motion::State& st, const DrawArgs& d, uint64_t frame, wonder_motion::Indices& out) {
    using namespace wonder_motion;
    const uint32_t size = 1u << d.itype;
    const uint64_t bytes = (uint64_t)d.count * size;
    if (!st.indices) {
        void* map = nullptr;
        if (!create_buffer(kIndexHalf * 2ull, VK_BUFFER_USAGE_INDEX_BUFFER_BIT, true, st.indices, st.indices_memory, &map, true) || !map)
            return false;
        st.indices_map = (uint8_t*)map;
    }
    uint64_t sample = 0x9e3779b97f4a7c15ull;
    for (int i = 0; i < 4; i++) {
        uint64_t v = 0;
        const uint64_t at = bytes <= 8 ? 0 : ((bytes - 8) * i / 3) & ~7ull;
        if (!memory_read_as_submitted(d.ibuf + at, &v, std::min<uint64_t>(bytes, 8))) return false;
        sample = (sample ^ v) * 0xff51afd7ed558ccdull;
    }
    const uint64_t key = (d.ibuf * 0x9e3779b97f4a7c15ull) ^ ((uint64_t)d.count << 2 | (uint64_t)d.itype);
    const auto it = st.known.find(key);
    if (it != st.known.end() && it->second.sample == sample) {
        out = it->second;
        return out.vertices != 0;
    }
    const wonder_read::Range range{d.ibuf, bytes};
    static thread_local std::vector<uint8_t> raw;
    raw.resize((size_t)bytes);
    if (!wonder_motion_cpu_sources(&range, 1) || !memory_read_as_submitted(d.ibuf, raw.data(), bytes)) return false;
    const uint32_t room = (uint32_t)((bytes + 3) & ~3ull);
    if (room > kIndexHalf) return false;
    if (st.half_used + room > kIndexHalf) {
        if (frame < st.half_taken + 8) return false;   // (the other half may still be drawn from)
        st.half ^= 1, st.half_used = 0, st.half_taken = frame, st.known.clear();
    }
    Indices x{st.half * kIndexHalf + st.half_used, 0, 0, sample};
    if (!span(raw.data(), (uint32_t)d.count, size, kMesh / 16 - 1, x.lo, x.vertices)) x.vertices = 0;
    else std::memcpy(st.indices_map + x.at, raw.data(), bytes), st.half_used += room, flush_mapped_range(st.indices_memory, x.at, bytes);
    st.known[key] = x;
    out = x;
    return x.vertices != 0;
}
}   // namespace

/// Before the draw's program is chosen for good. bent: the ray tracer's capture of this draw, if it made one (its offset)
static WonderMotionUse wonder_motion_before(const NvnState& s, const Program& p, const Targets& at, const DrawArgs& d,
                                            VkPrimitiveTopology topo, const RtUse& rt_use) {
    using namespace wonder_motion;
    WonderMotionUse use;
    wonder_pending.on = false;
    if (!s.ds.dw || !wonder_motion_wanted()) return use;
    const CpuTime spent;
    Facts facts;
    facts.scene_target = rt_scene_target(s, at);
    facts.depth_write = s.ds.dw, facts.triangles = d.prim == NVN_DRAW_PRIMITIVE_TRIANGLES, facts.indexed = d.indexed && d.ibuf;
    facts.indirect = d.indirect != 0, facts.mesh = d.mesh || p.mesh, facts.fallback = p.fallback;
    facts.instances = (uint32_t)d.instances, facts.count = (uint32_t)d.count, facts.index_type = (uint32_t)d.itype;
    if (!eligible(facts) || d.base_instance) return use;
    const uint64_t frame = texture_frame_no(), generation = texture_destroy_generation();

    // who the mesh is, and whether it is one that moves
    Key key;
    key.program = code_key(p), key.indices = d.ibuf, key.count = (uint32_t)d.count, key.base = d.base_vertex;
    if (s.nvattr > 0) {
        const nvn_va_st a = *reinterpret_cast<const nvn_va_st*>(&s.vattr[0]);
        if (a.stream < 15) key.vertices = s.vbuf[a.stream].address + (a.offset & 0x3fff);
    }
    float words[40]{};
    const auto& object = s.ubo[0][1];
    const size_t n = object.addr ? std::min<size_t>(object.size, sizeof words) : 0;
    if (!key.vertices || !n || !memory_read_as_submitted(object.addr, words, n)) return use;
    uint64_t extra = 0, extra_size = 0;   // (the block after the layer table: the bones, or a batch's records)
    for (int k = 2; k < 15; k++)
        if (s.ubo[0][k].addr && s.ubo[0][k].size == 0x900) {
            extra = s.ubo[0][k + 1].addr, extra_size = s.ubo[0][k + 1].size;
            break;
        }
    Capture c;
    bool skinned = false;
    uint64_t pose = 0x9e3779b97f4a7c15ull;
    const auto mix = [&](const void* data, size_t bytes) {
        for (size_t i = 0; i + 4 <= bytes; i += 4) {
            uint32_t v;
            std::memcpy(&v, (const uint8_t*)data + i, 4);
            pose = (pose ^ v) * 0xff51afd7ed558ccdull;
        }
    };
    if (object.size == 0x100) {
        std::memcpy(&key.token, &words[19], 4);
        uint32_t influences;
        std::memcpy(&influences, &words[12], 4);
        skinned = influences != 0;
        float m[12];
        std::memcpy(m, words, sizeof m);
        if (skinned && extra && extra_size >= 48 && !memory_read_as_submitted(extra, m, sizeof m)) return use;
        c.place[0] = m[3], c.place[1] = m[7], c.place[2] = m[11], c.placed = true;
        mix(words, 48), mix(words + 32, 16);
    } else {
        mix(words, n);
        if (object.size == 0x260 && extra) {
            key.extra = extra;
            uint8_t head[256];
            const size_t h = std::min<size_t>(extra_size, sizeof head);
            if (h && memory_read_as_submitted(extra, head, h)) mix(head, h);
        }
    }
    State& st = state();
    std::lock_guard lock(st.lock);
    if (generation != st.generation) st.generation = generation, st.known.clear(), st.movement.forget();
    const bool moved = st.movement.moved(key, pose, frame);
    const Places from = places_from(rt_use.program, rt_use.program && rt_use.n_offsets == 2);
    const bool rt_bent = from == Places::ray_tracer;
    if (from == Places::none) return use;
    rt::Bend* v = nullptr;
    if (from == Places::own) {
        v = rt::places_of(p);
        if (v->state.load(std::memory_order_acquire) != 1) return use;
        if (!skinned && !moved && !v->sways.load(std::memory_order_relaxed)) {
            st.still++;
            return use;
        }
    }
    PipeEntry* pipe = nullptr;
    if (!rt_bent && (!rt_layout(*v->program, rt::bent_layout()) || !(pipe = rt_pipeline(*v->program, s, at, topo)))) return use;
    Slot& f = st.slot[frame % 3];
    Indices x;
    if (!wonder_motion_slot(st, f, frame) || !wonder_motion_indices(st, d, frame, x)) return use;
    const uint32_t bytes = (x.vertices + 1) * 16, room = (bytes + 255) & ~255u;
    if (f.used + room > kRoom || f.spans_used >= kSpans) {
        st.full++;
        return use;
    }
    c.at = f.used / 16, c.vertices = x.vertices, c.first = (uint32_t)((int64_t)d.base_vertex + x.lo);
    wonder_pending = {true, key, {}};
    Item& item = wonder_pending.item;
    item.capture = c, item.depth = at.depth->image, item.indices_at = x.at, item.count = (uint32_t)d.count;
    item.index_size = 1u << d.itype, item.base = d.base_vertex;
    if (rt_bent) {
        item.rt_at = rt_use.offsets[1];
    } else {
        const uint32_t offset = f.spans_used++ * kSpanStep;
        const uint32_t say[2] = {c.first, c.vertices};
        std::memcpy(f.spans_map + offset, say, sizeof say);
        flush_mapped_range(f.spans_memory, offset, sizeof say);
        use.program = v->program.get(), use.pipe = pipe, use.set = f.set, use.offsets[0] = offset, use.offsets[1] = f.used;
    }
    f.used += room, f.value = vk_retirement_value();
    return use;
}

/// After the draw: its viewport and scissor are what the motion pass draws it with again
static void wonder_motion_drawn(const VkViewport& vp, const VkRect2D& sc) {
    if (!wonder_pending.on) return;
    wonder_pending.on = false;
    wonder_motion::State& st = wonder_motion::state();
    std::lock_guard lock(st.lock);
    wonder_pending.item.viewport = vp, wonder_pending.item.scissor = sc;
    st.tracker.begin(texture_frame_no(), texture_destroy_generation());
    st.tracker.add(wonder_pending.key, wonder_pending.item);
    st.captured++;
}
