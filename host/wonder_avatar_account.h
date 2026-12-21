/* nn::account asks first for the JPEG length with a null destination, then for the
   bytes. Validate both calls separately (the picture can be changed between them).
   The original zero-byte success is kept for the default silhouette and other UIDs. */
#pragma once
#include "wonder_avatar.h"
static uint32_t wonder_avatar_account(uint64_t out, uint64_t dest, uint64_t capacity, uint64_t uid,
                                      const uint64_t account[2]) {
    const uint32_t bad = 124u | (1u << 9);
    const uint64_t zero = 0;
    if (!out || !hos_guest_range(out, sizeof zero))
        return bad;
    const void *id = uid ? hos_guest_range(uid, 16) : NULL;
    int match = id && !memcmp(id, account, 16);
    hos_guest_copy(out, &zero, sizeof zero);
    if (!id)
        return bad;
    if (!match)
        return 0;
    if (!dest && !capacity) {
        uint64_t len = wonder_avatar_read(NULL, WONDER_AVATAR_LIMIT);
        hos_guest_copy(out, &len, sizeof len);
        return 0;
    }
    if (!dest || !capacity)
        return bad;
    unsigned char *image = malloc(WONDER_AVATAR_LIMIT);
    if (!image)
        return bad;
    uint64_t len = wonder_avatar_read(image, WONDER_AVATAR_LIMIT);
    if (!len) {
        free(image);
        return 0;
    }
    if (len > capacity || !hos_guest_range(dest, len) || (dest < out + sizeof zero && out < dest + len)) {
        free(image);
        return bad;
    }
    hos_guest_copy(dest, image, len);
    hos_guest_copy(out, &len, sizeof len);
    free(image);
    return 0;
}
