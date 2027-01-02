"""Optional GPU check of Wonder's object motion shaders (gpu/vk/shaders/wonder_motion.{vert,frag}).

The motion pass draws a mesh again from the places its own vertex program stored (this frame's and the frame
before's). With ModernGL on an OpenGL 4.5 context the two shaders are run as they are (gl_VertexIndex and
gl_InstanceIndex named as their OpenGL equivalents): a moved mesh's vector must be exact to 0.01 px, a vertex
range or instance window that changed between frames must map by absolute vertex and instance number and poison
what the previous frame did not hold, all three primitive topologies and instanced draws work, and a mesh that is
not the visible surface writes nothing. No game data. Usage: python -B tests/test_wonder_motion_gpu.py
"""
RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

from pathlib import Path
import struct

import moderngl as gl
import numpy as np

WIDTH, HEIGHT = 64, 64
JITTER = (0.3, -0.7)
CLEAR = (100.0, 100.0, 0.0, 0.0)


def adapt(stage, source):
    if stage == "vertex":
        source = source.replace("layout(set=0,binding=0,std430)", "layout(std430, binding=0)")
        source = source.replace("layout(set=0,binding=1,std430)", "layout(std430, binding=1)")
        source = source.replace("layout(set=0,binding=4,std430)", "layout(std430, binding=4)")
        source = source.replace("layout(push_constant) uniform Params", "layout(std140, binding=0) uniform Params")
        source = source.replace("gl_VertexIndex", "gl_VertexID").replace("gl_InstanceIndex", "gl_InstanceID")
    else:
        source = source.replace("layout(set=0,binding=2) uniform sampler2D visibleDepth;", "uniform sampler2D visibleDepth;")
        source = source.replace("layout(push_constant) uniform Params", "layout(std140, binding=0) uniform Params")
        # (Vulkan's framebuffer y runs down and the game's viewport has negative height; OpenGL's runs up)
        source = source.replace("gl_FragCoord.xy", "vec2(gl_FragCoord.x, p.size.y - gl_FragCoord.y)")
    return source


class Overlay:
    def __init__(self, source):
        self.ctx = gl.create_standalone_context(require=450)
        vert = adapt("vertex", (source / "wonder_motion.vert").read_text(encoding="utf-8"))
        frag = adapt("frag", (source / "wonder_motion.frag").read_text(encoding="utf-8"))
        self.prog = self.ctx.program(vertex_shader=vert, fragment_shader=frag)
        self.now = self.ctx.buffer(bytes(1 << 16))
        self.old = self.ctx.buffer(bytes(1 << 16))
        self.now.bind_to_storage_buffer(0)
        self.old.bind_to_storage_buffer(1)
        self.links = self.ctx.buffer(bytes(4096))
        self.links.bind_to_storage_buffer(4)
        self.params = self.ctx.buffer(bytes(128))
        self.params.bind_to_uniform_block(0)
        self.vao = self.ctx.vertex_array(self.prog, [])
        self.target = self.ctx.texture((WIDTH, HEIGHT), 4, dtype="f4")
        self.depth_tex = self.ctx.texture((WIDTH, HEIGHT), 1, dtype="f4")
        self.depth_tex.filter = (gl.NEAREST, gl.NEAREST)
        self.depth_tex.repeat_x = self.depth_tex.repeat_y = False
        self.fbo = self.ctx.framebuffer(color_attachments=[self.target])
        self.indices = self.ctx.buffer(bytes(4096))

    def frame(self, now, old, push, depth=0.5, indices=None, mode=gl.TRIANGLES, count=0, instances=1, first=0, indexed=False):
        self.now.write(now.astype(np.float32).tobytes())
        self.old.write(old.astype(np.float32).tobytes())
        self.params.write(push)
        self.depth_tex.write(np.full((HEIGHT, WIDTH), depth, np.float32).tobytes())
        self.depth_tex.use(2)
        self.prog["visibleDepth"].value = 2
        self.fbo.use()
        self.fbo.clear(*CLEAR)
        self.ctx.viewport = (0, 0, WIDTH, HEIGHT)
        self.ctx.disable(gl.DEPTH_TEST | gl.BLEND | gl.CULL_FACE)
        if indexed:
            self.indices.write(np.asarray(indices, dtype=np.uint32).tobytes())
            arr = self.ctx.vertex_array(self.prog, [], index_buffer=self.indices,
                                        index_element_size=4)
            arr.render(mode, vertices=count, instances=instances)
            arr.release()
        else:
            self.vao.render(mode, vertices=count, first=first, instances=instances)
        raw = self.fbo.read(components=4, dtype="f4")
        return np.frombuffer(raw, np.float32).reshape(HEIGHT, WIDTH, 4)


