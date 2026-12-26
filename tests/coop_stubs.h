/* For the fixtures that cut code out of host/: online co-op and its held threads (host/wonder_coop.h, host/hos.h), with no
   session on. Put before a fixture's own text (so nothing is included here). */
#ifndef COOP_STUBS_H
#define COOP_STUBS_H
enum { HOS_IDLE_NO, HOS_IDLE_WHILE_ZERO, HOS_IDLE_WHILE_ASLEEP, HOS_IDLE_WHILE_OWNED, HOS_IDLE_WHILE_SET, HOS_IDLE_JOINS, HOS_IDLE_POLLING, HOS_IDLE_OVER };
#define COOP_STUB static __attribute__((unused))
COOP_STUB void hos_idle_begin(int how, const volatile void *at, __UINT64_TYPE__ gen) { (void)how, (void)at, (void)gen; }
COOP_STUB void hos_idle_end(void) {}
COOP_STUB void hos_idle_woke(void) {}
COOP_STUB void hos_idle_took(void) {}
COOP_STUB int hos_idle_shut(void) { return 0; }
COOP_STUB void hos_idle_park(void) {}
COOP_STUB int hold_sleep(long long ns) { (void)ns; return 0; }
COOP_STUB long long frame_sleep(long long ns) { return ns; }
COOP_STUB int hos_wonder_coop_on(void) { return 0; }
COOP_STUB int hos_wonder_coop_rate(void) { return 0; }
COOP_STUB unsigned hos_wonder_coop_step(void) { return 0; }
COOP_STUB int hos_wonder_coop_whole(void) { return 1; }
COOP_STUB int hos_wonder_coop_unseen(void) { return 0; }
COOP_STUB int hos_wonder_coop_pad(unsigned id, int back, __UINT64_TYPE__ *number, __UINT64_TYPE__ *buttons, int *stick) {
    (void)id, (void)back, (void)number, (void)buttons, (void)stick;
    return 0;
}
COOP_STUB int hos_wonder_coop_has(unsigned id) { (void)id; return 0; }
COOP_STUB int hos_wonder_coop_players(void) { return 0; }
COOP_STUB int hos_wonder_coop_pressed(int button) { (void)button; return 1; }
COOP_STUB int hos_wonder_coop_try_waits(const volatile void *owner) { (void)owner; return 0; }
COOP_STUB void hos_wonder_coop_lent(const char *why) { (void)why; }
COOP_STUB void hos_wonder_coop_note(const char *what, const char *text) { (void)what, (void)text; }
void hos_looks_online(int active);
void hos_looks_online(int active) { (void)active; }   /* (host/wonder_looks.c) */
#endif
