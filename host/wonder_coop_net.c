/* (Wondershot) Online couch co-op's session: see wonder_coop_net.h. The game's thread takes a tick at a time; a thread of its
   own reads and answers in between, so a PC that loads for seconds is still heard, and one that has gone is told apart. */
#include "hos.h"
#include "wonder_coop_net.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#ifndef _WIN32
#include <unistd.h>
#endif

enum { WAIT_NS = 16666667, QUIET_NS = 30000000, GONE_NS = 1000000000 };
#define GONE_AFTER (15LL * GONE_NS)    /* nothing from a PC for this long: it is gone */
#define LEFT_AFTER (GONE_NS / 4)       /* (and for this long when the room says it left) */
#define FIRST_AFTER (90LL * GONE_NS)   /* (before the first tick it may still be starting) */
void hos_vi_frame_later(int64_t ns);   /* (nn_vi.c) */
static SRWLOCK lock = SRWLOCK_INIT;
static WcSync stream;
static WcLink wire;
static int state, reason, waits_for = -1, leaving;
static int64_t heard[WC_PLAYERS], wrote, started;
static uint8_t met;                    /* the players heard since the start */

static uint32_t found = WC_NEVER;      /* the first wrong tick, until it is run again */
static uint32_t wrong_now(void) {
    const uint32_t t = stream.guesses ? wc_wrong(&stream) : WC_NEVER;
    return t < found ? found = t : found;
}
static void finish(int why) {
    if (state == WCN_OVER) return;
    state = WCN_OVER, reason = why;
    hos_log("wonder-coop: the session is over at tick %u (%s)", (unsigned)stream.next,
            why == WCN_ENDED_LEFT ? "left" : why == WCN_ENDED_HOST_GONE ? "the host is gone" : why == WCN_ENDED_DROPPED ? "dropped" : "out of step");
}
static struct { int late, always, now; uint32_t went; void (*frame)(WcFrame *f, uint32_t tick); } alone;
static void write_all(int64_t now) {
    if (alone.frame) return;
    uint8_t out[WC_PACKET_MAX];
    for (int i = 0; i < WC_PLAYERS; i++) {
        const unsigned n = wc_write(&stream, i, out, sizeof out);
        if (n) wire.send(i, out, n);
    }
    wrote = now;
}
static int read_all(int64_t now) {   /* (locked) */
    uint8_t in[WC_PACKET_MAX + 1];
    int from, n, got = 0;
    for (int i = 1; alone.frame && i < WC_PLAYERS; i++)
        while ((stream.members >> i & 1) && stream.have[i] + (uint32_t)(alone.now || stream.certain ? !stream.certain : alone.late) <= stream.next) {
            WcFrame f;
            alone.frame(&f, stream.have[i]);
            stream.log[i][stream.have[i]++ % WC_HISTORY] = f.in[i];
        }
    if (alone.frame) return 0;
    for (int k = 0; k < 256 && (n = wire.receive(in, sizeof in, &from)) >= 0; k++) {
        if (from < 0 || from >= WC_PLAYERS || !wc_read(&stream, from, in, (unsigned)n)) continue;
        heard[from] = now, met |= (uint8_t)(1u << from), got = 1;
    }
    return got;
}
static void look(int64_t now) {   /* (locked) who is gone */
    if (state == WCN_OVER || alone.frame) return;
    for (int i = 0; i < WC_PLAYERS; i++) {
        if (i == stream.slot || !wc_active(&stream, i)) continue;
        const int known = met >> i & 1;
        const int left = known && wire.here && !wire.here(i);
        if (now - (known ? heard[i] : started) < (left ? LEFT_AFTER : known ? GONE_AFTER : FIRST_AFTER)) continue;
        if (!stream.slot) {
            if (!(stream.frozen >> i & 1)) hos_log("wonder-coop: player %d is gone", i + 1);
            wc_drop(&stream, i);
        } else if (!i) finish(WCN_ENDED_HOST_GONE);
    }
    if (!wc_active(&stream, stream.slot)) finish(WCN_ENDED_DROPPED);
}
static DWORD WINAPI pump(LPVOID arg) {
    (void)arg;
    for (;;) {
        Sleep(2);
        AcquireSRWLockExclusive(&lock);
        const int64_t now = hos_now_ns();
        read_all(now);
        look(now);
        if (now - wrote > QUIET_NS) write_all(now);   /* (the game's thread is busy: loading) */
        const int over = state == WCN_OVER;
        ReleaseSRWLockExclusive(&lock);
        if (over) return 0;
    }
}

