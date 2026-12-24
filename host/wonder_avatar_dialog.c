/* One local, controller-first picture browser for both Wondershot menus. Only the
   backend sees the file path; the modal has navigation labels and the square preview. */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#endif
#include "wonder_avatar.h"
#include "wonder_avatar_dialog.h"
#include "wonder_avatar_picker.h"
#include "wonder_modal_pad.h"
#include <stdlib.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

#define SHOWN 6
enum { NAV_LOC = -1, NAV_PARENT = -2, NAV_PREV = -3, NAV_NEXT = -4 };
typedef struct {
    WonderPictureLabels label;
    WonderPictureList list;
    WonderPictureOpen image;
    WonderPictureCrop crop;
    int selected, first, row_count, rows[260];
    int preview, existing, failed, result, finished;
    WonderModalPad pad;
} Browser;

static const WonderPictureLabels fallback = {
    "Choose profile picture", "Preview picture", "Locations", "Parent folder", "No pictures in this folder.",
    "More files in this folder.", "Open", "Use picture", "Back", "Close", "Only visible on this PC.",
    "Could not change the profile picture.", "Pictures", "Downloads", "Home", "File system", "Previous", "Next",
    "Adjust crop", "Move: D-pad, stick, arrows or drag", "Zoom: L/R, +/− or mouse wheel", "Reset crop", "Reset: X or Home"
};
static int browser_list(Browser *b, int op) {
    int r = wonder_avatar_picker(op, &b->list, sizeof b->list);
    if (r <= 0) {
        if (r < 0) b->failed = 1;
        return 0;
    }
    b->row_count = b->first = 0;
    if (b->list.location[0]) b->rows[b->row_count++] = NAV_LOC;
    if (b->list.location[0]) b->rows[b->row_count++] = NAV_PARENT;
    if (b->list.page) b->rows[b->row_count++] = NAV_PREV;
    if (b->list.page + 1 < b->list.pages) b->rows[b->row_count++] = NAV_NEXT;
    const int first_item = b->row_count;
    for (unsigned i = 0; i < b->list.count && i < WONDER_PICTURE_PAGE_SIZE; ++i)
        b->rows[b->row_count++] = (int)i;
    b->selected = first_item < b->row_count ? first_item : 0;
    if (b->selected >= SHOWN) b->first = b->selected - SHOWN + 1;
    b->failed = 0;
    return 1;
}
static int browser_start(Browser *b, int op, const WonderPictureLabels *labels) {
    b->label = labels ? *labels : fallback;
    b->existing = b->preview = op == WONDER_PICTURE_CURRENT;
    if (b->existing) return wonder_avatar_picker(op, b->image.rgba, sizeof b->image.rgba);
    return browser_list(b, WONDER_PICTURE_OPEN) ? 1 : -1;
}
static const char *browser_row(const Browser *b, int row) {
    const int i = b->rows[row];
    if (i == NAV_LOC) return b->label.locations;
    if (i == NAV_PARENT) return b->label.parent;
    if (i == NAV_PREV) return b->label.previous;
    if (i == NAV_NEXT) return b->label.next;
    const WonderPictureItem *item = &b->list.items[i];
    if (item->special == WONDER_PICTURE_PICTURES) return b->label.pictures;
    if (item->special == WONDER_PICTURE_DOWNLOADS) return b->label.downloads;
    if (item->special == WONDER_PICTURE_HOME) return b->label.home;
    if (item->special == WONDER_PICTURE_FILESYSTEM) return b->label.filesystem;
    return item->name;
}
static const char *browser_caption(const Browser *b) {
    return b->failed ? b->label.error : b->preview ? b->label.privacy
        : b->list.truncated ? b->label.more : !b->list.count ? b->label.empty : b->label.privacy;
}
static void browser_move(Browser *b, int delta) {
    if (!b->row_count) return;
    int to = b->selected + delta;
    b->selected = to < 0 ? 0 : to >= b->row_count ? b->row_count - 1 : to;
    if (b->selected < b->first) b->first = b->selected;
    if (b->selected >= b->first + SHOWN) b->first = b->selected - SHOWN + 1;
}
static int crop_bound(int value, int lo, int hi) { return value<lo ? lo : value>hi ? hi : value; }
static void browser_crop(Browser *b, int zoom, int pan_x, int pan_y) {
    if (!b->preview || b->existing) return;
    zoom=crop_bound(zoom,100,400); pan_x=crop_bound(pan_x,-1000,1000); pan_y=crop_bound(pan_y,-1000,1000);
    const uint32_t old_zoom=b->crop.zoom;
    const int old_x=b->crop.pan_x, old_y=b->crop.pan_y;
    if ((uint32_t)zoom==old_zoom && pan_x==old_x && pan_y==old_y) return;
    b->crop.zoom=(uint32_t)zoom; b->crop.pan_x=pan_x; b->crop.pan_y=pan_y;
    if (wonder_avatar_picker(WONDER_PICTURE_ADJUST,&b->crop,sizeof b->crop)>0) {
        memcpy(b->image.rgba,b->crop.rgba,sizeof b->image.rgba);
        b->failed=0;
    } else {
        b->crop.zoom=old_zoom; b->crop.pan_x=old_x; b->crop.pan_y=old_y;
        b->failed=1;
    }
}
static int crop_step(unsigned gain) {
    // About 4% of the visible image per tap, wherever the crop is zoomed or panned.
    return gain ? crop_bound((int)(gain/25),1,1000) : 0;
}
static void browser_exit(Browser *b, int result) { b->finished = 1; b->result = result; }
static void browser_input(Browser *b, int input) {
    if (b->finished) return;
    if (input == WMP_BACK) {
        if (b->existing) browser_exit(b,1);
        else if (b->preview) { wonder_avatar_picker(WONDER_PICTURE_DISCARD,NULL,0); b->preview = 0; b->failed = 0; }
        else if (b->list.location[0]) browser_list(b, WONDER_PICTURE_UP);
        else browser_exit(b,0);
        return;
    }
    if (b->preview) {
        if (input==WMP_OK || input==WMP_START) {
            if (b->existing || wonder_avatar_picker(WONDER_PICTURE_SAVE,NULL,0)>0) browser_exit(b,1);
            else b->failed=1;
        } else if (!b->existing) {
            const int z=(int)b->crop.zoom, x=b->crop.pan_x, y=b->crop.pan_y;
            const int dx=crop_step(b->crop.drag_x), dy=crop_step(b->crop.drag_y);
            if (input==WMP_RESET) browser_crop(b,100,0,0);
            else if (input==WMP_ZOOM_OUT || input==WMP_ZOOM_IN) browser_crop(b,z+(input==WMP_ZOOM_IN?10:-10),x,y);
            else if (input==WMP_LEFT || input==WMP_RIGHT) browser_crop(b,z,x+(input==WMP_RIGHT?dx:-dx),y);
            else if (input==WMP_UP || input==WMP_DOWN) browser_crop(b,z,x,y+(input==WMP_DOWN?dy:-dy));
        }
        return;
    }
    if (input == WMP_UP) browser_move(b, -1);
    if (input == WMP_DOWN) browser_move(b, 1);
    if (input == WMP_LEFT) browser_move(b, -SHOWN);
    if (input == WMP_RIGHT) browser_move(b, SHOWN);
    if ((input != WMP_OK && input != WMP_START) || !b->row_count) return;
    const int entry = b->rows[b->selected];
    if (entry < 0) {
        browser_list(b, entry == NAV_LOC ? WONDER_PICTURE_LOCATIONS : entry == NAV_PARENT ? WONDER_PICTURE_UP :
                        entry == NAV_PREV ? WONDER_PICTURE_PREVIOUS : WONDER_PICTURE_NEXT);
        return;
    }
    b->image.index = (unsigned)entry;
    int r = wonder_avatar_picker(WONDER_PICTURE_ENTER, &b->image, sizeof b->image);
    if (r == 1) browser_list(b, WONDER_PICTURE_LIST);
    else if (r == 2) {
        b->failed=0; b->preview=1;
        b->crop.zoom=0; b->crop.pan_x=b->crop.pan_y=0;
        browser_crop(b,100,0,0);
    }
    else b->failed = 1;
}
static void browser_buttons(Browser *b, unsigned flags) {
    /* Never interpret A+B as accepting a destructive choice. */
    if ((flags >> WMP_BACK) & 1u) browser_input(b, WMP_BACK);
    else for (int d = 0; d <= WMP_RESET; ++d)
        if ((flags >> d) & 1u) {
            browser_input(b, d);
            if (d == WMP_OK || d == WMP_START) break;   /* multiple confirm aliases still advance exactly one step */
        }
}

