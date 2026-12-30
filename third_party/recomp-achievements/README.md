# Recomp Achievements

The events part of the Recomp Achievements SDK, from
https://github.com/elripalda/RecompAchievements at commit
493eca89f4951a6055008bcdba83e00ed39aeae5, with one change, marked `(Wondershot)`
in `sdk/src/rl_achievements.c` `pump()`: a launcher that hangs up right after it
sent a line no longer crashes the game. The reply to that line closes the
connection and empties the input buffer, and the bytes left to move were counted
below zero. Drop the change once upstream has its own.

Kept: `sdk/include/rl_achievements.h`, `sdk/include/rl_retroachievements.h`,
`sdk/src/rl_achievements.c`, `sdk/src/rl_internal.h`, `sdk/src/rl_ra.c` (only its
stubs without `RL_ACH_WITH_RA`), cJSON and the rcheevos runtime and util sources
and headers `rl_achievements.c` links to, the LICENSE files, and
`tests/fake_launcher.py` and `tests/fake_launcher_reconnect.py`.

Left out: the RetroAchievements build (`rl_ra_http.c`, rcheevos' client, API and
hash sources and headers), the rcheevos files the runtime does not link to
(`rc_consoleinfo.c`, `rc_runtime_progress.c`, `rc_validate.c`, `rc_compat.c`,
`rc_version.c`, `include/rc_consoles.h`), examples, samples, bridges, docs and
the SDK's build files. rl_ra.c supplies the empty `rl__ra_frame` and
`rl__ra_shutdown` stubs that `rl_achievements.c` calls when RetroAchievements is
off.

To update: copy the same paths from a newer upstream commit, check by compiling
that the rcheevos set is still enough, update this file and `PROVENANCE.md`,
run `python -I scripts/check_third_party.py --update recomp-achievements`, and
run `tests/test_recomp_achievements_sdk.py`.
