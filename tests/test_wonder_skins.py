"""The Cheats tab's character skins and Toad colours: what is recoloured and what is not (gpu/vk/outfit_colour.h), the players'
own looks while playing online, the texture table's shape and the rows both menus show. Made-up pixels only; no game data."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import wonder_outfit_textures as T

MAIN = r'''
#include "outfit_textures.h"
#include "yoshi_textures.h"
#include <cstdio>
#include <cstdlib>
#include <vector>
using namespace outfit_colour;
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)

struct Img {
    int n;
    std::vector<uint8_t> px;
    Img(int n, uint32_t c) : n(n), px((size_t)n * n * 4) { for (int i = 0; i < n * n; i++) set(i % n, i / n, c); }
    void set(int x, int y, uint32_t c, uint8_t a = 200) {
        uint8_t* p = &px[4 * (y * n + x)];
        p[0] = (uint8_t)(c >> 16), p[1] = (uint8_t)(c >> 8), p[2] = (uint8_t)c, p[3] = a;
    }
    uint32_t at(int x, int y) const { const uint8_t* p = &px[4 * (y * n + x)]; return (uint32_t)p[0] << 16 | p[1] << 8 | p[2]; }
};
static bool near(uint32_t a, uint32_t b, int by = 14) {
    for (int k = 0; k < 24; k += 8) if (abs((int)(a >> k & 255) - (int)(b >> k & 255)) > by) return false;
    return true;
}
static uint32_t one(int who, Kind kind, uint32_t c, int skin, int spots = -1, int pose = 0) {
    Img i(8, c);
    recolour(i.px.data(), 8, 8, who, kind, pose, skin, spots);
    for (int k = 0; k < 64; k++) if (i.px[4 * k + 3] != 200) return 0xdead0001;   // (alpha is untouched)
    return i.at(4, 4);
}

int main() {
    const uint32_t skin_tone = 0xffaa82, hair = 0x641e00, glove = 0xd2deec, button = 0xd8c010, outline = 0x222222;
    // the plumbers' clothes take each skin's colours; skin, hair, gloves, buttons and outlines never change
    for (int s = 1; s < 6; s++) {
        CHECK(near(one(Mario, Body, kCloth[Mario], s), kSkin[Mario][s].shirt));
        CHECK(near(one(Mario, Body, kOveralls[Mario], s), kSkin[Mario][s].overalls));
        CHECK(near(one(Luigi, Body, kCloth[Luigi], s), kSkin[Luigi][s].shirt));
        CHECK(near(one(Luigi, Body, kOveralls[Luigi], s), kSkin[Luigi][s].overalls));
        for (int who : {Mario, Luigi})
            for (uint32_t keep : {skin_tone, hair, glove, button, outline}) CHECK(one(who, Body, keep, s) == keep);
    }
    // a power-up's own white, pink and grey stay; the overalls, red or green, are the skin's colour, a white skin's its overalls'
    for (int who : {Mario, Luigi})
        for (int s = 1; s < 6; s++)
            for (Kind kind : {Power, Drill}) {
                const bool white = kSkin[who][s].cap == 0xf2f2f2;
                CHECK(near(one(who, kind, kCloth[who], s), white ? kSkin[who][s].overalls : kSkin[who][s].cap));
                for (uint32_t keep : {0xdcdcdcu, 0xc861d2u, 0x3c3c3cu, skin_tone, hair, glove, outline}) CHECK(one(who, kind, keep, s) == keep);
                CHECK(one(who, PowerCap, kCloth[who], s) == kCloth[who]);   // (no letter's disc here, and only it changes)
            }
    CHECK(near(one(Mario, Power, button, 3), 0xf0f0f0, 20) && one(Mario, Power, button, 2) == button && one(Luigi, Power, button, 5) == button);
    CHECK(near(one(Mario, Power, 0x824800, 3), 0x1e9430, 40) && one(Mario, Drill, 0x824800, 3) == 0x824800);
    // a princess's power-up: the dress stays the power-up's; her sash and hems are the skin's, its other colour where that one is lost
    const uint32_t hers[3][3] = {{0xc80808, 0xff80b0, 0xdb4d7b}, {0xf26a30, 0xffbe2c, 0xf26a30}, {0xd2d2d2, 0x6cd6cc, 0x6cd6cc}}, dresses[3] = {0xdcdcdc, 0x9b45b9, 0x3c3c3c};
    for (int who : {Peach, Daisy, Rosalina})
        for (int s = 1; s < kSkins[who]; s++)
            for (int power = 0; power < 3; power++) {
                const Kind kind = power == 2 ? Drill : Power;
                const uint32_t dress = who == Rosalina && !power ? 0xc80808 : dresses[power];
                CHECK(one(who, kind, dress, s, -1, kFire + power) == dress);
                CHECK(one(who, kind, 0xffd1bf, s, -1, kFire + power) == 0xffd1bf);   // (skin)
                const int want = power_colour(who, power, kGown[who - kPlumbers][s]);
                CHECK(near(one(who, kind, hers[who - kPlumbers][power], s, -1, kFire + power), want < 0 ? hers[who - kPlumbers][power] : (uint32_t)want, 30));
                CHECK(want < 0 || !alike((uint32_t)want, dress, 55));
            }
    CHECK(power_colour(Peach, 1, kGown[0][2]) == kGown[0][2].dress && power_colour(Rosalina, 0, kGown[2][4]) == kGown[2][4].trim && power_colour(Peach, 0, kGown[0][5]) == -1);
    // Wario's shoes and soles are green, Waluigi's orange; every other skin leaves them brown
    const uint32_t leather[2] = {0x824800, 0x663f13}, sole = 0xd98000;
    for (int who : {Mario, Luigi}) {
        const int s = who == Mario ? 3 : 5;
        const uint32_t dark = one(who, Body, leather[who], s), light = one(who, Body, sole, s);
        CHECK(near(dark, kSkin[who][s].shoes) && one(who, Body, leather[who], 1) == leather[who] && one(who, Body, sole, 1) == sole);
        // the sole stays the lighter part, and in the same colour
        const Hsv d = to_hsv(dark >> 16, dark >> 8 & 255, dark & 255), l = to_hsv(light >> 16, light >> 8 & 255, light & 255);
        CHECK(l.v > d.v && std::abs(l.h - d.h) < 4);
    }
    // shading stays in order for white and black
    for (int s : {1, 4}) CHECK((one(Mario, AllCap, 0xe01818, s) & 255) > (one(Mario, AllCap, 0x901010, s) & 255));

    {   // the portrait: brown is shoes below the waist only (Mario's sideburns are the shoes' brown there)
        Img i(100, 0x8a5020);
        i.set(68, 58, 0xab6e68);
        i.set(70, 60, 0xffe040);
        recolour(i.px.data(), 100, 100, Mario, Picture, kPortrait, 3, -1);
        CHECK(i.at(35, 38) == 0x8a5020 && i.at(35, 75) != 0x8a5020);
        for (uint32_t c : {i.at(68, 58), i.at(70, 60)}) CHECK((c >> 8 & 255) > (c >> 16));
    }
    {   // and his eyes are the overalls' blue, his buttons the soles' yellow
        Img eyes(100, 0x3878f0), button(100, 0xe0a010);
        recolour(eyes.px.data(), 100, 100, Mario, Picture, kPortrait, 3, -1);
        recolour(button.px.data(), 100, 100, Mario, Picture, kPortrait, 3, -1);
        CHECK(eyes.at(55, 27) == 0x3878f0 && eyes.at(48, 60) != 0x3878f0);
        CHECK(button.at(48, 55) == 0xe0a010 && button.at(63, 52) == 0xe0a010 && button.at(70, 62) != 0xe0a010 && button.at(38, 68) != 0xe0a010);
        Img mouth(100, 0xf00000);
        recolour(mouth.px.data(), 100, 100, Mario, Picture, kPortrait, 3, -1);
        CHECK(mouth.at(54, 46) == 0xf00000 && mouth.at(55, 50) != 0xf00000);   // (the tongue, and the collar below the chin)
        // Luigi's: the shine on his overalls is recoloured, the same blue in his glove's creases is not
        Img shine(100, 0x9aa0c8);
        recolour(shine.px.data(), 100, 100, Luigi, Picture, kPortrait, 2, -1);
        // a standee's shoes are patches: a few texels of their brown, at an eyebrow's edge, are not
        Img stand(256, 0x222222);
        for (int y = 200; y < 215; y++) for (int x = 40; x < 60; x++) stand.set(x, y, 0x663f13);
        for (int x = 125; x < 128; x++) stand.set(x, 130, 0x663f13), stand.set(x, 40, 0x663f13);
        recolour(stand.px.data(), 256, 256, Luigi, Picture, 0, 5, -1);
        CHECK(near(stand.at(50, 207), kSkin[Luigi][5].shoes) && stand.at(126, 130) == 0x663f13 && stand.at(126, 40) == 0x663f13);
        CHECK(shine.at(52, 54) != 0x9aa0c8 && shine.at(35, 64) == 0x9aa0c8 && shine.at(48, 25) == 0x9aa0c8);
    }
    {   // a standee: the cap and the shirt apart (Black's are not the same colour), the face left alone
        Img i(256, kCloth[Mario]);
        recolour(i.px.data(), 256, 256, Mario, Picture, 0, 4, -1);
        CHECK(near(i.at(256 * 30 / 100, 256 * 15 / 100), kSkin[Mario][4].cap));
        CHECK(near(i.at(256 * 35 / 100, 256 * 52 / 100), kSkin[Mario][4].shirt));
        CHECK(i.at(256 * 51 / 100, 256 * 40 / 100) == kCloth[Mario]);
    }
    {   // the letter: its own colour inside the white disc, the cap's outside, and Wario's turned over
        auto cap = [](int s) {
            Img i(256, kCloth[Mario]);
            for (int y = 0; y < 256; y++)
                for (int x = 0; x < 256; x++) {
                    const float dx = x - 256 * 0.487f, dy = y - 256 * 0.17f;
                    if (dx * dx + dy * dy < 10 * 10) i.set(x, y, 0xf0f0f0);
                    if (dx > -5 && dx < 5 && dy > 1 && dy < 5) i.set(x, y, kCloth[Mario]);
                }
            recolour(i.px.data(), 256, 256, Mario, Picture, 0, s, -1);
            return i;
        };
        const Img white = cap(1), wario = cap(3);
        CHECK(near(white.at(124, 46), kCloth[Mario], 30));      // (White keeps the red letter)
        CHECK(near(white.at(100, 43), 0xf2f2f2));               // (and its cap has no red ring)
        int blue = 0;
        for (int y = 30; y < 58; y++) for (int x = 110; x < 140; x++) blue += near(wario.at(x, y), kSkin[Mario][3].letter, 30);
        CHECK(blue > 10);
    }
    // the princesses: dress, trim and hair; skin stays
    for (int s = 1; s < kSkins[Peach]; s++) {
        CHECK(near(one(Peach, Body, 0xff80b0, s), kGown[0][s].dress) && near(one(Peach, Body, 0xda4a7a, s), kGown[0][s].trim));
        CHECK(one(Peach, Body, 0xffd0b8, s) == 0xffd0b8 && one(Peach, Body, 0xe8e8e8, s) == 0xe8e8e8);
        CHECK(s == 1 ? near(one(Peach, Hair, 0xf4c80c, s), kGown[0][s].hair) : one(Peach, Hair, 0xf4c80c, s) == 0xf4c80c);
    }
    for (int s = 1; s < kSkins[Daisy]; s++) {
        CHECK(near(one(Daisy, Body, 0xffbe2c, s), kGown[1][s].dress) && near(one(Daisy, Body, 0xf26a30, s), kGown[1][s].trim));
        CHECK(one(Daisy, Hair, 0xc05a18, s) == 0xc05a18 && one(Daisy, Body, 0xf0a870, s) == 0xf0a870);
    }
    for (int s = 1; s < kSkins[Rosalina]; s++) {
        CHECK(near(one(Rosalina, Body, 0x6cd6cc, s), kGown[2][s].dress) && near(one(Rosalina, Body, 0xa6c4d8, s), kGown[2][s].trim, 30));
        for (uint32_t keep : {0xffd0b8u, 0xe8c078u, 0x808080u, 0xf0f0f0u}) CHECK(one(Rosalina, Body, keep, s) == keep);
    }
    for (int s : {6, 7}) {   // same pale blue at the slit, on the hem and on the stand's rim
        Img i(100, 0xa6c4d8);
        recolour(i.px.data(), 100, 100, Rosalina, Picture, 0, s, -1);
        CHECK(i.at(53, 78) != i.at(53, 86) && near(i.at(53, 86), kGown[2][s].trim, 30));
        CHECK(i.at(53, 96) == 0xa6c4d8);
    }
    {   // her portrait: the hem, collar and cuffs are as white as the underskirt, and only they take the trim's colour
        Img i(300, 0xf4f4f4);
        recolour(i.px.data(), 300, 300, Rosalina, Picture, kPortrait, 6, -1);
        for (auto [x, y] : {std::pair{40, 85}, {68, 83}, {47, 38}, {34, 52}, {67, 53}}) CHECK(near(i.at(x * 3, y * 3), kGown[2][6].trim, 24));
        CHECK(i.at(61 * 3, 82 * 3) == 0xf4f4f4 && i.at(52 * 3, 36 * 3) == 0xf4f4f4);
    }
    {   // her icon: the crown takes the skin's colour, her eye does not
        Img i(100, 0x808080);
        i.set(50, 60, 0x18a890);
        recolour(i.px.data(), 100, 100, Rosalina, Picture, kIcon, 1, -1);
        CHECK(near(i.at(50, 15), kGown[2][1].crown, 20) && i.at(50, 60) == 0x18a890 && i.at(20, 60) == 0x808080);
    }
    {   // the underside of the peak, just above Mario's eyebrow
        Img i(300, 0xaa2222);
        recolour(i.px.data(), 300, 300, Mario, Picture, kPortrait, 4, -1);
        CHECK(i.at(126, 88) != 0xaa2222 && i.at(126, 99) == 0xaa2222);
    }
    {   // Yellow's amber HUD gradient stays within the cap
        Img i(100, 0xffc620);
        i.set(73, 55, 0xede4cf);
        recolour(i.px.data(), 100, 100, YellowToad, Picture, kIcon, 0, 0x303038);
        CHECK((i.at(80, 56) >> 16) < 90 && i.at(42, 61) == 0xffc620 && i.at(73, 55) == 0xede4cf);
    }
    // the Toads: only the circles. The cap's white, its shade and the trim stay; a vest of the same colour is outside the cap
    for (int t = 0; t < kToads; t++) {
        for (int rgb : {0xff78b4, 0x303038, 0xf2f2f2}) {
            CHECK(near(one(BlueToad + t, Spots, kSpots[t], 0, rgb), rgb));
            for (uint32_t keep : {0xc8d2e1u, 0x8a94a4u, 0xcc7a00u, 0xf0b088u, 0x6e4428u}) CHECK(one(BlueToad + t, Spots, keep, 0, rgb) == keep);
        }
        for (int pose : {0, 1, 2, 3, 4, (int)kPortrait}) {
            Img i(100, kSpots[t]);
            recolour(i.px.data(), 100, 100, BlueToad + t, Picture, pose, 0, 0xff78b4);
            CHECK(near(i.at(50, 20), 0xff78b4) && i.at(50, 85) == kSpots[t]);
        }
    }

    // the choices: the game's by default, an unknown one too; online whoever plays the character's, and back afterwards
    for (int who = 0; who < kWho; who++) CHECK(look(who) == 0);
    g_skin[Mario] = 3, g_skin[Luigi] = 99, g_skin[Peach] = -4;
    set_spots(1, 0x000000);   // (black is a colour, not "unset")
    CHECK(look(Mario) == 3 && look(Luigi) == 0 && look(Peach) == 0 && look(YellowToad) != 0 && look(BlueToad) == 0);
    set_shared(true);
    for (int who = 0; who < kWho; who++) CHECK(look(who) == 0);
    CHECK(g_skin[Mario] == 3 && spots(1) == 0);
    set_their_skin(Luigi, 5), set_their_skin(Peach, 99), set_their_spots(0, 0x123456);
    CHECK(look(Luigi) == 5 && look(Peach) == 0 && look(Mario) == 0 && (look(BlueToad) & 0xffffff) == 0x123456 && look(YellowToad) == 0);
    CHECK(skin(Luigi) == 0 && spots(0) == -1);   // (this PC's own choice is not theirs)
    set_their_skin(Daisy, kSkins[Daisy]), set_their_custom(Daisy, 0, 0x204060), set_their_custom(Daisy, 1, -1);
    const uint32_t daisy = look(Daisy);
    CHECK((daisy & kCustomLook) && look_colour(Daisy) == 0x204060 && look_second_colour(Daisy) == -1 && custom(Daisy, 0) == -1);
    set_their_custom(Daisy, 0, 0x204061);
    CHECK(look(Daisy) != daisy);                  // (uploaded again)
    set_shared(false);
    CHECK(look(Mario) == 3 && look(YellowToad) != 0 && look(Luigi) == 0 && look(Daisy) == 0);
    {   // look 0 leaves every byte
        Img a(16, kCloth[Mario]), b = a;
        recolour(a.px.data(), 16, 16, Mario, Cap, 0, 0u);
        CHECK(a.px == b.px);
    }

    {   // Custom: each character's own two colours, one never the other's; a colour not chosen stays the game's
        for (int who = 0; who < kSkinned; who++) g_skin[who] = kSkins[who];
        for (int who = 0; who < kSkinned; who++) {
            const uint32_t before = look(who);
            CHECK(before & kCustomLook);
            const Kind body = Body;
            CHECK(look_colour(who) == -1 && look_second_colour(who) == -1);
            Img a(8, kOwnParts[who][0]), b = a;
            recolour(a.px.data(), 8, 8, who, body, 0, look(who));
            CHECK(a.px == b.px);
            set_custom(who, 0, 0x2090c0 + who * 0x100000);
            CHECK(look(who) != before && look_colour(who) == 0x2090c0 + who * 0x100000 && look_second_colour(who) == -1);
        }
        for (int who = 0; who < kSkinned; who++) {
            const uint32_t mine = 0x2090c0 + who * 0x100000;
            CHECK(custom(who, 0) == (int)mine && custom(who, 1) == -1);
            Img a(8, kOwnParts[who][0]), o(8, kOwnParts[who][1]), keep = o;
            recolour(a.px.data(), 8, 8, who, Body, 0, look(who));
            CHECK(near(a.at(4, 4), mine, 40));
            recolour(o.px.data(), 8, 8, who, Body, 0, look(who));
            if (who != Rosalina) CHECK(near(o.at(4, 4), keep.at(4, 4), 40));   // (her trim is told by its neighbours)
            CHECK(duplicate_look(who, 1) != look(who));
        }
        // a power-up's overalls: the hat's colour while none is chosen for them, then their own
        CHECK(near(one(Mario, Power, kCloth[Mario], kSkins[Mario]), (uint32_t)custom(Mario, 0), 40));
        set_custom(Mario, 1, 0x30a040);
        CHECK(near(one(Mario, Power, kCloth[Mario], kSkins[Mario]), 0x30a040, 40) && near(one(Mario, Drill, kCloth[Mario], kSkins[Mario]), 0x30a040, 40));
        const int hat = custom(Mario, 0);
        set_custom(Mario, 0, -1);
        CHECK(near(one(Mario, Power, kCloth[Mario], kSkins[Mario]), 0x30a040, 40));
        set_custom(Mario, 0, hat), set_custom(Mario, 1, -1);
        set_custom(Mario, 0, (int)kSkin[Mario][3].cap);                      // (a hat as Wario's: the second Mario is not Wario)
        CHECK(duplicate_look(Mario, 1) == 0 && duplicate_look(Mario, 2) == 2);
        const uint32_t was = look(Mario);
        set_custom(Mario, 1, 0x101010);
        CHECK(look(Mario) != was && look_second_colour(Mario) == 0x101010);
        for (int who = 0; who < kSkinned; who++) set_custom(who, 0, -1), set_custom(who, 1, -1), g_skin[who] = 0;
        CHECK(look(Mario) == 0);
    }

    // the table: sorted, found by hash and size, no Yoshi texture in it, valid poses
    const int total = (int)(sizeof kTextures / sizeof kTextures[0]);
    int pictures[kWho] = {};
    for (int i = 0; i < total; i++) {
        const Texel& t = kTextures[i];
        CHECK(!i || kTextures[i - 1].hash < t.hash);
        CHECK(size_known(t.width, t.height) && find(t.hash, t.width, t.height) == i && find(t.hash, t.width + 1, t.height) == -1);
        CHECK(yoshi_colour::find(t.hash, t.width, t.height) == -1);
        CHECK(t.who < kWho && t.pose < kPoseCount);
        pictures[t.who] += t.kind == Picture;
    }
    for (int who = 0; who < kWho; who++) CHECK(pictures[who] == (who < kSkinned ? 26 : 20));   // (9 standees, their 9 boards, portrait and icon; fire, bubble, drill)
    puts("ok");
    return 0;
}
'''


class Skins(unittest.TestCase):
    def test_rules(self):
        cxx = os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++")
        self.assertIsNotNone(cxx, "a C++ compiler is required (CXX)")
        with tempfile.TemporaryDirectory() as tmp:
            main, exe = Path(tmp) / "main.cpp", Path(tmp) / ("t.exe" if os.name == "nt" else "t")
            main.write_text(MAIN, encoding="utf-8")
            subprocess.run([cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-static", "-I" + str(ROOT / "gpu" / "vk"),
                            str(main), "-o", str(exe)], check=True)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout.strip()), (0, "ok"))

    def test_power_ups_and_other_toads_are_left_alone(self):
        for name in ("RosettaSuperHairMat_Alb.1", "KinopioSuperDrillMat_Alb.0", "KinopioSuperHeadMat_Alb.1", "KinopioSuperHeadMat_Alb.7",
                     "KinopicoSuperHeadMat_Alb.0", "KinopicoChibiHeadMat_Alb.0", "KinopioSuperBodyMat_Alb.0",
                     "KinopioCaptainSuperHeadMat_Alb.0", "KinopioYellow05_BoardMat_Alb", "KinopioBlue07_BoardMat_Alb"):
            self.assertIsNone(T.model(name), name)
        for name in ("KakashiKinopioBlue05", "KakashiKinopioYellow07", "IconPlayerKinopico", "IconPlayerYoshiRed"):
            self.assertIsNone(T.picture(name), name)
        self.assertEqual(T.model("MarioSuperBodyMat_Alb.0"), (0, "Body", 0))
        for name, want in (("MarioSuperBodyMat_Alb.1", (0, "Power", 0)), ("LuigiSuperBodyMat_Alb.3", (1, "Drill", 0)), ("MarioSuperCapMat_Alb.2", (0, "PowerCap", 0)),
                           ("MarioSuperDrillMat_Alb", (0, "Drill", 0)), ("Mario05_BoardMat_Alb", (0, "Picture", 11)),
                           ("PeachSuperBodyMat_Alb.1", (2, "Power", 11)), ("DaisySuperBodyMat_Alb.2", (3, "Power", 12)), ("RosettaSuperBodyMat_Alb.3", (4, "Drill", 13)),
                           ("PeachSuperDrillMat_Alb", (2, "Drill", 13)), ("Daisy07_BoardMat_Alb", (3, "Picture", 13)), ("PeachSuperBodyMat_Alb.0", (2, "Body", 0))):
            self.assertEqual(T.model(name), want, name)
        self.assertEqual(T.picture("KakashiLuigi07"), (1, "Picture", 13))
        self.assertEqual(T.model("KinopioSuperHeadMat_Alb.4"), (6, "Spots", 0))
        self.assertEqual(T.picture("IconPlayer^w"), (0, "Picture", T.ICON))

    def test_renderer(self):
        src = (ROOT / "gpu" / "vk" / "vk_texture.cpp").read_text(encoding="utf-8")
        self.assertIn("tex->outfit_look != outfit_look_now(*tex)", src)
        # whose it is, looked at again whenever new contents come: a character's textures reuse the memory of the one before
        upload = src[src.index("bool upload(Texture& tex, const Ranges* dirty) {"):]
        upload = upload[:upload.index("upload_inner(tex,")]
        self.assertLess(upload.index("tex.yoshi = (int16_t)yoshi_match(tex);"), upload.index("outfit_look_now(tex)"))
        self.assertIn("dirty = nullptr;", upload)
        # never shared with, or taken from, another texture's decode; whole uploads only; no compressed copy
        self.assertIn("if (tex.astc && !yoshi && tex.outfit < 0 && tex.wonder_bandage < 0) {", src)
        self.assertRegex(src, r"\|\| look \|\| look != tex\.outfit_look \? nullptr : dirty")
        self.assertIn("x.yoshi < 0 && x.outfit < 0", src)

    def test_menus(self):
        skins = (ROOT / "gpu" / "vk" / "menu" / "skins.cpp").read_text(encoding="utf-8")
        header = (ROOT / "gpu" / "vk" / "outfit_colour.h").read_text(encoding="utf-8")
        counts = [int(n) for n in re.search(r"kSkins\[kSkinned\] = \{([^}]*)\}", header)[1].split(",")]
        choices = [re.findall(r'"([^"]+)"', c) for c in re.findall(r"\.choices = \{([^}]*)\}", skins)]
        self.assertEqual([len(c) for c in choices], [n + 1 for n in counts])
        self.assertTrue(all(c[-1] == "Custom" for c in choices))
        self.assertTrue(all(c[0] == "Default" for c in choices))
        self.assertEqual(skins.count(".locked = skin_lock"), 6)
        for name in ("skins", "yoshi"):   # (a tab of their own, in both menus)
            self.assertIn('menu::tab("character")', (ROOT / "gpu" / "vk" / "menu" / (name + ".cpp")).read_text(encoding="utf-8"))
        layout = (ROOT / "gpu" / "vk" / "pc_settings_layout.h").read_text(encoding="utf-8")
        for key in ("skin_mario", "skin_luigi", "skin_peach", "skin_daisy", "skin_rosalina", "skin_duplicates", "toad_blue_hex", "toad_yellow_hex"):
            self.assertIn('{"%s"}' % key, layout)
        menu = (ROOT / "gpu" / "vk" / "vk_menu.cpp").read_text(encoding="utf-8")
        self.assertIn("outfit_colour::set_shared(value != 0), yoshi_colour::set_shared(value != 0);", menu)


if __name__ == "__main__":
    unittest.main()
