#!/usr/bin/env python3
"""FSR 3's first frame clears every image, then writes some again: a transfer barrier has to stand between the two.

Without it the clear of the Lanczos table may land after the table's upload (SYNC-HAZARD-WRITE-AFTER-WRITE).
"""
import re
from pathlib import Path

source = (Path(__file__).resolve().parent.parent / "gpu/vk/vk_fsr3.cpp").read_text(encoding="utf-8")
clear = source.index("for (const Image* t : all) vkCmdClearColorImage(")
upload = source.index("vkCmdCopyBufferToImage(", clear)
between = re.sub(r"\s+", " ", source[clear:upload])
want = ("memory_barrier(cmd, VK_PIPELINE_STAGE_2_TRANSFER_BIT, VK_ACCESS_2_TRANSFER_WRITE_BIT, "
        "VK_PIPELINE_STAGE_2_TRANSFER_BIT, VK_ACCESS_2_TRANSFER_WRITE_BIT);")
assert want in between, "no transfer barrier between the first clear and the writes after it"
print("ok")
