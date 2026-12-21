"""Compile and exercise the production portrait codec, store, guest handoff and UI bridge.
No game data or image/codec packages. The profile and all input images are synthetic and temporary.
"""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

RUN_ALL_ARGS = ["--cc", "{cc}"]
ROOT = Path(__file__).resolve().parents[1]


def png(width, height, rows):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    hdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", hdr) +
            chunk(b"tEXt", b"Comment\x00SYNTHETIC_PRIVATE_METADATA") +
            chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


HARNESS = r"""
#include "wonder_avatar.h"
#include "wonder_avatar_picker.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned char mem[196608];
static void *hos_guest_range(uint64_t a,uint64_t n) {return a<sizeof mem && n<=sizeof mem-a ? mem+a : NULL;}
static void hos_guest_copy(uint64_t a,const void *p,uint64_t n) {assert(hos_guest_range(a,n));memcpy(mem+a,p,n);}
#include "wonder_avatar_account.h"
static WonderPictureList list;
static WonderPictureOpen selected;
static int find(const char *name) {
    for (uint32_t i=0;i<list.count;i++) if(!strcmp(list.items[i].name,name)) return (int)i;
    return -1;
}
static int find_special(unsigned code) {
    for (uint32_t i=0;i<list.count;i++) if(list.items[i].special==code) return (int)i;
    return -1;
}
static void open_item(int index,int want) {
    assert(index>=0);
    selected.index=(uint32_t)index;
    assert(wonder_avatar_picker(WONDER_PICTURE_ENTER,&selected,sizeof selected)==want);
    if(want==1) assert(wonder_avatar_picker(WONDER_PICTURE_LIST,&list,sizeof list)==1);
}
static int browser(void) {
    #define B(op) wonder_avatar_picker(WONDER_PICTURE_##op,&list,sizeof list)
    #define A(op) wonder_avatar_picker(WONDER_PICTURE_##op,NULL,0)
    assert(A(SAVE)<0 && A(STATE)==1);
    assert(wonder_avatar_picker(WONDER_PICTURE_OPEN,&list,1)<0);
    assert(B(OPEN)==1 && strlen(list.location)>0 && strstr(list.location,"pictures-fixture"));
    assert(!list.truncated && list.count==256 && list.page==0 && list.pages==3);
    assert(list.items[0].kind==WONDER_PICTURE_FOLDER && !strcmp(list.items[0].name,"02-child"));
    assert(find("dont-show.txt")==-1 && find(".hidden.png")==-1 && find("link-pattern.jpg")==-1);
    assert(find("z-size.png")==-1 && find("zz-img.jpeg")==-1); /* paged */
    assert(find("FRONT.JPG")>=0 && A(STATE)==1);
    open_item(find("FRONT.JPG"),-1);  /* an invalid image is listed but never imported */
    assert(A(SAVE)<0);
    selected.index=UINT32_MAX;
    assert(wonder_avatar_picker(WONDER_PICTURE_ENTER,&selected,sizeof selected)<0);
    assert(B(NEXT)==1 && list.page==1 && list.count==256 && B(NEXT)==1 && list.page==2);
    assert(find("zz-img.jpeg")>=0 && find("z-size.png")>=0 && B(NEXT)==0 && list.page==2);
    const char *utf8="z-\xc3\xa1\xe6\xbc\xa2.jpg";
    assert(find(utf8)>=0);
    open_item(find("z-size.png"),-1);
    open_item(find(utf8),2);
    assert(selected.rgba[0]==16 && selected.rgba[1]==144 && selected.rgba[2]==16 && selected.rgba[3]==255);
    assert(A(STATE)==1); /* merely showing transition/preview never saves */
    assert(A(DISCARD)==1 && A(SAVE)<0 && B(PREVIOUS)==1 && list.page==1);
    assert(B(PREVIOUS)==1 && list.page==0 && B(PREVIOUS)==0 && list.page==0);
    open_item(find("02-child"),1);
    assert(strstr(list.location,"02-child") && list.count==1 && find("square.png")==0);
    open_item(0,2);
    assert(A(CLOSE)==1 && A(SAVE)<0 && A(STATE)==1); /* close also cancels */
    assert(B(OPEN)==1 && B(UP)==1 && strstr(list.location,"home-fixture"));
    assert(B(LOCATIONS)==1 && !*list.location && find_special(WONDER_PICTURE_HOME)>=0);
    assert(find_special(WONDER_PICTURE_PICTURES)>=0 && find_special(WONDER_PICTURE_DOWNLOADS)>=0);
    open_item(find_special(WONDER_PICTURE_DOWNLOADS),1);
    assert(strstr(list.location,"downloads-fixture") && list.count==2);
    open_item(find("replacement.png"),2);
    assert(A(SAVE)==1 && A(SAVE)<0 && A(STATE)==2);
    memset(selected.rgba,0,sizeof selected.rgba);
    assert(wonder_avatar_picker(WONDER_PICTURE_CURRENT,selected.rgba,sizeof selected.rgba)==1);
    assert(abs((int)selected.rgba[1]-144)<5 && selected.rgba[3]==255);
    assert(A(CLOSE)==1 && A(STATE)==2);
    return 0;
    #undef A
    #undef B
}
static WonderPictureCrop crop;
static void adjust(unsigned zoom, int32_t x, int32_t y) {
    crop.zoom=zoom; crop.pan_x=x; crop.pan_y=y;
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,sizeof crop)==1);
}
static void edge_test(int channel, unsigned char top_left, unsigned char bottom_right) {
    assert(crop.rgba[channel]==top_left);
    assert(crop.rgba[WONDER_PICTURE_RGBA_BYTES-4+channel]==bottom_right);
    assert(crop.rgba[3]==255 && crop.rgba[WONDER_PICTURE_RGBA_BYTES-1]==255);
}
static void crop_fixture(void) {
    assert(wonder_avatar_picker(WONDER_PICTURE_LOCATIONS,&list,sizeof list)==1);
    open_item(find_special(WONDER_PICTURE_DOWNLOADS),1);
    open_item(find("multitone.png"),2);
}
static int editable_crop(void) {
    static unsigned char before[WONDER_AVATAR_LIMIT], after[WONDER_AVATAR_LIMIT];
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,sizeof crop)<0);
    crop_fixture();
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,12)<0);
    adjust(100,0,0);
    assert(crop.drag_x==2000 && crop.drag_y==0);
    edge_test(0,90,150); edge_test(1,30,210);
    assert(!memcmp(crop.rgba,selected.rgba,sizeof crop.rgba));
    adjust(100,INT32_MIN,INT32_MAX);
    assert(crop.pan_x==-1000 && crop.pan_y==0);
    edge_test(0,20,90); edge_test(1,30,210);
    adjust(100,+1000,0);
    edge_test(0,150,220);
    adjust(200,crop.pan_x,crop.pan_y);
    assert(crop.pan_x==667 && crop.pan_y==0);
    edge_test(0,150,220); edge_test(1,80,140);
    assert(crop.drag_x==666 && crop.drag_y==2000);
    /* Edits use the retained preview pixels, not a reread of the source file. */
    assert(!rename("home-fixture/downloads-fixture/multitone.png","home-fixture/downloads-fixture/moved.png"));
    adjust(UINT32_MAX,INT32_MAX,INT32_MIN);
    assert(crop.zoom==400 && crop.pan_x==1000 && crop.pan_y==-1000);
    edge_test(0,220,220); edge_test(1,30,30); edge_test(2,110,110);
    assert(wonder_avatar_picker(WONDER_PICTURE_STATE,NULL,0)==1);
    assert(wonder_avatar_picker(WONDER_PICTURE_SAVE,NULL,0)==1);
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,sizeof crop)<0);
    assert(wonder_avatar_picker(WONDER_PICTURE_CURRENT,selected.rgba,sizeof selected.rgba)==1);
    assert(abs((int)selected.rgba[0]-220)<5 && abs((int)selected.rgba[1]-30)<5 &&
           abs((int)selected.rgba[2]-110)<5);
    assert(!rename("home-fixture/downloads-fixture/moved.png","home-fixture/downloads-fixture/multitone.png"));
    const size_t saved=wonder_avatar_read(before,sizeof before);
    assert(saved);
    crop_fixture();
    adjust(0,-1000,1000);
    assert(crop.zoom==100 && crop.pan_x==-1000 && crop.pan_y==0);
    edge_test(0,20,90); edge_test(1,30,210);
    assert(wonder_avatar_picker(WONDER_PICTURE_DISCARD,NULL,0)==1);
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,sizeof crop)<0);
    assert(wonder_avatar_picker(WONDER_PICTURE_SAVE,NULL,0)<0);
    crop_fixture();
    adjust(400,-1000,-1000);
    edge_test(0,20,20);
    assert(wonder_avatar_picker(WONDER_PICTURE_CLOSE,NULL,0)==1);
    assert(wonder_avatar_picker(WONDER_PICTURE_ADJUST,&crop,sizeof crop)<0);
    assert(wonder_avatar_read(after,sizeof after)==saved && !memcmp(before,after,saved));
    return 0;
}
int main(int argc,char **argv) {
    assert(argc==2);
    if(!strcmp(argv[1],"browse")) return browser();
    if(!strcmp(argv[1],"crop")) return editable_crop();
    static unsigned char square[256*256*3], jpg[WONDER_AVATAR_LIMIT], seen[256*256*3];
    const uint64_t id[2]={7,9};uint64_t len;
    const int size=24, uid=64, dst=512;
    memcpy(mem+uid,id,sizeof id);
    if(!strcmp(argv[1],"default") || !strcmp(argv[1],"reset")) {
        if(!strcmp(argv[1],"reset")) assert(wonder_avatar_picker(WONDER_PICTURE_RESET,NULL,0)==1);
        assert(wonder_avatar_picker(0,NULL,0)==1);
        assert(wonder_avatar_account(size,0,0,uid,id)==0);memcpy(&len,mem+size,8);assert(len==0);
        assert(wonder_avatar_picker(2,NULL,0)==1);return 0;
    }
    if(!strcmp(argv[1],"invalid")) {
        assert(wonder_avatar_picker(0,NULL,0)==1);
        assert(wonder_avatar_read(jpg,sizeof jpg)==0);return 0;
    }
    if(!strcmp(argv[1],"import")) {
        WonderPortrait src={0};assert(wonder_avatar_import("source.png",&src));
        assert(src.width==8 && src.height==4 && wonder_avatar_crop(&src,square));
        /* A hard horizontal crop: discard two blue columns on each side; semi-transparent,
           green center is flattened onto (32,32,32) before it is sampled. */
        for(int i=0;i<256*256;i++) assert(square[i*3]==16 && square[i*3+1]==144 && square[i*3+2]==16);
        free(src.rgb);assert(wonder_avatar_save(square));assert(!wonder_avatar_import("giant.png",&src));
        assert(!wonder_avatar_import("oversize.png",&src));assert(!wonder_avatar_import("truncated.png",&src));
    }
    assert(wonder_avatar_picker(0,NULL,0)==2);
    assert(wonder_avatar_view(seen));assert(abs((int)seen[0]-16)<5 && abs((int)seen[1]-144)<5);
    size_t actual=wonder_avatar_read(jpg,sizeof jpg);assert(actual>0 && actual<=sizeof jpg && jpg[0]==255 && jpg[1]==216);
    unsigned char shortbuf=77;assert(!wonder_avatar_read(&shortbuf,1) && shortbuf==77);
    assert(wonder_avatar_account(0,0,0,uid,id)!=0 && wonder_avatar_account(UINT64_MAX,0,0,uid,id)!=0);
    assert(wonder_avatar_account(size,0,0,UINT64_MAX,id)!=0);
    memset(mem+size,255,8);assert(!wonder_avatar_account(size,0,0,uid+16,id));memcpy(&len,mem+size,8);assert(!len);
    assert(!wonder_avatar_account(size,0,0,uid,id));memcpy(&len,mem+size,8);assert(len==actual);
    memset(mem+dst-1,77,len+2);assert(wonder_avatar_account(size,dst,len-1,uid,id)!=0);assert(mem[dst]==77);
    assert(wonder_avatar_account(size,UINT64_MAX,len,uid,id)!=0);
    assert(wonder_avatar_account(size,size+1,len,uid,id)!=0);
    assert(!wonder_avatar_account(size,dst,len,uid,id));assert(!memcmp(mem+dst,jpg,len));
    assert(mem[dst-1]==77 && mem[dst+len]==77);
    if(!strcmp(argv[1],"reimport")) {
        WonderPortrait src={0};assert(wonder_avatar_import("isolated/portrait.jpg",&src));
        assert(src.width==256 && src.height==256);free(src.rgb);assert(wonder_avatar_picker(2,NULL,0)==1);
    }
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wonder-portrait-") as tmp:
        work = Path(tmp)
        (work / "check.c").write_text(HARNESS, encoding="utf-8")
        exe = work / ("check.exe" if os.name == "nt" else "check")
        libs = ["-lshell32", "-lole32"] if os.name == "nt" else ["-lm"]
        cmd = [args.cc, "-std=gnu11", "-O1", "-DWONDER_AVATAR_PICKER_TEST_LOCATIONS", "-I", str(ROOT / "host"),
               str(work / "check.c"), str(ROOT / "host/wonder_avatar.c"),
               str(ROOT / "host/wonder_avatar_picker.c"), "-o", str(exe), *libs]
        subprocess.run(cmd, check=True)
        profile = work / "isolated"
        profile.mkdir()
        (profile / "profile.json").write_bytes(b"SENTINEL_EXISTING_NAME_AND_ID")
        env = dict(os.environ, WONDER_PROFILE_DIR=str(profile))
        def run(arg):
            subprocess.run([str(exe), arg], env=env, cwd=work, check=True)
        blue = bytes([0, 0, 250, 255])
        green = bytes([0, 255, 0, 128])
        p = png(8, 4, (b"\0" + blue * 2 + green * 4 + blue * 2) * 4)
        (work / "source.png").write_bytes(p)
        (work / "truncated.png").write_bytes(p[:35])
        (work / "giant.png").write_bytes(png(4096, 4096, b""))
        with (work / "oversize.png").open("wb") as f:
            f.truncate(8 * 1024 * 1024 + 1)
        home = work / "home-fixture"
        pictures = home / "pictures-fixture"
        child = pictures / "02-child"
        downloads = home / "downloads-fixture"
        child.mkdir(parents=True)
        downloads.mkdir()
        env.update(WONDER_AVATAR_TEST_HOME=str(home), WONDER_AVATAR_TEST_PICTURES=str(pictures),
                   WONDER_AVATAR_TEST_DOWNLOADS=str(downloads))
        (child / "square.png").write_bytes(p)
        (downloads / "replacement.png").write_bytes(p)
        crop_rows = b"".join(
            b"\0" + b"".join(bytes([r, g, 110, 255]) * 2 for r in (20, 90, 150, 220))
            for g in (30, 80, 140, 210)
        )
        (downloads / "multitone.png").write_bytes(png(8, 4, crop_rows))
        (pictures / "FRONT.JPG").write_bytes(b"JPEG filename is not enough.")
        (pictures / "dont-show.txt").write_bytes(p)
        (pictures / ".hidden.png").write_bytes(p)
        (pictures / "z-size.png").write_bytes(b"Decoder rejects this")
        (pictures / "zz-img.jpeg").write_bytes(p)
        (pictures / "z-\u00e1\u6f22.jpg").write_bytes(p)
        (pictures / ("long-" + "\u00e9" * 110 + ".jpg")).write_bytes(p)
        for i in range(550):
            (pictures / f"sample{i:03d}.png").touch()
        if os.name != "nt":
            (pictures / "link-pattern.jpg").symlink_to(work / "source.png")
            (pictures / "link-directory").symlink_to(child, target_is_directory=True)
            os.mkfifo(pictures / "pipe.png")
        run("default")
        run("crop")
        assert (profile / "portrait.jpg").is_file()
        run("reset")
        run("browse")
        assert (profile / "portrait.jpg").is_file()
        run("reimport")
        run("default")
        run("import")
        saved = (profile / "portrait.jpg").read_bytes()
        assert b"SYNTHETIC_PRIVATE_METADATA" not in saved
        run("reimport")
        run("default")
        (profile / "portrait.jpg").write_bytes(saved[:-10])
        run("invalid")
        assert (profile / "profile.json").read_bytes() == b"SENTINEL_EXISTING_NAME_AND_ID"
        assert not (work / "user").exists()
        assert not list(profile.glob("*.tmp*"))
    print("Portrait picker navigation, Unicode, paging, choose/cancel, persistence, pan/zoom crop, privacy and guest handoff passed.")


if __name__ == "__main__":
    main()
