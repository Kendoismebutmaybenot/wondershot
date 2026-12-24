"""High-FPS vertical camera and keep-jump regressions. All fixtures are synthetic; no game data.

python -I -B tests/test_wonder_vertical_camera.py --cc <C compiler>
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import oot_patches
from srccut import block

RUN_ALL_ARGS = ["--cc", "gcc"]

PREAMBLE = r"""
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <assert.h>
typedef struct { uint64_t x[32]; } Ctx;
typedef int SRWLOCK;
#define SRWLOCK_INIT 0
#define AcquireSRWLockExclusive(x) ((void)0)
#define ReleaseSRWLockExclusive(x) ((void)0)
#define hos_log(...) ((void)0)
static uint32_t hos_frame_seconds_bits;
static uint32_t recomp_load32(Ctx*c,uint64_t a){uint32_t v;memcpy(&v,(void*)a,4);return v;}
static uint64_t recomp_load64(Ctx*c,uint64_t a){uint64_t v;memcpy(&v,(void*)a,8);return v;}
static uint8_t recomp_load8(Ctx*c,uint64_t a){return *(uint8_t*)a;}
static void recomp_store32_sp(Ctx*c,uint64_t a,uint32_t v){memcpy((void*)a,&v,4);}
static void recomp_store8_sp(Ctx*c,uint64_t a,uint8_t v){*(uint8_t*)a=v;}
static void ptr(void*a,void*b){memcpy(a,&b,8);}
static void integer(void*a,uint32_t v){memcpy(a,&v,4);}
static void number(void*a,float v){memcpy(a,&v,4);}


