"""The achievements judged in a course: the rules (host/wonder_achievement_play.h) over whole runs, and the lift patch; no
game code."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'nx2'))
import oot_patches as P

MAIN = r'''
#include "wonder_achievement_play.h"
#include <assert.h>
#include <stdio.h>

static ApRun run;
static ApStreak streak;
static int session;
static uint32_t coins;
#define BIT(n) (1ull << (n))
static uint64_t send(int kind, int counted, uint32_t amount, uint32_t arg) {
    const ApEvent e = {0, amount, arg, (uint8_t)kind, 0, (uint8_t)counted};
    ApResult r = {0, 0, 0};
    ap_step(&run, &streak, &e, session, &r);
    coins += r.coins;
    return r.unlock;
}
static void start(int course) { send(APE_GONE, 0, 0, 0); send(APE_START, 0, 0, (uint32_t)course); send(APE_MODE, 1, 0, 0); }
static uint64_t end(int result, int pole, int players) {
    return send(APE_END, 0, (uint32_t)result, (uint32_t)(pole | players << 8));
}
static uint64_t clear(int players) { return end(1, 0, players); }

int main(void) {
    /* the stages a path names, and the table */
    assert(ap_stage("rom:/Stage/StageLoadInfo/Course040_Course.game__stage__StageLoadInfo.bgyml") == 40);
    assert(ap_stage("rom:/Stage/StageLoadInfo/World005.game__stage__StageLoadInfo.bgyml") == 0);
    assert(ap_stage("rom:/Stage/StageLoadInfo/Title.game__stage__StageLoadInfo.bgyml") == 0);
    /* a course as the game enters it, in its order: the number stays the course's */
    assert(ap_stage("content:/Stage/StageLoadInfo/DefaultWorldMap.game__stage__StageLoadInfo.bgyml") == 0);
    assert(ap_stage("content:/Stage/StageParam/Course005_Course.game__stage__StageParam.bgyml") == 5);
    assert(ap_stage("content:/Stage/StageParam/CourseBase.game__stage__StageParam.bgyml") == -1);
    assert(ap_stage("content:/Stage/StageParam/Course005_Sub1.game__stage__StageParam.bgyml") == -1);
    assert(ap_stage("content:/Stage/StageLoadInfo/DefaultCourse.game__stage__StageLoadInfo.bgyml") == -1);
    assert(ap_stage("content:/Stage/StageSequenceInfo/Course.game__stage__StageSequenceInfo.bgyml") == -1);
    assert(ap_stage("rom:/Model/a.bfres") == -1 && ap_stage("rom:/Stage/StageLoadInfo/Course04") == -1);
    assert(ap_flags(150) == (AP_COURSE | AP_MAIN | AP_PALACE) && ap_flags(850) & AP_SPECIAL && !ap_flags(999));
    assert(ap_flags(200) == AP_COURSE && ap_flags(1) == (AP_COURSE | AP_MAIN | AP_POLE | AP_TEN));

    {   /* a clean palace, small, no coin, no badge (a palace has no goal pole: not 39) */
        start(150);
        send(APE_BADGE, 1, 0, 0);
        const uint64_t u = clear(1);
        assert(u == (BIT(34) | BIT(38) | BIT(40)) && streak.n == 1);
        assert(!clear(1));   /* (a second end of the same run says nothing) */
    }
    {   /* a hit: no clean clear, the streak starts again; small is left when the power-up shows */
        start(1);
        send(APE_HIT, 1, 0, 0);
        assert(clear(1) == (BIT(38) | BIT(39)) && streak.n == 0);
        start(1);
        send(APE_MODE, 1, 1, 0);
        assert(!(clear(1) & BIT(38)));
        start(1);
        send(APE_HIT, 0, 0, 0);   /* (another PC's player) */
        clear(1);
        assert(streak.n == 1);
    }
    {   /* a death and the checkpoint: not from start to finish, the streak goes at once */
        start(850);
        send(APE_DEATH, 1, 0, 0);
        assert(streak.n == 0);
        send(APE_RELOAD, 0, 0, 0);
        send(APE_MODE, 1, 0, 0);
        const uint64_t u = clear(1);
        assert(!(u & (BIT(35) | BIT(36) | BIT(38))) && u & BIT(39));
        start(850);
        assert(clear(1) & BIT(35));
    }
    {   /* the whole course again starts the run over */
        start(3);
        send(APE_HIT, 1, 0, 0);
        send(APE_COIN, 1, 1, 0);
        send(APE_RELOAD, 0, 1, 0);
        send(APE_MODE, 1, 0, 0);
        streak.n = 0;
        assert(clear(1) == (BIT(38) | BIT(39)) && streak.n == 1);
    }
    {   /* what is damage: health, or a power-up; a bump is not, but Yoshi's and Nabbit's knockback stands for a hit */
        const uint32_t mario = 0, nabbit = 7, yoshi = 8;
        const WdHit small = {1, 1, 1, -1}, shrink = {0, WD_SHRINK, -1, -1}, electric = {0, WD_ELECTRIC, -1, -1}, bump = {0, 2, -1, -1},
                    knock = {0, WD_KNOCKBACK_SMALL, -1, -1}, pit = {1, 1, 28, -1};
        assert(ap_hurts(mario, &small) && ap_hurts(mario, &shrink) && ap_hurts(mario, &electric) && ap_hurts(mario, &pit));
        assert(!ap_hurts(mario, &bump) && !ap_hurts(mario, &knock) && !ap_hurts(yoshi, &bump));
        assert(ap_hurts(yoshi, &knock) && ap_hurts(nabbit, &knock));
    }
    {   /* the players signed off just before the end still count; one who left long before does not, and the course never has none */
        int players = 0, kept = 0;
        ap_players(&players, &kept, 2);
        for (int i = 0; i < 100; i++) ap_players(&players, &kept, i < 3 ? 1 : 0);
        assert(players == 2);
        ap_players(&players, &kept, 2);
        for (int i = 0; i <= AP_PLAYERS_KEEP; i++) ap_players(&players, &kept, 1);
        assert(players == 1);
        for (int i = 0; i <= 2 * AP_PLAYERS_KEEP; i++) ap_players(&players, &kept, 0);
        assert(players == 1);
        ap_players(&players, &kept, 3);
        assert(players == 3);
    }
    {   /* back at a checkpoint with no death told (the game's death flag is up since an earlier one): a life went all the same */
        streak.n = 0;
        start(3);
        send(APE_RELOAD, 0, 1, 0);
        send(APE_MODE, 1, 0, 0);
        send(APE_RELOAD, 0, 0, 0);
        send(APE_MODE, 1, 0, 0);
        assert(!(clear(2) & (BIT(38) | BIT(47))) && streak.n == 0);
        start(5);
        assert(clear(1) && streak.n == 1);
    }
    {   /* left with no hit: nothing, the streak stays; a hit ends it at once, Restart and Exit do not save it */
        start(4);
        assert(!end(3, 0, 1) && streak.n == 1);
        start(4);
        assert(!end(2, 0, 1) && streak.n == 1);
        start(4);
        send(APE_HIT, 0, 0, 0);
        assert(streak.n == 1);
        send(APE_HIT, 1, 0, 0);
        assert(streak.n == 0);
        send(APE_RELOAD, 0, 1, 0);
        assert((clear(1) & BIT(39)) && streak.n == 1);
        streak.n = 0;
    }
    {   /* five different courses, one of them twice; the note keeps them */
        const int courses[] = {1, 2, 2, 3, 4};
        for (int i = 0; i < 5; i++) { start(courses[i]); assert(!(clear(1) & BIT(36))); }
        assert(streak.n == 4);
        char text[64];
        ap_streak_text(&streak, text, sizeof text);
        ApStreak back;
        ap_streak_read(&back, text);
        assert(back.n == 4 && !memcmp(back.course, streak.course, 4 * sizeof *back.course));
        ap_streak_read(&back, "junk 999999 200");
        assert(back.n == 0);
        start(200);   /* (an arena is no course of the streak) */
        clear(1);
        assert(streak.n == 4);
        start(5);
        assert(clear(1) & BIT(36));
    }
    {   /* ten coins at once; the 10-flower coins and the pole's top */
        start(6);
        coins = 0;
        send(APE_COIN, 1, 10, 0);
        send(APE_COIN, 0, 1, 0);
        assert(coins == 10 && !(clear(1) & BIT(39)));
        start(6);
        send(APE_TEN, 1, 0, 100), send(APE_TEN, 1, 0, 200), send(APE_TEN, 1, 0, 200);
        assert(!(end(1, 1, 1) & BIT(37)));
        start(6);
        send(APE_TEN, 1, 0, 100), send(APE_TEN, 1, 0, 200), send(APE_TEN, 1, 0, 300);
        assert(end(1, 1, 1) & BIT(37));
        start(6);
        send(APE_TEN, 1, 0, 100), send(APE_TEN, 1, 0, 200), send(APE_RELOAD, 0, 0, 0), send(APE_TEN, 1, 0, 300);
        assert(!(end(1, 1, 1) & BIT(37)));
        start(6);
        send(APE_TEN, 1, 0, 100), send(APE_TEN, 1, 0, 200), send(APE_TEN, 1, 0, 300);
        assert(!(end(1, 0, 1) & BIT(37)));
    }
    {   /* together */
        start(1);
        assert((clear(2) & (BIT(46) | BIT(47) | BIT(48))) == (BIT(46) | BIT(47)));
        start(1);
        send(APE_DEATH, 0, 0, 0);
        assert((clear(2) & (BIT(46) | BIT(47))) == BIT(46));
        session = 1;
        start(200);
        assert(clear(1) == BIT(48));
        session = 0;
    }
    {   /* a course's manager seen again in the same run changes nothing; an unknown stage counts for nothing */
        start(150);
        send(APE_HIT, 1, 0, 0);
        send(APE_START, 0, 0, 150);
        assert(!(clear(1) & BIT(34)));
        start(999);
        assert(!clear(4));
    }
    puts("ok");
    return 0;
}
'''

# the events' way from the hooks to the rules (host/wonder_achievement_play.c): the functions as they are, over a made-up
# session
RING = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "wonder_achievement_play.h"
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
static void AcquireSRWLockExclusive(SRWLOCK *l) { assert(!(*l)++); }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { assert(!--*l); }
static int full_said;
static void hos_log(const char *f, ...) { (void)f; full_said++; }
static int in_session;
static uint32_t tick;
static int hos_wonder_coop_on(void) { return in_session; }
static uint32_t hos_wonder_coop_tick(void) { return tick; }
static int hos_coop_session(void) { return in_session; }
static int diag(void) { return 0; }
static uint32_t got;
static void earned(const ApResult *r) { got += r->coins; }
static ApRun run;
static ApStreak streak;
#define RING 8u
static struct { uint32_t head; ApEvent ring[RING]; } now, kept;
static SRWLOCK ring_lock = SRWLOCK_INIT;
static uint32_t judged;
@NOTE@
@JUDGE@
int main(void) {
    note(APE_COIN, 0, 1, 1, 0);
    judge(UINT32_MAX);
    assert(got == 1);
    /* a session: ticks 5 to 7, 6 and 7 guessed wrong and run again: each coin counts once */
    in_session = 1;
    tick = 5, note(APE_COIN, 0, 1, 10, 0);
    kept = now;
    tick = 6, note(APE_COIN, 0, 1, 100, 0);
    judge(6);
    assert(got == 11);
    now = kept;   /* (hos_rewind_host's) */
    tick = 6, note(APE_COIN, 0, 1, 1000, 0);
    tick = 7, note(APE_COIN, 0, 1, 10000, 0);
    judge(6);
    assert(got == 11);
    judge(UINT32_MAX);
    judge(UINT32_MAX);
    assert(got == 11011);
    /* full: said once, nothing read twice */
    for (int i = 0; i < 20; i++) note(APE_COIN, 0, 1, 1, 0);
    judge(UINT32_MAX);
    assert(got == 11019 && full_said == 1);
    puts("ok");
    return 0;
}
'''


def function(source, head):
    at = source.index(head)
    return source[at:source.index('\n}\n', at) + 3]


def lifted(addr, body):
    return 'void f_%x(Ctx *__restrict A64_NOESC c) {\n%s}\n' % (addr, body)


class Patch(unittest.TestCase):
    def source(self):
        functions = {}
        for addr, place, _ in P.WONDER_ACH_SITES:
            functions.setdefault(addr, '')
            if place:
                functions[addr] += place.lstrip('\n') + '    c->x[0]=1;\n'
        return '#include "a64.h"\n' + ''.join(lifted(a, '    c->x[1]=2;\n' + b) for a, b in functions.items())

    def test_every_place_once(self):
        out, done = P.patch_wonder_achievements(self.source())
        self.assertEqual(done, len(P.WONDER_ACH_SITES))
        calls = [c for _, _, c in P.WONDER_ACH_SITES]
        for call in set(calls):
            self.assertEqual(out.count('    ' + call), calls.count(call), call)
        self.assertEqual(out.count(P.WONDER_ACH_DECL), 1)
        for addr, place, call in P.WONDER_ACH_SITES:
            anchor = place or 'void f_%x(Ctx *__restrict A64_NOESC c) {\n' % addr
            at = out.index(anchor, out.index('void f_%x(' % addr)) + len(anchor)
            self.assertEqual(out[at:].split('   /*')[0].strip(), call)
        self.assertEqual(P.patch_wonder_achievements(out), (out, done))

    def test_other_code_is_left(self):
        s = '#include "a64.h"\n' + lifted(0x80000000, '')
        self.assertEqual(P.patch_wonder_achievements(s), (s, 0))


class Code(unittest.TestCase):
    def build(self, text):
        cc = os.environ.get('CC') or shutil.which('clang') or shutil.which('gcc')
        if not cc:
            self.skipTest('no C compiler')
        with tempfile.TemporaryDirectory() as temp:
            source, exe = Path(temp) / 't.c', Path(temp) / 't.exe'
            source.write_text(text, encoding='utf-8')
            subprocess.run([cc, '-std=c11', '-Wall', '-Werror', '-Wno-unused-function', '-I', str(ROOT / 'host'),
                            str(source), '-o', str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout, 'ok\n')

    def test_runs(self):
        self.build(MAIN)

    def test_ring(self):
        c = (ROOT / 'host/wonder_achievement_play.c').read_text(encoding='utf-8')
        self.build(RING.replace('@NOTE@', function(c, 'static void note('))
                   .replace('@JUDGE@', function(c, 'static void judge(')))


    def test_casual_cheats(self):
        """The Cheats tab's rows that help make a session Casual. Yoshi & Nabbit damage only makes the game harder"""
        code = (ROOT / 'host/wonder_achievement_play.c').read_text(encoding='utf-8')
        table = code[code.index('cheats[] = {'):]
        table = table[:table.index('};')]
        for option in ('LIVES', 'INVINCIBLE', 'MOON_JUMP', 'DOUBLE_SPEED'):
            self.assertIn('{HOS_OPT_WONDER_' + option + ',', table)
        self.assertNotIn('PLAYER_DAMAGE', table)


if __name__ == '__main__':
    unittest.main()
