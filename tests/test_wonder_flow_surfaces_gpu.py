"""Check motion-vector spill at a smooth surface beside moving particles.

Optional: NumPy, ModernGL, OpenGL 4.5. No game assets. Supply --shader PATH
to compare to another revision. The water and cylinder have known, different
motion, and both images receive real subpixel sample jitter.
"""

RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

import argparse
import struct
from pathlib import Path

import moderngl as gl
import numpy as np

WIDTH, HEIGHT = 384, 224
PASSES = ((0, 2), (0, 4), (0, 8), (16, 16), (8, 8), (4, 4), (2, 2), (1, 1))
JITTER_PAIRS = (
    ((0, 0), (0.25, -0.37)),
    ((-0.28, 0.4), (0.41, 0.1)),
    ((0.31, 0.16), (-0.29, -0.42)),
    ((-0.13, -0.33), (0.35, 0.37)),
)


def scene(frame, jitter, camera):
    y, x = np.indices((HEIGHT, WIDTH), np.float32)
    x = x - jitter[0] + frame * camera
    y -= jitter[1]
    u, v = x - 70, y - 65
    cylinder = (u >= 0) & (u < 222) & (v >= 0) & (v < 140)
    shade = 0.24 + 0.47 * np.exp(-(((u - 64) / 28) ** 2)) + 0.13 * np.cos(u * 0.062) + 0.03 * np.sin(v * 0.10)
    shade += 0.26 * np.exp(-(((u - 147) / 2.5) ** 2)) + 0.13 * ((v >= 12) & (v <= 18))
    bg = (
        0.40
        + 0.06 * np.sin(x * 0.17)
        + 0.05 * np.cos(y * 0.24)
        + 0.055 * np.sin(x * 0.13 + y * 0.09)
        + 0.045 * np.cos(x * 0.08 - y * 0.14)
    )
    rgb = np.stack((0.55 * bg, 0.8 * bg, 1.3 * bg), -1)
    rgb[cylinder] = np.stack((0.05 * shade, 0.78 * shade, 0.11 * shade), -1)[cylinder]
    depth = np.where(cylinder, 0.38, 0.68)
    droplets = np.zeros_like(cylinder)
    for k in range(12):
        u = (x - (84 + (k * 37) % 190 + frame * 5)) / (3 + k % 4)
        v = (y - (64 + (k * 29) % 132 - frame * 7)) / (4 + (2 * k) % 5)
        mask = u * u + v * v < 1
        highlight = 0.7 + 0.4 * np.exp(-5 * ((u + 0.35) ** 2 + (v + 0.1) ** 2))
        rgb[mask] = highlight[mask, None] * [0.72, 1.03, 1.32]
        depth[mask] = 0.15
        droplets |= mask
    return np.dstack((rgb, depth)).astype(np.float32), cylinder, droplets


def grow(mask, radius):
    """Exact disk dilation; scoring stays clear of the test image boundaries."""
    r = int(np.ceil(radius))
    out = np.zeros_like(mask)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy < radius * radius:
                out |= np.roll(mask, (dy, dx), axis=(0, 1))
    return out


