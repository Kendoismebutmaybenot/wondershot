# Wonder: the achievements

48 achievements of Wondershot's own, shown on a screen of the game's own Options kind, opened by a button in both pause menus,
and reported to RecompLauncher when it started the game. Nothing of the game's is written, and no network or launcher is needed.

## The one list

`host/wonder_achievement_list.h` is the list: event ID, title, description, category, points, type, bonus, secret, how many it
takes, icon. The game's side, the menus and the launcher's JSON are all made from it.

- **An event ID is permanent.** It is in players' files and in RecompLauncher's list. Change a title freely, an ID never.
- After a change: `python scripts/achievements.py` (makes `assets/achievements/achievements.json` and `gpu/vk/achievement_icons.h`;
  it needs Pillow and an installed Edge, Chrome or Chromium to draw the SVG icons), then the text in all 15 tables of
  `gpu/vk/menu_i18n.h`. `scripts/menu_i18n.py` and `tests/test_achievement_list.py` fail on a missing language or a stale file.
- The icon in the JSON is `/media/ach/wondershot/<icon>.svg`, which exists once the icons are uploaded in RecompLauncher's List
  Builder. The achievements are submitted by the maintainer, never by a build.

## Who does what

| File | What |
|---|---|
| `host/wonder_achievements.c` | The core: progress, unlocks, the profile's `achievements.txt`, the queue of notices, and the one thread that talks to RecompLauncher (`third_party/recomp-achievements`) |
| `host/wonder_achievement_save.c` | Reads the game's `game_data.sav`: seeds, flower coins, poles, badges, standees, story, Bellabel Park. An achievement no field tells about is `HOS_ACH_SAVE_SILENT`, which is *not* progress |
| `host/wonder_achievement_play.{h,c}` | What happens in a course: coins picked up, hits, deaths, power-ups, badges, the course's end. The rules are in the header, plain C, played through by `tests/test_wonder_achievement_play.py` |
| `nx2/oot_patches.py` `WONDER_ACH_SITES` | The places in the lifted game that call it; the build warns when one is not found |
| `gpu/vk/menu_achievements.inc` | The screen's pages; `host/wonder_pc_menu.c` draws them with the game's own Options rows |
| `nx2/wonder_quit_button.py`, `host/wonder_quit_button.c` | The buttons: a full one in the world map's Main Menu, a trophy beside amiibo in a course's menu |
| `gpu/vk/menu_ach_notice.inc` | The notice of an unlock, in the game's own fonts |

## Rules worth knowing

- **The save is the authority** for everything it stores: it is read at the start (what is there then is reported as earned
  *before*, so RecompLauncher counts it as Casual) and at each of the game's own commits (live).
- **Coins are counted as they are picked up**, whatever they are worth, not from the counter on screen: 100 coins becoming a
  life loses nothing, and buying something takes nothing away. An old save starts at 0, since the game keeps no lifetime total.
- **What the game tells of a course** (seen in the running game, so do not simplify): the course's number comes from its
  `Stage/StageParam/CourseNNN_Course` file, opened each time it is entered (its `StageLoadInfo` is often not). The manager's
  death flag stays up after a player's first death, so a death is a hit that takes the health left. A reaction with no cost is
  damage only when a power-up goes with it (`ap_hurts`): bumps come as reactions too. The players are signed off up to a
  second before the course's end is told, so their number is remembered (`ap_players`).
- **A cheat, a mod that changes play or a control bridge that writes** makes the session Casual. Yoshi & Nabbit damage does
  not: it only makes the game harder. The picture's settings, the frame
  rate and languages do not. A mod only changes looks when all its files do: those the Builder's converter listed
  (`wondershot_cosmetic.txt`), and, for a mod put into the folder by hand, those the game finds to by comparing them with its own
  (`host/mod_looks.h`: textures, layouts, effects, and models that move like the game's). Online Campaign asks the same question.
- **Online.** Events are noted with their tick in a struct that a rollback rewinds, and judged once the session is sure of the
  tick, so a tick played again counts once. Only this PC's player's events count for their own; a guest's save is never the host's.
- **Files.** `achievements.txt` is beside the profile's saves, replaced whole, with a checksum; the one before stays as a backup.

## Testing without the launcher

`HOS_ACH_DIAG=1` logs every event of a course as it is judged, and what it earned (`achievements: ...`).

`RL_ACH_TEST=<achievements.json>` writes every event to the console and to `rl_achievements_test.log`. `RL_SESSION` names the
launcher's pipe (or socket); a script that answers `hello` with the list is enough to stand in for it.
