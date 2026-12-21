"""host/vibration.h: what plays each controller's vibration, and what the Controls page says about it. Compiled and run.

The rule, case by case: Off plays nothing and Basic the motors, on every pad. Auto plays every pad RenHDrum knows
through it, when it is loaded: a DualSense on a cable through its sound card when that is there, over Bluetooth through
its HID device, an Xbox pad's four motors, a Switch pad's HD rumble, a Steam Controller (2026)'s grips (by its USB ids,
through its HID device). Without RenHDrum, or without what it needs, a pad plays as before and the page says why (no
sound card yet, no RenHDrum, a Bluetooth DualSense's HID device): a Switch pad our HD rumble when it takes it, the others
their motors. A DualShock 4 is not a DualSense (Sony's, but two channels and no voice coils). =motors plays the motors
everywhere; =hd keeps RenHDrum out (pad_sdl.c never loads it then). SDL2's and SDL3's type numbers are told apart, and
the status packs the pad's kind and what it says into one number and back.

    python -I -B tests/test_vibration_pick.py [--cxx g++]
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]

TEST = r"""
#include <stdio.h>
#include "vibration.h"
static int failed;
#define CHECK(x) do { if (!(x)) printf("FAIL %d: %s\n", __LINE__, #x), failed = 1; } while (0)
/* (pick for one pad: mode, force, kind, wireless, hd, rh, ds_usb, ds_hid) */
#define PICK vibration_pick
int main(void) {
    enum { A = VIB_MODE_AUTO, B = VIB_MODE_BASIC, O = VIB_MODE_OFF, FA = VIB_FORCE_AUTO, FR = VIB_FORCE_RENHDRUM };
    /* the switch */
    CHECK(vibration_force(NULL) == FA && vibration_force("") == FA && vibration_force("auto") == FA);
    CHECK(vibration_force("motors") == VIB_FORCE_MOTORS && vibration_force("hd") == VIB_FORCE_HD && vibration_force("renhdrum") == FR);
    CHECK(vibration_force("RenHDrum") == FA);   /* (anything else: Auto) */
    /* the pads, from SDL3's and SDL2's numbers */
    CHECK(vibration_pad_kind(3, 6, "x", 0, 0) == VIB_PAD_DUALSENSE && vibration_pad_kind(2, 7, "x", 0, 0) == VIB_PAD_DUALSENSE);
    CHECK(vibration_pad_kind(3, 3, "x", 0, 0) == VIB_PAD_XBOX && vibration_pad_kind(2, 2, "x", 0, 0) == VIB_PAD_XBOX);
    CHECK(vibration_pad_kind(3, 2, "Xbox 360 Controller", 0, 0) == VIB_PAD_OTHER);   /* (no trigger motors) */
    CHECK(vibration_pad_kind(3, 7, "x", 0, 0) == VIB_PAD_SWITCH && vibration_pad_kind(3, 10, "x", 0, 0) == VIB_PAD_SWITCH);
    CHECK(vibration_pad_kind(2, 5, "x", 0, 0) == VIB_PAD_SWITCH && vibration_pad_kind(2, 13, "x", 0, 0) == VIB_PAD_SWITCH);
    CHECK(vibration_pad_kind(3, 5, "PS4 Controller", 0, 0) == VIB_PAD_OTHER && vibration_pad_kind(2, 4, "PS4 Controller", 0, 0) == VIB_PAD_OTHER);
    CHECK(vibration_pad_kind(3, 7, "x", 0, 0) != vibration_pad_kind(2, 7, "x", 0, 0));   /* (7: SDL3's Switch Pro, SDL2's PS5) */
    CHECK(vibration_pad_kind(0, 0, "DualSense Edge Wireless Controller", 0, 0) == VIB_PAD_DUALSENSE);   /* (an SDL with no type) */
    CHECK(vibration_pad_kind(0, 0, "Generic pad", 0, 0) == VIB_PAD_OTHER && vibration_pad_kind(0, 0, NULL, 0, 0) == VIB_PAD_OTHER);
    /* a Steam Controller (2026) by its ids, whatever SDL calls it; Steam's stand-in pad and the 2015 one are others */
    CHECK(vibration_pad_kind(3, 1, "Steam Controller", 0x28de, 0x1302) == VIB_PAD_STEAM);
    CHECK(vibration_pad_kind(3, 3, "x", 0x28de, 0x1303) == VIB_PAD_STEAM && vibration_pad_kind(2, 0, "x", 0x28de, 0x1304) == VIB_PAD_STEAM);
    CHECK(vibration_pad_kind(3, 1, "Steam Virtual Gamepad", 0x28de, 0x11ff) == VIB_PAD_OTHER);
    CHECK(vibration_pad_kind(3, 1, "Steam Controller", 0x28de, 0x1102) == VIB_PAD_OTHER);
    CHECK(vibration_pad_kind(3, 1, "x", 0x045e, 0x1302) == VIB_PAD_OTHER);
    /* Off and Basic, on every pad */
    for (int k = VIB_PAD_OTHER; k <= VIB_PAD_STEAM; k++) {
        CHECK(PICK(O, FR, k, 0, 1, 1, 1, 1) == VIB_NONE);
        CHECK(PICK(B, FR, k, 0, 1, 1, 1, 1) == VIB_MOTORS);
        CHECK(PICK(A, VIB_FORCE_MOTORS, k, 0, 1, 1, 1, 1) == VIB_MOTORS);
    }
    /* a DualSense, Auto */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 0, 0, 1, 1, 1) == VIB_RH_DS_USB);
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, -1, 0, 1, 1, 1) == VIB_RH_DS_USB);   /* (SDL2: placed by its sound card) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 0, 0, 1, 0, 1) == VIB_MOTORS);       /* (no sound card yet) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 0, 0, 0, 1, 1) == VIB_MOTORS);       /* (no RenHDrum) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 1, 0, 1, 1, 1) == VIB_RH_DS_BT);     /* (Bluetooth: its HID device) */
    CHECK(PICK(A, FR, VIB_PAD_DUALSENSE, 1, 0, 1, 0, 1) == VIB_RH_DS_BT);
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 1, 0, 1, 0, 0) == VIB_MOTORS);       /* (no HID device to write) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 0, 0, 1, 0, 1) == VIB_MOTORS);       /* (on a cable: its sound card, not HID) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, -1, 0, 1, 0, 1) == VIB_MOTORS);      /* (SDL can't say: not Bluetooth's report) */
    CHECK(PICK(A, FR, VIB_PAD_DUALSENSE, -1, 0, 1, 0, 1) == VIB_RH_DS_BT);    /* (testers: Bluetooth's report then) */
    CHECK(PICK(A, FA, VIB_PAD_DUALSENSE, 1, 0, 0, 0, 1) == VIB_MOTORS);       /* (no RenHDrum) */
    /* One wired pad and one BT pad, even identical models; only the same non-empty HID path aliases. */
    CHECK(vibration_same_hid("wid#A", "WID#a", 1) && !vibration_same_hid("wid#A", "WID#a", 0));
    CHECK(!vibration_same_hid("vid054c#usb", "vid054c#bt", 1));
    CHECK(!vibration_same_hid("vid054c#usb", "vid054c#usb#alias", 1));
    CHECK(!vibration_same_hid("", "", 1) && !vibration_same_hid(NULL, "usb", 1));
    CHECK(vibration_usb_endpoint(17, 1, 23, 2) == 17);   /* prefer the wired pad's actual endpoint */
    CHECK(vibration_usb_endpoint(17, 2, 23, 1) < 0);     /* duplicate matches aren't safe */
    CHECK(vibration_usb_endpoint(-1, 0, 23, 1) == 23);  /* older SDL: single unambiguous endpoint */
    CHECK(vibration_usb_endpoint(-1, 0, 23, 2) < 0);     /* don't silently take the wrong pad */
    CHECK(vibration_usb_endpoint(-1, 0, -1, 0) < 0);
    /* an Xbox pad, a Switch pad, a Steam Controller (2026), another pad */
    CHECK(PICK(A, FA, VIB_PAD_XBOX, 0, 0, 1, 0, 0) == VIB_RH_XBOX);
    CHECK(PICK(A, FA, VIB_PAD_XBOX, 1, 0, 1, 0, 0) == VIB_RH_XBOX);
    CHECK(PICK(A, FA, VIB_PAD_XBOX, 1, 0, 0, 0, 0) == VIB_MOTORS);           /* (no RenHDrum) */
    CHECK(PICK(A, FA, VIB_PAD_SWITCH, 0, 1, 1, 0, 0) == VIB_RH_SWITCH);
    CHECK(PICK(A, FA, VIB_PAD_SWITCH, 0, 1, 0, 0, 0) == VIB_HD);             /* (no RenHDrum: our HD rumble) */
    CHECK(PICK(A, FA, VIB_PAD_SWITCH, 0, 0, 0, 0, 0) == VIB_MOTORS);          /* (and SDL refused HD rumble) */
    CHECK(PICK(A, VIB_FORCE_HD, VIB_PAD_SWITCH, 0, 1, 0, 0, 0) == VIB_HD);    /* (=hd: RenHDrum is never loaded) */
    CHECK(PICK(A, FR, VIB_PAD_SWITCH, 1, 1, 1, 0, 0) == VIB_RH_SWITCH);
    CHECK(PICK(A, FA, VIB_PAD_STEAM, 0, 0, 1, 0, 1) == VIB_RH_STEAM);
    CHECK(PICK(A, FA, VIB_PAD_STEAM, 1, 0, 1, 0, 0) == VIB_MOTORS);           /* (no HID device to write) */
    CHECK(PICK(A, FA, VIB_PAD_STEAM, 1, 0, 0, 0, 1) == VIB_MOTORS);           /* (no RenHDrum) */
    CHECK(PICK(A, FR, VIB_PAD_OTHER, 0, 0, 1, 1, 1) == VIB_MOTORS);
    /* what the page says */
    CHECK(vibration_say(VIB_NONE, VIB_PAD_XBOX, 0, 1, O) == VIB_SAY_OFF);
    CHECK(vibration_say(VIB_RH_DS_USB, VIB_PAD_DUALSENSE, 0, 1, A) == VIB_SAY_FINE_USB);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_DUALSENSE, 0, 1, A) == VIB_SAY_WAITING);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_DUALSENSE, -1, 0, A) == VIB_SAY_NO_LIB);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_DUALSENSE, 1, 1, A) == VIB_SAY_BLUETOOTH);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_DUALSENSE, 1, 0, A) == VIB_SAY_NO_LIB);
    CHECK(vibration_say(VIB_RH_STEAM, VIB_PAD_STEAM, 0, 1, A) == VIB_SAY_GRIPS);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_XBOX, 0, 0, A) == VIB_SAY_NO_LIB);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_XBOX, 0, 0, B) == VIB_SAY_MOTORS);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_DUALSENSE, 0, 1, B) == VIB_SAY_MOTORS);   /* (Basic asked for the motors) */
    CHECK(vibration_say(VIB_HD, VIB_PAD_SWITCH, 0, 0, A) == VIB_SAY_HD);
    CHECK(vibration_say(VIB_RH_XBOX, VIB_PAD_XBOX, 0, 1, A) == VIB_SAY_FOUR);
    CHECK(vibration_say(VIB_MOTORS, VIB_PAD_OTHER, 0, 0, A) == VIB_SAY_MOTORS);
    for (int k = VIB_PAD_OTHER; k <= VIB_PAD_STEAM; k++)
        for (int s = VIB_SAY_NO_PAD; s <= VIB_SAY_GRIPS; s++) {
            const int st = vibration_status(k, s);
            CHECK(vibration_status_kind(st) == k && vibration_status_say(st) == s);
        }
    CHECK(VIB_SAY_GRIPS < 16);   /* (the say fits beside the kind) */
    /* the strength as a gain */
    CHECK(vibration_gain(0) == 0.0f && vibration_gain(-5) == 0.0f && vibration_gain(100) == 1.0f);
    CHECK(vibration_gain(25) == 0.25f && vibration_gain(200) == 2.0f && vibration_gain(999) == 2.0f);
    if (!failed) printf("vibration pick: ok\n");
    return failed;
}
"""


# Use the real host selection, departure, HID-claim and fallback gates with stubbed devices.
def mixed_dualsense_test():
    pad = (ROOT / "host/pad_sdl.c").read_text(encoding="utf-8")
    rumble = (ROOT / "host/rumble_renhdrum.c").read_text(encoding="utf-8")
    leave = pad[pad.index("static void vib_leave("):pad.index("static void vib_choose(")]
    choose = pad[pad.index("static void vib_choose("):].split("\n}\n", 1)[0] + "\n}\n"
    claim = rumble[rumble.index("int rh_ds_path_claimed("):rumble.index("int rh_bt_open(")]
    start = pad.index("            if (pads[i].vib_kind == VIB_PAD_DUALSENSE &&\n                rh_ds_path_claimed")
    fallback = pad[start:pad.index("            uint16_t motors[2];", start)]
    return r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include "vibration.h"
#include "hd_rumble.h"
static struct {
    void *gc;
    int vib, vib_kind, vib_failed, wireless, product, ds_usb_token, hd_kind, hd, hd_ever;
    int rumble_lo, rumble_hi, four[4];
    int64_t vib_retry_ns, ds_usb_next_look, rumble_ns, four_ns;
} pads[3];
static int u, b, alias, bt_ok = 1, usb_ok = 1, usb_closes, motor[3];
static void *usb_pad, *bt_pad;
static int vib_force = VIB_FORCE_AUTO;
static const char *hos_sdl_pad_path(void *pad) { return pad == &b ? "bt-interface" : "usb-interface"; }
static const char *hos_sdl_pad_name(void *pad) { (void)pad; return "DualSense"; }
static int hos_sdl_hid_can(void) { return 1; }
static void hos_log(const char *fmt, ...) { (void)fmt; }
static int vib_rh_for(int kind) { (void)kind; return 1; }
static void hos_sdl_pad_rumble(void *pad, int a, int b1, int c) {
    (void)a; (void)b1; (void)c; ++motor[pad == &u ? 0 : pad == &b ? 1 : 2];
}
static void hos_sdl_pad_rumble_triggers(void *pad, int a, int b1, int c) { (void)pad; (void)a; (void)b1; (void)c; }
static void rh_pad_close(void *pad) { (void)pad; }
static int rh_pad_open(void *pad, int a, int b1, int c) { (void)pad; (void)a; (void)b1; (void)c; return 0; }
static int rh_usb_find(void *pad) { return pad == &u ? 5 : -1; }
static int rh_usb_open(void *pad, int token) { assert(token == 5); usb_pad = pad; return 1; }
static int rh_bt_open(void *pad, const char *path) {
    assert(pad == &b && !strcmp(path, "bt-interface")); if (!bt_ok) return 0; bt_pad = pad; return 1;
}
static void *rh_usb_owner(void) { return usb_pad; }
static void *rh_bt_owner(void) { return bt_pad; }
static void *rh_steam_owner(void) { return NULL; }
static int rh_usb_alive(void) { return usb_ok; }
static int rh_bt_alive(void) { return bt_ok; }
static int rh_steam_alive(void) { return 0; }
static void rh_usb_close(void) { ++usb_closes; usb_pad = NULL; }
static void rh_bt_close(void) { bt_pad = NULL; }
static void rh_steam_close(void) {}
static int rh_steam_open(void *pad, const char *path, int cable) { (void)pad; (void)path; (void)cable; return 0; }
""" + claim + leave + choose + r"""
static void fallback_poll(int i) {
    for (int once = 0; once < 1; ++once) {
        void *gc = pads[i].gc;
""" + fallback + r"""
        hos_sdl_pad_rumble(gc, 1, 1, 1);
    }
}
int main(void) {
    int64_t now = 10000000000LL;
    pads[0].gc = &u; pads[1].gc = &b; pads[2].gc = &alias;
    for (int i = 0; i < 3; ++i) {
        pads[i].vib = pads[i].vib_failed = -1;
        pads[i].vib_kind = VIB_PAD_DUALSENSE;
        pads[i].wireless = i != 0;
    }
    vib_choose(0, VIB_MODE_AUTO, now);
    assert(usb_pad == &u && motor[0] == 0);
    /* A duplicate SDL view of the wired HID cannot open BT or send even a zero motor report. */
    vib_choose(2, VIB_MODE_AUTO, now);
    assert(pads[2].vib == VIB_MOTORS && !bt_pad);
    fallback_poll(2);
    vib_leave(2, now);
    assert(!motor[2]);
    /* A real second pad can fail, use its own motors, then retry and play in parallel. */
    bt_ok = 0;
    vib_choose(1, VIB_MODE_AUTO, now);
    assert(pads[1].vib == VIB_MOTORS);
    fallback_poll(1);
    vib_choose(0, VIB_MODE_AUTO, now);
    assert(usb_pad == &u && !usb_closes && !motor[0] && motor[1] == 1);
    bt_ok = 1; now += 6000000000LL;
    vib_choose(1, VIB_MODE_AUTO, now);
    assert(bt_pad == &b && usb_pad == &u && !usb_closes);
    vib_leave(1, now);
    vib_choose(0, VIB_MODE_AUTO, now);
    assert(!bt_pad && usb_pad == &u && !usb_closes && !motor[0]);
    /* An intentional change to Basic still releases the owner and restores its motors. */
    vib_choose(0, VIB_MODE_BASIC, now);
    assert(!usb_pad && usb_closes == 1 && pads[0].vib == VIB_MOTORS);
    puts("mixed DualSense hotplug: ok");
    return 0;
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--cxx", default=os.environ.get("CXX", "c++"))
    a = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        for name, source in (("vibration_pick", TEST), ("mixed_dualsense", mixed_dualsense_test())):
            c = Path(d) / (name + ".c")
            c.write_text(source, encoding="utf-8")
            exe = Path(d) / (name + (".exe" if os.name == "nt" else ""))
            subprocess.run([a.cxx, "-I", str(ROOT / "host"), "-x", "c", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c),
                            "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
