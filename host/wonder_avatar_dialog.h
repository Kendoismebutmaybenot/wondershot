/* Borrowed UTF-8 label pointers. The renderer owns them until the synchronous call returns. */
#pragma once
typedef struct {
    const char *choose, *preview, *locations, *parent, *empty, *more, *open, *use, *back, *close, *privacy, *error;
    const char *pictures, *downloads, *home, *filesystem, *previous, *next;
    const char *adjust, *move, *zoom, *reset, *reset_hint;
} WonderPictureLabels;