void wcn_start(const WcLink *l, uint32_t session, int slot, uint8_t members, int delay, int guesses) {
    AcquireSRWLockExclusive(&lock);
    wire = *l;
    wc_start(&stream, session, slot, members, 1, delay);   /* (the game's first tick is 1: wonder_coop.c) */
    stream.guesses = guesses < 0 ? 0 : guesses > WC_GUESSES_MAX ? WC_GUESSES_MAX : guesses;
    state = WCN_STARTING, reason = 0, waits_for = -1, leaving = 0, met = 0, started = hos_now_ns(), wrote = 0;
    memset(heard, 0, sizeof heard), found = WC_NEVER;
    ReleaseSRWLockExclusive(&lock);
    HANDLE t = CreateThread(NULL, 0, pump, NULL, 0, NULL);
    if (t) CloseHandle(t);
    hos_log("wonder-coop: session %08x: player %d, players %#x", (unsigned)session, slot + 1, members);
}
int wcn_guess(int guesses) {
    AcquireSRWLockExclusive(&lock);
    const int done = wc_guess(&stream, guesses);
    ReleaseSRWLockExclusive(&lock);
    return done;
}
int wcn_guesses(void) { return state == WCN_OVER ? 0 : stream.guesses; }
void wcn_lab_alone(int players, int guesses, int always, void (*frame)(WcFrame *f, uint32_t tick)) {
    wc_start(&stream, 1, 0, (uint8_t)((1u << players) - 1), 1, 0);
    stream.guesses = guesses, stream.fixed_delay = 1;
    alone.late = guesses, alone.always = always, alone.frame = frame;
    state = WCN_PLAYING;
}
int wcn_slot(void) { return stream.slot; }
int wcn_on(void) { return __atomic_load_n(&state, __ATOMIC_ACQUIRE) != WCN_OFF; }
int wcn_state(int *why, int *waits) {
    AcquireSRWLockShared(&lock);
    const int s = state;
    if (why) *why = reason;
    if (waits) *waits = waits_for;
    ReleaseSRWLockShared(&lock);
    return s;
}
void wcn_leave(void) { __atomic_store_n(&leaving, 1, __ATOMIC_RELEASE); }
void wcn_check(uint32_t tick, uint32_t sum) {
    AcquireSRWLockExclusive(&lock);
    wc_check(&stream, tick, sum);
    if (stream.desync_slot >= 0 && state != WCN_OVER) {   /* (what each sees from here on is not the same game) */
        hos_log("wonder-coop: out of step with player %d at tick %u", stream.desync_slot + 1, (unsigned)stream.desync_tick);
        finish(WCN_ENDED_DESYNC);
    }
    ReleaseSRWLockExclusive(&lock);
}
static void report(int64_t now, int64_t waited) {   /* (locked) one line a while: how the connection does */
    static int64_t at, total, most;
    static uint32_t from;
    total += waited;
    if (waited > most) most = waited;
    if (!at) at = now, from = stream.next;
    if (now - at < 10LL * GONE_NS) return;
    hos_log("wonder-coop: tick %u, %.1f a second, delay %d, waited %.2f ms a tick, %.0f at most", (unsigned)stream.next, (stream.next - from) * 1e9 / (double)(now - at),
            stream.delay, total / 1e6 / (stream.next - from ? stream.next - from : 1), most / 1e6);
    at = now, from = stream.next, total = most = 0;
}
uint32_t wcn_look(uint32_t *sure, int waits) {
    AcquireSRWLockExclusive(&lock);
    if (waits) stream.loads = stream.next;
    alone.now = waits;
    read_all(hos_now_ns());
    uint32_t wrong = wrong_now();
    if (alone.always && wrong == WC_NEVER && stream.at == stream.next && stream.next != alone.went && stream.next > 300 && stream.next > stream.loads + (uint32_t)alone.late + 1) wrong = found = stream.at = (alone.went = stream.next) - (uint32_t)alone.late;
    if (sure) *sure = state == WCN_OVER || !stream.guesses ? WC_NEVER : stream.sure;
    ReleaseSRWLockExclusive(&lock);
    return wrong;
}
int wcn_again(WcFrame *out) {
    AcquireSRWLockExclusive(&lock);
    const int more = wc_again(&stream, out);
    found = WC_NEVER;
    ReleaseSRWLockExclusive(&lock);
    return more;
}
int wcn_frame(void (*local)(WcInput *in), WcFrame *out, int certain) {
    WcInput mine;
    const int64_t began = hos_now_ns();
    int64_t counted = began;
    int waiting = 0;
    local(&mine);
    AcquireSRWLockExclusive(&lock);
    wc_certain(&stream, certain);
    wc_input(&stream, &mine);
    read_all(began);
    write_all(began);
    for (;;) {
        int64_t now = hos_now_ns();
        if (__atomic_load_n(&leaving, __ATOMIC_ACQUIRE)) finish(WCN_ENDED_LEFT);
        look(now);
        if (state == WCN_OVER) { ReleaseSRWLockExclusive(&lock); return 0; }
        if (wrong_now() != WC_NEVER) { ReleaseSRWLockExclusive(&lock); return 2; }
        const int who = wc_short(&stream);
        if (who < 0) break;
        waits_for = who;
        if (now - began > GONE_NS / 2) state = met & (1u << who) ? WCN_WAITING : WCN_STARTING;
        if (now - counted >= WAIT_NS) {   /* (a wait counts as a tick's time for the delay's working out) */
            WcFrame none;
            counted = now;
            ReleaseSRWLockExclusive(&lock);
            local(&mine);
            AcquireSRWLockExclusive(&lock);
            wc_input(&stream, &mine);
            if (wc_short(&stream) >= 0) wc_tick(&stream, &none);
            write_all(now);
        }
        waiting = 1;
        ReleaseSRWLockExclusive(&lock);
        Sleep(1);
        AcquireSRWLockExclusive(&lock);
        read_all(hos_now_ns());
    }
    wc_tick(&stream, out);
    state = WCN_PLAYING, waits_for = -1;
    const int64_t now = hos_now_ns();
    report(now, waiting ? now - began : 0);
    const int ahead = wc_ahead(&stream);
    int alone_waits = !stream.guesses;
    for (int i = 0; i < WC_PLAYERS; i++) if (i != stream.slot && wc_active(&stream, i) && !stream.peer[i].guesses) alone_waits = 0;
    ReleaseSRWLockExclusive(&lock);
    /* (this PC runs first, so its player's inputs come early to the others and theirs late to it, waited for each tick even: a
       little slower until they run together) */
    if (ahead > 0) hos_vi_frame_later(ahead > 4 ? 1000000 : ahead * 250000);
    /* (this PC guesses nothing and the others do: they never wait for it, so a wait each tick is only this PC being early, taken
       from its in-between pictures: later by a little of it. A whole tick's is the connection's) */
    else if (alone_waits && waiting && now - began < WAIT_NS) hos_vi_frame_later(now - began > 2000000 ? 250000 : (now - began) / 8);
    return 1;
}

