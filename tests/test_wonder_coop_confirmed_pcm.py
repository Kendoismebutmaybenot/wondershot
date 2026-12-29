"""Exercise production audio staging plus the production load-window input controller.
Corrected speculative audio must never reach the device twice, or block the next confirmed sound.
No game assets, audio device, encoder or network service required.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "clang")
RUN_ALL_ARGS = ["--cc", "{cc}"]

PROGRAM = r'''
#include "host/wonder_coop_pcm.h"
#include "host/wonder_coop_sync.c"
#include <assert.h>
#include <stdio.h>

static WcPcm q;
static unsigned calls, frames_emitted, expect = 1, layout = 2;
static void write_pcm(const int16_t *v, unsigned frames, unsigned channels) {
    assert(frames && channels == layout);
    for (unsigned i = 0; i < frames * channels; ++i) assert(v[i] == (int16_t)expect);
    calls++; frames_emitted += frames; expect++;
}
static void stage(unsigned tick, unsigned sample, unsigned blocks, unsigned channels) {
    int16_t pcm[240 * 6];
    for (unsigned n = 0; n < 240 * channels; n++) pcm[n] = (int16_t)sample;
    wc_pcm_begin(&q, tick);
    for (unsigned n = 0; n < blocks; n++) wc_pcm_add(&q, tick, pcm, 240, channels);
    wc_pcm_end(&q, tick);
}
int main(void) {
    /* Opening with the renderer not running must not leave playback stuck on tick 0. */
    stage(0, 0, 0, 2); wc_pcm_confirm(&q, 1, write_pcm);
    assert(q.next == 1 && !calls);
    unsigned total = 0;
    /* Late data after different simulated prediction depths; through many ring wraps. */
    for (unsigned first = 1; first < 240; ) {
        unsigned depth = 1 + first % WC_GUESSES_MAX;
        unsigned last = first + depth;
        layout = (first & 1) ? 2 : 6;
        for (unsigned t = first; t < last; ++t) stage(t, 600+t, 3, layout);
        wc_pcm_confirm(&q, first, write_pcm);
        assert(q.next == first);
        wc_pcm_back(&q, first);
        wc_pcm_confirm(&q, last, write_pcm); /* final network inputs, before simulation replay */
        assert(q.next == first);
        for (unsigned t = first; t < last; ++t) {
            unsigned blocks=3+((t%3)==2);
            stage(t,t,blocks,layout); total += blocks*240;
            wc_pcm_confirm(&q,last,write_pcm);
            wc_pcm_confirm(&q,last,write_pcm); /* duplicate confirmation */
            assert(q.next==t+1 && calls==t && frames_emitted==total);
        }
        first=last;
    }
    /* A load has been marked for the tick about to run, not the tick after it. A client with
       no real remote inputs buffered temporarily adds two ticks here; the manual floor stays. */
    static WcSync s;
    wc_start(&s, 19, 0, 3, 100, 1);
    s.guesses=8; s.peer[1].guesses=8; s.peer[1].spare=8;
    wc_certain(&s,1); adapt(&s);
    assert(s.loads==100 && s.delay==3 && s.raised==2);
    for(int i=0;i<15;i++){s.next++;wc_certain(&s,1);adapt(&s);}
    assert(s.delay==3 && s.raised==2);
    s.next+=SECOND; s.peer[1].spare=9;wc_certain(&s,0);adapt(&s);
    assert(s.delay==1 && !s.raised);
    /* A responsive menu needs real inputs but is not a load. Auto must learn the
       connection there, so gameplay does not begin at one tick of delay on an 80ms link. */
    wc_start(&s, 23, 0, 3, 1, 1);
    wc_auto(&s); s.guesses=8;
    s.peer[1].heard=1; s.peer[1].guesses=8; s.peer[1].redo=1;
    for(s.next=1;s.next<1200;s.next++){
        s.peer[1].delay=s.delay;
        s.spare[1]=s.peer[1].spare=(uint8_t)(8 + s.delay - 3);
        wc_certain(&s,WC_CERTAIN_SCENE);
        auto_floor(&s); adapt(&s);
        assert(s.loads==0 && s.certain && lacks(&s,1)); /* no speculation */
    }
    assert(s.floor==3);
    /* A genuine shortfall raised the delay by seven ticks. Once the steady scene has spare,
       give back only one tick at a time; no permanent menu input lag from startup stalls. */
    s.delay=10; s.raised=7; s.changed=s.next-3*SECOND;
    s.members|=4; s.peer[2].spare=255;
    s.peer[1].spare=12;
    adapt(&s); assert(s.delay==10 && s.raised==7);
    s.members&=~4u;
    adapt(&s); assert(s.delay==9 && s.raised==6);
    adapt(&s); assert(s.delay==9 && s.raised==6);
    wc_certain(&s,WC_CERTAIN_NONE);adapt(&s);
    assert(s.delay>=s.floor && !s.raised && !s.certain);
    puts("ok"); return 0;
}
'''

class ConfirmedAudio(unittest.TestCase):
    def test_rollback_audio_and_adaptive_load(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d, "check.c")
            exe = Path(d, "check.exe" if os.name == "nt" else "check")
            source.write_text(PROGRAM, encoding="utf-8")
            subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", "-I", str(ROOT), str(source), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cc", default=CC)
    args, rest = p.parse_known_args()
    CC = args.cc
    unittest.main(argv=[sys.argv[0]] + rest)