#ifdef _WIN32
#include "wonder_modal_win.h"
typedef struct {
    Browser *b;
    HWND owner;
    HFONT regular, bold, title;
    int w, h, hover, dragging, mouse_x, mouse_y, pan_x, pan_y;
    UINT dpi;
    unsigned char bgra[sizeof ((WonderPictureOpen *)0)->rgba];
} Window;
static RECT box(Window *s, int x, int y, int w, int h) {
    return (RECT){MulDiv(x,s->dpi,96), MulDiv(y,s->dpi,96), MulDiv(x+w,s->dpi,96), MulDiv(y+h,s->dpi,96)};
}
static void label(HDC dc, HFONT font, RECT r, const char *utf8, COLORREF color, UINT flags) {
    WCHAR w[1280];
    if (!MultiByteToWideChar(CP_UTF8, 0, utf8, -1, w, sizeof w / sizeof *w)) return;
    const HGDIOBJ old = SelectObject(dc, font);
    SetTextColor(dc, color); SetBkMode(dc, TRANSPARENT);
    DrawTextW(dc, w, -1, &r, DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX | flags);
    SelectObject(dc, old);
}
static RECT preview_box(Window *s) {
    return s->b->existing ? box(s,172,51,276,276) : box(s,180,42,260,260);
}
static int row_at(Window *s, POINT p) {
    const int y = MulDiv(p.y,96,s->dpi);
    if (!s->b->preview && p.x >= box(s,22,0,0,0).left && p.x < box(s,594,0,0,0).left && y >= 112 && y < 352)
        return s->b->first + (y-112)/40;
    return -1;
}
static void paint(Window *s, HDC dc) {
    Browser *b = s->b;
    const int radius = MulDiv(26,s->dpi,96);
    const RECT bounds = {0,0,s->w,s->h};
    wonder_modal_card(dc,bounds,KB_PANEL,radius);
    label(dc,s->title,box(s,22,9,576,34), b->preview ? (b->existing ? b->label.preview : b->label.adjust) : b->label.choose, RGB(255,255,255), DT_CENTER | DT_END_ELLIPSIS);
    if (b->preview) {
        for (unsigned i=0;i<sizeof s->bgra;i+=4) {
            s->bgra[i]=b->image.rgba[i+2]; s->bgra[i+1]=b->image.rgba[i+1];
            s->bgra[i+2]=b->image.rgba[i]; s->bgra[i+3]=255;
        }
        BITMAPINFO bi = {0};
        bi.bmiHeader.biSize=sizeof bi.bmiHeader;
        bi.bmiHeader.biWidth=WONDER_AVATAR_SIDE; bi.bmiHeader.biHeight=-WONDER_AVATAR_SIDE;
        bi.bmiHeader.biPlanes=1; bi.bmiHeader.biBitCount=32; bi.bmiHeader.biCompression=BI_RGB;
        RECT q=preview_box(s), margin=box(s,0,0,5,5);
        RECT frame=q; InflateRect(&frame,margin.right,margin.bottom);
        wonder_modal_card(dc,frame,KB_FIELD,MulDiv(18,s->dpi,96));
        SetStretchBltMode(dc, HALFTONE);
        StretchDIBits(dc,q.left,q.top,q.right-q.left,q.bottom-q.top,0,0,WONDER_AVATAR_SIDE,WONDER_AVATAR_SIDE,
                      s->bgra,&bi,DIB_RGB_COLORS,SRCCOPY);
        if (!b->existing) {
            char amount[20]; snprintf(amount,sizeof amount,"%u%%",b->crop.zoom);
            label(dc,s->bold,box(s,453,41,92,29),amount,RGB(255,212,38),DT_LEFT);
            label(dc,s->regular,box(s,22,311,576,21),b->label.move,RGB(245,241,222),DT_CENTER|DT_END_ELLIPSIS);
            label(dc,s->regular,box(s,22,332,576,21),b->label.zoom,RGB(245,241,222),DT_CENTER|DT_END_ELLIPSIS);
            wonder_modal_card(dc,box(s,453,233,145,36),KB_FIELD,radius);
            label(dc,s->regular,box(s,460,233,131,36),b->label.reset,KB_INK,DT_CENTER|DT_END_ELLIPSIS);
            label(dc,s->regular,box(s,448,271,154,23),b->label.reset_hint,RGB(245,241,222),DT_CENTER|DT_END_ELLIPSIS);
        }
    } else {
        wonder_modal_card(dc,box(s,22,53,576,41),KB_FIELD,radius);
        label(dc,s->regular,box(s,39,53,542,41),!b->list.location[0] ? b->label.locations : b->list.location,KB_INK,DT_END_ELLIPSIS | DT_LEFT);
        for (int i=b->first; i<b->row_count && i<b->first+SHOWN; ++i) {
            int y = 112+(i-b->first)*40;
            wonder_modal_card(dc,box(s,22,y,572,36), i == b->selected ? KB_YELLOW : i == s->hover ? RGB(248,233,185) : KB_FIELD,radius);
            const int entry = b->rows[i];
            const char *icon = entry < 0 ? "\xe2\x86\x90" : b->list.items[entry].kind ? "\xe2\x96\xb8" : "\xc2\xb7";
            label(dc,s->bold,box(s,35,y,22,36),icon,KB_INK,DT_CENTER);
            label(dc,s->regular,box(s,62,y,514,36),browser_row(b,i),KB_INK,DT_LEFT | DT_END_ELLIPSIS);
        }
        if (b->row_count > SHOWN) {
            const int y=112+b->first*210/b->row_count, bar=210*SHOWN/b->row_count;
            wonder_modal_card(dc,box(s,599,112,6,236),KB_EDGE,6);
            wonder_modal_card(dc,box(s,599,y,6,bar>22?bar:22),KB_YELLOW,6);
        }
    }
    label(dc,s->regular,box(s,22,352,576,34),browser_caption(b), b->failed ? RGB(255,210,183) : RGB(245,241,222), DT_CENTER | DT_END_ELLIPSIS);
    const RECT accept = box(s,119,395,179,41), back = box(s,322,395,179,41);
    wonder_modal_card(dc,accept,b->preview || b->row_count ? KB_YELLOW : KB_GREY,radius);
    wonder_modal_card(dc,back,KB_FIELD,radius);
    label(dc,s->bold,accept,b->existing ? b->label.close : b->preview ? b->label.use : b->label.open,KB_INK,DT_CENTER | DT_END_ELLIPSIS);
    label(dc,s->bold,back,b->label.back,KB_INK,DT_CENTER | DT_END_ELLIPSIS);
}
static INT_PTR CALLBACK browser_proc(HWND w, UINT message, WPARAM wp, LPARAM lp) {
    Window *s=(Window *)GetWindowLongPtrW(w,DWLP_USER);
    if (message == WM_INITDIALOG) {
        s=(Window *)lp;
        SetWindowLongPtrW(w,DWLP_USER,(LONG_PTR)s);
        SetWindowTextW(w,L"Wondershot");
        s->dpi = wonder_modal_dpi(s->owner ? s->owner : w);
        RECT monitor;
        HMONITOR m=MonitorFromWindow(s->owner?s->owner:w,MONITOR_DEFAULTTONEAREST);
        MONITORINFO info={0}; info.cbSize=sizeof info;
        SystemParametersInfoW(SPI_GETWORKAREA,0,&monitor,0);
        if (GetMonitorInfoW(m,&info)) monitor=info.rcWork;
        const int width=monitor.right-monitor.left, height=monitor.bottom-monitor.top;
        if ((int)s->dpi>width*96/640) s->dpi=width*96/640;
        if ((int)s->dpi>height*96/470) s->dpi=height*96/470;
        if (!s->dpi) s->dpi=96;
        s->w=MulDiv(620,s->dpi,96); s->h=MulDiv(454,s->dpi,96);
        SetWindowPos(w,HWND_TOP,monitor.left+(width-s->w)/2,monitor.top+(height-s->h)/2,s->w,s->h,0);
        int corner=MulDiv(28,s->dpi,96);
        HRGN rr=CreateRoundRectRgn(0,0,s->w+1,s->h+1,corner,corner);
        if (rr && !SetWindowRgn(w,rr,TRUE)) DeleteObject(rr);
        s->regular=CreateFontW(-MulDiv(13,s->dpi,72),0,0,0,FW_SEMIBOLD,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
        s->bold=CreateFontW(-MulDiv(13,s->dpi,72),0,0,0,FW_BOLD,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
        s->title=CreateFontW(-MulDiv(18,s->dpi,72),0,0,0,FW_BOLD,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
        SetTimer(w,7,16,NULL);
        SetFocus(w);
        return FALSE;
    }
    if (!s) return FALSE;
    Browser *b=s->b;
    switch(message) {
    case WM_ERASEBKGND: return TRUE;
    case WM_PAINT: {
        PAINTSTRUCT p; HDC dc=BeginPaint(w,&p), mem=CreateCompatibleDC(dc);
        HBITMAP bmp=mem ? CreateCompatibleBitmap(dc,s->w,s->h) : NULL;
        if (bmp) {
            HGDIOBJ old=SelectObject(mem,bmp);
            paint(s,mem); BitBlt(dc,0,0,s->w,s->h,mem,0,0,SRCCOPY);
            SelectObject(mem,old); DeleteObject(bmp);
        } else paint(s,dc);
        if (mem) DeleteDC(mem);
        EndPaint(w,&p); return TRUE;
    }
    case WM_PRINTCLIENT: paint(s,(HDC)wp); return TRUE;
    case WM_TIMER: {
        if (GetForegroundWindow()!=w) return TRUE;
        unsigned flags=wonder_modal_input(&b->pad,GetTickCount64());
        if (!flags) return TRUE;
        browser_buttons(b,flags); break;
    }
    case WM_LBUTTONDOWN: {
        const POINT pt={GET_X_LPARAM(lp),GET_Y_LPARAM(lp)};
        RECT q=preview_box(s);
        if (b->preview && !b->existing && PtInRect(&q,pt)) {
            s->dragging=1; s->mouse_x=pt.x; s->mouse_y=pt.y;
            s->pan_x=b->crop.pan_x; s->pan_y=b->crop.pan_y;
            SetCapture(w);
        }
        return TRUE;
    }
    case WM_CAPTURECHANGED: s->dragging=0; return TRUE;
    case WM_MOUSEMOVE: {
        if (s->dragging && b->preview && !b->existing) {
            RECT q=preview_box(s);
            int x=s->pan_x-MulDiv(GET_X_LPARAM(lp)-s->mouse_x,(int)b->crop.drag_x,q.right-q.left);
            int y=s->pan_y-MulDiv(GET_Y_LPARAM(lp)-s->mouse_y,(int)b->crop.drag_y,q.bottom-q.top);
            browser_crop(b,(int)b->crop.zoom,x,y);
            InvalidateRect(w,NULL,FALSE);
            return TRUE;
        }
        int i=row_at(s,(POINT){GET_X_LPARAM(lp),GET_Y_LPARAM(lp)});
        if (i != s->hover) { s->hover=i; InvalidateRect(w,NULL,FALSE); }
        return TRUE;
    }
    case WM_LBUTTONUP: {
        POINT p={GET_X_LPARAM(lp),GET_Y_LPARAM(lp)};
        RECT ok=box(s,119,395,179,41), back=box(s,322,395,179,41);
        RECT reset=box(s,453,233,145,36);
        if (s->dragging) { ReleaseCapture(); return TRUE; }
        if (b->preview && !b->existing && PtInRect(&reset,p)) { browser_input(b,WMP_RESET); break; }
        int i=row_at(s,p);
        if (i>=0 && i<b->row_count) { b->selected=i; browser_input(b,WMP_OK); }
        else if (PtInRect(&ok,p)) browser_input(b,WMP_OK);
        else if (PtInRect(&back,p)) browser_input(b,WMP_BACK);
        break;
    }
    case WM_RBUTTONUP: browser_input(b,WMP_BACK); break;
    case WM_MOUSEWHEEL:
        if (b->preview) {
            if (!b->existing && !s->dragging) browser_input(b,GET_WHEEL_DELTA_WPARAM(wp)<0?WMP_ZOOM_OUT:WMP_ZOOM_IN);
        } else browser_move(b,GET_WHEEL_DELTA_WPARAM(wp)<0?3:-3);
        break;
    case WM_KEYDOWN:
        if (wp==VK_RETURN || wp==VK_SPACE) { if (!(lp & (1L<<30))) browser_input(b,WMP_OK); }
        else if (wp==VK_ESCAPE || wp==VK_BACK) { if (!(lp & (1L<<30))) browser_input(b,WMP_BACK); }
        else if (wp==VK_UP || wp==VK_DOWN || wp==VK_LEFT || wp==VK_RIGHT)
            browser_input(b,wp==VK_UP?WMP_UP:wp==VK_DOWN?WMP_DOWN:wp==VK_LEFT?WMP_LEFT:WMP_RIGHT);
        else if (wp==VK_PRIOR || wp==VK_NEXT) { if (!b->preview) browser_move(b,wp==VK_PRIOR?-SHOWN:SHOWN); }
        else if (wp==VK_HOME || wp==VK_END) {
            if (!b->preview) browser_move(b,wp==VK_HOME?-b->row_count:b->row_count);
            else if (wp==VK_HOME) browser_input(b,WMP_RESET);
        }
        else if (wp==VK_OEM_PLUS || wp==VK_ADD || wp==VK_OEM_MINUS || wp==VK_SUBTRACT)
            browser_input(b,wp==VK_OEM_PLUS || wp==VK_ADD ? WMP_ZOOM_IN : WMP_ZOOM_OUT);
        else return FALSE;
        break;
    case WM_COMMAND:
        if (LOWORD(wp)==IDOK) browser_input(b,WMP_OK);
        else if (LOWORD(wp)==IDCANCEL) browser_input(b,WMP_BACK);
        break;
    case WM_CLOSE: browser_exit(b,0); break;
    case WM_DESTROY: KillTimer(w,7); return FALSE;
    default: return FALSE;
    }
    if (b->finished) EndDialog(w,b->result);
    else InvalidateRect(w,NULL,FALSE);
    return TRUE;
}
static DWORD WINAPI picker_win(void *arg) {
    Window *s=arg;
    _Alignas(DWORD) unsigned char buf[256]={0};
    DLGTEMPLATE *d=(DLGTEMPLATE *)buf;
    d->style=WS_POPUP|DS_MODALFRAME;
    d->cx=260; d->cy=150;
    s->hover=-1;
    if (DialogBoxIndirectParamW(GetModuleHandleW(NULL),d,s->owner,browser_proc,(LPARAM)s)<0) s->b->result=-1;
    if (s->regular) DeleteObject(s->regular);
    if (s->bold) DeleteObject(s->bold);
    if (s->title) DeleteObject(s->title);
    return 0;
}
static int modal_run(Browser *b) {
    Window *s=calloc(1,sizeof *s);
    if (!s) return -1;
    s->b=b;
    s->owner=wonder_modal_game_owner();
    if (!s->owner) EnumWindows(wonder_modal_find_owner,(LPARAM)&s->owner);
    HANDLE t=CreateThread(NULL,0,picker_win,s,0,NULL);
    int r=-1;
    if (t) {
        WaitForSingleObject(t,INFINITE); CloseHandle(t);
        r=b->result;
        for (int i=0;i<25 && wonder_modal_raw();i++) Sleep(10);
    }
    free(s);
    return r;
}
#else
/* Linux renders the same controller-first browser in a separate optional GTK process. */
#include "wonder_avatar_dialog_gtk.inc"
#include "wonder_text_dialog_gtk.inc"
#endif

extern int hos_vcore_away(void);
extern void hos_vcore_back(void);
int wonder_profile_picture_ui(int op, void *out, unsigned size) {
    if (op == WONDER_PICTURE_STATE) return wonder_avatar_picker(op,NULL,0);
    if (op != WONDER_PICTURE_OPEN && op != WONDER_PICTURE_CURRENT && op != WONDER_PICTURE_RESET) return -1;
    static atomic_flag modal_busy = ATOMIC_FLAG_INIT;
    if (atomic_flag_test_and_set_explicit(&modal_busy,memory_order_acquire)) return -1;
    if (op == WONDER_PICTURE_RESET) {
        const int result=wonder_avatar_picker(op,NULL,0);
        atomic_flag_clear_explicit(&modal_busy,memory_order_release);
        return result;
    }
    const WonderPictureLabels *labels = out && size == sizeof(WonderPictureLabels) ? out : &fallback;
    int away=hos_vcore_away(), result=-1;
#ifdef _WIN32
    Browser *b=calloc(1,sizeof *b);
    if (b) {
        result=browser_start(b,op,labels);
        if (result>0) result=modal_run(b);
        wonder_avatar_picker(WONDER_PICTURE_CLOSE,NULL,0);
        free(b);
    }
#else
    result=modal_run_linux(op,labels);
#endif
    if (away) hos_vcore_back();
    atomic_flag_clear_explicit(&modal_busy,memory_order_release);
    return result;
}