/* ---- HOS_COOP_NET=<slot>:<players>:<port>[:<delay ms>:<jitter ms>:<loss %>[:<cut from s>:<for s>]]: copies of the game on this
   PC, each at 127.0.0.1:<port + slot>, what they send held back and lost as a network would */
#ifdef _WIN32
#include <winsock2.h>
#pragma comment(lib, "ws2_32")
#else
#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/socket.h>
typedef int SOCKET;
#endif
enum { LINE = 2048 };
static struct { int64_t due; int to; unsigned size; uint8_t data[WC_PACKET_MAX]; } *line;
static SOCKET udp;
static int lab_slot, lab_port, lab_delay, lab_jitter, lab_loss, lab_cut, lab_cut_for;
static uint32_t lab_random;
static int64_t lab_began;
static SRWLOCK line_lock = SRWLOCK_INIT;
static uint32_t draw(void) { lab_random ^= lab_random << 13, lab_random ^= lab_random >> 17, lab_random ^= lab_random << 5; return lab_random; }
static void lab_flush(void) {
    const int64_t now = hos_now_ns();
    for (int i = 0; i < LINE; i++)
        if (line[i].size && line[i].due <= now) {
            struct sockaddr_in a = {0};
            a.sin_family = AF_INET, a.sin_addr.s_addr = htonl(0x7f000001), a.sin_port = htons((uint16_t)(lab_port + line[i].to));
            sendto(udp, (const char *)line[i].data, (int)line[i].size, 0, (struct sockaddr *)&a, sizeof a);
            line[i].size = 0;
        }
}
static void lab_send(int to, const void *data, unsigned size) {
    const int64_t now = hos_now_ns(), s = (now - lab_began) / GONE_NS;
    AcquireSRWLockExclusive(&line_lock);
    if ((int)(draw() % 100) >= lab_loss && !(lab_cut_for && s >= lab_cut && s < lab_cut + lab_cut_for))
        for (int i = 0; i < LINE; i++)
            if (!line[i].size) {
                line[i].due = now + (lab_delay + (lab_jitter ? (int)(draw() % (unsigned)(lab_jitter + 1)) : 0)) * 1000000LL;
                line[i].to = to, line[i].size = size;
                memcpy(line[i].data, data, size);
                break;
            }
    ReleaseSRWLockExclusive(&line_lock);
}
static int lab_receive(void *data, unsigned cap, int *from) {
    struct sockaddr_in a;
#ifdef _WIN32
    int len = sizeof a;
#else
    socklen_t len = sizeof a;
#endif
    AcquireSRWLockExclusive(&line_lock);
    lab_flush();
    ReleaseSRWLockExclusive(&line_lock);
    for (int tries = 0; tries < 8; tries++) {
        const int n = (int)recvfrom(udp, data, (int)cap, 0, (struct sockaddr *)&a, &len);
        if (n >= 0) { *from = ntohs(a.sin_port) - lab_port; return n; }
#ifdef _WIN32
        if (WSAGetLastError() == WSAECONNRESET) continue;   /* (the other copy is not there yet) */
#endif
        break;
    }
    return -1;
}
int wcn_lab(const char *spec, int guesses) {
    int players = 0;
    if (!spec || sscanf(spec, "%d:%d:%d:%d:%d:%d:%d:%d", &lab_slot, &players, &lab_port, &lab_delay, &lab_jitter, &lab_loss, &lab_cut, &lab_cut_for) < 3 ||
        players < 2 || players > WC_PLAYERS || lab_slot < 0 || lab_slot >= players) return -1;
#ifdef _WIN32
    WSADATA w;
    WSAStartup(MAKEWORD(2, 2), &w);
#endif
    line = calloc(LINE, sizeof *line);
    udp = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET, a.sin_addr.s_addr = htonl(0x7f000001), a.sin_port = htons((uint16_t)(lab_port + lab_slot));
    if (!line || bind(udp, (struct sockaddr *)&a, sizeof a)) { hos_log("wonder-coop: HOS_COOP_NET: no socket"); return -1; }
#ifdef _WIN32
    u_long on = 1;
    ioctlsocket(udp, FIONBIO, &on);
#else
    fcntl(udp, F_SETFL, O_NONBLOCK);
#endif
    lab_random = 7919u * (uint32_t)(lab_slot + 1), lab_began = hos_now_ns();
    static const WcLink udp_link = {lab_send, lab_receive, NULL};
    wcn_start(&udp_link, 0x4c414221, lab_slot, (uint8_t)((1u << players) - 1), guesses ? 0 : 2, guesses);
    return lab_slot;
}
