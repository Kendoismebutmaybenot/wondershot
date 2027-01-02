"""Optional GPU check of the FSR reactive mask written by gpu/vk/shaders/wonder_flow.comp.

(a) A detailed hard-edged scene with depth steps, still camera, real jitter pairs with large and small deltas and
flag 1|32768: the mask on edge pixels averages under 0.03 and 99% of all pixels are under 0.1.
(b) A bright disc that appears over the scene at the same depth (a particle) and a region whose depth changes
(disocclusion): the mean mask inside each is above 0.9.
(c) With cameraFlags bit 65536 (DLSS takes no mask) the mask image keeps the value it already had.
ModernGL, NumPy, OpenGL 4.5, no game data. Optional --shader runs another revision (the test itself needs none).
Usage: python -B tests/test_wonder_fsr_mask_gpu.py [--shader PATH]
"""
RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

import argparse
import struct
from pathlib import Path

import moderngl as gl
import numpy as np

WIDTH, HEIGHT = 256, 144
PASSES = ((0, 2), (0, 4), (0, 8), (16, 16), (8, 8), (4, 4), (2, 2), (1, 1))
PHASES = 32
PHASE_PAIRS = ((1, 19), (2, 26), (4, 28), (7, 31),
               (30, 31), (25, 26), (15, 30), (8, 25))
FLAG_CAMERA = 1 | 32768
FLAG_NO_MASK = 1 | 32768 | 65536


def halton(n, base):
    f, v = 1.0, 0.0
    while n:
        f /= base
        v += f * (n % base)
        n //= base
    return v


def jitter(frame):
    i = frame % PHASES + 1
    return halton(i, 2) - .5, halton(i, 3) - .5


def detail(u, v):
    tile = (np.floor(u / 4.0).astype(np.int32) + np.floor(v / 3.0).astype(np.int32)) & 1
    c = np.where(tile == 0, 0.10, 0.90).astype(np.float64)
    c = np.where((np.floor(v / 2.0).astype(np.int32) % 2) == 0, 1.0 - c, c)
    c = np.where(((u * 0.79 + v * 0.51) % 2.3) < 0.8, 0.95 - 0.8 * c, c)
    rings = (((u * 0.9) % 11.0 - 5.5) ** 2 + ((v * 1.1) % 9.0 - 4.5) ** 2) < 4.0
    c = np.where(rings, 0.04, c)
    blocks = ((np.floor(u / 7.0).astype(np.int32) + np.floor(v / 5.0).astype(np.int32)) % 3) == 0
    c = np.where(blocks, np.minimum(1.0, 0.45 + 0.5 * c), c)
    return np.clip(c, 0.0, 1.0)


def colour(u, v):
    c = detail(u, v)
    return np.stack((c, 0.2 + 0.7 * (1.0 - c), np.where(c > 0.5, 0.9, 0.08)), axis=-1).astype(np.float32)


def depth(u, v):
    bx = np.floor(u / 13.0).astype(np.int32)
    by = np.floor(v / 9.0).astype(np.int32)
    return (0.22 + 0.16 * ((bx * 3 + by * 5) % 4)).astype(np.float32)


def grid():
    y, x = np.indices((HEIGHT, WIDTH), dtype=np.float64)
    return x, y


def scene_at(j):
    x, y = grid()
    u, v = x + .5 - j[0], y + .5 - j[1]
    return colour(u, v), depth(u, v)


def edge_mask(rgb, z):
    lum = rgb.mean(axis=-1)
    out = np.zeros((HEIGHT, WIDTH), bool)
    dx = (np.abs(np.diff(lum, axis=1)) > 0.18) | (np.abs(np.diff(z, axis=1)) > 0.04)
    out[:, :-1] |= dx
    out[:, 1:] |= dx
    dy = (np.abs(np.diff(lum, axis=0)) > 0.18) | (np.abs(np.diff(z, axis=0)) > 0.04)
    out[:-1, :] |= dy
    out[1:, :] |= dy
    return out


