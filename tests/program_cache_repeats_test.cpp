// (appended by tests/test_program_cache_repeats.py to program_cache_one_variant_test.cpp's stand-ins, up to its `#undef fread`)
// A program is kept once in the program cache, and made once from a cache that has it more often (Longshot #3870): every shader
// preparation translated a few hundred state list records into variants the cache had already, and kept them again; a start that
// loads every listed program made each copy.

// (the program saved, as a translation leaves it: in this run's memory, not ready yet)
static std::unique_ptr<Program> save_graphics(uint64_t key, uint8_t answer = 1, uint32_t word = 0x100, uint32_t second = 0,
                                              bool hdr = false) {
    auto made = std::make_unique<Program>();
    Program& p = *made;
    p.key = key;
    p.hdr_push = hdr;
    p.stages.resize(2);
    p.stages[0].nvn_stage = 0, p.stages[0].vk_stage = VK_SHADER_STAGE_VERTEX_BIT;
    p.stages[0].c1.assign(300, 0x5a);
    p.stages[1].nvn_stage = 1, p.stages[1].vk_stage = VK_SHADER_STAGE_FRAGMENT_BIT;
    p.stages[1].info.handle_programs = {{1, 2}}, p.stages[1].info.texture_descriptors = {1};
    p.answers.push_back({1, 0, answer, false});
    std::vector<std::vector<uint32_t>> code{{0x07230203, word}, {0x07230203, second ? second : word}};
    program_cache_save(p, code);
    return made;
}
static size_t records(uint64_t key) { return disk_records.count(key) ? disk_records.at(key).size() : 0; }
static void release(std::vector<std::unique_ptr<Program>>& programs) {
    for (auto& p : programs)
        for (auto& st : p->stages)
            if (st.module) vkDestroyShaderModule(dev.device, st.module, nullptr);
    programs.clear();
}

int main(int argc, char** argv) {
    CHECK(argc == 1 || argc == 2);
    if (argc == 2) {
        CHECK(store.open(argv[1]));
        store_on = true;
    }
    disk_in = disk_out = std::fopen("fixture-repeats.bin", "w+b");
    CHECK(disk_in);
    save_graphics(7);
    save_graphics(7);   // (the same program again in one run: not kept twice)
    CHECK(records(7) == 1);
    // (a later run knows none of it: the files of older builds, which kept the same program again at each preparation)
    for (int run = 0; run < 3; run++) kept_ids.clear(), save_graphics(7);
    kept_ids.clear();
    save_graphics(7, 2);   // (another variant: other answers)
    save_graphics(9);      // (another program)
    CHECK(records(7) == 5 && records(9) == 1);
    kept_ids.clear();
    std::vector<std::unique_ptr<Program>> made;
    program_cache_load(7, made, true);   // (borrowed: the records stay listed)
    // (an existing cache stays readable: each distinct variant made once, in the file's order, the copies passed over)
    CHECK(made.size() == 2 && created == 4 && st_cache_hits == 2 && st_cache_repeats == 3);
    CHECK(made[0]->answers[0].type == 1 && made[1]->answers[0].type == 2);
    save_graphics(7);   // (read in this run: not kept again, as a preparation after the read)
    CHECK(records(7) == 5);
    program_cache_load(7, made);   // (into a list that has both already: nothing is made)
    CHECK(made.size() == 2 && created == 4 && st_cache_repeats == 8);
    program_cache_load(9, made);   // (another key's program of the same answers and code is its own)
    CHECK(made.size() == 3 && created == 6);
    release(made);
    // (the same answers with other code, in the record or in the store: both kept, both made)
    save_graphics(11), save_graphics(11, 1, 0x101);
    kept_ids.clear();
    program_cache_load(11, made);
    CHECK(disk_taken.at(11).size() == 2 && made.size() == 2);
    release(made);
    // (the same key, answers and first stage, another fragment stage: both kept, both made; only the second stage tells them apart)
    save_graphics(13), save_graphics(13, 1, 0x100, 0x106);
    kept_ids.clear();
    program_cache_load(13, made);
    CHECK(disk_taken.at(13).size() == 2 && made.size() == 2);
    release(made);
    // (a variant translated in this run, its record read later in the same run: passed over, not made a second time. The save
    // keeps each stage's code hash on the program for that)
    made.push_back(save_graphics(15));
    made.back()->variant = answers_hash(*made.back());
    made.back()->ready.store(true);
    unsigned before_made = created;
    int64_t before_repeats = st_cache_repeats;
    program_cache_load(15, made);
    CHECK(made.size() == 1 && created == before_made && st_cache_repeats == before_repeats + 1);
    made.clear();   // (its stages have no modules: it was never made into any here)
    // (Wondershot: a shader_overrides/hdr/ program is never kept, and one in memory does not hide the cached program of the
    // same key and answers: its fragment stage's code is the override's, so the cached one is still made)
    const size_t file_before = (size_t)_ftelli64(disk_out);
    save_graphics(17);
    kept_ids.clear();
    CHECK(records(17) == 1);
    made.push_back(save_graphics(17, 1, 0x100, 0x2bd, true));   // (the HDR override of 17's fragment stage)
    CHECK(records(17) == 1 && (size_t)_ftelli64(disk_out) > file_before);
    made.back()->variant = answers_hash(*made.back());
    made.back()->ready.store(true);
    before_made = created, before_repeats = st_cache_repeats;
    program_cache_load(17, made);
    CHECK(made.size() == 2 && created == before_made + 2 && st_cache_repeats == before_repeats);
    CHECK(!made[0]->stages[0].module && made[1]->stages[1].module && made_of.at(made[1]->stages[1].module).first == 0x100);
    std::printf("program cache repeats: kept once, made once%s\n", store_on ? " (shader store)" : "");
    return 0;
}
