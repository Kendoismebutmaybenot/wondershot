"""Regression for a fixed ray beside a moving background (actual compiled GLSL)."""

from pathlib import Path
import sys, struct, json, math
import numpy as np
import moderngl as gl

RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}
b = Path(__file__).resolve().parent


def run(shader):
    w, h = 64, 40
    ow, oh = 96, 60
    ctx = gl.create_standalone_context(require=450)
    text = (
        Path(shader)
        .read_text(encoding="utf8")
        .replace("binding=8,", "binding=0,")
        .replace("layout(push_constant,row_major)", "layout(std140,row_major,binding=0)")
    )
    cs = ctx.compute_shader(text)

    def tex(size, k, dtype):
        t = ctx.texture(size, k, dtype=dtype)
        t.repeat_x = t.repeat_y = False
        t.filter = gl.NEAREST, gl.NEAREST
        return t

    i = (w, h)
    o = (ow, oh)
    src = tex(i, 4, "f2")
    dp = tex(i, 1, "f4")
    ref = tex(i, 4, "f2")
    vel = tex(i, 2, "f2")
    q = tex(i, 1, "f1")
    pit = tex(i, 1, "f1")
    out = tex(o, 4, "f2")
    acc = tex((ow * 2, oh), 4, "f2")
    texm = tex(i, 2, "f2")
    ray = tex((ow, h + oh), 1, "f4")
    tw = (w + 1) // 2
    th = (h + 1) // 2

    def halton(n, b):
        inv = 1.0
        val = 0.0
        while n:
            inv /= b
            val += inv * (n % b)
            n //= b
        return val

    def center(k, tie):
        f = 0.5 - (k + 0.5) * (2.0 / 3.0)
        j = f - math.floor(f + 0.5)
        return (0.49998 if tie else -0.49998) if j < -0.49998 else j

    phases = []
    for k in range(18):
        if k % 2 == 0:
            z = k // 2
            y = z % 3
            x = (z // 3 + y) % 3
            phases.append((center(x, y % 2 != 0), center(y, x % 2 != 0)))
        else:
            phases.append((halton(k + 1, 2) - 0.5, halton(k + 1, 3) - 0.5))
    cols = 4
    rows = (len(phases) + cols - 1) // cols
    atl = tex((tw * cols, th * rows), 4, "f2")
    oldatl = tex((tw * cols, th * rows), 1, "f4")
    U = ctx.buffer(bytes(112))
    U.bind_to_uniform_block(0)
    flags = 12 | 64 | 256 | 1024

    def linear(x, y):
        return np.empty((y, x, 4), np.float32)

    xp = (np.arange(ow) + 0.5) * w / ow - 0.5
    yp = (np.arange(oh) + 0.5) * h / oh - 0.5
    fy, fx = np.indices((h, w))
    rayX = 47
    world_edge = xp[rayX] - 0.020
    focused = (rayX, 24)
    moving = (rayX - 4, 24)
    solid = (rayX + 5, 24)
    measurements = []
    raw_trace = []
    camera_cut_errors = []
    actor_checks = []
    new_checks = []
    previous_actor = np.zeros((oh, ow), bool)
    previous_two = previous_actor.copy()
    prior_three = previous_actor.copy()
    for tick in range(166):
        n = tick % len(phases)
        jx, jy = phases[n]
        tx, ty = n % cols * tw, n // cols * th
        cut = tick in (0, 124)
        J = np.clip(0.51 + 0.47 * np.sin(tick * 0.29), 0.08, 1.0)
        back = np.array([0.62 * J, 0.23 * J + 0.10, 0.63 * J], np.float32)
        green = np.array([0.18, 0.41, 0.12], np.float32)
        z = linear(w, h)
        target = linear(ow, oh)
        z[:] = [*back, 0.64]
        inter = fx - jx > world_edge
        z[inter] = [*green, 0.39]
        target[:] = [*back, 1.0]
        target[:, xp > world_edge, :] = [*green, 1.0]
        # False contamination in a perfectly stable foreground ray.
        target[:, rayX, :3] = green * 0.26 + back * 0.74 if tick % 7 in (0, 2, 3) else green
        actor_on = 92 <= tick < 113
        actor_x = 21 + tick - 92
        mask = (abs(fx - actor_x) < 3) & (abs(fy - 16) < 4) & actor_on
        actor = (abs(xp[None, :] - actor_x) < 3) & (abs(yp[:, None] - 16) < 4) & actor_on
        inside = (abs(xp[None, :] - actor_x) < 1.5) & (abs(yp[:, None] - 16) < 2) & actor_on
        target[actor, :3] = [0.93, 0.03, 0.02]
        z[mask] = [0.93, 0.03, 0.02, 0.24]
        u = np.zeros((h, w, 2), np.float16)
        u[mask, 0] = 1.8 if tick % 2 else -1.9
        if tick >= 124:
            z[:, :, :3] *= 0.30
            target[:, :, :3] *= 0.30
        src.write(z.astype("f2").tobytes())
        vel.write(u.tobytes())
        out.write(target.astype("f2").tobytes())

        def send(c, j, reset, extra=0):
            seen = tick >= len(phases) if tick < 124 else tick - 124 >= len(phases)
            used = flags | extra | (16 if seen else 0)
            delta = (0.0, 0.0)
            U.write(struct.pack("4i2fiI16f2f", w, h, c, int(reset), *delta, 0, used, *([float(n)] + [0.0] * 15), *j))
            sm = {-16: atl, -13: oldatl, -11: q}.get(c, dp)
            for k, t in enumerate((src, sm, ref, vel)):
                t.use(k)
            depths = {-15: oldatl, -16: ray, -11: ray}
            hs = {-17: atl, -12: ref}
            for k, t in [(4, out), (5, depths.get(c, dp)), (6, texm), (7, hs.get(c, acc)), (0, q if c == -13 else pit)]:
                t.bind_to_image(k, read=True, write=True)
            ext = o if c == -11 else (tw, th) if c in (-15, -17) else i
            cs.run((ext[0] + 7) // 8, (ext[1] + 7) // 8)
            ctx.memory_barrier()

        send(-15, (tx, ty), cut)
        send(-17, (tx, ty), cut, 128)
        send(-16, (tx, ty), cut)
        send(-13, (tx, ty), cut)
        send(-11, (jx, jy), cut)
        if tick % len(phases) == 0 or cut:
            send(-12, (jx, jy), cut)
        got = np.frombuffer(out.read(), np.float16).astype("f").reshape(oh, ow, 4)
        err = np.max(abs(got[:, :, :3] - target[:, :, :3]), axis=2)
        if cut:
            camera_cut_errors.append(float(err.max()))
        if inside.any():
            actor_checks.extend(err[inside])
        # Newly visible true background far enough outside the current geometric silhouette.
        broad = (abs(xp[None, :] - actor_x) < 4) & (abs(yp[:, None] - 16) < 5) & actor_on
        exposed = (previous_actor | previous_two | prior_three) & ~broad & (xp[None, :] < world_edge - 3.0)
        if exposed.any():
            new_checks.extend(err[exposed])
        prior_three = previous_two
        previous_two = previous_actor
        previous_actor = actor
        raw_trace.append(float(target[focused[1], focused[0], 2]))
        measurements.append([float(got[y, x, 2]) for x, y in (focused, moving, solid)])
        assert bytes(vel.read()) == u.tobytes()
    m = np.array(measurements)
    n = min(95, 124)
    x = m[79:n]
    old = np.array(raw_trace[79:n])
    t = {
        "device": ctx.info["GL_RENDERER"],
        "rawAdjacentRayRange": float(np.ptp(old)),
        "fixedAdjacentRayRange": float(np.ptp(x[:, 0])),
        "highestSteadyColorError": float(np.max(abs(x[:, 0] - 0.12))),
        "trueAnimatedBackgroundRange": float(np.ptp(m[63:95, 1])),
        "flatForegroundRange": float(np.ptp(x[:, 2])),
        "cutMaxError": max(camera_cut_errors),
        "movingForegroundMaxError": float(max(actor_checks)),
        "newlyExposedBackgroundMaxError": float(max(new_checks)),
    }
    print(json.dumps(t), flush=True)
    assert t["fixedAdjacentRayRange"] < 0.045 and t["highestSteadyColorError"] < 0.05, t
    assert (
        t["trueAnimatedBackgroundRange"] > 0.43
        and t["flatForegroundRange"] < 0.002
        and t["cutMaxError"] < 0.001
        and t["movingForegroundMaxError"] < 0.005
        and t["newlyExposedBackgroundMaxError"] < 0.005
    ), t


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else b.parent / "gpu/vk/shaders/wonder_flow.comp")
