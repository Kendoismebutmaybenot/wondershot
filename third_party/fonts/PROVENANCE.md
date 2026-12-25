The font the overlays (the Insert menu, the FPS counter, the start-up screen) fall back to when the player's game files do
not have the game's own menu font: Libertinus, under the SIL Open Font License 1.1 (libertinus/OFL.txt). Unmodified and not
renamed; nx2/ui_fonts.py compiles the files' bytes into the Vulkan back end as they are. And the Thai letters every overlay
has, Wondershot Thai, under the same licence (thai/OFL.txt): changed, and so renamed.

- libertinus/: Libertinus 7.051, from https://github.com/alerque/libertinus (release v7.051, Libertinus-7.051.zip, sha256
  4d9be29b5cb380c35af8ba967abcc752ad1e07be1f738a9789c33e0dd7478c92): static/TTF/LibertinusSans-{Regular,Bold}.ttf,
  static/TTF/LibertinusSerif-Semibold.ttf, and OFL.txt.
- thai/: made by scripts/make_thai_font.py from Mitr, https://github.com/cadsondemak/mitr, as Google Fonts ships it
  (https://github.com/google/fonts, ofl/mitr: Mitr-Medium.ttf, sha256
  847340933424d473bff6d011bc08543a2a2d2a670985a93e3431e3ac8926068f, and Mitr-SemiBold.ttf, sha256
  257e8612923ed13838b2f0a0f9b25527aa83513c657df049a5ee608e6d4a059d). Only the Thai letters are kept, and each place a
  vowel or tone mark is drawn at is a glyph of its own (gpu/vk/thai_shape.h). nx2/wonder_prompt_font.py takes the bold one's
  letters into the button icons' font too, for the game's own text boxes.

sha256 of the files:
9ebce4e4463c806336ee7ab353c06fe40a6ee8691b5187f32118458726e3ed82  libertinus/LibertinusSans-Bold.ttf
a488d956f64d88b14df8a01708c5b480815107695e711d45e13561038004f0af  libertinus/LibertinusSans-Regular.ttf
a51b4c1c5664750f4e5a758b33735863c33b6db577fa68cc236b05002f11f077  libertinus/LibertinusSerif-Semibold.ttf
38fd286f7c041574a965516f1a9fe51b8e72b2e966903a8120cfaa80be4f9181  thai/WondershotThai.ttf
2f8e0aa66306c20c023d36cc6658b20b804604ff6d244fcd2d145bb0ff9f07dc  thai/WondershotThaiBold.ttf

tree-sha256: f2640d4aa2db551f1ccfcb9bd5750c3127c917ba28835c854f0f030b0dc1fbfc
