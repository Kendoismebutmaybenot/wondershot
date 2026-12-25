"""Player input windows, airborne gravity and Havok sleep by game time (handlers: host/wonder_time_player.c)."""

SITES = (
    (0x801DB9F8, 0xAA1303E0, "hos_wt_player_begin(c);"),  # once a frame, before the actors: update serial
    (0x80083248, 0x11000508, "hos_wt_player_count(c);"),  # T2 pad hold count +1
    (0x801699F0, 0x1E2E1001, "hos_wt_player_step(c);"),  # N3 +1.0: a race transform's 5-frame flag
    (0x815B3664, 0x1E2E1001, "hos_wt_player_step(c);"),  # N3 the same code, other copy
    (0x80B45CB8, 0xF9403D08, "hos_wt_player_gravity(c);"),  # H velocity + gravity * dt, before the clamp
    (0x80B45CE0, 0x2D4012A3, "hos_wt_player_velocity(c);"),  # H the velocity the mover ends up with
    (0x825A6FE4, 0x11000509, "hos_wt_player_sleep_count(c);"),  # D rigid deactivator frame counter
    (0x825A7180, 0x6A09011F, "hos_wt_player_sleep_test(c);"),  # D1 period test
    (0x825A71A4, 0x6A09011F, "hos_wt_player_sleep_test(c);"),  # D2 period test
)
