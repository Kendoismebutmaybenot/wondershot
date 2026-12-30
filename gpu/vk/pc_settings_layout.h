// (Wondershot) PC Settings: the game's own Options menu's page of the Insert menu's settings, in categories. A category is a
// list of the Insert menu's rows by their key (menu_model.h Setting.key, their line in the options file) and of its section
// headings by their id, so both menus show the same settings with the same rules: their values, steps, locks, restarts,
// translations and saving are the Insert menu's (vk_menu.cpp pc_menu_*). A key the menu has not built on this PC (a row
// another GPU, platform or build has) is left out, as is a heading with nothing under it. Debug and developer rows stay in the
// Insert menu alone. tests/test_pc_settings_layout.py checks every key and heading here against the menu as built.
#pragma once

namespace mkwvk::pc_settings {

/// One line of a category: a row by its key, a heading by its section id ('#' first), or a page of its own ('>' first: the
/// Insert menu's page that a row opens, shown as a row that opens it)
struct Line {
    const char* ref;
};
struct Category {
    const char* id;
    const char* label;   // (a text id: translated as the Insert menu's)
    const Line* lines;
    int count;
};

// (PCS_LINES and PCS_ID mark keys and ids, never drawn: scripts/menu_i18n.py leaves their literals out of the texts to translate)
#define PCS_LINES(name, ...) inline constexpr Line name[] = {__VA_ARGS__}
#define PCS_ID(id) id

PCS_LINES(kDisplay, {"#resolution"}, {"ultrawide"}, {"output_res"}, {"@Custom output size"}, {"handheld_profile"},
          {"#screen"}, {"fullscreen"}, {"fullscreen_monitor"}, {"vsync"}, {"upscaling"}, {"crt_filter"}, {"crt_lines"},
          {"#hdr"}, {"hdr"}, {"hdr_paper_white"}, {"hdr_peak_brightness"}, {"hdr_highlights"}, {"hdr_highlight_start"},
          {"hdr_sdr_gamma"}, {"hdr_exposure"}, {"hdr_contrast"}, {"hdr_shadows"}, {"hdr_saturation"},
          {"hdr_highlight_saturation"});
PCS_LINES(kGraphics, {"wonder_renderer"}, {"wonder_quality"}, {"wonder_model"}, {"wonder_rr"}, {"wonder_rr_model"}, {"wonder_fg"}, {"wonder_fg_multiplier"}, {"wonder_fg_model"}, {"anti_aliasing"}, {"sharpness"}, {"anisotropic_filtering"}, {"wonder_fog"}, {"wonder_bloom"}, {"#ray_tracing"}, {"wonder_rt"}, {"wonder_rt_strength"}, {"wonder_rt_ao"}, {"wonder_rt_sun"}, {"wonder_rt_local"}, {"wonder_rt_gi"}, {"wonder_rt_reflections"}, {"wonder_rt_emissive"}, {"wonder_rt_resolution"}, {"#accessibility"}, {"colour_vision"});
PCS_LINES(kPerformance, {"#framegen"}, {"frame_rate_cap"}, {"nvidia_reflex"}, {"amd_anti-lag_2"}, {"#gpu"}, {"gpu_device"},
          {"wonder_gpu_clock"}, {"low_end_mode"}, {"#pcs_fps"}, {"fps_counter"}, {"fps_counter_position"}, {"fps_counter_size"},
          {">fps_details"});
PCS_LINES(kAudio, {"volume"}, {"mute_in_background"}, {"output_device"});
// (Controls: the buttons and keys first, then the controller's settings)
PCS_LINES(kControls, {"controls_player"}, {"keyboard_player"}, {"player_controller"}, {"layout_preset"}, {"button_prompts"},
          {"@bindings"}, {"controller_in_background"}, {"stick_dead_zone"}, {"vibration"}, {"rumble_strength"},
          {"test_vibration"}, {"dualsense_hd_haptics"}, {"menu_shortcut"}, {"controller_menu_button"},
          {"compact_menu_key"});
PCS_LINES(kSystem, {"game_language"}, {"menu_language"}, {"menu_size"}, {"#pcs_online"},
          {"wonder_online_enabled"}, {"wonder_playing_as"}, {"wonder_edit_profile"}, {"wonder_online_direct"}, {"wonder_online_status"},
          {"#pcs_nfc"}, {"nfc_choose_folder"}, {"nfc_reset_folder"}, {"nfc_tag"}, {"tap_tag"}, {"remove_tag"}, {"scan_tag"}, {"#pcs_session"}, {"show_startup_splash"}, {"user_choice"}, {"user_switch"}, {"user_add"}, {"restart"}, {"quit"});
PCS_LINES(kCheats, {"yoshi_nabbit_damage"}, {"wonder_99_lives"}, {"wonder_invincibility"}, {"wonder_moon_jump"},
          {"wonder_double_movement_speed"}, {"wonder_super_speed_factor"}, {"wonder_duplicate_characters"});
PCS_LINES(kCharacter, {"#skins"}, {"skin_mario"}, {"skin_luigi"}, {"skin_peach"}, {"skin_daisy"}, {"skin_rosalina"}, {"skin_duplicates"},
          {"#skin_custom"}, {"skin_custom_part"}, {"skin_custom_preset"}, {"skin_custom_hex"}, {"skin_custom_hue"}, {"skin_custom_saturation"},
          {"skin_custom_brightness"}, {"skin_custom_reset"},
          {"#yoshi_green"}, {"yoshi_green_on"}, {"yoshi_green_preset"}, {"yoshi_green_hex"},
          {"yoshi_green_hue"}, {"yoshi_green_saturation"}, {"yoshi_green_brightness"}, {"yoshi_green_reset"},
          {"#yoshi_red"}, {"yoshi_red_on"}, {"yoshi_red_preset"}, {"yoshi_red_hex"}, {"yoshi_red_hue"}, {"yoshi_red_saturation"},
          {"yoshi_red_brightness"}, {"yoshi_red_reset"}, {"#yoshi_yellow"}, {"yoshi_yellow_on"}, {"yoshi_yellow_preset"}, {"yoshi_yellow_hex"},
          {"yoshi_yellow_hue"}, {"yoshi_yellow_saturation"}, {"yoshi_yellow_brightness"}, {"yoshi_yellow_reset"},
          {"#yoshi_blue"}, {"yoshi_blue_on"}, {"yoshi_blue_preset"}, {"yoshi_blue_hex"}, {"yoshi_blue_hue"}, {"yoshi_blue_saturation"},
          {"yoshi_blue_brightness"}, {"yoshi_blue_reset"},
          {"#toad_blue"}, {"toad_blue_on"}, {"toad_blue_preset"}, {"toad_blue_hex"}, {"toad_blue_hue"}, {"toad_blue_saturation"}, {"toad_blue_brightness"}, {"toad_blue_reset"},
          {"#toad_yellow"}, {"toad_yellow_on"}, {"toad_yellow_preset"}, {"toad_yellow_hex"}, {"toad_yellow_hue"}, {"toad_yellow_saturation"}, {"toad_yellow_brightness"}, {"toad_yellow_reset"});
PCS_LINES(kProfile, {"wonder_online_name"}, {"wonder_picture_choose"}, {"wonder_picture_preview"}, {"wonder_picture_reset"});
#undef PCS_LINES

/// Headings of PC Settings' own (the Insert menu has these rows on a tab of their own or under no heading): id, text id
inline constexpr const char* kOwnHeadings[][2] = {
    {PCS_ID("pcs_fps"), "FPS counter"}, {PCS_ID("pcs_online"), "Online multiplayer"}, {PCS_ID("pcs_nfc"), "NFC"}, {PCS_ID("pcs_session"), "Game"},
};

template <int N> constexpr int count_of(const Line (&)[N]) { return N; }
/// The categories, in the order the category list shows them
inline constexpr Category kCategories[] = {
    {PCS_ID("display"), "Display", kDisplay, count_of(kDisplay)},
    {PCS_ID("graphics"), "Graphics", kGraphics, count_of(kGraphics)},
    {PCS_ID("performance"), "Performance", kPerformance, count_of(kPerformance)},
    {PCS_ID("audio"), "Audio", kAudio, count_of(kAudio)},
    {PCS_ID("controls"), "Controls", kControls, count_of(kControls)},
    {PCS_ID("system"), "System", kSystem, count_of(kSystem)},
    {PCS_ID("cheats"), "Cheats", kCheats, count_of(kCheats)},
    {PCS_ID("character"), "Character customisation", kCharacter, count_of(kCharacter)},
    {PCS_ID("profile"), "Profile", kProfile, count_of(kProfile)},
};
inline constexpr int kCategoryCount = (int)(sizeof kCategories / sizeof kCategories[0]);

} // namespace mkwvk::pc_settings
