"""Optional GPU check of the Wonder GLSL search with known object and camera motion.

Requires ModernGL, NumPy and OpenGL 4.5. The same compute source runs with its
Vulkan push constants supplied through a uniform buffer. No game data needed.
"""
RUN_ALL_SKIP = {"windows": "optional ModernGL GPU test", "linux": "optional ModernGL GPU test"}

import struct
from pathlib import Path

import moderngl as gl
import numpy as np

ctx = gl.create_standalone_context(require=450)
print(ctx.info["GL_RENDERER"])
source = (Path(__file__).resolve().parents[1] / "gpu/vk/shaders/wonder_flow.comp").read_text()
# OpenGL gives images and samplers separate binding spaces, with only eight image units.
source = source.replace("binding=8,", "binding=0,")
shader = ctx.compute_shader(source.replace("layout(push_constant,row_major)", "layout(std140,row_major,binding=0)").replace("layout(push_constant)", "layout(std140,binding=0)"))
params = ctx.buffer(bytes(112))  # also zeroes the optional gameplay camera for the pure optical-flow fixture
params.bind_to_uniform_block(0)
w, h = 640, 360


def texture(n, dtype="f2", scale=1):
    t = ctx.texture(((w+scale-1)//scale, (h+scale-1)//scale), n, dtype=dtype)
    t.repeat_x = t.repeat_y = False
    t.filter = (gl.LINEAR, gl.LINEAR) if n == 4 else (gl.NEAREST, gl.NEAREST)
    return t


scene, z, color, depth, mv, bias = texture(4), texture(1, "f4"), texture(4), texture(1, "f4"), texture(2), texture(1, "f1")
levels = [[texture(4, scale=i) for i in (1, 2, 4, 8)] for _ in range(2)]
tiles = [texture(2, scale=2) for _ in range(2)]
rng = np.random.default_rng(57)
# Backward vectors in render pixels. The player jumps, an enemy runs in the
# opposite direction and a platform rises while the camera pans.
regions = [("camera", 0, 0, w, h, 4, 0), ("player", 90, 140, 52, 70, -4, 6),
           ("enemy", 300, 180, 56, 48, 8, 0), ("platform", 420, 215, 144, 32, 4, -6)]
patterns = [rng.random((rh,rw,4), dtype=np.float32) for _,x,y,rw,rh,dx,dy in regions]
for frame in (0,1):
    rgb = np.zeros((h,w,4), np.float32)
    for k, (_,x,y,rw,rh,dx,dy) in enumerate(regions):
        a = patterns[k]
        a[:,:,3] = .18-.04*k
        if not frame:
            if not k:
                a = np.roll(a, (dy,dx), axis=(0,1))
            else:
                x += dx
                y += dy
        rgb[y:y+rh,x:x+rw] = a
    scene.write(rgb.astype(np.float16).tobytes())
    z.write(rgb[:,:,3].tobytes())
    cur, prev = levels[frame], levels[1-frame]
    for index, (stride,scale) in enumerate(((0,2),(0,4),(0,8),(16,16),(8,8),(4,4),(2,2),(1,1))):
        level = index if not stride else max(0,stride.bit_length()-2)
        reset = index == 0 if not stride else frame == 0
        params.write(struct.pack("4i2fi",w,h,stride,reset,0,0,0))
        for binding, t in enumerate((cur[level] if level else scene,z,prev[level],tiles[index%2])):
            t.use(binding)
        target = mv if stride == 1 else tiles[1-index%2]
        for binding, t in enumerate((color,depth,target,cur[level+1 if not stride else 0],bias),4):
            t.bind_to_image(binding % 8,read=False,write=True)
        shader.run((w+8*scale-1)//(8*scale),(h+8*scale-1)//(8*scale),1)
        ctx.memory_barrier()
    result = np.frombuffer(mv.read(),np.float16).reshape(h,w,2).astype(np.float32)
    assert np.isfinite(result).all()
    if not frame:
        assert not result.any()
scores = []
for name,x,y,rw,rh,dx,dy in regions:
    if name == "camera":
        rh = 100
    err = np.linalg.norm(result[y+6:y+rh-6,x+6:x+rw-6] - [dx,dy],axis=2)
    score = np.mean(err < 1)
    print(f"{name}  {score:.1%} within one pixel of ({dx}, {dy})")
    scores.append(score)
assert min(scores) > .85