def pack(now_at, before_at, first, vertices, before_first, before_vertices, now_stride=0, before_stride=0,
         instances=1, before_instances=1, inst_base=0, before_inst_base=0, each=0, links_at=0):
    now_stride = now_stride or vertices + 1
    before_stride = before_stride or before_vertices + 1
    return struct.pack("<2f2f14I", WIDTH, HEIGHT, JITTER[0], JITTER[1], now_at, before_at, first, vertices,
                       before_first, before_vertices, now_stride, before_stride, instances, before_instances,
                       inst_base, before_inst_base, each, links_at) + bytes(128 - 72)


def quad(x0, x1, y0, y1, w=1.0):
    # (top-left, bottom-left, bottom-right, top-right) clip space; z = 0 maps to OpenGL depth 0.5
    return [np.array([x0 * w, y0 * w, 0.0, w]), np.array([x0 * w, y1 * w, 0.0, w]),
            np.array([x1 * w, y1 * w, 0.0, w]), np.array([x1 * w, y0 * w, 0.0, w])]


def check(name, got, expected, mask=None):
    err = np.abs(got[..., :2] - expected)
    if mask is not None:
        err = err[mask]
        assert mask.any()
    worst = float(err.max())
    assert worst < 0.01, f"{name}: motion differs by {worst:.4f} px (expected {expected.flat[:2]}, got {got[0, 0, :2]})"
    return worst


