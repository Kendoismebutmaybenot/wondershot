"""The player's input histories (jump buffer, wall kick, ...) by game time (handlers: host/wonder_time_input.c).

Thirteen rings of 10 {pressed, duration} entries in the player's input history (vtable 0x8384b248, update f_802920a0). Each row is
(after the capacity load, after the entry's duration is stored)."""

SITES = (
    (0x80292970, 0xB943F268, "hos_wt_input_3e8(c);"),  # jump press: windows 4/8 and 10 frames
    (0x802929CC, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x802929E0, 0xB9445A68, "hos_wt_input_450(c);"),  # jump press: window from a parameter
    (0x80292A3C, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292A50, 0xB944C268, "hos_wt_input_4b8(c);"),
    (0x80292AAC, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292AC0, 0xB945FA68, "hos_wt_input_5f0(c);"),  # SpecialTrigHistoryFrame
    (0x80292B1C, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292C64, 0xB9400808, "hos_wt_input_push(c);"),  # +0x658 (HistoryTrigFrame), +0x6c0, +0x728
    (0x80292CB8, 0xF9000008, "hos_wt_input_done_x0(c);"),
    (0x802930B0, 0xB9452A68, "hos_wt_input_520(c);"),
    (0x8029310C, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80293150, 0xB9459268, "hos_wt_input_588(c);"),
    (0x802931AC, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292D14, 0xB947BA68, "hos_wt_input_7b0(c);"),
    (0x80292D70, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292D84, 0xB9482268, "hos_wt_input_818(c);"),
    (0x80292DE0, 0xBD000508, "hos_wt_input_done_x8(c);"),
    (0x80292EA4, 0xB9488A6A, "hos_wt_input_880(c);"),  # wall kick (window 3 frames)
    (0x80292F10, 0xBD000528, "hos_wt_input_done_x9(c);"),
    (0x80292F20, 0xB948F268, "hos_wt_input_8e8(c);"),  # wall kick, the other side
    (0x80292F88, 0xBD000508, "hos_wt_input_done_x8(c);"),
)
