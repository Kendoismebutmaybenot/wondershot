"""Compile the actual Bulrush injections against a synthetic Switch 2 history."""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
from oot_patches import patch_wonder_bulrush

RUN_ALL_ARGS = ["--cc", "gcc"]

PREAMBLE = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define A64_NOESC
typedef struct { uint64_t x[32], vreg[32][2]; } Ctx;
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(x) ((void)0)
#define ReleaseSRWLockExclusive(x) ((void)0)
static void a64_vset64(uint64_t *v,uint64_t x){v[0]=x;}
static uint32_t recomp_load32(Ctx*c,uint64_t a){uint32_t x;memcpy(&x,(void*)a,4);return x;}
static uint64_t recomp_load64(Ctx*c,uint64_t a){uint64_t x;memcpy(&x,(void*)a,8);return x;}
static void recomp_store32(Ctx*c,uint64_t a,uint64_t v){uint32_t x=v;memcpy((void*)a,&x,4);}
static float value(uint32_t bits){float f;memcpy(&f,&bits,4);return f;}
"""

FIXTURE = r"""
void f_80e1db40(Ctx *__restrict A64_NOESC c) {
}
void f_80e1e7a0(Ctx *__restrict A64_NOESC c) {
}
void f_80e1e4d0(Ctx *__restrict A64_NOESC c) {
}
void f_80e1ef10(Ctx *__restrict A64_NOESC c) {
    if (!c->x[1]) return;
    c->x[19]=c->x[0];
    c->vreg[0][0]=recomp_load32(c,c->x[19]+184);
    c->x[10]=recomp_load32(c,c->x[19] + 160);
    c->x[8]=c->x[10]+(int)value(c->vreg[0][0]);
    recomp_store32(c,c->x[19] + 160,c->x[8]);
    if(c->x[8]>=300){
        recomp_store32(c,c->x[19]+160,0);
        *(uint8_t*)(c->x[19]+164)=1;
    }
}
void f_80e1f620(Ctx *__restrict A64_NOESC c) {
L_80e1f8e4:;
    { { uint64_t _v=recomp_load32(c,(c->x[19]+184ULL)); a64_vset64(c->vreg[2],_v); } }
    c->x[9]=recomp_load64(c,c->x[19] + 720);
    float hz=60/value(c->vreg[2][0]);
    int lag=(int)(3*c->x[24]/(6.0f/hz));
    int slot=(int)recomp_load32(c,c->x[19]+160)-100-lag;
    c->x[22]=slot<0?slot+300:slot;
}
"""

CASES = r"""
int main(void){
    int rates[]={60,120,137,240};
    for(int j=0;j<4;j++){
        int fps=rates[j];
        float step=60.0f/fps;
        uint8_t a[768]={0},b[768]={0};
        Ctx c={0};c.x[0]=(uint64_t)a;c.x[1]=1;
        memcpy(a+184,&step,4);memcpy(b+184,&step,4);
        f_80e1db40(&c);
        int history[300]={0};
        for(int i=1;i<=12*fps;i++){
            f_80e1ef10(&c);
            int ticks=i*60/fps;
            assert(recomp_load32(&c,(uint64_t)a+160)==ticks%300);
            assert(a[164]==(ticks>=300));
            history[ticks%300]=ticks;
            for(int k=0;k<=6;k++){
                c.x[24]=k;f_80e1f620(&c);
                int sample=ticks-100-30*k;
                assert(c.x[22]==(sample+300)%300);
                if(sample>=0)assert(history[c.x[22]]==sample);
            }
        }
        if(fps>60){
            void (*reset[])(Ctx*)={f_80e1db40,f_80e1e7a0,f_80e1e4d0};
            for(int k=0;k<3;k++){
                for(int i=0;i<fps/60-1;i++)f_80e1ef10(&c);
                c.x[1]=0;f_80e1ef10(&c);c.x[1]=1;
                c.x[0]=(uint64_t)b;f_80e1ef10(&c);
                assert(recomp_load32(&c,(uint64_t)b+160)==0);
                f_80e1e4d0(&c);c.x[0]=(uint64_t)a;
                assert(wonder_trails && wonder_trails->component==(uint64_t)a);
                assert(wonder_trails->phase>0 && wonder_trails->phase<1);
                reset[k](&c);
                assert(!wonder_trails);
                f_80e1ef10(&c);
                assert(recomp_load32(&c,(uint64_t)a+160)==120);
                f_80e1e4d0(&c);
                assert(!wonder_trails);
            }
        }
        printf("PASS: %d FPS, 720 ticks, two wraps, follower samples and lifecycle\n",fps);
    }
}
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    patched = patch_wonder_bulrush(FIXTURE)
    assert patch_wonder_bulrush(patched) == patched
    assert patch_wonder_bulrush("void unrelated(void) {}") == "void unrelated(void) {}"
    source = (ROOT / "host/nn_vi.c").read_text(encoding="utf-8")
    helpers = source[source.index("typedef struct WonderTrail"):source.index("/* Switch 2 Wonder's vertical")]
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "trail.c"
        exe = src.with_suffix(".exe")
        src.write_text(PREAMBLE + helpers + patched + CASES, encoding="utf-8")
        subprocess.run([args.cc, str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