def main():
    source = Path(__file__).resolve().parents[1] / "gpu/vk/shaders"
    o = Overlay(source)
    print(o.ctx.info["GL_RENDERER"])
    quad_a = np.array(quad(-1, 1, -1, 1), dtype=np.float32)
    # (1) exact motion, indexed triangles: previous x clip shifted by 4/W gives 2 px + jitter
    now = np.zeros((1024, 4), np.float32)
    old = np.zeros((1024, 4), np.float32)
    now[10:14] = quad_a
    old[20:24] = quad_a + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)
    idx = [0, 1, 2, 0, 2, 3]
    out = o.frame(now, old, pack(10, 20, 0, 4, 0, 4), indices=idx, count=6, indexed=True)
    exp = np.zeros((HEIGHT, WIDTH, 2), np.float32)
    exp[..., 0] = 2.0 + JITTER[0]
    exp[..., 1] = JITTER[1]
    worst = check("basic indexed", out, exp)

    # (2) previous frame in a different vertex span: places map by absolute vertex number
    now[10:14] = quad_a
    old[20:26] = 0
    old[20 + 2:20 + 6] = quad_a + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)   # absolute vertices 10..13
    idx10 = [10, 11, 12, 10, 12, 13]
    out = o.frame(now, old, pack(10, 20, 10, 4, 8, 6), indices=idx10, count=6, indexed=True)
    check("shifted span", out, exp)
    # (2b) previous frame does not hold that vertex range: poisoned before discards, sentinel stays
    out = o.frame(now, old, pack(10, 20, 10, 4, 100, 6), indices=idx10, count=6, indexed=True)
    assert np.allclose(out[..., :2], CLEAR[:2]), "a poisoned vertex range wrote motion"

    # (2c) a shorter previous span: left quad's vertices held, right quad's poisoned
    ll = quad(-1, 0, -1, 1)
    rr = quad(0, 1, -1, 1)
    now8 = np.zeros((1024, 4), np.float32)
    old8 = np.zeros((1024, 4), np.float32)
    now8[0:4] = ll
    now8[4:8] = rr
    old8[16:20] = np.array(ll, np.float32) + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)
    idx8 = [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7]
    out = o.frame(now8, old8, pack(0, 16, 0, 8, 0, 4), indices=idx8, count=12, indexed=True)
    left = np.zeros((HEIGHT, WIDTH), bool)
    left[:, :WIDTH // 2] = True
    check("shorter previous span, held half", out, exp, mask=left)
    assert np.allclose(out[left == False][:, :2], CLEAR[:2]), "an out-of-span vertex wrote motion"

    # (3) instances sliding base and changed stride: current instances 3,4; previous 2,3 -> only abs 3 pairs
    now_i = np.zeros((2048, 4), np.float32)
    old_i = np.zeros((2048, 4), np.float32)
    q = np.array(quad(-1, 0, -1, 1), np.float32)
    strip = q[[0, 1, 3, 2]]   # left half, triangle strip order
    now_i[100:104] = strip
    now_i[105:109] = np.array(quad(0, 1, -1, 1), np.float32)[[0, 1, 3, 2]]   # right half
    old_i[200:204] = strip                                               # previous local 0: abs 2 (unused)
    old_i[205:209] = strip + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)  # previous local 1: abs 3
    out = o.frame(now_i, old_i, pack(100, 200, 0, 4, 0, 4, now_stride=5, before_stride=5,
                                     instances=2, before_instances=2, inst_base=3, before_inst_base=2),
                  mode=gl.TRIANGLE_STRIP, count=4, instances=2, first=0)
    check("sliding instance base, held half", out, exp, mask=left)
    assert np.allclose(out[left == False][:, :2], CLEAR[:2]), "a poisoned instance wrote motion"
    # (3b) previous w not 1 still gives the same normalised previous position
    old[20:24] = (quad_a + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)) * np.array([2, 2, 2, 2], np.float32)
    out = o.frame(now, old, pack(10, 20, 0, 4, 0, 4), indices=idx, count=6, indexed=True)
    check("previous w = 2", out, exp)

    # (4) triangle fan and non-indexed strip topology draw places as current geometry
    now[10:14] = quad_a
    out = o.frame(now, old, pack(10, 20, 0, 4, 0, 4), mode=gl.TRIANGLE_FAN, count=4)
    check("fan non-indexed", out, exp)
    now_strip = now.copy()
    now_strip[10:14] = quad_a[[0, 1, 3, 2]]
    old_strip = old.copy()
    old_strip[20:24] = old[20:24][[0, 1, 3, 2]]
    out = o.frame(now_strip, old_strip, pack(10, 20, 0, 4, 0, 4), mode=gl.TRIANGLE_STRIP, count=4)
    check("strip non-indexed", out, exp)

    # (4b) a batch whose tiles changed their numbers: the left tile was number 1, the right one is new. Its own place is
    # measured from, not the place of the tile that had its number (64 px away here)
    tiles_old = np.zeros((1024, 4), np.float32)
    tiles_old[16:20] = np.array(quad(-3, -2, -1, 1), np.float32)
    tiles_old[20:24] = np.array(ll, np.float32) + np.array([4.0 / WIDTH, 0, 0, 0], np.float32)
    o.links.write(np.array([99, 99, 1, 0xffffffff], np.uint32).tobytes())
    out = o.frame(now8, tiles_old, pack(0, 16, 0, 8, 0, 8, each=4, links_at=2), indices=idx8, count=12, indexed=True)
    check("batch, renumbered tile", out, exp, mask=left)
    assert np.allclose(out[left == False][:, :2], CLEAR[:2]), "a new tile wrote motion"

    # (5) another surface is the one the picture shows there: nothing is written
    for other in (0.4, 0.6):
        out = o.frame(now, old, pack(10, 20, 0, 4, 0, 4), indices=idx, count=6, indexed=True, depth=other)
        assert np.allclose(out[..., :2], CLEAR[:2]), "a mesh that is not the visible surface wrote motion"
    print(f"max motion error: {worst:.5f} px")
    print("PASS: object motion shaders are exact for moved, changed-span, and instanced draws")


if __name__ == "__main__":
    main()
