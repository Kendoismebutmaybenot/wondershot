// Which words of a vertex stage's constant buffers gl_Position depends on: a backward slice of its SPIR-V from the
// Position output's stores, done once for a program (stage_position_deps), read every frame by wonder_motion.
// No Vulkan or guest memory here (tests/test_wonder_motion_deps.py).
#pragma once
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <tuple>
#include <unordered_map>
#include <vector>

namespace mkwvk::wonder_motion {
/// A byte range of an NVN constant buffer (cbuf >= 4: the camera block 3 is never hashed). bytes == 0: the whole block.
/// sel_kind != 0: an indexed range (the layer table): offset + index * sel_stride, index read from sel_cbuf at sel_offset
/// (kind 1: float clamped to uint like the shader, kind 2: raw uint word).
struct DepRange {
    uint32_t cbuf = 0, offset = 0, bytes = 0;
    uint32_t sel_cbuf = 0, sel_offset = 0, sel_stride = 0;
    uint8_t sel_kind = 0;
};
constexpr uint32_t kMaxDepRanges = 24;
struct PositionDeps {
    uint8_t state = 0;   // 0 not computed, 1 exact ranges below, 2 conservative: hash every used vertex block
    uint8_t count = 0;
    DepRange ranges[kMaxDepRanges]{};
    bool conservative() const { return state != 1; }
};
/// A vertex constant buffer descriptor binding (set 0) and the NVN constant buffer its element 0 is (count 1 only)
struct DepBinding {
    uint32_t binding = 0, cbuf = 0, count = 1;
};
/// spirv: a vertex stage's words. map: its constant-buffer descriptors, from Vulkan binding to NVN cbuf index.
/// false: conservative (out is state 2).
inline bool position_deps(const uint32_t* spv, size_t words, const DepBinding* map, size_t map_n, PositionDeps& out) {
    struct Inst {
        uint32_t op = 0, n = 0;
        size_t at = 0;
    };
    out = {};
    out.state = 2;
    if (!spv || words < 6 || spv[0] != 0x07230203u) return false;
    if (!map_n) { out.state = 1; out.count = 0; return true; }   // (no constant buffers at all)
    const uint32_t bound = spv[3];
    if (!bound || bound > (1u << 22)) return false;
    auto is_type = [](uint32_t op) { return op >= 19 && op <= 39; };
    auto no_result = [](uint32_t op) {
        switch (op) {
        case 3: case 5: case 6: case 7: case 8: case 10: case 11: case 14: case 15: case 16: case 17:
        case 54: case 56: case 62: case 63: case 64: case 71: case 72: case 73: case 74: case 104: case 224:
        case 225: case 246: case 247: case 248: case 249: case 250: case 251: case 252: case 253: case 254: case 255:
        case 317: case 330: case 331: case 332: case 333:
            return true;
        default:
            return false;
        }
    };
    std::vector<Inst> insts;
    std::vector<uint32_t> def_at(bound, ~0u), def_type(bound, 0), type_at(bound, ~0u);
    std::vector<uint32_t> desc_set(bound, ~0u), binding(bound, ~0u), array_stride(bound, 0);
    std::vector<uint8_t> position_builtin(bound, 0);
    uint32_t position_struct = 0, position_member = 0;
    std::unordered_map<uint64_t, uint32_t> member_offset, member_mstride;
    std::unordered_map<uint64_t, uint8_t> member_rowmajor;
    const auto key = [](uint32_t s, uint32_t m) { return (uint64_t)s << 32 | m; };
    for (size_t i = 5; i < words;) {
        const uint32_t n = spv[i] >> 16, op = spv[i] & 0xffff;
        if (!n || i + n > words) return false;
        const uint32_t idx = (uint32_t)insts.size();
        insts.push_back({op, n, i});
        const uint32_t* a = spv + i;
        if (is_type(op)) {
            if (n >= 2 && a[1] < bound) type_at[a[1]] = idx;
        } else if (op == 71) {
            if (n >= 4 && a[1] < bound) {
                const uint32_t d = a[2], v = a[3];
                if (d == 34) desc_set[a[1]] = v;
                else if (d == 33) binding[a[1]] = v;
                else if (d == 6) array_stride[a[1]] = v;
                else if (d == 11 && v == 0) position_builtin[a[1]] = 1;
            }
        } else if (op == 72) {
            if (n >= 5) {
                const uint64_t k = key(a[1], a[2]);
                if (a[3] == 35) member_offset[k] = a[4];
                else if (a[3] == 7) member_mstride[k] = a[4];
                else if (a[3] == 4) member_rowmajor[k] = 1;
                else if (a[3] == 5) member_rowmajor[k] = 0;
                else if (a[3] == 11 && a[4] == 0) position_struct = a[1], position_member = a[2];
            }
        } else if (op == 248 /* OpLabel */ || op == 11 /* OpExtInstImport */) {
            // (ids that are not values)
        } else if (!no_result(op) && n >= 3 && a[1] < bound && a[2] < bound) {
            def_at[a[2]] = idx, def_type[a[2]] = a[1];
        }
        i += n;
    }
    const auto value = [&](uint32_t id) -> const uint32_t* {
        if (!id || id >= bound || def_at[id] == ~0u) return nullptr;
        return spv + insts[def_at[id]].at;
    };
    const auto type = [&](uint32_t id) -> const uint32_t* {
        if (!id || id >= bound || type_at[id] == ~0u) return nullptr;
        return spv + insts[type_at[id]].at;
    };
    const auto scalar_bytes = [&](uint32_t id) -> uint32_t {
        const uint32_t* t = type(id);
        if (!t) return 0;
        const uint32_t op = t[0] & 0xffff, n = t[0] >> 16;
        if ((op == 21 || op == 22) && n >= 3) return (t[2] + 7) / 8;
        return 0;
    };
    const auto const_u32 = [&](uint32_t id, uint32_t& v) -> bool {
        const uint32_t* a = value(id);
        if (!a) return false;
        const uint32_t op = a[0] & 0xffff, n = a[0] >> 16;
        if (op == 43 && n >= 4) { v = a[3]; return true; }
        if (op == 42 || op == 46) { v = 0; return true; }
        if (op == 41) { v = 1; return true; }
        return false;
    };
    std::function<uint32_t(uint32_t, int)> size_of = [&](uint32_t id, int depth) -> uint32_t {
        if (depth > 16) return 0;
        const uint32_t* t = type(id);
        if (!t) return 0;
        const uint32_t op = t[0] & 0xffff, n = t[0] >> 16;
        if (op == 21 || op == 22) return scalar_bytes(id);
        if (op == 23 && n >= 4) {
            const uint32_t s = scalar_bytes(t[2]);
            return s ? s * t[3] : 0;
        }
        if (op == 24 && n >= 4) {
            const uint32_t c = size_of(t[2], depth + 1);
            return c ? c * t[3] : 0;
        }
        if (op == 28 && n >= 4) {
            uint32_t len = 0;
            if (!const_u32(t[3], len)) return 0;
            const uint32_t stride = array_stride[id];   // (needed for matrix element padding; without it: whole block)
            return stride ? stride * len : 0;
        }
        if (op == 30 && n >= 3) {
            uint32_t end = 0;
            for (uint32_t m = 0; 2 + m < n; m++) {
                const auto it = member_offset.find(key(id, m));
                if (it == member_offset.end()) return 0;
                const uint32_t* mt = type(t[2 + m]);
                if (mt && (mt[0] & 0xffff) == 24) return 0;   // (matrix stride padding: conservative whole block)
                const uint32_t sz = size_of(t[2 + m], depth + 1);
                if (!sz) return 0;
                end = std::max(end, it->second + sz);
            }
            return end;
        }
        return 0;
    };
    struct Ptr {
        uint32_t var = ~0u, pointee = 0, mat_stride = 0;
        uint64_t off = 0;
        uint32_t sel_cbuf = 0, sel_off = 0, stride = 0;
        bool dynamic = false, unknown = false, row_major = false, indexed = false, sel_float = false;
    };
    const auto map_binding = [&](uint32_t b, uint32_t& cbuf) -> bool {
        for (size_t i = 0; i < map_n; i++)
            if (map[i].binding == b) {
                if (map[i].count != 1) return false;
                cbuf = map[i].cbuf;
                return true;
            }
        return false;
    };
    std::vector<Ptr> ptr_memo(bound);
    std::vector<uint8_t> ptr_seen(bound, 0);
    std::function<Ptr(uint32_t, int)> ptr_of;
    ptr_of = [&](uint32_t id, int depth) -> Ptr {
        Ptr r{};
        if (depth > 24 || !id || id >= bound) { r.unknown = true; return r; }
        if (ptr_seen[id]) return ptr_memo[id];
        ptr_seen[id] = 1;
        const uint32_t* a = value(id);
        if (!a) { r.unknown = true; ptr_memo[id] = r; return r; }
        const uint32_t op = a[0] & 0xffff, n = a[0] >> 16;
        if (op == 59) {   // OpVariable
            r.var = id;
            const uint32_t* pt = type(a[1]);
            if (pt && (pt[0] & 0xffff) == 32 && (pt[0] >> 16) >= 4) r.pointee = pt[3];
            else r.unknown = true;
            ptr_memo[id] = r;
            return r;
        }
        if (op == 65 || op == 66) {   // OpAccessChain, OpInBoundsAccessChain
            r = ptr_of(a[3], depth + 1);
            if (r.unknown || r.dynamic) { ptr_memo[id] = r; return r; }
            uint32_t t = r.pointee;
            for (uint32_t k = 4; k < n && !r.unknown && !r.dynamic; k++) {
                const uint32_t* mt = type(t);
                if (!mt) { r.unknown = true; break; }
                const uint32_t mop = mt[0] & 0xffff, mn = mt[0] >> 16;
                uint32_t idx = 0;
                const bool known = const_u32(a[k], idx);
                if (mop == 30) {   // struct
                    if (!known || 2 + idx >= mn) { r.dynamic = true; break; }
                    const auto it = member_offset.find(key(t, idx));
                    r.off += it == member_offset.end() ? 0 : it->second;   // (built-in blocks have no Offset)
                    const uint32_t mtype = mt[2 + idx];
                    const uint32_t* mtt = type(mtype);
                    r.row_major = false, r.mat_stride = 0;
                    if (mtt && (mtt[0] & 0xffff) == 24) {
                        const auto ms = member_mstride.find(key(t, idx));
                        if (ms != member_mstride.end()) r.mat_stride = ms->second;
                        const auto rm = member_rowmajor.find(key(t, idx));
                        r.row_major = rm != member_rowmajor.end() && rm->second;
                    }
                    t = mtype;
                } else if (mop == 28 || mop == 29) {   // array, runtime array
                    const uint32_t stride = array_stride[t] ? array_stride[t] : size_of(mt[2], 0);
                    if (!stride) { r.dynamic = true; break; }
                    if (!known) {
                        if (r.indexed) { r.dynamic = true; break; }
                        // (the layer table's index: (index << 4) + base >> log2(stride), selected by a uniform scalar)
                        const uint32_t* x = value(a[k]);
                        uint32_t sh = 0, cb = 0, so = 0, sc = 0, ss = 0, base = 0;
                        bool fl = false, ok = false;
                        if (x && (x[0] & 0xffff) == 194 && (x[0] >> 16) >= 5 && const_u32(x[4], sh) && sh <= 4 &&
                            (1u << sh) == stride) {
                            const uint32_t* y = value(x[3]);
                            if (y && (y[0] & 0xffff) == 128 && (y[0] >> 16) >= 5) {
                                uint32_t shifted = 0;
                                if (const_u32(y[3], base)) shifted = y[4];
                                else if (const_u32(y[4], base)) shifted = y[3];
                                const uint32_t* z = value(shifted);
                                uint32_t sc2 = 0;
                                if (z && (z[0] & 0xffff) == 196 && (z[0] >> 16) >= 5 && const_u32(z[4], sc2) && sc2 == 4 &&
                                    base % stride == 0) {
                                    // (find the single uniform scalar load in the conversion chain)
                                    const uint32_t expr = z[3];
                                    uint32_t found = 0;
                                    int nfound = 0;
                                    std::vector<uint8_t> seen(bound, 0);
                                    std::function<void(uint32_t, int)> walk = [&](uint32_t vid, int d) {
                                        if (!vid || vid >= bound || seen[vid] || d > 16) return;
                                        seen[vid] = 1;
                                        const uint32_t* v = value(vid);
                                        if (!v) return;
                                        const uint32_t vop = v[0] & 0xffff, vn = v[0] >> 16;
                                        if (vop == 61) {   // OpLoad
                                            const uint32_t* rt = type(def_type[vid]);
                                            if (!rt || !((rt[0] & 0xffff) == 21 || (rt[0] & 0xffff) == 22) || (rt[0] >> 16) < 3 || rt[2] != 32)
                                                return;
                                            const Ptr pl = ptr_of(v[3], 0);
                                            if (pl.unknown || pl.dynamic || pl.indexed || pl.var == ~0u) return;
                                            const uint32_t* pv = value(pl.var);
                                            if (!pv || (pv[0] & 0xffff) != 59) return;
                                            uint32_t b = 0;
                                            if (binding[pl.var] == ~0u || desc_set[pl.var] != 0 || !map_binding(binding[pl.var], b)) return;
                                            if (b < 4 || b > 18) return;
                                            nfound++;
                                            if (nfound == 1) found = vid, cb = b, so = (uint32_t)pl.off, fl = (rt[0] & 0xffff) == 22;
                                            return;
                                        }
                                        if (vop == 43 || vop == 41 || vop == 42 || vop == 46 || vop == 48 || vop == 49 || vop == 50)
                                            return;
                                        if (vop == 12) {
                                            for (uint32_t k2 = 5; k2 < vn; k2++) walk(v[k2], d + 1);
                                            return;
                                        }
                                        if (vop == 81) {
                                            if (vn > 3) walk(v[3], d + 1);
                                            return;
                                        }
                                        if (vop == 245) {
                                            for (uint32_t k2 = 3; k2 + 1 < vn; k2 += 2) walk(v[k2], d + 1);
                                            return;
                                        }
                                        if (vop == 59 || vop == 65 || vop == 66 || no_result(vop) || is_type(vop)) return;
                                        for (uint32_t k2 = 3; k2 < vn; k2++) walk(v[k2], d + 1);
                                    };
                                    walk(expr, 0);
                                    if (nfound == 1 && found) ok = true, sc = cb, ss = 1u << sc2;   // (layer entry stride, 16)
                                }
                            }
                        }
                        if (!ok) { r.dynamic = true; break; }
                        r.off += base;
                        r.indexed = true, r.sel_cbuf = sc, r.sel_off = so, r.stride = ss, r.sel_float = fl;
                        t = mt[2];
                        r.mat_stride = 0, r.row_major = false;
                        continue;
                    }
                    r.off += (uint64_t)idx * stride;
                    t = mt[2];
                    r.mat_stride = 0, r.row_major = false;
                } else if (mop == 24) {   // matrix
                    if (!known || r.row_major) { r.dynamic = true; break; }
                    const uint32_t stride = r.mat_stride ? r.mat_stride : size_of(mt[2], 0);
                    if (!stride) { r.dynamic = true; break; }
                    r.off += (uint64_t)idx * stride;
                    t = mt[2];
                    r.mat_stride = 0;
                } else if (mop == 23) {   // vector
                    if (!known) { r.dynamic = true; break; }
                    const uint32_t sb = scalar_bytes(mt[2]);
                    if (!sb) { r.dynamic = true; break; }
                    r.off += (uint64_t)idx * sb;
                    t = mt[2];
                } else {
                    r.unknown = true;
                }
            }
            const uint32_t* rt = type(a[1]);
            if (rt && (rt[0] & 0xffff) == 32 && (rt[0] >> 16) >= 4) r.pointee = rt[3];
            ptr_memo[id] = r;
            return r;
        }
        if (op == 83 || op == 124) {   // OpCopyObject, OpBitcast
            r = ptr_of(a[3], depth + 1);
            ptr_memo[id] = r;
            return r;
        }
        r.unknown = true;
        ptr_memo[id] = r;
        return r;
    };
    uint32_t position_var = ~0u, position_off = 0;
    for (uint32_t i = 0; i < bound; i++) {
        const uint32_t* v = value(i);
        if (!v || (v[0] & 0xffff) != 59 || (v[0] >> 16) < 4 || v[3] != 3) continue;
        const uint32_t* pt = type(v[1]);
        if (!pt || (pt[0] & 0xffff) != 32 || (pt[0] >> 16) < 4) continue;
        if (position_builtin[i]) { position_var = i, position_off = 0; break; }
        if (position_struct && pt[3] == position_struct) {
            const auto it = member_offset.find(key(position_struct, position_member));
            position_var = i, position_off = it != member_offset.end() ? it->second : 0;
            break;
        }
    }
    bool conservative = position_var == ~0u;
    for (const Inst& d : insts)
        if (d.op == 63 || d.op == 64 || d.op == 73 || d.op == 74) conservative = true;
    std::unordered_map<uint32_t, std::vector<uint32_t>> stores;
    std::vector<uint32_t> position_values;
    for (const Inst& d : insts) {
        const uint32_t* a = spv + d.at;
        if (d.op == 59 && d.n >= 4 && (a[3] == 6 || a[3] == 7) && d.n >= 5) stores[a[2]].push_back(a[4]);
        else if (d.op == 62 && d.n >= 3) {
            const Ptr p = ptr_of(a[1], 0);
            if (p.var != ~0u) stores[p.var].push_back(a[2]);
            if (p.var == position_var && !p.dynamic && p.off == position_off) position_values.push_back(a[2]);
        }
    }
    if (position_values.empty()) conservative = true;
    std::vector<DepRange> ranges;
    const auto add_range = [&](uint32_t cbuf, uint64_t off, uint32_t bytes, uint32_t sc = 0, uint32_t so = 0,
                               uint32_t ss = 0, uint8_t kind = 0) {
        if (cbuf < 4 || cbuf > 18) return;   // (camera c3 and the driver banks are not mesh animation)
        DepRange r;
        r.cbuf = cbuf, r.offset = bytes ? (uint32_t)off : 0u, r.bytes = bytes;
        r.sel_cbuf = sc, r.sel_offset = so, r.sel_stride = ss, r.sel_kind = kind;
        ranges.push_back(r);
    };
    std::vector<uint32_t> work(position_values.begin(), position_values.end());
    std::vector<uint8_t> seen(bound, 0);
    while (!work.empty() && !conservative) {
        const uint32_t id = work.back();
        work.pop_back();
        if (!id || id >= bound || seen[id]) continue;
        seen[id] = 1;
        const uint32_t* a = value(id);
        if (!a) continue;
        const uint32_t op = a[0] & 0xffff, n = a[0] >> 16;
        if (op == 43 || op == 41 || op == 42 || op == 44 || op == 46 || op == 48 || op == 49 || op == 50) continue;
        if (op == 57) { conservative = true; break; }   // (a helper function in Position's slice: conservative for now)
        if (op == 59) continue;
        if (op == 61) {   // OpLoad
            const Ptr p = ptr_of(a[3], 0);
            if (p.unknown || p.var == ~0u) { conservative = true; break; }
            const uint32_t* v = value(p.var);
            if (!v || (v[0] & 0xffff) != 59 || (v[0] >> 16) < 4) { conservative = true; break; }
            const uint32_t sc = v[3];
            if (sc == 2) {   // Uniform
                uint32_t cb = 0;
                if (binding[p.var] == ~0u || desc_set[p.var] != 0 || !map_binding(binding[p.var], cb)) {
                    conservative = true;
                    break;
                }
                if (p.dynamic || p.row_major) add_range(cb, 0, 0);
                else if (p.indexed) {
                    const uint32_t bytes = size_of(def_type[id], 0);
                    if (bytes) add_range(cb, p.off, bytes, p.sel_cbuf, p.sel_off, p.stride, p.sel_float ? 1 : 2);
                    else add_range(cb, 0, 0);
                } else {
                    uint32_t bytes = size_of(def_type[id], 0);
                    const uint32_t* rt = type(def_type[id]);
                    if (rt && (rt[0] & 0xffff) == 24 && (rt[0] >> 16) >= 4) {   // (whole matrix: MatrixStride padding)
                        const uint32_t cols = rt[3], colsz = size_of(rt[2], 0);
                        const uint32_t stride = p.mat_stride ? p.mat_stride : colsz;
                        if (cols && colsz) bytes = (cols - 1) * stride + colsz;
                    }
                    add_range(cb, p.off, bytes);
                }
            } else if (sc == 6 || sc == 7) {   // Function, Private
                const auto it = stores.find(p.var);
                if (it != stores.end())
                    for (uint32_t s : it->second) work.push_back(s);
            }
            continue;
        }
        if (op == 245) {   // OpPhi
            for (uint32_t k = 3; k + 1 < n; k += 2) work.push_back(a[k]);
            continue;
        }
        if (op == 12) {   // OpExtInst
            for (uint32_t k = 5; k < n; k++) work.push_back(a[k]);
            continue;
        }
        if (op == 81) {   // OpCompositeExtract
            if (n > 3) work.push_back(a[3]);
            continue;
        }
        if (op == 82) {   // OpCompositeInsert
            if (n > 3) work.push_back(a[3]);
            if (n > 4) work.push_back(a[4]);
            continue;
        }
        if (op == 79) {   // OpVectorShuffle
            if (n > 3) work.push_back(a[3]);
            if (n > 4) work.push_back(a[4]);
            continue;
        }
        if (op == 87 || op == 88 || op == 89 || op == 90 || op == 95) {   // samples and fetches
            if (n > 3) work.push_back(a[3]);
            if (n > 4) work.push_back(a[4]);
            continue;
        }
        if (op == 65 || op == 66 || no_result(op) || is_type(op)) continue;
        for (uint32_t k = 3; k < n; k++) work.push_back(a[k]);
    }
    if (conservative) {
        out = {};
        out.state = 2;
        return false;
    }
    std::sort(ranges.begin(), ranges.end(), [](const DepRange& a, const DepRange& b) {
        return std::tie(a.cbuf, a.sel_kind, a.sel_cbuf, a.sel_offset, a.sel_stride, a.offset, a.bytes) <
               std::tie(b.cbuf, b.sel_kind, b.sel_cbuf, b.sel_offset, b.sel_stride, b.offset, b.bytes);
    });
    std::vector<DepRange> merged;
    for (const DepRange& r : ranges) {
        if (!merged.empty() && merged.back().cbuf == r.cbuf && merged.back().sel_kind == r.sel_kind &&
            merged.back().sel_cbuf == r.sel_cbuf && merged.back().sel_offset == r.sel_offset &&
            merged.back().sel_stride == r.sel_stride) {
            DepRange& b = merged.back();
            if (b.bytes == 0) continue;
            if (r.bytes == 0) { b.offset = 0, b.bytes = 0; continue; }
            const uint64_t be = (uint64_t)b.offset + b.bytes, re = (uint64_t)r.offset + r.bytes;
            if (r.offset <= be) { b.bytes = (uint32_t)std::max(be, re) - b.offset; continue; }
        }
        merged.push_back(r);
    }
    if (merged.size() > kMaxDepRanges) {
        out = {};
        out.state = 2;
        return false;
    }
    out = {};
    out.state = 1;
    out.count = (uint8_t)merged.size();
    for (size_t i = 0; i < merged.size(); i++) out.ranges[i] = merged[i];
    return true;
}
}   // namespace mkwvk::wonder_motion