class Flow:
    def __init__(self, source):
        self.ctx = gl.create_standalone_context(require=450)
        source = source.replace("binding=8,", "binding=0,")
        self.shader = self.ctx.compute_shader(
            source.replace("layout(push_constant,row_major)", "layout(std140,row_major,binding=0)").replace(
                "layout(push_constant)", "layout(std140,binding=0)")
        )
        self.params = self.ctx.buffer(bytes(112))
        self.params.bind_to_uniform_block(0)

        def texture(channels, dtype="f2", scale=1):
            t = self.ctx.texture(((WIDTH + scale - 1) // scale, (HEIGHT + scale - 1) // scale), channels, dtype=dtype)
            t.repeat_x = t.repeat_y = False
            t.filter = (gl.LINEAR, gl.LINEAR) if channels == 4 else (gl.NEAREST, gl.NEAREST)
            return t

        self.scene, self.z, self.color, self.depth_tex = texture(4), texture(1, "f4"), texture(4), texture(1, "f4")
        self.motion, self.bias = texture(2), texture(1, "f1")
        self.levels = [[texture(4, scale=s) for s in (1, 2, 4, 8)] for _ in range(2)]
        self.tiles = [texture(2, scale=2), texture(2, scale=2)]

    def frame(self, frame, jitter, prev_jitter, flags, rgb, z):
        self.scene.write(np.dstack((rgb, z)).astype(np.float16).tobytes())
        self.z.write(z.astype(np.float32).tobytes())
        cur, prev = self.levels[frame], self.levels[1 - frame]
        identity = np.eye(4, dtype=np.float32)
        for i, (stride, scale) in enumerate(PASSES):
            level = max(0, stride.bit_length() - 2) if stride else i
            reset = frame == 0 if stride else i == 0
            self.params.write(struct.pack(
                "4i2fiI16f2f", WIDTH, HEIGHT, stride, reset,
                prev_jitter[0] - jitter[0], prev_jitter[1] - jitter[1], 0, flags,
                *identity.flat, *jitter))
            for k, tex in enumerate((cur[level] if level else self.scene, self.z, prev[level], self.tiles[i % 2])):
                tex.use(k)
            dest = self.motion if stride == 1 else self.tiles[1 - i % 2]
            for k, tex in enumerate((self.color, self.depth_tex, dest, cur[level + 1 if not stride else 0], self.bias), 4):
                tex.bind_to_image(k % 8, read=False, write=True)
            self.shader.run((WIDTH + 8 * scale - 1) // (8 * scale), (HEIGHT + 8 * scale - 1) // (8 * scale), 1)
            self.ctx.memory_barrier()
        self.ctx.finish()

    def pair_mask(self, previous, current, j0, j1, flags):
        self.frame(0, j0, j0, flags, *previous)
        self.frame(1, j1, j0, flags, *current)
        return np.frombuffer(self.bias.read(), dtype=np.uint8).reshape(HEIGHT, WIDTH).astype(np.float32) / 255.0


def changed_scene(j, particle_centre, particle_radius, depth_rect):
    x, y = grid()
    u, v = x + .5 - j[0], y + .5 - j[1]
    rgb = colour(u, v)
    z = depth(u, v)
    dx = u - particle_centre[0]
    dy = v - particle_centre[1]
    particle = dx * dx + dy * dy <= particle_radius * particle_radius
    rgb[particle] = np.array([4.0, 4.0, 4.0], np.float32)
    # Same depth over the particle; a separate rectangle changes depth only (disocclusion).
    x0, y0, x1, y1 = depth_rect
    in_rect = (u >= x0) & (u <= x1) & (v >= y0) & (v <= y1)
    z[in_rect] = 0.05
    return rgb, z, particle, in_rect


def erode(mask, radius=3):
    out = mask.copy()
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            shifted = np.zeros_like(mask)
            ys = slice(max(0, dy), HEIGHT + min(0, dy))
            xs = slice(max(0, dx), WIDTH + min(0, dx))
            yt = slice(max(0, -dy), HEIGHT + min(0, -dy))
            xt = slice(max(0, -dx), WIDTH + min(0, -dx))
            shifted[ys, xs] = mask[yt, xt]
            out &= shifted
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shader", type=Path, default=Path(__file__).resolve().parents[1] / "gpu/vk/shaders/wonder_flow.comp")
    source = ap.parse_args().shader.read_text(encoding="utf-8")
    flow = Flow(source)
    print(flow.ctx.info["GL_RENDERER"])

    # (a) detailed hard-edged still camera scene with depth steps, whole cycle's real jitter pairs.
    edge_means = []
    low_shares = []
    for p0, p1 in PHASE_PAIRS:
        j0, j1 = jitter(p0), jitter(p1)
        prev = scene_at(j0)
        cur = scene_at(j1)
        mask = flow.pair_mask(prev, cur, j0, j1, FLAG_CAMERA)
        edges = edge_mask(*cur)
        edge_mean = float(mask[edges].mean())
        low_share = float((mask < 0.1).mean())
        edge_means.append(edge_mean)
        low_shares.append(low_share)
        print(f"(a) phases {p0},{p1}: mask edge mean {edge_mean:.5f}, "
              f"pixels <0.1 {100 * low_share:.2f}%, p99 {float(np.percentile(mask, 99)):.4f}")

    # (b) an appearing bright disc at the same depth and a depth-changing rectangle (disocclusion).
    particle_centre = (64.0, 48.0)
    particle_radius = 15.0
    depth_rect = (160.0, 40.0, 232.0, 104.0)
    particle_means = []
    depth_means = []
    for p0, p1 in PHASE_PAIRS:
        j0, j1 = jitter(p0), jitter(p1)
        x, y = grid()
        u, v = x + .5 - j1[0], y + .5 - j1[1]
        dx = u - particle_centre[0]
        dy = v - particle_centre[1]
        particle = dx * dx + dy * dy <= particle_radius * particle_radius
        x0, y0, x1, y1 = depth_rect
        in_rect = (u >= x0) & (u <= x1) & (v >= y0) & (v <= y1)
        rgb, z, _, _ = changed_scene(j1, particle_centre, particle_radius, depth_rect)
        prev = scene_at(j0)
        mask = flow.pair_mask(prev, (rgb, z), j0, j1, FLAG_CAMERA)
        pin = erode(particle)
        din = erode(in_rect)
        pm = float(mask[pin].mean())
        dm = float(mask[din].mean())
        particle_means.append(pm)
        depth_means.append(dm)
        print(f"(b) phases {p0},{p1}: particle inside mean {pm:.4f} ({int(pin.sum())} px), "
              f"depth-change inside mean {dm:.4f} ({int(din.sum())} px)")

    # (c) flag 65536: the mask image is untouched.
    pattern = (np.arange(WIDTH * HEIGHT, dtype=np.uint64) * 37 % 256).astype(np.uint8).tobytes()
    flow.bias.write(pattern)
    j0, j1 = jitter(1), jitter(19)
    flow.frame(0, j0, j0, FLAG_NO_MASK, *scene_at(j0))
    flow.frame(1, j1, j0, FLAG_NO_MASK, *scene_at(j1))
    after = flow.bias.read()
    preserved = after == pattern
    flow.bias.write(pattern)
    flow.frame(0, j0, j0, FLAG_CAMERA, *scene_at(j0))
    flow.frame(1, j1, j0, FLAG_CAMERA, *scene_at(j1))
    mask_written = flow.bias.read() != pattern

    # Assertions after printing all numbers so a failing revision reports its margins.
    assert max(edge_means) < 0.03, f"mask mean on edge pixels {max(edge_means):.5f} >= 0.03"
    assert min(low_shares) >= 0.99, f"99% under 0.1 failed: {100 * min(low_shares):.2f}%"
    assert min(particle_means) > 0.9, f"appearing particle mask {min(particle_means):.4f} <= 0.9"
    assert min(depth_means) > 0.9, f"depth-change mask {min(depth_means):.4f} <= 0.9"
    assert preserved, "flag 65536 still wrote the bias mask image"
    assert mask_written, "the mask test did not write the mask without 65536"
    print(f"PASS: FSR reactive mask (max edge mean {max(edge_means):.5f}, min particle {min(particle_means):.4f}, "
          f"min depth {min(depth_means):.4f}; 65536 preserves the image)")


if __name__ == "__main__":
    main()
