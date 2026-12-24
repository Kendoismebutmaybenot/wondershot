// Textures prepared ahead of their first draw (gpu/vk/texture_ahead.h): tests/test_texture_ahead.py compiles and runs this.
#include "../gpu/vk/texture_ahead.h"

#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#define CHECK(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

int main(int argc, char** argv) {
    using namespace mkwvk::texture_ahead;
    // ---- the signature: a texture's shape and a sample of its storage ----
    std::vector<uint8_t> a(4096), b;
    for (size_t i = 0; i < a.size(); i++) a[i] = (uint8_t)(i * 7 + 3);
    b = a;
    const uint64_t sa = signature(0x4b, 256, 256, 1, 9, a.size(), a.data());
    CHECK(sa != 0);
    CHECK(sa == signature(0x4b, 256, 256, 1, 9, b.size(), b.data()));       // (the same texture in another run)
    CHECK(sa != signature(0x4c, 256, 256, 1, 9, a.size(), a.data()));       // (another format)
    CHECK(sa != signature(0x4b, 128, 256, 1, 9, a.size(), a.data()));       // (another shape)
    CHECK(sa != signature(0x4b, 256, 256, 1, 8, a.size(), a.data()));
    CHECK(sa != signature(0x4b, 256, 256, 1, 9, a.size() - 64, a.data()));  // (another size)
    b[0] ^= 1;                                                              // (its first bytes are in the sample)
    CHECK(sa != signature(0x4b, 256, 256, 1, 9, b.size(), b.data()));
    b = a, b[b.size() - 1] ^= 1;                                            // (and its last)
    CHECK(sa != signature(0x4b, 256, 256, 1, 9, b.size(), b.data()));
    CHECK(signature(0x4b, 256, 256, 1, 9, a.size(), nullptr) == 0);         // (storage not readable: no signature)
    // (a storage under 64 bytes: its shape alone, nothing read)
    CHECK(signature(0x25, 4, 4, 1, 1, 16, a.data()) == signature(0x25, 4, 4, 1, 1, 16, a.data() + 100));
    CHECK(signature(0x25, 4, 4, 1, 1, 16, a.data()) != 0);
    // (exactly 64 bytes: read once from end to end, never past them)
    CHECK(signature(0x25, 4, 4, 1, 1, 64, a.data()) != signature(0x25, 4, 4, 1, 1, 64, a.data() + 1));

    // ---- the allowance: after a light frame only, told by its draws (the same on a slow PC and a fast one) ----
    const int64_t ms = 1000000;
    CHECK(allowance_ns(5, 12 * ms) == 12 * ms);                 // (a loading screen)
    CHECK(allowance_ns(81, 12 * ms) == 12 * ms);                // (the title, a menu)
    CHECK(allowance_ns(kLightDraws - 1, 12 * ms) == 12 * ms);
    CHECK(allowance_ns(kLightDraws, 12 * ms) == 0);
    CHECK(allowance_ns(1188, 12 * ms) == 0);                    // (play)
    CHECK(kLightDraws >= 100 && kLightDraws <= 500);

    // ---- room in the cache: a reserve under its budget stays free ----
    const uint64_t MB = 1ull << 20;
    CHECK(kReserveBytes == 256 * MB);
    CHECK(room(1000 * MB, 2400 * MB));
    CHECK(room(2144 * MB, 2400 * MB));
    CHECK(!room(2145 * MB, 2400 * MB));
    CHECK(!room(3000 * MB, 2400 * MB));
    CHECK(!room(0, 0));                                         // (the budget not known yet)

    // ---- the queue: oldest first, a second after it was made ----
    Queue<int> q;
    int got = 0;
    q.made(0x1000, 0, 1);
    q.made(0x2000, 500, 2);
    CHECK(q.waiting() == 2);
    CHECK(!q.take(999, &got));                    // (not settled yet)
    CHECK(q.take(1000, &got) && got == 1);
    CHECK(!q.take(1000, &got));                   // (the next one was made half a second later)
    CHECK(q.take(1500, &got) && got == 2);
    CHECK(q.waiting() == 0 && !q.take(99999, &got));
    // (released, or drawn meanwhile: not handed out)
    q.made(0x1000, 2000, 3);
    q.made(0x2000, 2000, 4);
    q.gone(0x1000);
    CHECK(q.take(3000, &got) && got == 4);
    CHECK(!q.take(3000, &got));
    // (made again at the same place: the new one alone, at its own time)
    q.made(0x3000, 4000, 5);
    q.made(0x3000, 4600, 6);
    CHECK(q.waiting() == 1);
    CHECK(!q.take(5000, &got));
    CHECK(q.take(5600, &got) && got == 6);
    CHECK(!q.take(9000, &got));
    // (gone, then made again at the same place: the new one is there)
    q.made(0x4000, 10000, 7);
    q.gone(0x4000);
    q.made(0x4000, 10100, 8);
    CHECK(q.take(11100, &got) && got == 8);
    // (one nobody could prepare for two minutes is let go: made in play, where no frame is light)
    q.made(0x5000, 20000, 9);
    q.made(0x6000, 139000, 10);
    CHECK(q.trim(140000) == 0 && q.waiting() == 2);
    CHECK(q.trim(140001) == 1 && q.waiting() == 1);
    CHECK(q.take(140001, &got) && got == 10);
    q.made(0x7000, 200000, 11);
    CHECK(!q.take(200000 + kStaleMs + 1, &got) && q.waiting() == 0);   // (take lets them go too)

    // ---- preloading an unlearned texture requires a registered descriptor of the same lifetime ----
    Queue<int> cold;
    bool registered = false;
    cold.made(0x2000, 0, 1, 31);
    cold.registered(0x2000, 30);
    CHECK(cold.take(1000, &got, &registered) && got == 1 && !registered);
    cold.made(0x2000, 2000, 2, 32);
    cold.registered(0x2000, 32);
    CHECK(!cold.take(2999, &got, &registered));
    CHECK(cold.take(3000, &got, &registered) && got == 2 && registered);
    cold.made(0x2000, 4000, 3, 33);
    cold.registered(0x2000, 33);
    cold.made(0x2000, 4100, 4, 34);
    CHECK(cold.take(5100, &got, &registered) && got == 4 && !registered);
    CHECK(cold_bytes(512, 512, 256 * 1024) == 2 * MB);
    CHECK(cold_bytes(1024, 256, 256 * 1024) == 2 * MB);
    CHECK(!cold_bytes(1024, 512, 256 * 1024));
    CHECK(!cold_bytes(512, 512, 513 * 1024));
    CHECK(!cold_bytes(512, 512, 0));
    CHECK(!cold_bytes(0, 512, 256 * 1024));
    CHECK(kColdFrameBytes == 4 * MB);

    // ---- when a texture was made, kept until it is released: what a draw's first upload of it is aged by ----
    Queue<int> m;
    int64_t at = -1;
    CHECK(!m.made_at(0x1000, &at));
    m.made(0x1000, 100, 1);
    CHECK(m.made_at(0x1000, &at) && at == 100);
    CHECK(m.take(1100, &got) && got == 1);
    CHECK(m.made_at(0x1000, &at) && at == 100);     // (looked at already: still known, its first draw may come later)
    m.made(0x1000, 5000, 2);                        // (made again at the same place)
    CHECK(m.made_at(0x1000, &at) && at == 5000);
    m.gone(0x1000);
    CHECK(!m.made_at(0x1000, &at));
    m.made(0x2000, 10000, 3);                       // (one let go for its age is still the game's texture)
    CHECK(m.trim(10000 + kStaleMs + 1) == 1 && m.made_at(0x2000, &at) && at == 10000);

    // ---- what is remembered: a texture first drawn soon after it was made (a load's), not one met later in play ----
    // (a session of an hour and a half tripled the list with textures drawn minutes after their load, and each load then
    // prepared them all: 0.5 to 1 GB more video memory on a Steam Deck)
    CHECK(learnable(1000, 1000));
    CHECK(learnable(1000, 1000 + kLearnMs));
    CHECK(!learnable(1000, 1000 + kLearnMs + 1));
    CHECK(kLearnMs >= 60000);   // (an arrival's textures were made up to a minute before their first draw)

    // ---- what the list holds: a texture where the game put it ----
    // (the game makes the same textures in several zones, at other places, and each zone's first frames draw only some of
    // them: kept by their signature alone, every zone prepared what any zone had drawn. Hyrule Field: 1910 textures
    // prepared for the 770 its first frames draw, 0.8 GB more video memory)
    const uint64_t at_a = place(sa, 0x10a9cca400ull), at_b = place(sa, 0x10aa5e0e00ull);
    CHECK(at_a != 0 && at_a != at_b && at_a != sa);
    CHECK(at_a == place(sa, 0x10a9cca400ull));   // (the same zone loaded again puts it there again)
    CHECK(place(sa + 1, 0x10a9cca400ull) != at_a);
    CHECK(place(0, 0x10a9cca400ull) == 0);       // (no signature: no entry)

    // ---- the list is bounded: full, the entry used longest ago gives its place to a new one ----
    // (a save loaded again puts some of its textures elsewhere, each a new entry: it would grow without end)
    {
        DrawnList list;
        CHECK(list.add(5) && list.size() == 1);
        CHECK(!list.add(5) && list.size() == 1);                       // (one it has)
        for (uint64_t i = 1; list.size() < kDrawnMax; i++) CHECK(list.add(i << 8));
        CHECK(!list.add(5) && list.size() == kDrawnMax);               // (full, and one it has: nothing goes)
        CHECK(list.add(7) && list.size() == kDrawnMax && list.count(7) == 1);   // (full, and a new one: one goes)
        CHECK(list.count(5) == 1 && list.count(1 << 8) == 0);          // (the one used longest ago, not the one just used)
    }
    CHECK(kDrawnMax >= 8192);
    // a load's textures, used again by the next load, outlast a long session of new ones (cleared whole, they were lost)
    {
        DrawnList list;
        const uint64_t load = 1ull << 40, other = 2ull << 40, play = 3ull << 40;
        for (uint64_t i = 0; i < 1500; i++) CHECK(list.add(load + i));
        for (uint64_t i = 0; i < 20000; i++) CHECK(list.add(other + i));
        for (uint64_t i = 0; i < 1500; i++) CHECK(list.use(load + i));
        for (uint64_t i = 0; i < 30000; i++) CHECK(list.add(play + i));
        for (uint64_t i = 0; i < 1500; i++) CHECK(list.count(load + i) == 1);
        CHECK(list.size() == kDrawnMax);
        CHECK(!list.use(5) && list.count(5) == 0);   // (looked for and not there: not put in)
    }

    // ---- the signatures drawn before, kept in a file between runs ----
    if (argc > 1) {
        const std::string path = std::string(argv[1]) + "/drawn.bin";
        const auto entries = [](const DrawnList& l) { return std::vector<uint64_t>(l.begin(), l.end()); };
        DrawnList set, back;
        set.add(1), set.add(2), set.add(0xfeedfacecafebeefull);
        CHECK(!load_drawn(path.c_str(), &back) && back.size() == 0);   // (no file yet)
        CHECK(save_drawn(path.c_str(), set));
        CHECK(load_drawn(path.c_str(), &back) && entries(back) == entries(set));
        set.add(77), set.use(1);
        CHECK(save_drawn(path.c_str(), set));                      // (over the one there; the order of use is kept)
        DrawnList again;
        CHECK(load_drawn(path.c_str(), &again) && entries(again) == entries(set) && *again.begin() == 2);
        // (a file cut short, or not one of these: nothing taken from it)
        std::FILE* f = std::fopen(path.c_str(), "rb+");
        CHECK(f);
        std::fseek(f, 0, SEEK_END);
        const long size = std::ftell(f);
        std::fclose(f);
        f = std::fopen(path.c_str(), "wb");
        std::vector<char> junk((size_t)size - 3, 'x');
        std::fwrite(junk.data(), 1, junk.size(), f);
        std::fclose(f);
        DrawnList none_read;
        CHECK(!load_drawn(path.c_str(), &none_read) && none_read.size() == 0);
        // (a list from before: version 1 held textures drawn at any time, version 2 signatures without their place: not taken)
        f = std::fopen(path.c_str(), "wb");
        const uint32_t old_head[2] = {kDrawnMagic, 2};
        const uint64_t none = 0;
        std::fwrite(old_head, sizeof old_head, 1, f);
        std::fwrite(&none, sizeof none, 1, f);
        std::fclose(f);
        CHECK(kDrawnVersion == 3 && !load_drawn(path.c_str(), &none_read) && none_read.size() == 0);
        // (one that says it holds more than a list ever does: not taken)
        f = std::fopen(path.c_str(), "wb");
        const uint32_t head[2] = {kDrawnMagic, kDrawnVersion};
        const std::vector<uint64_t> many(kDrawnMax + 1, 9);
        const uint64_t count = many.size();
        std::fwrite(head, sizeof head, 1, f);
        std::fwrite(&count, sizeof count, 1, f);
        std::fwrite(many.data(), sizeof(uint64_t), many.size(), f);
        std::fclose(f);
        CHECK(!load_drawn(path.c_str(), &none_read) && none_read.size() == 0);
    }
    std::printf("PASS: textures prepared ahead\n");
    return 0;
}
