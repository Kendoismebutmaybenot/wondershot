"""Optional GPU check of Wonder's player depth mask under viewport jitter (gpu/vk/vk_draw.cpp wonder_jitter).

A slanted-edge shape is rendered into an HDR colour target and an R16G16F/R32G32F depth mask with real viewport
jitter, composited like the game does (mask == 0 -> background, else the shape's colour) and averaged over one
whole 4K phase cycle (4K Performance's 32 phases). With the mask jittered alongside the shape, the averaged
silhouette is close to the 16x16-supersampled true coverage; with the mask left un-jittered it stays a staircase
and the error is much larger. ModernGL, OpenGL 4.5, no game data. Run: python -B tests/test_wonder_player_mask_gpu.py
"""
RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

import math

import moderngl as gl
import numpy as np

WIDTH, HEIGHT = 3840, 2160
PHASES = 32                       # 4K Performance's phase count (dlss_jitter_phases(1920, 1080, 3840, 2160))
SUPERSAMPLE = 16
CENTRE = (WIDTH / 2.0, HEIGHT / 2.0)
HALF = (1250.0, 420.0)
ANGLE = math.radians(20.0)
COS, SIN = math.cos(ANGLE), math.sin(ANGLE)
BACKGROUND = (0.02, 0.03, 0.05)
SHAPE_COLOUR = (1.6, 0.7, 0.25)   # HDR, above 1


def halton(n, base):
    f, v = 1.0, 0.0
    while n:
        f /= base
        v += f * (n % base)
        n //= base
    return v


def jitter(phase):
    i = phase % PHASES + 1
    return halton(i, 2) - .5, halton(i, 3) - .5


def shape_vertices():
    corners = []
    for lx, ly in ((-HALF[0], -HALF[1]), (HALF[0], -HALF[1]), (HALF[0], HALF[1]), (-HALF[0], HALF[1])):
        x = CENTRE[0] + COS * lx - SIN * ly
        y = CENTRE[1] + SIN * lx + COS * ly
        corners.append((x, y))
    return np.array(corners, dtype="f4")


VERTEX = """#version 450
in vec2 in_pos;
uniform vec2 size;
uniform vec2 jitter;
uniform float depth;
void main() {
    vec2 p = in_pos + jitter;
    gl_Position = vec4(p.x / size.x * 2.0 - 1.0, p.y / size.y * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
}
"""
FRAG_COLOUR = """#version 450
out vec4 f_colour;
uniform vec4 colour;
void main() { f_colour = colour; }
"""
FRAG_MASK = """#version 450
out vec4 f_mask;
uniform vec4 mask;
void main() { f_mask = mask; }
"""
COMPOSITE = """#version 450
layout(local_size_x=8, local_size_y=8) in;
layout(binding=0) uniform sampler2D colour;
layout(binding=1) uniform sampler2D mask;
layout(binding=2, r32f) uniform image2D accum;
uniform int first;
uniform vec4 background;
void main() {
    ivec2 p = ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(p, imageSize(accum)))) return;
    vec4 c = texelFetch(colour, p, 0);
    vec4 m = texelFetch(mask, p, 0);
    // The game's composite: discard where the mask is 0 (background), else the shape's colour.
    vec4 out_colour = (m.r != 0.0 || m.g != 0.0) ? c : background;
    float shape = out_colour.r > 0.5 ? 1.0 : 0.0;
    float was = first != 0 ? 0.0 : imageLoad(accum, p).r;
    imageStore(accum, p, vec4(was + shape));
}
"""
COVERAGE = """#version 450
layout(local_size_x=8, local_size_y=8) in;
layout(binding=0, r32f) uniform image2D coverage;
uniform vec2 centre;
uniform vec2 extent;
uniform float c;
uniform float s;
void main() {
    ivec2 p = ivec2(gl_GlobalInvocationID.xy);
    if (any(greaterThanEqual(p, imageSize(coverage)))) return;
    float hit = 0.0;
    for (int j = 0; j < %d; ++j)
        for (int i = 0; i < %d; ++i) {
            vec2 q = vec2(p) + (vec2(float(i), float(j)) + 0.5) / float(%d);
            vec2 d = q - centre;
            vec2 l = vec2(c * d.x + s * d.y, -s * d.x + c * d.y);
            if (abs(l.x) <= extent.x && abs(l.y) <= extent.y) hit += 1.0;
        }
    imageStore(coverage, p, vec4(hit / float(%d * %d)));
}
""" % (SUPERSAMPLE, SUPERSAMPLE, SUPERSAMPLE, SUPERSAMPLE, SUPERSAMPLE)


