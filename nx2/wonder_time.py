"""Wonder's update-counted code by game time: C after single instructions, by address (host/wonder_time.h).

Each group's SITES are (address, the instruction's word, the C to run after it). The C calls handlers of host/wonder_time_*.c:
`void name(Ctx *)` or `void name(Ctx *, int)`. A word that differs stops the build: half of a correction is worse than none.
The Graphics tab's Fog (wonder_scene) comes in the same way.
"""

import re

import wonder_scene
import wonder_time_actors
import wonder_time_camera
import wonder_time_graph
import wonder_time_input
import wonder_time_player
import wonder_time_wide
from wonder_wide import BUILD_ID

# (imported by name: the lift's key covers the modules it imports, nx2/make_game.py lift_sources)
GROUPS = (wonder_time_graph, wonder_time_camera, wonder_time_actors, wonder_time_player,
          wonder_time_input, wonder_time_wide, wonder_scene)
# str s0, [x8, #0x460]: the step of the frame function f_801db9b0, before anything of the frame runs
CLOCK = ((0x801DB9F0, 0xBD000100, "hos_wonder_time_begin(c);"),)
CALL = re.compile(r"\b(hos_w\w+)\(c(, )?")


def sites():
    return [row for group in GROUPS for row in group.SITES] + list(CLOCK)


def splice(code):
    calls = sorted({(m[1], bool(m[2])) for m in CALL.finditer(code)})
    decl = "".join("extern void %s(Ctx *%s); " % (name, ", int" if arg else "") for name, arg in calls)
    return "{ " + decl + code + " }   /* (nx2/wonder_time.py) */"


def install(lifter, image, build_id):
    if build_id != BUILD_ID:
        return 0
    rows = sites()
    seen = set()
    for pc, word, _ in rows:
        if pc in seen:
            raise SystemExit("wonder_time: two hooks after %#x" % pc)
        seen.add(pc)
        if image.word(pc) != word:
            raise SystemExit("wonder_time: %#x is %08x, not %08x" % (pc, image.word(pc), word))
    for pc, _, code in rows:
        lifter.after[pc] = (lifter.after[pc] + "\n" if pc in lifter.after else "") + splice(code)
    print("Wonder game time: %d instructions hooked" % len(rows))
    return len(rows)
