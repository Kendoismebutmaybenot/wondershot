"""Optional GPU check of Wonder's camera vectors (gpu/vk/shaders/wonder_flow.comp, cameraFlags bit 15: 32768).

A hard-edged, detailed scene is drawn at real sub-pixel jitter phases for several pairs of phases. With the camera
flag set and a reprojection matrix, every pixel's motion (edges included) must be the true reprojected motion within
0.02 px for a still camera, an orthographic pan and a perspective camera moving over ground with depth, under both
clip-z conventions (cameraFlags bit 2, minus_w). Without the flag the edge pixels of the still camera are worse; with
the flag set but the camera invalid (bit 1 clear) the image motion is left as it was. ModernGL, NumPy, OpenGL 4.5,
no game data. Usage: python -B tests/test_wonder_vectors_gpu.py [--shader PATH]
"""
RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

import argparse
import struct
from pathlib import Path

import moderngl as gl
import numpy as np

WIDTH, HEIGHT = 160, 96
PASSES = ((0, 2), (0, 4), (0, 8), (16, 16), (8, 8), (4, 4), (2, 2), (1, 1))
PHASES = 32   # 4K Performance's phase count (dlss_jitter_phases(1920, 1080, 3840, 2160))
PHASE_PAIRS = ((1, 19), (2, 26), (4, 28), (7, 31),      # real phases, deltas under 0.1 px
               (30, 31), (25, 26), (15, 30), (8, 25))   # real phases, deltas 0.92-0.95 px
PAN = np.array([30.0, -12.0], np.float32)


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
    c = np.where(tile == 0, 0.12, 0.88).astype(np.float64)
    c = np.where(((np.floor(v / 2.0).astype(np.int32) % 3) == 0), 1.0 - c, c)
    c = np.where(((u * 0.71 + v * 0.43) % 1.9) < 0.62, 0.95 - 0.8 * c, c)
    c = np.where((((u * 0.9) % 9.0 - 4.5) ** 2 + ((v * 1.1) % 8.0 - 4.0) ** 2) < 3.2, 0.03, c)
    return np.clip(c, 0.0, 1.0)


def colour(u, v):
    c = detail(u, v)
    return np.stack((c, 1.0 - 0.75 * c, np.where(c > 0.5, 0.95, 0.08)), axis=-1).astype(np.float32)


def depth_2d(u, v):
    return (0.15 + 0.70 * (((u * 0.37 + v * 0.23) % 13.0) / 13.0)).astype(np.float32)


def grid():
    y, x = np.indices((HEIGHT, WIDTH), dtype=np.float64)
    return x, y


def still_2d(j, shift=(0.0, 0.0)):
    x, y = grid()
    u, v = x + .5 - j[0] - shift[0], y + .5 - j[1] - shift[1]
    return colour(u, v), depth_2d(u, v)


def norm(v):
    return v / np.linalg.norm(v)


def look_at(eye, target, up=(0.0, 1.0, 0.0)):
    eye, target, up = np.array(eye, float), np.array(target, float), np.array(up, float)
    f = norm(target - eye)
    s = norm(np.cross(f, up))
    u = np.cross(s, f)
    v = np.eye(4)
    v[0, :3], v[1, :3], v[2, :3] = s, u, -f
    v[0, 3], v[1, 3], v[2, 3] = -s @ eye, -u @ eye, f @ eye
    return v


def projection(minus_w, near=0.5, far=40.0, fov_y=40.0):
    p = np.zeros((4, 4))
    f = 1.0 / np.tan(np.radians(fov_y) / 2.0)
    p[0, 0] = f / (WIDTH / HEIGHT)
    p[1, 1] = f
    if minus_w:
        p[2, 2] = (far + near) / (near - far)
        p[2, 3] = 2 * far * near / (near - far)
    else:
        p[2, 2] = far / (near - far)
        p[2, 3] = far * near / (near - far)
    p[3, 2] = -1.0
    return p