class MaskRenderer:
    def __init__(self, ctx, mask_dtype):
        self.ctx = ctx
        self.colour_tex = ctx.texture((WIDTH, HEIGHT), 4, dtype="f2")
        self.mask_tex = ctx.texture((WIDTH, HEIGHT), 2, dtype=mask_dtype)
        self.depth_colour = ctx.depth_renderbuffer((WIDTH, HEIGHT))
        self.depth_mask = ctx.depth_renderbuffer((WIDTH, HEIGHT))
        self.fbo_colour = ctx.framebuffer([self.colour_tex], self.depth_colour)
        self.fbo_mask = ctx.framebuffer([self.mask_tex], self.depth_mask)
        for tex in (self.colour_tex, self.mask_tex):
            tex.filter = (gl.NEAREST, gl.NEAREST)
        for fbo in (self.fbo_colour, self.fbo_mask):
            fbo.depth_mask = True
        self.prog_colour = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAG_COLOUR)
        self.prog_mask = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAG_MASK)
        self.vbo = ctx.buffer(shape_vertices().tobytes())
        self.vao_colour = ctx.vertex_array(self.prog_colour, [(self.vbo, "2f", "in_pos")])
        self.vao_mask = ctx.vertex_array(self.prog_mask, [(self.vbo, "2f", "in_pos")])
        for prog in (self.prog_colour, self.prog_mask):
            prog["size"].value = (WIDTH, HEIGHT)
            prog["depth"].value = 0.5
        self.prog_colour["colour"].value = (*SHAPE_COLOUR, 1.0)
        self.prog_mask["mask"].value = (0.5, 0.25, 0.0, 0.0)
        self.accum = ctx.texture((WIDTH, HEIGHT), 1, dtype="f4")
        self.accum.filter = (gl.NEAREST, gl.NEAREST)
        self.comp = ctx.compute_shader(COMPOSITE)
        self.comp["background"].value = (*BACKGROUND, 1.0)

    def render(self, mask_jittered):
        ctx = self.ctx
        ctx.enable(gl.DEPTH_TEST)
        ctx.viewport = (0, 0, WIDTH, HEIGHT)
        for phase in range(PHASES):
            jx, jy = jitter(phase)
            # Vueport/geometry jitter is x right, y down in the game; GL is y up.
            jitter_gl = (jx, -jy)
            self.fbo_colour.use()
            self.fbo_colour.clear(*BACKGROUND, 1.0)
            self.prog_colour["jitter"].value = jitter_gl
            self.vao_colour.render(gl.TRIANGLE_FAN)
            self.fbo_mask.use()
            self.fbo_mask.clear(0.0, 0.0, 0.0, 0.0, depth=1.0)
            self.prog_mask["jitter"].value = jitter_gl if mask_jittered else (0.0, 0.0)
            self.vao_mask.render(gl.TRIANGLE_FAN)
            self.colour_tex.use(0)
            self.mask_tex.use(1)
            self.accum.bind_to_image(2, read=True, write=True)
            self.comp["first"].value = 1 if phase == 0 else 0
            self.comp.run(WIDTH // 8, HEIGHT // 8, 1)
            ctx.memory_barrier()
        ctx.finish()
        data = np.frombuffer(self.accum.read(), dtype=np.float32).reshape(HEIGHT, WIDTH)
        return data / PHASES


def true_coverage(ctx):
    tex = ctx.texture((WIDTH, HEIGHT), 1, dtype="f4")
    tex.filter = (gl.NEAREST, gl.NEAREST)
    prog = ctx.compute_shader(COVERAGE)
    prog["centre"].value = CENTRE
    prog["extent"].value = HALF
    prog["c"].value = COS
    prog["s"].value = SIN
    tex.bind_to_image(0, read=False, write=True)
    prog.run(WIDTH // 8, HEIGHT // 8, 1)
    ctx.memory_barrier()
    ctx.finish()
    return np.frombuffer(tex.read(), dtype=np.float32).reshape(HEIGHT, WIDTH)


def main():
    ctx = gl.create_standalone_context(require=450)
    print(ctx.info["GL_RENDERER"])
    coverage = true_coverage(ctx)
    edge = (coverage > 0.02) & (coverage < 0.98)
    assert edge.sum() > 1000, "the fixture has no edge pixels"
    for mask_dtype in ("f2", "f4"):
        renderer = MaskRenderer(ctx, mask_dtype)
        jittered = renderer.render(True)
        static = renderer.render(False)
        err_jittered = np.abs(jittered - coverage)
        err_static = np.abs(static - coverage)
        rmse_jittered = float(np.sqrt(np.mean(err_jittered ** 2)))
        rmse_static = float(np.sqrt(np.mean(err_static ** 2)))
        edge_j = float(err_jittered[edge].mean())
        edge_s = float(err_static[edge].mean())
        print(f"mask {'R16G16F' if mask_dtype == 'f2' else 'R32G32F'}: "
              f"jittered max {float(err_jittered.max()):.4f} rmse {rmse_jittered:.5f} edge {edge_j:.4f}; "
              f"not jittered max {float(err_static.max()):.4f} rmse {rmse_static:.5f} edge {edge_s:.4f}")
        # Jittered mask: the averaged silhouette follows the supersampled coverage closely.
        assert float(err_jittered.max()) < 0.12, "the jittered mask silhouette is not close to true coverage"
        assert rmse_jittered < 0.004, "the jittered mask silhouette error is too large"
        # Un-jittered mask: the average stays a staircase, far from the true coverage.
        assert float(err_static.max()) > 0.35, "the un-jittered mask average is not a staircase"
        assert rmse_static > 3.0 * rmse_jittered and edge_s > 2.0 * edge_j, \
            "the un-jittered mask is not clearly worse than the jittered one"
        assert float(err_static.max()) > 0.30 and float(err_static.max()) > 2.5 * float(err_jittered.max()), \
            "the un-jittered mask max error is not clearly larger"
    print("PASS: jittered player mask matches true coverage; un-jittered mask stays a staircase")


if __name__ == "__main__":
    main()
