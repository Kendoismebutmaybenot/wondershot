"""Behaviour graph nodes by game time (host/wonder_time_graph.c)."""

SITES = (
    # S, P: a Sequential's and a Repeat's step to the next child, on 60 Hz frames only (tst w8,#0xc: the child is finished)
    (0x8004AF30, 0x721E051F, "hos_wt_graph_step(c);"),
    (0x8079BC5C, 0x721E051F, "hos_wt_graph_step(c);"),
    # ldrb w8,[x0,#0x1f]: the node run; the finished child of a held step does not run again
    (0x8004A380, 0x39407C08, "hos_wt_graph_node(c);"),
    # I: add w2,w20,#1: incrementS32LocalBlackboard's calc (f_815602d0)
    (0x81560318, 0x11000682, "hos_wt_graph_count(c);"),
    # G3: ldr x8,[x19,#0x30]: AddF32ToLocalBlackboard's input (f_814ac810), s8 the blackboard's value
    (0x814AC854, 0xF9401A68, "hos_wt_graph_add(c);"),
    # J1-J3: ldr s1,[x8,#0xd24]: job-mode runners give f_800483e0 the constant step (s0 1.0, s1 1/60)
    (0x8081B4B8, 0xBD4D2501, "hos_wt_graph_job(c);"),
    (0x82A94E9C, 0xBD4D2501, "hos_wt_graph_job(c);"),
    (0x82A94F2C, 0xBD4D2501, "hos_wt_graph_job(c);"),
    # J4: movk x8,#0x3d08,lsl #48: the same as a stored pair (1.0, 1/30) for f_80483d90
    (0x80483CF4, 0xF2E7A108, "hos_wt_graph_job_pair(c);"),
    # C: fmov s1,#1.0: what WaitFrameNonVFR's calc adds to its count (f_80c0a320)
    (0x80C0A324, 0x1E2E1001, "hos_wt_graph_wait(c);"),
    # A: ldr w8,[x0,#0x20]: CheckFrameCount's frames left, in its per-update tick (f_80c0dc70)
    (0x80C0DC70, 0xB9402008, "hos_wt_graph_countdown(c);"),
    # G1, G2: ldrb w8,[x8]: IsSetWhenUpdate in the per-update calcs of the blackboard Sets (f_80623850, f_80c03d90)
    (0x80623880, 0x39400108, "hos_wt_graph_set(c);"),
    (0x80C03DC0, 0x39400108, "hos_wt_graph_set(c);"),
    # the float typed sets: scale the new value by what the math node was given
    (0x8016C2E0, 0xBD400108, "hos_wt_graph_value(c);"),
    (0x8016CE48, 0xBD400108, "hos_wt_graph_value(c);"),
    (0x8016C340, 0xF9409409, "hos_wt_graph_store(c);"),
    # fmadd s8,s8,s0,s1: CalcErinGradSpeed adds its slope acceleration to the speed, two branches (f_816d5ef0)
    (0x816D6030, 0x1F000508, "hos_wt_graph_grad(c);"),
    (0x816D605C, 0x1F000508, "hos_wt_graph_grad(c);"),
)
