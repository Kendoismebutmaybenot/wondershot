"""Game memory is imported for the GPU in 4 MB chunks where the pools have VRAM mirrors, and in 16 MB ones where they have none or
on NVIDIA's Windows driver (gpu/vk/device_policy.h import_chunk_mb, vk_memory.cpp import_chunk; no game/GPU required).
A pool's VRAM mirror covers its import's whole range: with 16 MB chunks 28-39% of the mirrors' bytes were outside every game
pool. With 4 MB ones NVIDIA's Windows driver lost the device at a course's first frame. RX_VK_IMPORT_CHUNK_MB still sets it, and a pool across a chunk's end is still taken into one import (span_game_pools).

python -I -B tests/test_import_chunk_default.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    mem = (ROOT / "gpu/vk/vk_memory.cpp").read_text(encoding="utf-8")
    chunk = block(mem, "uint64_t import_chunk()")
    if 'getenv("RX_VK_IMPORT_CHUNK_MB")' not in chunk:
        raise SystemExit("vk_memory.cpp: import_chunk() no longer reads RX_VK_IMPORT_CHUNK_MB")
    if ": (int)dev.policy.import_chunk_mb) << 20;" not in chunk:
        raise SystemExit("vk_memory.cpp: import_chunk()'s default is no longer the device policy's")
    policy = (ROOT / "gpu/vk/device_policy.h").read_text(encoding="utf-8")
    if "return mirrors && !(windows && nvidia) ? 4 : 16;" not in block(policy, "inline uint32_t import_chunk_mb("):
        raise SystemExit("device_policy.h: import_chunk_mb() is not 4 MB with VRAM mirrors and 16 without them or on NVIDIA's "
                         "Windows driver (4 lost the device there at a course's first frame; 16 leaves 28-39% of the mirrors "
                         "outside the game's pools elsewhere)")
    if "span_game_pools(" not in block(mem, "Pool* pool_lookup(uint64_t guest, uint64_t size) {"):
        raise SystemExit("vk_memory.cpp: pool_lookup() no longer takes a game pool across a chunk's end into one import")
    print("imports by 4 MB chunk with mirrors, 16 on NVIDIA's Windows driver: ok")


if __name__ == "__main__":
    main()
