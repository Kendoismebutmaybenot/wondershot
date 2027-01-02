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
    f.frame = frame, f.used = f.spans_used = 0, f.records.clear();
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
/// them no longer say the same (memory used again). 8-bit indices are kept as 16-bit ones (no device feature needed for them).
bool wonder_motion_indices(wonder_motion::State& st, const DrawArgs& d, uint64_t frame, wonder_motion::Indices& out) {
    using namespace wonder_motion;
    const uint32_t size = 1u << d.itype;
    const bool widen = d.itype == 0;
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
    static thread_local std::vector<uint8_t> raw, wide;
    raw.resize((size_t)bytes);
    if (!wonder_motion_cpu_sources(&range, 1) || !memory_read_as_submitted(d.ibuf, raw.data(), bytes)) return false;
    const uint32_t room = (uint32_t)((bytes * (widen ? 2 : 1) + 3) & ~3ull);
    if (room > kIndexHalf) return false;
    if (st.half_used + room > kIndexHalf) {
        if (frame < st.half_taken + 8) return false;   // (the other half may still be drawn from)
        st.half ^= 1, st.half_used = 0, st.half_taken = frame, st.known.clear();
    }
    Indices x{st.half * kIndexHalf + st.half_used, 0, 0, sample};
    if (!span(raw.data(), (uint32_t)d.count, size, kMesh / 16 - 1, x.lo, x.vertices)) x.vertices = 0;
    else if (widen) {
        wide.resize((size_t)d.count * 2);
        for (uint32_t i = 0; i < (uint32_t)d.count; i++) wide[i * 2] = raw[i], wide[i * 2 + 1] = 0;
        std::memcpy(st.indices_map + x.at, wide.data(), (size_t)d.count * 2);
        st.half_used += room, flush_mapped_range(st.indices_memory, x.at, (size_t)d.count * 2);
    } else {
        std::memcpy(st.indices_map + x.at, raw.data(), bytes);
        st.half_used += room, flush_mapped_range(st.indices_memory, x.at, bytes);
    }
    st.known[key] = x;
    out = x;
    return x.vertices != 0;
}
/// A batch's pieces and their records, as the draw was submitted. The vertices are read again only when two of them no longer
/// say the same (memory used again)
bool wonder_motion_pieces(wonder_motion::State& st, wonder_motion::Slot& f, const NvnState& s, uint64_t records, uint64_t size,
                          wonder_motion::Item& item) {
    using namespace wonder_motion;
    if (s.nvattr < 2 || !records || size <= 64) return false;
    uint64_t at[2];
    uint32_t step[2];
    for (int i = 0; i < 2; i++) {   // (the corner, and where a normal would be the piece's number)
        const nvn_va_st a = *reinterpret_cast<const nvn_va_st*>(&s.vattr[i]);
        if (a.stream >= 15 || !s.vbuf[a.stream].address || s.vstream[a.stream].divisor || s.vstream[a.stream].stride < 12 ||
            vertex_format(a.fmt) != VK_FORMAT_R32G32B32_SFLOAT)
            return false;
        step[i] = s.vstream[a.stream].stride;
        at[i] = s.vbuf[a.stream].address + (a.offset & 0x3fff) + (uint64_t)step[i] * item.capture.first;
    }
    const uint32_t n = item.capture.vertices;
    float ends[2];
    if (!memory_read_as_submitted(at[1] + 8, &ends[0], 4) || !memory_read_as_submitted(at[1] + (uint64_t)step[1] * (n - 1) + 8, &ends[1], 4))
        return false;
    uint64_t sample;
    std::memcpy(&sample, ends, 8);
    if (st.grids.size() > 4096) st.grids.clear();
    auto [it, fresh] = st.grids.try_emplace((at[0] * 0x9e3779b97f4a7c15ull) ^ (at[1] * 0xff51afd7ed558ccdull) ^ n);
    if (fresh || it->second.sample != sample) {
        it->second = {{}, sample};
        static thread_local std::vector<uint8_t> raw[2];
        bool read = true;
        for (int i = 0; i < 2; i++) {
            raw[i].resize((size_t)step[i] * n);
            const size_t bytes = raw[i].size() - step[i] + 12;
            const wonder_read::Range range{at[i], bytes};
            read = read && wonder_motion_cpu_sources(&range, 1) && memory_read_as_submitted(at[i], raw[i].data(), bytes);
        }
        if (read) pieces_of(raw[1].data(), step[1], raw[0].data(), step[0], n, it->second.pieces);
        else it->second.sample = ~sample;   // (not known yet: asked again)
    }
    const Pieces& p = it->second.pieces;
    if (!p.each || 64 + ((uint64_t)p.first + p.count) * sizeof(Record) > size) return false;
    item.pieces = p, item.records_at = (uint32_t)f.records.size();
    f.records.resize(f.records.size() + p.count);
    if (memory_read_as_submitted(records + 64 + (uint64_t)p.first * sizeof(Record), f.records.data() + item.records_at, p.count * sizeof(Record)))
        return true;
    f.records.resize(item.records_at);
    return false;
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
    // (an indirect draw: the arguments as the game submitted them. One record, readable here; more is left to image motion)
    DrawArgs eff = d;
    bool indirect_bad = false;
    if (d.indirect) {
        const uint32_t unit = 1u << std::max(0, d.itype);
        const int stride = std::max(d.stride, d.indexed ? 20 : 16);
        uint32_t nrec = (uint32_t)std::max(0, d.max);
        if (d.count_addr) {
            uint32_t cnt = 0;
            if (memory_read_as_submitted(d.count_addr, &cnt, 4)) nrec = std::min(nrec, cnt);
            else nrec = 0;
        }
        uint32_t rec[5]{};
        Indirect ind;
        if (nrec == 1 && stride >= 0 && memory_read_as_submitted(d.indirect, rec, d.indexed ? 20 : 16) &&
            indirect_frame(rec, d.indexed && d.ibuf, ind)) {
            eff.indirect = 0, eff.count = (int)ind.count, eff.instances = (int)std::max(1u, ind.instances);
            if (d.indexed && d.ibuf) {
                eff.ibuf = d.ibuf + (uint64_t)ind.first * unit, eff.first = 0, eff.base_vertex = ind.base;
                eff.base_instance = (int)ind.base_instance;
            } else {
                eff.indexed = false, eff.ibuf = 0, eff.first = (int)ind.first, eff.base_vertex = 0;
                eff.base_instance = (int)ind.base_instance;
            }
        } else {
            indirect_bad = true;
        }
    }
    Facts facts;
    facts.scene_target = rt_scene_target(s, at);
    facts.depth_write = s.ds.dw;
    facts.triangles = eff.prim == NVN_DRAW_PRIMITIVE_TRIANGLES || eff.prim == NVN_DRAW_PRIMITIVE_TRIANGLE_STRIP ||
                      eff.prim == NVN_DRAW_PRIMITIVE_TRIANGLE_FAN;
    facts.indexed = eff.indexed && eff.ibuf;
    facts.indirect = indirect_bad;
    facts.mesh = eff.mesh || p.mesh, facts.fallback = p.fallback;
    facts.instances = (uint32_t)std::max(1, eff.instances);
    facts.count = (uint32_t)std::max(0, eff.count);
    facts.index_type = (uint32_t)eff.itype;
    const uint64_t frame = texture_frame_no(), generation = texture_destroy_generation();
    // (a hash of the draw's view-projection: the map's player layer draws into another target with the scene's camera)
    uint64_t camera_hash = 0;
    if (facts.scene_target) {
        const auto& cam = s.ubo[0][0];
        if (cam.addr && cam.size == wonder_camera::block_size) {
            static thread_local uint64_t last_frame = ~0ull, last_addr = 0, last_hash = 0;
            if (last_frame != frame || last_addr != cam.addr) {
                uint32_t vp[16]{};
                if (memory_read_as_submitted(cam.addr + 0x30, vp, sizeof vp)) {
                    uint64_t h = 0x9e3779b97f4a7c15ull;
                    for (uint32_t w : vp) h = (h ^ w) * 0xff51afd7ed558ccdull;
                    last_hash = h ? h : 1;
                } else {
                    last_hash = 0;
                }
                last_frame = frame, last_addr = cam.addr;
            }
            camera_hash = last_hash;
        }
    }
    State& st = state();
    std::lock_guard lock(st.lock);
    if (generation != st.generation) st.generation = generation, st.known.clear(), st.grids.clear(), st.movement.forget();
    if (facts.scene_target && camera_hash && at.depth) {
        LayerCamera* found = nullptr;
        for (auto& lc : st.layer_cam)
            if (lc.frame == frame && lc.depth == at.depth->image && lc.width == at.width && lc.height == at.height) {
                found = &lc;
                break;
            }
        if (found) {
            if (found->camera != camera_hash) found->conflict = true, found->camera = 0;
        } else {
            LayerCamera& lc = st.layer_cam[st.layer_cam_next++ % 16];
            lc = {at.depth->image, camera_hash, frame, at.width, at.height, false};
        }
    }
    if (!eligible(facts)) return use;

    // who the mesh is, and whether it is one that moves
    Key key;
    key.program = code_key(p);
    key.indices = !facts.indexed ? 0 : d.indirect ? d.ibuf : eff.ibuf;
    key.base = facts.indexed ? eff.base_vertex : eff.first;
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
    if (object.size == 0x100) {
        std::memcpy(&key.token, &words[19], 4);
        uint32_t influences;
        std::memcpy(&influences, &words[12], 4);
        skinned = influences != 0;
        float m[12];
        std::memcpy(m, words, sizeof m);
        if (skinned && extra && extra_size >= 48 && !memory_read_as_submitted(extra, m, sizeof m)) return use;
        c.place[0] = m[3], c.place[1] = m[7], c.place[2] = m[11], c.placed = true;
    }
    bool moved = false;
    if (!skinned) {
        // (hash only the vertex constant-buffer words gl_Position reads: a static mesh's pose stays still, a mesh whose
        // world matrix or time-driven vertex block changed moves. No heap allocation here.)
        uint64_t pose = 0x9e3779b97f4a7c15ull;
        const auto mix_into = [](uint64_t h, const void* data, size_t bytes) {
            const uint8_t* p = (const uint8_t*)data;
            while (bytes >= 8) {
                uint64_t v;
                std::memcpy(&v, p, 8);
                h = (h ^ v) * 0xff51afd7ed558ccdull, p += 8, bytes -= 8;
            }
            if (bytes >= 4) {
                uint32_t v;
                std::memcpy(&v, p, 4);
                h = (h ^ (uint64_t)v) * 0xff51afd7ed558ccdull, p += 4, bytes -= 4;
            }
            if (bytes) {
                uint32_t v = 0;
                std::memcpy(&v, p, bytes);
                h = (h ^ (uint64_t)v) * 0xff51afd7ed558ccdull;
            }
            return h;
        };
        const auto mix = [&](const void* data, size_t bytes) { pose = mix_into(pose, data, bytes); };
        const Stage* vstage = nullptr;
        for (const Stage& stage : p.stages)
            if (stage.vk_stage == VK_SHADER_STAGE_VERTEX_BIT) { vstage = &stage; break; }
        uint8_t buf[1024];
        // (large shared blocks - a batch's records, a shared table - are read and hashed once a frame, not once a draw)
        struct BlockDigest {
            uint64_t addr = 0;
            uint32_t begin = 0, end = 0;
            uint64_t digest = 0;
        };
        static thread_local uint64_t digest_frame = ~0ull;
        static thread_local uint32_t digest_n = 0;
        static thread_local BlockDigest digests[16];
        if (digest_frame != frame) digest_frame = frame, digest_n = 0;
        const auto hash_block = [&](uint32_t cbuf, uint64_t begin, uint64_t end) {
            if (end <= begin) return;
            const uint32_t tag[3] = {cbuf, (uint32_t)begin, (uint32_t)(end - begin)};
            mix(tag, sizeof tag);
            // (the object block was read above: its words need no second read from guest memory)
            if (cbuf == 4 && (begin & 3) == 0 && end <= n) {
                mix((const uint8_t*)words + begin, (size_t)(end - begin));
                return;
            }
            const uint64_t addr = s.ubo[0][cbuf - 3].addr;
            if (end - begin >= 512) {
                uint64_t digest = 0;
                bool found = false;
                for (uint32_t ci = 0; ci < digest_n; ci++)
                    if (digests[ci].addr == addr && digests[ci].begin == (uint32_t)begin &&
                        digests[ci].end == (uint32_t)end) {
                        digest = digests[ci].digest, found = true;
                        break;
                    }
                if (!found) {
                    digest = 0x243f6a8885a308d3ull;
                    bool ok = true;
                    for (uint64_t at = begin; at < end;) {
                        const size_t take = (size_t)std::min<uint64_t>(end - at, sizeof buf);
                        if (!memory_read_as_submitted(addr + at, buf, take)) { ok = false; break; }
                        digest = mix_into(digest, buf, take);
                        at += take;
                    }
                    if (ok && digest_n < 16) digests[digest_n++] = {addr, (uint32_t)begin, (uint32_t)end, digest};
                }
                pose = (pose ^ digest) * 0xff51afd7ed558ccdull;
                return;
            }
            for (uint64_t at = begin; at < end;) {
                const size_t take = (size_t)std::min<uint64_t>(end - at, sizeof buf);
                if (!memory_read_as_submitted(addr + at, buf, take)) return;
                mix(buf, take);
                at += take;
            }
        };
        const PositionDeps* deps = vstage ? &vstage->motion_deps : nullptr;
        if (deps && deps->state == 1) {
            for (uint32_t i = 0; i < deps->count; i++) {
                const DepRange& r = deps->ranges[i];
                if (r.cbuf < 4 || r.cbuf > 18) continue;
                const auto& b = s.ubo[0][r.cbuf - 3];
                if (!b.addr || !b.size) continue;
                uint64_t end = b.size;
                if (r.sel_kind) {
                    // (a layer table record: the index comes from a float (clamped as the shader does) or a uint word)
                    bool ok = false;
                    uint32_t idx = 0;
                    if (r.sel_cbuf >= 4 && r.sel_cbuf <= 18) {
                        uint32_t raw = 0;
                        bool have = false;
                        if (r.sel_cbuf == 4 && (r.sel_offset & 3) == 0 && (uint64_t)r.sel_offset + 4 <= n) {
                            std::memcpy(&raw, (const uint8_t*)words + r.sel_offset, 4);
                            have = true;
                        } else {
                            const auto& sb = s.ubo[0][r.sel_cbuf - 3];
                            have = sb.addr && sb.size >= (uint64_t)r.sel_offset + 4 &&
                                   memory_read_as_submitted(sb.addr + r.sel_offset, &raw, 4);
                        }
                        if (have) {
                            if (r.sel_kind == 2) idx = raw, ok = true;
                            else {
                                float f;
                                std::memcpy(&f, &raw, 4);
                                if (std::isnan(f)) idx = 0;
                                else if (f >= 2147483648.0f) idx = 0x7fffffffu;
                                else {
                                    double t = std::trunc((double)f);
                                    if (t < -2147483648.0) t = -2147483648.0;
                                    if (t > 2147483520.0) t = 2147483520.0;
                                    idx = (uint32_t)(int32_t)t;
                                }
                                ok = true;
                            }
                        }
                    }
                    if (!ok || idx > 0x100000u) {   // (no index or absurd: the whole block, conservatively)
                        hash_block(r.cbuf, 0, end);
                        continue;
                    }
                    const uint64_t off = (uint64_t)r.offset + (uint64_t)idx * r.sel_stride;
                    const uint64_t len = r.bytes ? r.bytes : end;
                    const uint64_t to = std::min<uint64_t>(end, off + len);
                    if (off >= to) hash_block(r.cbuf, 0, end);
                    else hash_block(r.cbuf, off, to);
                    continue;
                }
                if (vstage && r.cbuf < Shader::Info::MAX_CBUFS) {
                    const uint32_t used = vstage->info.constant_buffer_used_sizes[r.cbuf];
                    if (used) end = std::min<uint64_t>(end, used);
                }
                const uint64_t begin = r.bytes ? std::min<uint64_t>(r.offset, end) : 0;
                if (r.bytes) end = std::min<uint64_t>(end, begin + r.bytes);
                hash_block(r.cbuf, begin, end);
            }
        } else {
            // (conservative: every constant buffer the vertex stage's descriptors name)
            for (const Stage& stage : p.stages) {
                if (stage.vk_stage != VK_SHADER_STAGE_VERTEX_BIT) continue;
                for (const auto& desc : stage.info.constant_buffer_descriptors) {
                    for (uint32_t k = 0; k < desc.count; k++) {
                        const uint32_t cbuf = desc.index + k;
                        if (cbuf < 4 || cbuf > 18) continue;
                        const auto& b = s.ubo[0][cbuf - 3];
                        if (!b.addr || !b.size) continue;
                        uint64_t end = b.size;
                        if (cbuf < Shader::Info::MAX_CBUFS) {
                            const uint32_t used = stage.info.constant_buffer_used_sizes[cbuf];
                            if (used) end = std::min<uint64_t>(end, used);
                        }
                        hash_block(cbuf, 0, end);
                    }
                }
            }
        }
        moved = st.movement.moved(key, pose, frame);
    }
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
    if (!wonder_motion_slot(st, f, frame)) return use;
    Indices x;
    uint32_t span_vertices = 0, span_first = 0;
    if (facts.indexed) {
        if (!wonder_motion_indices(st, eff, frame, x)) return use;
        span_vertices = x.vertices, span_first = (uint32_t)((int64_t)eff.base_vertex + x.lo);
    } else {
        if (facts.count > kMesh / 16 - 1) return use;
        span_vertices = facts.count, span_first = (uint32_t)eff.first;
    }
    if (!span_vertices || span_vertices > kMesh / 16 - 1) return use;
    c.at = f.used / 16, c.vertices = span_vertices, c.first = span_first;
    c.instances = (uint32_t)std::max(1, eff.instances);
    c.instance_base = eff.base_instance;
    c.stride = c.vertices + 1;
    const uint64_t total = (uint64_t)c.stride * c.instances;
    if (total > kMesh / 16 || total * 16 > kMesh) return use;
    const uint32_t bytes = (uint32_t)total * 16, room = (bytes + 255) & ~255u;
    if (f.used + room > kRoom || f.spans_used >= kSpans) {
        st.full++;
        return use;
    }
    Item item;
    item.capture = c, item.batch = object.size == 0x260;
    if (item.batch && !wonder_motion_pieces(st, f, s, extra, extra_size, item)) return use;   // (its pieces cannot be told apart)
    item.depth = at.depth->image, item.indices_at = facts.indexed ? x.at : 0;
    item.count = facts.count;
    item.index_size = facts.indexed ? (eff.itype == 0 ? 2u : 1u << eff.itype) : 2u;
    item.base = facts.indexed ? eff.base_vertex : 0;
    item.indexed = facts.indexed;
    item.topology = eff.prim == NVN_DRAW_PRIMITIVE_TRIANGLE_STRIP ? 1 : eff.prim == NVN_DRAW_PRIMITIVE_TRIANGLE_FAN ? 2 : 0;
    item.target_w = at.width, item.target_h = at.height, item.camera = camera_hash;
    if (rt_bent) {
        item.rt_at = rt_use.offsets[1];
    } else {
        const uint32_t offset = f.spans_used++ * kSpanStep;
        const uint32_t say[4] = {c.first, c.vertices, c.stride, (uint32_t)c.instance_base};
        std::memcpy(f.spans_map + offset, say, sizeof say);
        flush_mapped_range(f.spans_memory, offset, sizeof say);
        use.program = v->program.get(), use.pipe = pipe, use.set = f.set, use.offsets[0] = offset, use.offsets[1] = f.used;
    }
    f.used += room, f.value = vk_retirement_value();
    wonder_pending = {true, key, item};
    return use;
}

/// After the draw: its viewport and scissor are what the motion pass draws it with again
static void wonder_motion_drawn(const VkViewport& vp, const VkRect2D& sc) {
    if (!wonder_pending.on) return;
    wonder_pending.on = false;
    wonder_motion::State& st = wonder_motion::state();
    std::lock_guard lock(st.lock);
    wonder_pending.item.viewport = vp, wonder_pending.item.scissor = sc;
    const uint64_t frame = texture_frame_no(), generation = texture_destroy_generation();
    st.tracker.begin(frame, generation);
    st.tracker.add(wonder_pending.key, wonder_pending.item);
    st.captured++;
}