#include <math.h>
"""

CAMERA_CASES = r"""int main(void){
 Ctx c={0};uint8_t node[1024]={0},pcam[512]={0},pending[12]={0};
 uint64_t n=(uint64_t)node,p=(uint64_t)pcam,q=(uint64_t)pending;
 const int rates[]={60,90,120,137,144,240};
 for(int j=0;j<6;j++){
  rate=rates[j];
  float r=60.0f/rate,native=1.5f*r*(1.0f-powf(.5f,r));
  for(int dir=-1;dir<=1;dir+=2){
   number(node+0x104,r);
   float before=100.0f;
   for(int i=0;i<rate;i++){
    number(node+0xac,dir*1.5f*r);
    number(pcam+0x2c,before);
    number(pending+4,before+dir*native);
    hos_wonder_camera_position(&c,n,p,q);
    float next=wonder_camera_load_float(&c,q+4);
    assert(fabsf((next-before)*rate-dir*45.0f)<0.003f);
    assert(wonder_camera_load_float(&c,p+0x2c)==before);
    before=next;
   }
   assert(fabsf(before-100.0f-dir*45.0f)<.003f);
   const float ignored[]={0,.00001f,.45f*native,-native,1.25f*native,native};
   for(int k=0;k<6;k++){
    number(node+0xac,dir*(k==5?.5f:1.5f)*r);
    number(pcam+0x2c,100);
    float y=100+dir*ignored[k];
    number(pending+4,y);
    hos_wonder_camera_position(&c,n,p,q);
    assert(wonder_camera_load_float(&c,q+4)==y);
   }
   number(node+0xf4,0.01f);
   hos_wonder_camera_scroll_after(&c,n,0);
   float speed=wonder_camera_load_float(&c,n+0xf4);
   assert(fabsf(speed-.01f/r)<1e-6f);
  }
 }
 puts("PASS: vertical tracking +/-45 units/s, tiny, opposite, fast and uncapped pans, speed at 60/90/120/137/144/240");
}
"""

FLOAT_CASES = r"""int main(void) {
 uint8_t node[256]={0},link[16]={0},actor[1024]={0},impl[4096]={0},pc[8192]={0};
 uint8_t comps[512]={0},bb[1024]={0},flags[16]={0};uint32_t ints[16]={0};Ctx c={0};
 ptr(node+8,link);ptr(link+8,actor);ptr(actor+0x1f0,impl);ptr(actor+0x1f8,bb);
 ptr(impl+0x210,comps);integer(impl+0x208,0x25);ptr(comps+0x120,pc);
 integer(bb+0x198,16);ptr(bb+0x1a0,flags);integer(bb+0xa8,16);ptr(bb+0xb0,ints);
 integer(pc+0x31c,1);integer(pc+0x2ac,2);integer(pc+0x320,3);integer(pc+0x380,4);integer(node+0x64,5);
 flags[2]=flags[3]=1;ints[4]=1;ints[5]=6;node[0x18]=2;
 number(&hos_frame_seconds_bits,1.0f/240.0f);number(impl+0x32c,30.0f);
 uint64_t n=(uint64_t)node;
 hos_wonder_float_gravity(&c,n,0);assert(!flags[1]); /* no previous float: cannot initiate one */
 flags[1]=1;hos_wonder_float_gravity(&c,n,1);
 for(int reason=-1;reason<9;reason++){
  flags[1]=0;flags[2]=flags[3]=1;ints[4]=1;ints[5]=6;node[0x18]=2;
  number(impl+0x32c,30.0f);number(&hos_frame_seconds_bits,1.0f/240.0f);
  if(reason==0)flags[2]=0;if(reason==1)flags[3]=0;if(reason==2)ints[4]=0;
  if(reason==3)ints[5]=0;if(reason==4)number(impl+0x32c,-1.0f);
  if(reason==5)number(&hos_frame_seconds_bits,1.0f/60.0f);
  if(reason==6)node[0x18]=0;if(reason==7)number(impl+0x32c,50.0f);
  if(reason==8)integer(pc+0x31c,0xffffffff);
  hos_wonder_float_gravity(&c,n,0);
  assert(flags[1]==(reason==-1));
  assert(wonder_camera_load_float(&c,(uint64_t)(impl+0x32c))==(reason==-1?39.1f:reason==4?-1.0f:reason==7?50.0f:30.0f));
 }
 integer(pc+0x31c,1);flags[1]=0;hos_wonder_float_gravity(&c,n,1);
 flags[2]=flags[3]=1;ints[4]=1;ints[5]=6;node[0x18]=2;number(impl+0x32c,30.0f);
 hos_wonder_float_gravity(&c,n,0);assert(!flags[1]);
 puts("PASS: active float restored; inactive float, wrong area/mode/gravity, falling, 60 FPS, inactive node, fast rise and invalid key unchanged");
}
"""

def check_patches():
    calc = "void f_8043d320(Ctx *__restrict A64_NOESC c) {\n"
    setter = "c->x[30] = 0x8043e244ULL; f_8043fe70(c);"
    out = oot_patches.patch_wonder_camera_follow(calc + setter + "\n}\n")
    assert out.index("0x80134728ULL") < out.index("hos_wonder_camera_position(c,") < out.index(setter)
    assert oot_patches.patch_wonder_camera_follow(out) == out
    for head, patch, calls in (
        (oot_patches.WONDER_SCROLL_HEAD, oot_patches.patch_wonder_camera_follow,
         ("hos_wonder_camera_scroll_owner(c,", "hos_wonder_camera_scroll_after(c,")),
        (oot_patches.WONDER_FLOAT_HEAD, oot_patches.patch_wonder_float,
         ("hos_wonder_float_gravity(c, node, 0);", "hos_wonder_float_gravity(c, node, 1);")),
    ):
        fixture = '#include "a64.h"\n' + head + '    f_8043d320(c);\n    return;\n}\n'
        out = patch(fixture)
        assert all(out.count(call) == 1 for call in calls), "missing or duplicate hook"
        assert patch(out) == out, "patch is not idempotent"
        assert patch('#include "a64.h"\n') == '#include "a64.h"\n', "unrelated file changed"
        assert out.index(calls[0]) < out.index(calls[1]), "hook order changed"
    print("PASS: camera and float wrappers are ordered, unique and idempotent")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    check_patches()
    source = (ROOT / "host/nn_vi.c").read_text(encoding="utf-8")
    common = block(source, "static float wonder_camera_load_float(")
    camera = "static int rate; static int fps_max(void){return rate;} static int fps_step(void){return rate;}\n" + common + "\n" + block(source, "static float wonder_camera_scroll_delta(")
    camera += "\n" + block(source, "void hos_wonder_camera_scroll_after(")
    camera += "\n" + block(source, "void hos_wonder_camera_position(")
    begin = source.index("static SRWLOCK wonder_float_lock")
    end = source.index("volatile uint64_t hos_wonder_step_probe", begin)
    gravity = common + "\n" + source[begin:end]
    with tempfile.TemporaryDirectory(prefix="wonder-vertical-") as directory:
        for name, functions, cases in (("camera", camera, CAMERA_CASES), ("float", gravity, FLOAT_CASES)):
            src = Path(directory) / (name + ".c")
            exe = Path(directory) / (name + ".exe")
            src.write_text(PREAMBLE + functions + "\n" + cases, encoding="utf-8")
            subprocess.run([args.cc, str(src), "-o", str(exe), "-lm"], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
