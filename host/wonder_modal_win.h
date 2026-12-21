/* The room keyboard's cream and yellow keys on a dark rounded game dialog. */
#pragma once
#include <windows.h>
#define KB_PANEL RGB(40,42,40)
#define KB_EDGE RGB(16,18,16)
#define KB_FIELD RGB(252,248,234)
#define KB_INK RGB(62,52,42)
#define KB_YELLOW RGB(255,212,38)
#define KB_GREY RGB(120,124,120)
static BOOL CALLBACK wonder_modal_find_owner(HWND window, LPARAM parameter) {
    DWORD pid = 0;
    GetWindowThreadProcessId(window, &pid);
    if (pid == GetCurrentProcessId() && IsWindowVisible(window) && !GetWindow(window, GW_OWNER)) {
        *(HWND *)parameter = window;
        return FALSE;
    }
    return TRUE;
}
static inline HWND wonder_modal_game_owner(void) {
    HWND w = NULL;
    while ((w = FindWindowExW(NULL,w,L"Wonder",NULL))) {
        DWORD owner = 0; GetWindowThreadProcessId(w,&owner);
        if (owner==GetCurrentProcessId() && IsWindowVisible(w)) return w;
    }
    return NULL;
}
static inline UINT wonder_modal_dpi(HWND window) {
    typedef UINT (WINAPI *WindowDpi)(HWND);
    WindowDpi f = (WindowDpi)GetProcAddress(GetModuleHandleW(L"user32.dll"), "GetDpiForWindow");
    UINT dpi = f ? f(window) : 96;
    return dpi ? dpi : 96;
}
static inline void wonder_modal_card(HDC dc, RECT r, COLORREF color, int radius) {
    HBRUSH fill = CreateSolidBrush(color);
    HPEN border = CreatePen(PS_SOLID, 2, KB_EDGE);
    HGDIOBJ hb = SelectObject(dc, fill), hp = SelectObject(dc, border);
    RoundRect(dc, r.left, r.top, r.right, r.bottom, radius, radius);
    SelectObject(dc, hb); SelectObject(dc, hp);
    DeleteObject(fill); DeleteObject(border);
}
