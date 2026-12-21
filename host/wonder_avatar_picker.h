/* The host-controlled image-browser state used by the controller dialog.
   There are no path inputs: UI passes only indices into the current snapshot. */
#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum {
    WONDER_PICTURE_STATE, /* 1 default, 2 custom */
    WONDER_PICTURE_OPEN,  /* out: WonderPictureList, starts in Pictures */
    WONDER_PICTURE_RESET,
    WONDER_PICTURE_CURRENT,   /* out: WONDER_PICTURE_RGBA_BYTES bytes (1 picture, 0 default) */
    WONDER_PICTURE_ENTER,     /* in/out: WonderPictureOpen, 1 folder (read LIST), 2 preview */
    WONDER_PICTURE_UP,        /* out: WonderPictureList, parent or Locations at root */
    WONDER_PICTURE_LOCATIONS, /* out: WonderPictureList, Pictures/Downloads/Home/volumes */
    WONDER_PICTURE_SAVE,      /* commit pending preview */
    WONDER_PICTURE_CLOSE,     /* discard pending preview and release browse state */
    WONDER_PICTURE_LIST,      /* out: WonderPictureList, current view */
    WONDER_PICTURE_NEXT,      /* out: WonderPictureList, next page (0 at last) */
    WONDER_PICTURE_PREVIOUS,  /* out: WonderPictureList, previous page (0 at first) */
    WONDER_PICTURE_DISCARD,   /* discard the preview without leaving the browser */
    WONDER_PICTURE_ADJUST     /* in/out: WonderPictureCrop (1 preview, -1 no image/bad size) */
};
enum { WONDER_PICTURE_FILE, WONDER_PICTURE_FOLDER, WONDER_PICTURE_LOCATION };
enum {
    WONDER_PICTURE_LITERAL,
    WONDER_PICTURE_PICTURES,
    WONDER_PICTURE_DOWNLOADS,
    WONDER_PICTURE_HOME,
    WONDER_PICTURE_FILESYSTEM
};
#define WONDER_PICTURE_SIDE 256
#define WONDER_PICTURE_RGBA_BYTES (WONDER_PICTURE_SIDE * WONDER_PICTURE_SIDE * 4)
#define WONDER_PICTURE_PAGE_SIZE 256
#define WONDER_PICTURE_LABEL_BYTES 1024
typedef struct {
    uint32_t kind, special;
    char name[WONDER_PICTURE_LABEL_BYTES];
} WonderPictureItem;
typedef struct {
    uint32_t count, truncated, page, pages;
    char location[WONDER_PICTURE_LABEL_BYTES]; /* empty means Locations */
    WonderPictureItem items[WONDER_PICTURE_PAGE_SIZE];
} WonderPictureList;
typedef struct {
    uint32_t index;
    unsigned char rgba[WONDER_PICTURE_RGBA_BYTES];
} WonderPictureOpen;
#define WONDER_PICTURE_ZOOM_MIN 100
#define WONDER_PICTURE_ZOOM_MAX 400
#define WONDER_PICTURE_PAN_MAX 1000
typedef struct {
    uint32_t zoom;           /* 100% fit-to-cover through 400% */
    int32_t pan_x, pan_y;    /* -1000 to 1000 across available crop travel, zero centered */
    uint32_t drag_x, drag_y; /* out: normalized pan per full preview width/height moved */
    unsigned char rgba[WONDER_PICTURE_RGBA_BYTES];
} WonderPictureCrop;
/* Use one browse session at a time. A negative result leaves the displayed
   browse snapshot intact; failed imports never touch the current portrait. */
int wonder_avatar_picker(int action, void *out, unsigned size);
#ifdef __cplusplus
}
#endif
