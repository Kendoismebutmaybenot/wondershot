"""Actor and enemy code that counts updates: hooks of host/wonder_time_actors.c (see nx2/wonder_time.py)."""

SITES = (
    (0x81633CB8, 0x71000508, "hos_wt_actor_poll(c);"),  # N9 ServerKakashiDataMgr poll count
    (0x814AF8C4, 0x1E2E1001, "hos_wt_actor_rate(c, 1);"),  # N6 AreaOut stagger +1
    (0x80FFA888, 0x1E2E1001, "hos_wt_actor_rate(c, 1);"),  # P3 SlimeMario wobble +1
    (0x8100099C, 0x1A9FC128, "hos_wt_actor_hold(c);"),  # N1 SlimeMario hold count
    (0x81004EAC, 0xBD4E7502, "hos_wt_actor_rate(c, 2);"),  # N1 SlimeMario ramp up
    (0x81004ED0, 0xBD413902, "hos_wt_actor_rate(c, 2);"),  # N1 SlimeMario ramp down
    (0x81005614, 0x11000529, "hos_wt_actor_count(c, 9);"),  # N2 SlimeMario count
    (0x8168B13C, 0x11000508, "hos_wt_actor_count(c, 8);"),  # N7 SlimeMario hip drop fall frames
    (0x8168B2A4, 0x11000508, "hos_wt_actor_count(c, 8);"),  # N7 hip drop ground frames (unlisted sibling)
    (0x816D74E4, 0xBD417102, "hos_wt_actor_rate(c, 2);"),  # N4 CalcFollowActorPosToTag X up
    (0x816D750C, 0xBD417103, "hos_wt_actor_rate(c, 3);"),  # N4 Y up
    (0x816D7688, 0xBD41B522, "hos_wt_actor_rate(c, 2);"),  # N4 X down
    (0x816D76A8, 0xBD41B503, "hos_wt_actor_rate(c, 3);"),  # N4 Y down
    (0x814BEF4C, 0x1B09A148, "hos_wt_actor_blink(c);"),  # N5 BlinkModel visible half: count % period
    (0x814BEF54, 0xB9002E7F, "hos_wt_actor_blink_carry(c);"),  # N5 ticks past the toggle
    (0x814BEF98, 0x1B09A148, "hos_wt_actor_blink(c);"),  # N5 hidden half
    (0x814BEFA4, 0xB9002E7F, "hos_wt_actor_blink_carry(c);"),  # N5
    (0x814C5D00, 0x1E212800, "hos_wt_actor_timer(c, 19);"),  # K BossKoopaJr slip ramp timer
    (0x817F6BEC, 0x1AC80D28, "hos_wt_actor_per_second(c);"),  # B6 QueryDownDokan updates per second
    (0x810B07DC, 0x1E230100, "hos_wt_actor_sync_frame(c);"),  # SF SyncFrame phase keeps the global frame's fraction
    (0x81568D44, 0x910083FD, "hos_wt_actor_sleep_frames(c);"),  # B3 Koopa knuckle sleep counter increment
    (0x81569944, 0x11000509, "hos_wt_actor_latch(c);"),  # N8 Koopa knuckle latch count
    (0x81533D90, 0x4B090101, "hos_wt_actor_body_frames(c);"),  # B4 Hebimushi frames this update, head before it moves
    (0x81533E5C, 0x395B96C9, "hos_wt_actor_body_ring(c);"),  # B4 ring push: one slot per whole frame
    (0x81534768, 0xBD005BE0, "hos_wt_actor_body_read(c);"),  # B4 segment between two slots
    (0x81534F30, 0x1E202008, "hos_wt_actor_body_lag(c);"),  # B4 segment at a fractional lag
    (0x81001764, 0x11000508, "hos_wt_actor_count(c, 8);"),  # SlimeMario updates without contact (unlisted sibling)
)
