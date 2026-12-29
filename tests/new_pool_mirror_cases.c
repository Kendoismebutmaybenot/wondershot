/* First map of a new pool inside an existing mirror, with no store after the map.
   The fixture supplies the production registration, lifted store mark and collect_in. */
enum { PAGE = 4096, PAGES = A64_DIRTY_PAGES };
static uint8_t guest_mem[PAGES * PAGE], mirror[PAGES * PAGE];
static void fill_page(unsigned p, uint8_t value) {
    memset(guest_mem + p * PAGE, value, PAGE);
    /* Each lifted store in the fill publishes a mark; one is sufficient for this page. */
    A64_MARK((uint64_t)p * PAGE, 4);
}
/* The copy destination is host memory in this test (no Vulkan driver needed).
   Like a resident mirror, it retains any page not returned by the host collector. */
static int sync_mirror(unsigned first, unsigned end) {
    const uint64_t range[][2] = {{(uint64_t)first * PAGE, (uint64_t)end * PAGE}};
    uint32_t *pages = NULL;
    const int count = (int)collect_in(range, 1, &pages);
    for (int i = 0; i < count; i++) {
        const unsigned p = pages[i] & 0x7fffffff;
        memcpy(mirror + p * PAGE, guest_mem + p * PAGE, PAGE);
    }
    free(pages);
    return count;
}
int main(int argc, char **argv) {
    assert(argc == 3);
    const int block_pages = atoi(argv[1]), all_store_bits = atoi(argv[2]);
    /* 2 already-resident 64 KiB sparse blocks, or an already-resident 16 MiB dense chunk. */
    assert(block_pages == 16 || block_pages == 4096);
    const unsigned end = block_pages < 32 ? 32 : block_pages;
    /* An existing pool has brought the allocation in. It has since received a
       GPU-only result; its CPU page must not be copied on a later overlapping map. */
    hos_gpu_track(4 * PAGE, PAGE, 1);
    sync_mirror(0, end);
    mirror[4 * PAGE] = 0xa5;
    /* Six pages of geometry at 0xc000..0x12000, populated before the game creates
       the pool. At page 16 this crosses a residency boundary in sparse mode. */
    for (unsigned p = 12; p < 18; p++) fill_page(p, (uint8_t)(p + 20));
    /* The page below the mapping must be gated for future straddling stores but
       is not part of this pool. It will get its own first mapping later. */
    fill_page(11, 0x64);
    hos_gpu_pages_env();
    assert(!(a64_gpu_pages[100] & 1));   /* (off: only GPU pages) */
    all_bits = all_store_bits;
    hos_gpu_pages_env();   /* (rollback can prefill the store filter too) */
    assert(a64_gpu_pages[100] == (all_store_bits ? 0xff : 0));
    hos_gpu_track(12 * PAGE, 6 * PAGE, 1);
    int n = sync_mirror(0, end);
    if (n != 6 || memcmp(guest_mem + 12 * PAGE, mirror + 12 * PAGE, 6 * PAGE)) {
        fprintf(stderr, "stale first mapping: expected 6 initialized pages, collected %d\n", n);
        return 1;
    }
    assert(mirror[4 * PAGE] == 0xa5 && !mirror[11 * PAGE]);
    /* Register a former guard for real. Its contents predate the guard. */
    hos_gpu_track(11 * PAGE, PAGE, 1);
    assert(sync_mirror(0, end) == 1 && mirror[11 * PAGE] == 0x64);
    /* Duplicate, partial overlap, unmap and re-register: no new CPU write. */
    mirror[12 * PAGE] = 0xef;
    hos_gpu_track(12 * PAGE, 6 * PAGE, 1);
    hos_gpu_track(12 * PAGE, 6 * PAGE, 0);
    hos_gpu_track(12 * PAGE + 64, 2 * PAGE, 1);
    hos_gpu_track(4 * PAGE, PAGE, 0);
    hos_gpu_track(4 * PAGE, PAGE, 1);
    assert(!sync_mirror(0, end) && mirror[12 * PAGE] == 0xef && mirror[4 * PAGE] == 0xa5);
    /* Later real writes are still seen, also across the guard boundary. */
    guest_mem[11 * PAGE] = 0xa1;
    A64_MARK(11 * PAGE - 1, 2);
    assert(sync_mirror(0, end) == 2 && mirror[11 * PAGE] == 0xa1);
    /* Registration is not a new guest write to rollback. A genuine pending write
       on a different page must not be erased when its pool is registered. */
    assert(!hos_rewind_marks[12] && hos_rewind_marks[10] && hos_rewind_marks[11]);
    a64_dirty[24] = 1;
    hos_gpu_track(24 * PAGE, PAGE, 1);
    assert(sync_mirror(0, end) == 1 && hos_rewind_marks[24]);
    /* One pool overlaps old GPU-owned pages AND adds an untouched page. Only the
       new page is uploaded. An earlier GPU-ordering mark must remain older. */
    guest_mem[18 * PAGE] = 0xd8;
    hos_gpu_track(12 * PAGE, 7 * PAGE, 1);
    assert(sync_mirror(0, end) == 1 && mirror[12 * PAGE] == 0xef && mirror[18 * PAGE] == 0xd8);
    a64_dirty[25] = HOS_MARK_OLDER;
    hos_gpu_track(25 * PAGE, PAGE, 1);
    const uint64_t older_range[][2] = {{25 * PAGE, 26 * PAGE}};
    uint32_t *ordered = NULL;
    assert(collect_in(older_range, 1, &ordered) == 1 && ordered[0] == (25u | (1u << 31)));
    free(ordered);
    puts("PASS first map / resident mirror / remap / rollback bookkeeping");
    return 0;
}