class Perspective:
    def __init__(self, minus_w, eye_cur, eye_prev, target=(0.0, 0.0, 0.0)):
        self.minus_w = minus_w
        self.p = projection(minus_w)
        self.v_cur = look_at(eye_cur, target)
        self.v_prev = look_at(eye_prev, target)
        self.m_cur = self.p @ self.v_cur
        self.m_prev = self.p @ self.v_prev
        self.eye_cur = np.array(eye_cur, float)
        self.eye_prev = np.array(eye_prev, float)
        self.reproject = (self.m_prev @ np.linalg.inv(self.m_cur)).astype(np.float32)

    def world(self, eye, j):
        x, y = grid()
        u, v = x + .5 - j[0], y + .5 - j[1]
        xndc = (u / WIDTH) * 2.0 - 1.0
        yndc = 1.0 - (v / HEIGHT) * 2.0
        dcam = np.stack((xndc / self.p[0, 0], yndc / self.p[1, 1], -np.ones_like(xndc)), axis=-1)
        v = self.v_cur if eye is self.eye_cur else self.v_prev
        dw = dcam @ v[:3, :3]
        t = -eye[1] / dw[..., 1]
        return eye + dw * t[..., None]

    def render(self, eye, j):
        world = self.world(eye, j)
        m = self.m_cur if eye is self.eye_cur else self.m_prev
        clip = world @ m[:, :3].T + m[:, 3]
        z = clip[..., 2] / clip[..., 3]
        raw = (z + 1.0) / 2.0 if self.minus_w else z
        return colour(world[..., 0] * 35.0, world[..., 2] * 35.0), raw.astype(np.float32)

    def expected(self, j):
        world = self.world(self.eye_cur, j)
        clip = world @ self.m_prev[:, :3].T + self.m_prev[:, 3]
        ndc = clip[..., :2] / clip[..., 3:4]
        x, y = grid()
        u_prev = (ndc[..., 0] * .5 + .5) * WIDTH
        v_prev = (.5 - ndc[..., 1] * .5) * HEIGHT
        return np.stack((u_prev - (x + .5 - j[0]), v_prev - (y + .5 - j[1])), axis=-1).astype(np.float32)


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

        self.scene, self.z, self.color, self.depth = texture(4), texture(1, "f4"), texture(4), texture(1, "f4")
        self.motion, self.bias = texture(2), texture(1, "f1")
        self.levels = [[texture(4, scale=s) for s in (1, 2, 4, 8)] for _ in range(2)]
        self.tiles = [texture(2, scale=2), texture(2, scale=2)]

    def frame(self, frame, jitter, prev_jitter, flags, matrix, rgb, z):
        self.scene.write(np.dstack((rgb, z)).astype(np.float16).tobytes())
        self.z.write(z.astype(np.float32).tobytes())
        cur, prev = self.levels[frame], self.levels[1 - frame]
        for i, (stride, scale) in enumerate(PASSES):
            level = max(0, stride.bit_length() - 2) if stride else i
            reset = frame == 0 if stride else i == 0
            self.params.write(struct.pack(
                "4i2fiI16f2f", WIDTH, HEIGHT, stride, reset,
                prev_jitter[0] - jitter[0], prev_jitter[1] - jitter[1],
                0, flags, *np.asarray(matrix, np.float32).flat, *jitter))
            for k, tex in enumerate((cur[level] if level else self.scene, self.z, prev[level], self.tiles[i % 2])):
                tex.use(k)
            dest = self.motion if stride == 1 else self.tiles[1 - i % 2]
            for k, tex in enumerate((self.color, self.depth, dest, cur[level + 1 if not stride else 0], self.bias), 4):
                tex.bind_to_image(k % 8, read=False, write=True)
            self.shader.run((WIDTH + 8 * scale - 1) // (8 * scale), (HEIGHT + 8 * scale - 1) // (8 * scale))
            self.ctx.memory_barrier()
        motion = np.frombuffer(self.motion.read(), np.float16).reshape(HEIGHT, WIDTH, 2).astype(np.float32)
        assert np.isfinite(motion).all()
        return motion

    def pair(self, j0, j1, flags, matrix, previous, current):
        # previous and current are (rgb, z) for frame 0 (j0) and frame 1 (j1)
        self.frame(0, j0, j0, flags, matrix, *previous)
        return self.frame(1, j1, j0, flags, matrix, *current)


def edge_mask(rgb):
    gray = rgb.mean(axis=-1) if rgb.ndim == 3 else rgb
    out = np.zeros((HEIGHT, WIDTH), bool)
    dx = np.abs(np.diff(gray, axis=1)) > 0.25
    dy = np.abs(np.diff(gray, axis=0)) > 0.25
    out[:, :-1] |= dx
    out[:, 1:] |= dx
    out[:-1, :] |= dy
    out[1:, :] |= dy
    return out


def check_all(name, flow, j0, j1, flags, matrix, previous, current, expected, tolerance=0.02):
    motion = flow.pair(j0, j1, flags, matrix, previous, current)
    err = np.linalg.norm(motion - expected, axis=2)
    worst = float(err.max())
    assert worst < tolerance, f"{name}: pixel motion differs from the true one by {worst:.4f} px (limit {tolerance})"
    return motion, err


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shader", type=Path, default=Path(__file__).resolve().parents[1] / "gpu/vk/shaders/wonder_flow.comp")
    source = ap.parse_args().shader.read_text(encoding="utf-8")
    flow = Flow(source)
    print(flow.ctx.info["GL_RENDERER"])

    worst = {"still": 0.0, "ortho": 0.0, "perspective": 0.0}
    for minus_w in (False, True):
        clip_bit = 2 if minus_w else 0
        cam_flags = 1 | 32768 | clip_bit
        zero = np.zeros((HEIGHT, WIDTH, 2), np.float32)

        # (a) still camera: the true motion is zero at every pixel, edges included.
        eye = np.array([0.55, 1.4, 2.8])
        eye_opposite = np.array([-0.55, 1.4, 2.8])
        ident = np.eye(4, dtype=np.float32)
        still = Perspective(minus_w, eye, eye)
        for p0, p1 in PHASE_PAIRS:
            j0, j1 = jitter(p0), jitter(p1)
            prev = still_2d(j0)
            cur = still_2d(j1)
            _, err = check_all(f"still minus_w={minus_w} phases {p0},{p1}", flow, j0, j1, cam_flags, ident,
                               prev, cur, zero)
            worst["still"] = max(worst["still"], float(err.max()))
        # Negative control: without flag 32768 the still camera's edge pixels are worse.
        j0, j1 = jitter(0), jitter(2)
        prev, cur = still_2d(j0), still_2d(j1)
        with_cam, err_with = check_all(f"still control flags minus_w={minus_w}", flow, j0, j1, cam_flags, ident,
                                       prev, cur, zero)
        without, err_without = check_all(f"still control no flag minus_w={minus_w}", flow, j0, j1, 1 | clip_bit, ident,
                                         prev, cur, zero, tolerance=1e9)
        edges = edge_mask(cur[0])
        assert edges.sum() > 200, "the still fixture has no edges"
        worse = float(err_without[edges].mean())
        best = float(err_with[edges].max())
        assert worse > 0.02 and worse > 2.0 * best + 0.01, \
            f"without flag 32768 edge motion error {worse:.4f} is not worse than with flag {best:.4f}"
        # Flag set but the camera invalid (bit 1 clear): image motion unchanged, not zero at edges.
        fallback = flow.pair(j0, j1, 32768 | clip_bit, ident, prev, cur)
        plain = flow.pair(j0, j1, clip_bit, ident, prev, cur)
        assert np.array_equal(fallback, plain), "32768 without bit 1 changed the image-motion result"
        fallback_gap = float(np.max(np.abs(fallback - zero)))
        assert fallback_gap > 0.02, "the invalid-camera fallback is indistinguishable from zero"
        print(f"still minus_w={minus_w}: edge error without flag {worse:.4f} px, with flag max {best:.4f} px; "
              f"invalid-camera fallback differs from zero by {fallback_gap:.4f} px")

        # (b) orthographic pan, 30 px: the motion is the same pan at every pixel, any depth; the
        # pixels whose previous position is off the picture (entering at the border) keep it too.
        pan = PAN
        ortho = np.eye(4, dtype=np.float32)
        ortho[0, 3] = 2.0 * pan[0] / WIDTH
        ortho[1, 3] = -2.0 * pan[1] / HEIGHT
        expected_pan = np.broadcast_to(pan, (HEIGHT, WIDTH, 2)).copy()
        xs, ys = grid()
        for p0, p1 in PHASE_PAIRS:
            j0, j1 = jitter(p0), jitter(p1)
            prev = still_2d(j0, shift=pan)
            cur = still_2d(j1)
            motion, err = check_all(f"ortho pan minus_w={minus_w} phases {p0},{p1}", flow, j0, j1, cam_flags,
                                    ortho, prev, cur, expected_pan)
            dx, dy = j0[0] - j1[0], j0[1] - j1[1]
            off = ((xs + .5 + pan[0] + dx < 0) | (xs + .5 + pan[0] + dx > WIDTH) |
                   (ys + .5 + pan[1] + dy < 0) | (ys + .5 + pan[1] + dy > HEIGHT))
            assert off.sum() > 200, "the 30 px pan has no off-picture border pixels"
            assert float(err[off].max()) < 0.02, "an off-picture border pixel did not get the exact vector"
            worst["ortho"] = max(worst["ortho"], float(err.max()))

        # (c) perspective camera moving over ground with depth, both clip-z conventions.
        persp = Perspective(minus_w, eye, eye + np.array([-0.005, -0.001, -0.005]))
        for p0, p1 in PHASE_PAIRS:
            j0, j1 = jitter(p0), jitter(p1)
            prev = persp.render(persp.eye_prev, j0)
            cur = persp.render(persp.eye_cur, j1)
            expected = persp.expected(j1)
            assert np.isfinite(expected).all() and float(np.abs(expected).max()) < 0.45, "perspective fixture range"
            _, err = check_all(f"perspective minus_w={minus_w} phases {p0},{p1}", flow, j0, j1, cam_flags,
                               persp.reproject, prev, cur, expected)
            worst["perspective"] = max(worst["perspective"], float(err.max()))

    print(f"max motion error: still {worst['still']:.4f} px, orthographic {worst['ortho']:.4f} px, "
          f"perspective {worst['perspective']:.4f} px")
    print("PASS: camera reprojection is exact for still, orthographic and perspective cameras, both clip-z conventions")


if __name__ == "__main__":
    main()
