# Mods in Wondershot

The Builder's **Mods** page finds, converts, installs and removes mods. It works with every install the Builder or
RecompLauncher made, whether the game is read from a `.nup` or from an extracted folder, on Windows and Linux.

## Install a mod

- **From GameBanana:** open **Find on GameBanana**, choose a mod and then **Install**. The file comes from GameBanana
  itself. The mod's page shows its author, credits and licence, and **Open on GameBanana** opens the original page.
- **From your PC:** open **Installed mods** and choose **Import file** (ZIP, RAR or 7z) or **Import folder**. You can also
  drop either on the window. Layouts made for Atmosphère and emulators are recognised, and so are loose model, level and layout
  files without their folders.

When a download holds several versions of a mod, the Builder asks which ones you want. Close the game before you install,
change or remove mods. Changes apply the next time you start it.

## Switch 1 mods

Almost every mod for Super Mario Bros. Wonder was made for the Switch 1 game. The Builder finds out what a mod changes and
makes the same changes to the Switch 2 Edition's files, so what the Switch 2 Edition improved stays. A Switch 1 copy of the
game is not needed. A mod made for the Switch 2 Edition is installed as it is: the Builder
knows it by its file names, textures or models. One that holds only plain data files does not show what it was made for, and is
handled like a Switch 1 mod.

| What the mod changes | Converted |
|---|---|
| Textures, icons, layouts | Yes. A picture the Switch 2 Edition has redrawn keeps the new one |
| Texts | Yes. Texts the Switch 2 Edition no longer has are left out |
| Character and object models, their animations and materials | Yes. New objects get the closest materials the Switch 2 Edition has. Power-ups that are new in the Switch 2 Edition keep the game's own look |
| Levels, their objects and terrain | Yes. The game builds the ground from the level itself, since the Switch 1's collision files do not fit |
| Settings of characters, enemies, badges and items | Yes |
| Voices, sounds and music | Yes. In a sound bank only the sounds the mod changed are replaced |
| AI and events | Yes, unless they need something the Switch 2 Edition no longer has |
| Animation logic, effect links and sound links | No |
| Program code (`exefs`: `.ips`, `.pchtxt`, `subsdk`) | No. Its author has to make it again for the Switch 2 Edition |

**Details** shows the result for each file:

- **Ready:** everything was converted, and the mod is on. A mod can still behave a little differently than on Switch 1.
- **Parts missing:** some files could not be converted. The mod is installed switched off. You can turn it on to try it.
- **Needs a rebuild:** the mod has code patches made for the Switch 2 Edition. Build the game again to use them.

If nothing in a mod can be converted, it is not installed and the Builder says why. Save files are not mods and are not installed.

## Several mods at once

Mods further down the list win over those above them. When two mods change different parts of the same file, both changes are
kept. When they change the same part, the Builder names both and lets you choose the winner.

The sizes the game sets aside for its files (its resource size table) are worked out again for your mods. Your shader cache
and pipeline cache are kept. An effect that only a mod uses is prepared the first time it shows, which can cause a short stutter once.

## Playing online with mods

Online Campaign and the game's Local Wireless need the same gameplay on every PC. Wondershot compares the mods by their
content:

- Mods that only change the picture or the texts can differ between players.
- Mods that change levels, settings, collision, sounds or code must be the same for everyone. For Online Campaign,
  Wondershot says when they are not. In Local Wireless, only rooms with the same mods are listed.

## Going back

**Remove** deletes a mod's files, and unticking it leaves them out. The game's own files are never written to, so the game is
then as it was before. Progress saved with a mod stays in your save: back it up before trying mods that change levels.

## Safety

Archives are checked before they are unpacked: files that point outside the mod's folder, links and archives that unpack to
an unreasonable size are refused. Programs inside a download are never started or installed.
