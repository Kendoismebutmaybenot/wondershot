SITES = (
    (0x8043D5FC, 0xBD4CBD00, "hos_wt_camera_scale(c, 0);"),  # C2a upper displacement
    (0x8043D608, 0xBD4EE104, "hos_wt_camera_scale(c, 4);"),  # C2a lower displacement
    (0x8043D7C4, 0xBD422703, "hos_wt_camera_scale(c, 3);"),  # C2d two-player threshold
    (0x8043D840, 0xBD422701, "hos_wt_camera_scale(c, 1);"),  # C2b horizontal threshold
    (0x8043E804, 0xBC685920, "hos_wt_camera_scale(c, 0);"),  # C7 outer edge
    (0x8043EB78, 0xF2A79468, "hos_wt_camera_edge(c);"),  # C7 before duplication
    (0x8043EBEC, 0xBC685920, "hos_wt_camera_scale(c, 0);"),  # C7 inner edge
    (0x8043EC10, 0x1E204C2B, "hos_wt_camera_scale(c, 11);"),  # C6b selected X
    (0x8043EC20, 0xBC68592F, "hos_wt_camera_scale(c, 15);"),  # C6b selected Y
    (0x8043EC40, 0x1E201C2B, "hos_wt_camera_scale(c, 11);"),  # C5c selected pan
    (0x8043EC4C, 0x51000508, "hos_wt_camera_count(c);"),  # C6 snap
    (0x8043EEC4, 0xBD4D2503, "hos_wt_camera_scale(c, 3);"),  # C2e two-player weight
    (0x8043F068, 0xF2E7D008, "hos_wt_camera_caps(c);"),  # C9 X approach
    (0x8043F104, 0xF2E7D008, "hos_wt_camera_caps(c);"),  # C9 Y approach
    (0x8043F68C, 0xF2E7B988, "hos_wt_camera_follow(c, 0);"),  # S3b speed increments
    (0x8043F6A8, 0x1E224C20, "hos_wt_camera_follow(c, 1);"),  # S3b normalized target
    (0x8043F8A0, 0xBD4F5101, "hos_wt_camera_scale(c, 1);"),  # C8 line slide
    (0x8043F900, 0xBD4F5101, "hos_wt_camera_scale(c, 1);"),  # C8 line slide
    (0x8043F964, 0xBD4F5101, "hos_wt_camera_scale(c, 1);"),  # C8 line slide
    (0x8043F9D8, 0xBD4F5101, "hos_wt_camera_scale(c, 1);"),  # C8 line slide
    (0x8043FA48, 0xBD4FE903, "hos_wt_camera_scale(c, 3);"),  # C10 clockwise
    (0x8043FA78, 0xBD43CD03, "hos_wt_camera_scale(c, 3);"),  # C10 counterclockwise
    (0x80440658, 0xBD41D102, "hos_wt_camera_ramp(c, 2);"),  # C3a input already includes step
    (0x80440664, 0xBD41B101, "hos_wt_camera_ramp(c, 1);"),  # C3a growth minus one
    (0x804406E8, 0x1E2E1000, "hos_wt_camera_scale(c, 0);"),  # C3b decay
    (0x80440714, 0xBD41D501, "hos_wt_camera_normalize(c, 1);"),  # C3c normalized rising threshold
    (0x80440730, 0x1E2A1001, "hos_wt_camera_normalize(c, 1);"),  # C3d normalized rising target
    (0x8044092C, 0x1E200961, "hos_wt_camera_normalize(c, 1);"),  # C2c requested velocity
    (0x8044096C, 0x2D400A60, "hos_wt_camera_scale(c, 10);"),  # C2c change in velocity
    (0x804409CC, 0x1E234C41, "hos_wt_camera_move(c);"),  # C2c integrate bounded velocity
    (0x80440A24, 0x1E203820, "hos_wt_camera_speed(c);"),  # C2c retain velocity
    (0x804DA644, 0x51000508, "hos_wt_camera_count(c);"),  # the margin function's third countdown (+0x20c)
    (0x804DA678, 0x51000508, "hos_wt_camera_count(c);"),  # C4a margin
    (0x804DA684, 0x51000508, "hos_wt_camera_count(c);"),  # C4b smoke
    (0x815780F4, 0x51000508, "hos_wt_camera_count(c);"),  # C5a goal wait
    (0x81578110, 0xBD4F5101, "hos_wt_camera_scale(c, 1);"),  # C5b settled threshold
)