class Flow:
    def __init__(self, source):
        self.ctx = gl.create_standalone_context(require=450)
        # In OpenGL image and sampler slots are separate; Vulkan's push constants
        # become a UBO. All production shader math and dispatches are unchanged.
        source = source.replace("binding=8,", "binding=0,")
        self.shader = self.ctx.compute_shader(
            source.replace("layout(push_constant,row_major)", "layout(std140,row_major,binding=0)").replace(
                "layout(push_constant)", "layout(std140,binding=0)"
            )
        )
        self.params = self.ctx.buffer(bytes(112))
        self.params.bind_to_uniform_block(0)

        def texture(channels, dtype="f2", scale=1):
            tex = self.ctx.texture(((WIDTH + scale - 1) // scale, (HEIGHT + scale - 1) // scale), channels, dtype=dtype)
            tex.repeat_x = tex.repeat_y = False
            tex.filter = (gl.LINEAR, gl.LINEAR) if channels == 4 else (gl.NEAREST, gl.NEAREST)
            return tex

        self.scene, self.z, self.color, self.depth = texture(4), texture(1, "f4"), texture(4), texture(1, "f4")
        self.motion, self.bias = texture(2), texture(1, "f1")
        self.levels = [[texture(4, scale=s) for s in (1, 2, 4, 8)] for _ in range(2)]
        self.tiles = [texture(2, scale=2), texture(2, scale=2)]

    def run(self, frame, jitter, prev_jitter, camera, camera_known=True):
        data, cylinder, droplets = scene(frame, jitter, camera)
        self.scene.write(data.astype(np.float16).tobytes())
        self.z.write(data[:, :, 3].tobytes())
        cur, prev = self.levels[frame], self.levels[1 - frame]
        for i, (stride, scale) in enumerate(PASSES):
            level = max(0, stride.bit_length() - 2) if stride else i
            reset = frame == 0 if stride else i == 0
            matrix = np.identity(4, dtype=np.float32)
            # Unlike the particle, a world-static point moves camera pixels under this projection.
            matrix[0, 3] = 2.0 * camera / WIDTH
            self.params.write(
                struct.pack(
                    "4i2fiI16f2f",
                    WIDTH,
                    HEIGHT,
                    stride,
                    reset,
                    prev_jitter[0] - jitter[0],
                    prev_jitter[1] - jitter[1],
                    0,
                    3 if camera_known else 0,
                    *matrix.flat,
                    *jitter,
                )
            )
            for k, tex in enumerate((cur[level] if level else self.scene, self.z, prev[level], self.tiles[i % 2])):
                tex.use(k)
            dest = self.motion if stride == 1 else self.tiles[1 - i % 2]
            for k, tex in enumerate((self.color, self.depth, dest, cur[level + 1 if not stride else 0], self.bias), 4):
                tex.bind_to_image(k % 8, read=False, write=True)
            self.shader.run((WIDTH + 8 * scale - 1) // (8 * scale), (HEIGHT + 8 * scale - 1) // (8 * scale))
            self.ctx.memory_barrier()
        motion = np.frombuffer(self.motion.read(), np.float16).reshape(HEIGHT, WIDTH, 2).astype(np.float32)
        assert np.isfinite(motion).all() and (frame or not motion.any())
        return motion, cylinder, droplets


def scores(flow, camera, camera_known=True):
    errors = [[] for _ in range(3)]
    y, x = np.indices((HEIGHT, WIDTH))
    for j0, j1 in JITTER_PAIRS:
        _, c0, d0 = flow.run(0, j0, j0, camera, camera_known)
        motion, c, d = flow.run(1, j1, j0, camera, camera_known)
        x0 = np.rint(x + camera + j0[0] - j1[0]).astype(int).clip(0, WIDTH - 1)
        y0 = np.rint(y + j0[1] - j1[1]).astype(int).clip(0, HEIGHT - 1)
        # No expected reprojection for newly uncovered pixels. Shrink the mask
        # away from the silhouette and distinguish particles from their neighbours.
        visible = c & ~d & c0[y0, x0] & ~d0[y0, x0] & ~grow(~c, 3.01)
        near = visible & grow(d, 9.0)
        foreground = d & ~grow(~d, 1.51)
        surface_error = np.linalg.norm(motion - [camera, 0], axis=2)
        drop_error = np.linalg.norm(motion - [camera - 5, 7], axis=2)
        for acc, values in zip(errors, (surface_error[near], surface_error[visible], drop_error[foreground])):
            acc.append(values)
    return [np.mean(np.concatenate(a) > 1) for a in errors]


def slit_scene(frame, jitter, camera):
    # Authored fixture: separated opaque cylinders, a bright sliver behind them, and
    # a small independently moving foreground disc. The camera displacement is exact.
    y, x = np.indices((HEIGHT, WIDTH), np.float32)
    x = x - jitter[0] + frame * camera
    y = y - jitter[1]
    pos = np.mod(x + 4.6, 57.0)
    pipe = (pos < 52.4) & (y > 51.2) & (y < 191.7)
    body = 0.10 + 0.17 * np.exp(-(((pos - 32.0) / 7.0) ** 2))
    base = 0.58 + 0.05 * np.sin(x * 0.29) + 0.04 * np.cos(y * 0.19)
    rgb = np.stack((0.75 * base, base, 1.15 * base), axis=-1)
    rgb[pipe] = np.stack((0.09 * body, 0.96 * body, 0.21 * body), axis=-1)[pipe]
    depth = np.where(pipe, 0.114, 0.153)
    u = (x - 194.0 - frame * 6.0) / 8.0
    v = (y - 118.0 + frame * 5.0) / 8.0
    mover = u * u + v * v < 1.0
    paint = 0.65 + 0.23 * np.sin(3.4 * u) + 0.09 * v
    rgb[mover] = paint[mover, None] * [1.0, 0.44, 0.08]
    depth[mover] = 0.091
    return np.dstack((rgb, depth)).astype("f4"), pipe, mover


def slit_scores(flow, known):
    global scene
    original = scene
    scene = slit_scene
    errors = []
    motion_errors = []
    y, x = np.indices((HEIGHT, WIDTH))
    camera = 3.0
    try:
        for j0, j1 in JITTER_PAIRS:
            flow.run(0, j0, j0, camera, known)
            motion, mask, mover = flow.run(1, j1, j0, camera, known)
            border = grow(mask, 1.51) & grow(~mask, 1.51) & ~grow(mover, 12.0)
            border &= (x > 12) & (x < WIDTH - 12) & (y > 60) & (y < 181)
            errors.extend(np.linalg.norm(motion[border] - [camera, 0], axis=-1))
            core = mover & ~grow(~mover, 2.51)
            motion_errors.extend(np.linalg.norm(motion[core] - [camera - 6.0, 5.0], axis=-1))
    finally:
        scene = original
    return np.mean(np.array(errors) > 0.5), np.mean(np.array(motion_errors) > 1.0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shader", type=Path, default=Path(__file__).resolve().parents[1] / "gpu/vk/shaders/wonder_flow.comp"
    )
    flow = Flow(parser.parse_args().shader.read_text())
    print(flow.ctx.info["GL_RENDERER"])
    fallback = scores(flow, 4, camera_known=False)
    stationary = scores(flow, 0)
    panning = scores(flow, 4)
    print(
        "Fraction >1 input pixel error (near droplets, whole visible surface, droplets):",
        "static",
        stationary,
        "panning",
        panning,
    )
    print("No verified camera, panning fallback:", fallback)
    assert stationary[0] < 0.18, "motion leaked onto the stationary surface beside the droplets"
    assert panning[1] < 0.20, "the cylinder failed to follow the moving camera"
    assert panning[2] < 0.65 and panning[2] <= fallback[2] + 0.06, "do not silence genuine foreground motion"

    unguided = slit_scores(flow, False)
    guided = slit_scores(flow, True)
    print(
        "Fraction of static slit vectors >0.5px and foreground mover errors >1px:",
        "image only",
        unguided,
        "native guidance",
        guided,
    )
    assert guided[0] < 0.10 and guided[0] < unguided[0] - 0.05, (
        "jitter was misread as motion across a stationary background slit"
    )
    assert guided[1] <= unguided[1] + 0.08, (
        "an independent opaque foreground object must not inherit the background camera"
    )
