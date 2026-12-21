/* Run the actual Windows picker window on a private desktop, driving only its polled pad.
   A deterministic local picker fixture means no inspection of the real Pictures directory. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
#include "wonder_avatar_picker.h"
#include "../gpu/vk/vk_api.h"
static HWND test_window, game_owner;
static HWND test_foreground(void) { return test_window; }
#define GetForegroundWindow test_foreground
#include "../host/wonder_avatar_dialog.c"
#undef GetForegroundWindow

static volatile LONG raw;
static volatile LONG path_depth, discarded, previews, saves, adjustments, zoomed, panned;
static int has_picture;
int hos_vcore_away(void) { return 0; }
void hos_vcore_back(void) {}
int hos_binding(int set, int key, int slot) {
    (void)set; (void)slot;
    return key == HOS_SW_A ? HOS_PAD_WEST : key == HOS_SW_B ? HOS_PAD_NORTH : -1; /* a real custom binding, not fallback A/B */
}
int hos_sdl_pads_player(int p, uint64_t *pad, int32_t stick[4]) {
    if(p) return 0;
    const uint32_t value = (uint32_t)InterlockedCompareExchange(&raw,0,0);
    *pad |= value & ~(1u<<30);
    if (value & (1u<<30)) stick[1] = -32000;
    return 1;
}
static void fill(unsigned char *pixels) {
    for (unsigned i=0;i<WONDER_PICTURE_RGBA_BYTES;i+=4) {
        pixels[i]=44; pixels[i+1]=130; pixels[i+2]=203; pixels[i+3]=255;
    }
}
int wonder_avatar_picker(int op, void *out, unsigned size) {
    if (op==WONDER_PICTURE_STATE) return 1+has_picture;
    if (op==WONDER_PICTURE_RESET) { has_picture=0; return 1; }
    if (op==WONDER_PICTURE_CURRENT && size==WONDER_PICTURE_RGBA_BYTES) { if(has_picture) fill(out); return has_picture; }
    if (op==WONDER_PICTURE_ADJUST && size==sizeof(WonderPictureCrop)) {
        WonderPictureCrop *c=out;
        InterlockedIncrement(&adjustments);
        if(c->zoom>100) InterlockedExchange(&zoomed,1);
        if(c->pan_x || c->pan_y) InterlockedExchange(&panned,1);
        c->drag_x=1500; c->drag_y=1000;
        fill(c->rgba); return 1;
    }
    if (op==WONDER_PICTURE_SAVE) { has_picture=1; InterlockedIncrement(&saves); return 1; }
    if (op==WONDER_PICTURE_DISCARD) { InterlockedIncrement(&discarded); return 1; }
    if (op==WONDER_PICTURE_CLOSE) return 1;
    if (op==WONDER_PICTURE_ENTER && size==sizeof(WonderPictureOpen)) {
        WonderPictureOpen *image=out;
        LONG depth=InterlockedCompareExchange(&path_depth,0,0);
        if (!depth || (depth==1 && image->index==1)) { InterlockedIncrement(&path_depth); return 1; }
        if (depth==2 && image->index==7) { InterlockedIncrement(&previews); fill(image->rgba); return 2; }
        return -1;
    }
    if (size!=sizeof(WonderPictureList)) return -1;
    if (op==WONDER_PICTURE_OPEN) InterlockedExchange(&path_depth,1);
    if (op==WONDER_PICTURE_LOCATIONS) InterlockedExchange(&path_depth,0);
    if (op==WONDER_PICTURE_UP && InterlockedCompareExchange(&path_depth,0,0)>0) InterlockedDecrement(&path_depth);
    const LONG depth = InterlockedCompareExchange(&path_depth,0,0);
    WonderPictureList *list = out; memset(list,0,size); list->pages=1;
    if (depth) snprintf(list->location,sizeof list->location,
        "C:/Pictures/\xe6\x97\xa5\xe6\x9c\xac\xe8\xaa\x9e/Folder %s",
        depth==2?"with a deliberately long name to exercise clipping in the path panel":"");
    list->count=depth==0?1:depth==1?2:8;
    for (unsigned i=0;i<list->count;i++) {
        list->items[i].kind=depth==2?WONDER_PICTURE_FILE:WONDER_PICTURE_FOLDER;
        snprintf(list->items[i].name,sizeof list->items[i].name,depth==0?"Pictures":depth==1?"Folder %u":"Picture %u.png",i+1);
    }
    return 1;
}
static void tap(unsigned code) { InterlockedExchange(&raw,(LONG)(1u<<code)); Sleep(40); InterlockedExchange(&raw,0); Sleep(55); }
static BOOL CALLBACK find_window(HWND w, LPARAM l) {
    (void)l; DWORD p=0; GetWindowThreadProcessId(w,&p);
    wchar_t name[32]; GetWindowTextW(w,name,32);
    if (p!=GetCurrentProcessId() || !IsWindowVisible(w) || wcscmp(name,L"Wondershot")) return TRUE;
    test_window=w; return FALSE;
}
static int shot(const char *path, int preview) {
    RECT r; GetClientRect(test_window,&r);
    HDC dc=GetDC(test_window), mem=CreateCompatibleDC(dc);
    BITMAPINFO bi={0}; bi.bmiHeader.biSize=sizeof bi.bmiHeader; bi.bmiHeader.biWidth=r.right; bi.bmiHeader.biHeight=-r.bottom;
    bi.bmiHeader.biPlanes=1; bi.bmiHeader.biBitCount=32;
    unsigned char *pixels=NULL;
    HBITMAP bm=CreateDIBSection(dc,&bi,DIB_RGB_COLORS,(void **)&pixels,NULL,0);
    int result=0;
    if (bm && pixels && mem) {
        HGDIOBJ was=SelectObject(mem,bm);
        SendMessageW(test_window,WM_PRINTCLIENT,(WPARAM)mem,PRF_CLIENT);
        const unsigned char *p=pixels+4*(r.right*(r.bottom/3)+r.right/2);
        result=!preview || (p[0]==203 && p[1]==130 && p[2]==44);
        FILE *f=fopen(path,"wb");
        if(f) {
            BITMAPFILEHEADER h={0}; h.bfType=0x4d42; h.bfOffBits=sizeof h+sizeof bi.bmiHeader;
            h.bfSize=h.bfOffBits+(DWORD)r.right*r.bottom*4;
            fwrite(&h,sizeof h,1,f); fwrite(&bi.bmiHeader,sizeof bi.bmiHeader,1,f);
            fwrite(pixels,1,(size_t)r.right*r.bottom*4,f); fclose(f);
        } else result=0;
        SelectObject(mem,was);
    }
    if(bm) DeleteObject(bm);
    if(mem) DeleteDC(mem);
    ReleaseDC(test_window,dc);
    return result;
}
static DWORD WINAPI controls(void *arg) {
    const int mode=*(int *)arg;
    test_window=NULL;
    for(int i=0;i<150 && !test_window;i++) { EnumDesktopWindows(GetThreadDesktop(GetCurrentThreadId()),find_window,0); Sleep(20); }
    if(!test_window) return 2;
    Sleep(110);
    int rc=0;
    if (GetWindow(test_window,GW_OWNER)!=game_owner || IsWindowEnabled(game_owner)) {
        printf("modal owner=%p, expected %p, owner enabled=%d\n",(void *)GetWindow(test_window,GW_OWNER),
               (void *)game_owner,IsWindowEnabled(game_owner));
        rc=8;
    }
    if (wonder_profile_picture_ui(WONDER_PICTURE_RESET,NULL,0)>=0) rc=9;
    if(mode==0) {
        // The A press that opened the dialog was held. Releasing it must not accidentally open a folder.
        if (InterlockedCompareExchange(&path_depth,0,0)!=1 || InterlockedCompareExchange(&previews,0,0)!=0) rc=3;
        InterlockedExchange(&raw,0); Sleep(50);
        tap(30); /* Left stick down, then A enters Folder 2. */
        tap(HOS_PAD_WEST);
        if(InterlockedCompareExchange(&path_depth,0,0)!=2) rc=4;
        shot("picker-controller.bmp",0);
        tap(HOS_PAD_RIGHT); /* scroll six rows without a mouse */
        tap(HOS_PAD_DOWN); tap(HOS_PAD_WEST);
        if(InterlockedCompareExchange(&previews,0,0)!=1 || !shot("picker-preview.bmp",1)) rc=5;
        tap(HOS_PAD_RSHOULDER);
        tap(HOS_PAD_RIGHT);
        if(!InterlockedCompareExchange(&zoomed,0,0) || !InterlockedCompareExchange(&panned,0,0)) rc=19;
        shot("picker-crop.bmp",1);
        SendMessageW(test_window,WM_KEYDOWN,VK_HOME,0);
        RECT r; GetClientRect(test_window,&r);
        const int x=r.right/2,y=r.bottom/3;
        SendMessageW(test_window,WM_LBUTTONDOWN,MK_LBUTTON,MAKELPARAM(x,y));
        SendMessageW(test_window,WM_MOUSEMOVE,MK_LBUTTON,MAKELPARAM(x+14,y+12));
        SendMessageW(test_window,WM_LBUTTONUP,0,MAKELPARAM(x+14,y+12));
        if(InterlockedCompareExchange(&adjustments,0,0)<5) rc=20;
        tap(HOS_PAD_NORTH); /* B discards preview, then A reopens, A applies. */
        if(InterlockedCompareExchange(&discarded,0,0)!=1 || InterlockedCompareExchange(&saves,0,0)) rc=6;
        tap(HOS_PAD_WEST); tap(HOS_PAD_WEST);
    } else if(mode==1) {
        tap(HOS_PAD_NORTH); tap(HOS_PAD_NORTH); /* from Pictures up to Locations, Back exits */
    } else {
        if(!shot("picker-saved.bmp",1)) rc=7;
        int before=(int)InterlockedCompareExchange(&adjustments,0,0);
        tap(HOS_PAD_RTRIGGER); tap(HOS_PAD_RIGHT);
        if(InterlockedCompareExchange(&adjustments,0,0)!=before) rc=18;
        tap(HOS_PAD_WEST);
    }
    if(IsWindow(test_window)) PostMessageW(test_window,WM_CLOSE,0,0); /* time out a failed scenario without hanging */
    return rc;
}
static DWORD WINAPI owner_window(void *unused) {
    (void)unused;
    PeekMessageW(&(MSG){0},NULL,0,0,PM_NOREMOVE);
    WNDCLASSW wc={0}; wc.lpfnWndProc=DefWindowProcW; wc.hInstance=GetModuleHandleW(NULL); wc.lpszClassName=L"Wonder";
    RegisterClassW(&wc);
    game_owner=CreateWindowExW(0,L"Wonder",L"Private gameplay fixture",WS_VISIBLE|WS_OVERLAPPEDWINDOW,
                                20,20,800,600,NULL,NULL,GetModuleHandleW(NULL),NULL);
    MSG msg;
    while (GetMessageW(&msg,NULL,0,0)>0) { TranslateMessage(&msg); DispatchMessageW(&msg); }
    return 0;
}
static int child(void) {
    DWORD tid=0;
    HANDLE owner=CreateThread(NULL,0,owner_window,NULL,0,&tid);
    if(!owner) return 23;
    for(int i=0;i<150 && !game_owner;i++) Sleep(20);
    if(!game_owner) return 24;
    for(int i=0;i<3;i++) {
        if(i==0) InterlockedExchange(&raw,1u<<HOS_PAD_WEST);
        HANDLE t=CreateThread(NULL,0,controls,&i,0,NULL);
        if(!t) return 22;
        int r=wonder_profile_picture_ui(i==2?WONDER_PICTURE_CURRENT:WONDER_PICTURE_OPEN,NULL,0);
        DWORD code=1;
        WaitForSingleObject(t,10000); GetExitCodeThread(t,&code); CloseHandle(t);
        printf("picture dialog %d: result=%d, pad scenario=%lu\n",i,r,(unsigned long)code);
        if(r!=(i!=1) || code || !IsWindowEnabled(game_owner)) return 10+i;
    }
    PostThreadMessageW(tid,WM_QUIT,0,0);
    WaitForSingleObject(owner,1000); CloseHandle(owner);
    return (has_picture && saves==1 && wonder_profile_picture_ui(WONDER_PICTURE_RESET,NULL,0)==1
            && !has_picture) ? 0 : 15;
}
int wmain(int argc,wchar_t **argv) {
    if(argc==2 && !wcscmp(argv[1],L"child")) return child();
    wchar_t name[128], path[160], self[MAX_PATH], cmd[MAX_PATH+30];
    swprintf(name,128,L"WondershotPickerTest%lu",GetCurrentProcessId());
    swprintf(path,160,L"winsta0\\%ls",name);
    HDESK hd=CreateDesktopW(name,NULL,NULL,0,GENERIC_ALL,NULL);
    if(!hd) return 21;
    GetModuleFileNameW(NULL,self,MAX_PATH); swprintf(cmd,MAX_PATH+30,L"\"%ls\" child",self);
    STARTUPINFOW si={0}; PROCESS_INFORMATION pi={0};
    si.cb=sizeof si; si.lpDesktop=path; si.dwFlags=STARTF_USESTDHANDLES;
    si.hStdOutput=GetStdHandle(STD_OUTPUT_HANDLE); si.hStdError=GetStdHandle(STD_ERROR_HANDLE); si.hStdInput=GetStdHandle(STD_INPUT_HANDLE);
    if(!CreateProcessW(self,cmd,NULL,NULL,TRUE,CREATE_NO_WINDOW,NULL,NULL,&si,&pi)) { CloseDesktop(hd); return 22; }
    DWORD r=45;
    if(WaitForSingleObject(pi.hProcess,46000)==WAIT_TIMEOUT) TerminateProcess(pi.hProcess,r);
    else GetExitCodeProcess(pi.hProcess,&r);
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread); CloseDesktop(hd);
    return (int)r;
}
