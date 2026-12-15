/* PC text entry for the Switch 2 software-keyboard SDK boundary.
   String is {guest buffer, byte capacity}; KeyboardConfig is 0x518 bytes.
   The supported SDK stores max/min length at 940/944, password flag at 948,
   and UTF-8 output flag at 957. Cancellation is Result 0x29f.
   No submitted text, password, or callback payload is written to a log. */
#include "hos.h"
#include <stdint.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>
#endif

static void config_u32(unsigned char *p, unsigned offset, uint32_t value) { memcpy(p+offset,&value,4); }
static uint32_t config_read(const unsigned char *p, unsigned offset) { uint32_t value; memcpy(&value,p+offset,4); return value; }
static void config_default(unsigned char *p, unsigned preset) {
    memset(p,0,0x518);
    config_u32(p,0,preset==2 ? 0 : 2);
    config_u32(p,948,preset==1);
    config_u32(p,952,preset==2 ? 0 : 1);
    p[958]=1;
    memset(p+992,0xff,32);
}
HLE(_ZN2nn5swkbd24InitializeKeyboardConfigEPNS0_14KeyboardConfigE) { if (ARG(0)) config_default(GP(ARG(0)),0); RET(0); }
HLE(_ZN2nn5swkbd10MakePresetEPNS0_14KeyboardConfigENS0_6PresetE) { if (ARG(0)) config_default(GP(ARG(0)),(unsigned)ARG(1)); RET(0); }
static void copy_text(Ctx *c, unsigned offset, unsigned capacity, int utf8) {
    if (ARG(0) && ARG(1)) {
        uint16_t *out=(uint16_t *)((unsigned char *)GP(ARG(0))+offset);
        memset(out,0,capacity*2);
#ifdef _WIN32
        if (utf8) {
            char input[1025]; unsigned count=0;
            while (count<1024 && ((const char *)GP(ARG(1)))[count]) { input[count]=((const char *)GP(ARG(1)))[count]; ++count; }
            input[count]=0;
            int length=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,input,(int)count,(WCHAR *)out,(int)capacity-1);
            if (length<0) out[0]=0;
            SecureZeroMemory(input,sizeof input);
        } else
#else
        (void)utf8;
#endif
        { const uint16_t *in=GP(ARG(1)); for (unsigned i=0;i+1<capacity && in[i];++i) out[i]=in[i]; }
    }
    RET(0);
}
HLE(_ZN2nn5swkbd13SetHeaderTextEPNS0_14KeyboardConfigEPKDs) { copy_text(c,36,65,0); }
HLE(_ZN2nn5swkbd17SetHeaderTextUtf8EPNS0_14KeyboardConfigEPKc) { copy_text(c,36,65,1); }
HLE(_ZN2nn5swkbd10SetSubTextEPNS0_14KeyboardConfigEPKDs) { copy_text(c,166,129,0); }
HLE(_ZN2nn5swkbd14SetSubTextUtf8EPNS0_14KeyboardConfigEPKc) { copy_text(c,166,129,1); }
HLE(_ZN2nn5swkbd12SetGuideTextEPNS0_14KeyboardConfigEPKDs) { copy_text(c,424,257,0); }
HLE(_ZN2nn5swkbd16SetGuideTextUtf8EPNS0_14KeyboardConfigEPKc) { copy_text(c,424,257,1); }
HLE(_ZN2nn5swkbd9SetOkTextEPNS0_14KeyboardConfigEPKDs) { copy_text(c,4,9,0); }
HLE(_ZN2nn5swkbd13SetOkTextUtf8EPNS0_14KeyboardConfigEPKc) { copy_text(c,4,9,1); }
HLE(_ZN2nn5swkbd24SetLeftOptionalSymbolKeyEPNS0_14KeyboardConfigEDs) { if (ARG(0)) { uint16_t value=(uint16_t)ARG(1); memcpy((unsigned char *)GP(ARG(0))+22,&value,2); } RET(0); }
HLE(_ZN2nn5swkbd25SetRightOptionalSymbolKeyEPNS0_14KeyboardConfigEDs) { if (ARG(0)) { uint16_t value=(uint16_t)ARG(1); memcpy((unsigned char *)GP(ARG(0))+24,&value,2); } RET(0); }

#ifdef _WIN32
#include "../gpu/vk/vk_api.h"   /* (HOS_PAD_*, HOS_BIND_PAD, HOS_SW_*: the controller's buttons) */
int hos_sdl_pads_player(int player, uint64_t *buttons, int32_t stick[4]);   /* pad_sdl.c */
int hos_binding(int set, int button, int slot);                             /* nn_hid.c */
enum { TEXT_EDIT=101, TEXT_GUIDE=102, TEXT_TITLE=103, KEY_FIRST=200, KEY_BACKSPACE=199, FOCUS_EDIT=WM_APP+42, PAD_TIMER=7 };
/* (Wondershot) The text window drawn as the game's menus are: a dark grey panel with rounded corners (the grey of the game's
   menu frames), its title in bold white, the text in a cream field, a grid of keys and pill buttons, the one the cursor is on
   yellow as the game's selected row. A controller works it as the game's own keyboard: the D-pad or the left stick moves the
   cursor, the button bound to A presses the key, B deletes (or cancels when the text is empty), Plus accepts. The keyboard
   types into the field as before; Enter accepts and Esc cancels */
#define KB_PANEL RGB(40,42,40)
#define KB_EDGE RGB(16,18,16)
#define KB_FIELD RGB(252,248,234)
#define KB_INK RGB(62,52,42)
#define KB_YELLOW RGB(255,212,38)
#define KB_GREY RGB(120,124,120)
typedef struct {
    HWND owner;
    HFONT font, bold, big;
    HBRUSH panel, field;
    WCHAR title[80], guide[258], text[1002];
    const WCHAR *keys;   /* (the keys of the grid, rows split by '\n') */
    unsigned minimum, maximum;
    int numeric, masked, accepted;
    int hot;             /* (the control the cursor is on: a key's, KEY_BACKSPACE, IDOK or IDCANCEL) */
    uint64_t held;       /* (the controller's buttons held at the last look, and when a direction repeats) */
    int armed, repeat_dir;
    ULONGLONG repeat_at;
} KeyboardDialog;
static volatile LONG keyboard_busy;
static BOOL CALLBACK keyboard_owner(HWND window, LPARAM parameter) {
    DWORD pid=0; GetWindowThreadProcessId(window,&pid);
    if (pid==GetCurrentProcessId() && IsWindowVisible(window) && !GetWindow(window,GW_OWNER)) {
        *(HWND *)parameter=window; return FALSE;
    }
    return TRUE;
}
static int valid_text(KeyboardDialog *state, HWND window) {
    WCHAR text[1002];
    int count=GetDlgItemTextW(window,TEXT_EDIT,text,1002);
    int valid=count>=(int)state->minimum && count<=(int)state->maximum;
    if (state->numeric) for (int i=0;i<count;++i) if (text[i]<L'0' || text[i]>L'9') valid=0;
    SecureZeroMemory(text,sizeof text);
    return valid;
}
static void kb_hot(HWND window, KeyboardDialog *state, int id) {
    if (id==state->hot) return;
    HWND was=GetDlgItem(window,state->hot), now=GetDlgItem(window,id);
    state->hot=id;
    if (was) InvalidateRect(was,NULL,TRUE);
    if (now) InvalidateRect(now,NULL,TRUE);
}
/* (the cursor one step in a direction: the nearest key or button that way, by the centres of their places) */
static void kb_move(HWND window, KeyboardDialog *state, int dx, int dy) {
    HWND from=GetDlgItem(window,state->hot);
    if (!from) { kb_hot(window,state,IDOK); return; }
    RECT a; GetWindowRect(from,&a);
    const int ax=(a.left+a.right)/2, ay=(a.top+a.bottom)/2;
    int best=0; long long best_score=0;
    for (HWND child=GetWindow(window,GW_CHILD);child;child=GetWindow(child,GW_HWNDNEXT)) {
        const int id=GetDlgCtrlID(child);
        if (id==state->hot || !(id>=KEY_FIRST || id==KEY_BACKSPACE || id==IDOK || id==IDCANCEL) || !IsWindowEnabled(child)) continue;
        RECT b; GetWindowRect(child,&b);
        const int bx=(b.left+b.right)/2, by=(b.top+b.bottom)/2;
        const int along=dx ? (bx-ax)*dx : (by-ay)*dy, across=dx ? abs(by-ay) : abs(bx-ax);
        if (along<=4) continue;
        const long long score=(long long)along+3LL*across;
        if (!best || score<best_score) best=id, best_score=score;
    }
    if (best) kb_hot(window,state,best);
}
/* (a key pressed, by the controller or the mouse: its character typed into the field as the keyboard's would be) */
static void kb_press(HWND window, KeyboardDialog *state, int id) {
    HWND edit=GetDlgItem(window,TEXT_EDIT);
    if (id==IDOK || id==IDCANCEL) { SendMessageW(window,WM_COMMAND,MAKEWPARAM(id,BN_CLICKED),0); return; }
    if (!edit) return;
    if (id==KEY_BACKSPACE) { SendMessageW(edit,WM_CHAR,VK_BACK,0); return; }
    WCHAR ch=0; GetWindowTextW(GetDlgItem(window,id),&ch,1);
    WCHAR text[4]; GetWindowTextW(GetDlgItem(window,id),text,4);
    ch=text[0];
    if (ch==0x2423) ch=L' ';   /* (the space key's mark) */
    if (ch) SendMessageW(edit,WM_CHAR,ch,0);
    (void)state;
}
static void kb_pad(HWND window, KeyboardDialog *state) {
    uint64_t raw=0; int32_t stick[4]={0};
    for (int p=0;p<4;p++) hos_sdl_pads_player(p,&raw,stick);
    if (stick[0]<-20000) raw|=1ull<<HOS_PAD_LEFT;
    if (stick[0]>20000) raw|=1ull<<HOS_PAD_RIGHT;
    if (stick[1]>20000) raw|=1ull<<HOS_PAD_UP;
    if (stick[1]<-20000) raw|=1ull<<HOS_PAD_DOWN;
    if (!state->armed) { state->armed=(raw & ~(1ull<<HOS_PAD_GUIDE))==0; state->held=raw; return; }   /* (the press that opened it let go first) */
    const uint64_t press=raw & ~state->held;
    state->held=raw;
    int confirm=hos_binding(HOS_BIND_PAD,HOS_SW_A,0), back=hos_binding(HOS_BIND_PAD,HOS_SW_B,0);
    if (confirm<0 || confirm>=32) confirm=HOS_PAD_EAST;
    if (back<0 || back>=32) back=HOS_PAD_SOUTH;
    static const int dirs[4][3]={{HOS_PAD_LEFT,-1,0},{HOS_PAD_RIGHT,1,0},{HOS_PAD_UP,0,-1},{HOS_PAD_DOWN,0,1}};
    const ULONGLONG now=GetTickCount64();
    int dir=-1;
    for (int d=0;d<4;d++) if (raw>>dirs[d][0] & 1) dir=d;
    if (dir<0) state->repeat_dir=-1;
    else if (press>>dirs[dir][0] & 1) { kb_move(window,state,dirs[dir][1],dirs[dir][2]); state->repeat_dir=dir; state->repeat_at=now+350; }
    else if (dir==state->repeat_dir && now>=state->repeat_at) { kb_move(window,state,dirs[dir][1],dirs[dir][2]); state->repeat_at=now+90; }
    if (press>>confirm & 1) kb_press(window,state,state->hot);
    if (press>>back & 1) {
        if (GetWindowTextLengthW(GetDlgItem(window,TEXT_EDIT))>0) kb_press(window,state,KEY_BACKSPACE);
        else SendMessageW(window,WM_COMMAND,MAKEWPARAM(IDCANCEL,BN_CLICKED),0);
    }
    if (press>>HOS_PAD_START & 1) SendMessageW(window,WM_COMMAND,MAKEWPARAM(IDOK,BN_CLICKED),0);
}
static INT_PTR CALLBACK keyboard_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    KeyboardDialog *state=(KeyboardDialog *)GetWindowLongPtrW(window,DWLP_USER);
    if (message==WM_INITDIALOG) {
        state=(KeyboardDialog *)lparam; SetWindowLongPtrW(window,DWLP_USER,(LONG_PTR)state);
        SetWindowTextW(window,state->title[0] ? state->title : L" ");
        typedef UINT (WINAPI *WindowDpi)(HWND);
        HMODULE user32=GetModuleHandleW(L"user32.dll");
        WindowDpi window_dpi=(WindowDpi)GetProcAddress(user32,"GetDpiForWindow");
        UINT dpi=window_dpi ? window_dpi(state->owner ? state->owner : window) : 96; if (!dpi) dpi=96;
        /* (the grid: its rows and the longest one) */
        int rows=0, longest=0;
        for (const WCHAR *k=state->keys;k && *k;) { int n=0; while (k[n] && k[n]!=L'\n') n++; rows++; if (n>longest) longest=n; k+=n; if (*k) k++; }
        const int margin=MulDiv(18,dpi,96), title_height=state->title[0] ? MulDiv(34,dpi,96) : 0, guide_height=MulDiv(30,dpi,96);
        const int edit_height=MulDiv(40,dpi,96), key=MulDiv(44,dpi,96), gap=MulDiv(6,dpi,96);
        const int button_height=MulDiv(40,dpi,96), button_width=MulDiv(130,dpi,96);
        const int grid_width=longest*key+(longest-1)*gap+key*2+gap;   /* (and the delete key, two wide, on the first row) */
        int width=MulDiv(620,dpi,96); if (grid_width+2*margin>width) width=grid_width+2*margin;
        const int top_edit=margin/2+title_height+guide_height+gap;
        const int top_grid=top_edit+edit_height+margin;
        const int height=top_grid+rows*(key+gap)+margin/2+button_height+margin;
        RECT owner; if (!state->owner || !GetWindowRect(state->owner,&owner)) SystemParametersInfoW(SPI_GETWORKAREA,0,&owner,0);
        SetWindowPos(window,HWND_TOP,owner.left+(owner.right-owner.left-width)/2,owner.top+(owner.bottom-owner.top-height)/2,width,height,0);
        state->font=CreateFontW(-MulDiv(12,dpi,72),0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Segoe UI");
        state->bold=CreateFontW(-MulDiv(15,dpi,72),0,0,0,FW_BOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Segoe UI");
        state->big=CreateFontW(-MulDiv(16,dpi,72),0,0,0,FW_SEMIBOLD,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Segoe UI");
        state->panel=CreateSolidBrush(KB_PANEL); state->field=CreateSolidBrush(KB_FIELD);
        HFONT font=state->font ? state->font : (HFONT)GetStockObject(DEFAULT_GUI_FONT);
        if (state->title[0]) {
            HWND title=CreateWindowW(L"STATIC",state->title,WS_CHILD|WS_VISIBLE|SS_CENTER,margin,margin/2,width-2*margin,title_height,window,(HMENU)TEXT_TITLE,NULL,NULL);
            if (title) SendMessageW(title,WM_SETFONT,(WPARAM)(state->bold ? state->bold : font),TRUE);
        }
        HWND label=CreateWindowW(L"STATIC",state->guide[0] ? state->guide : L"Type the text requested by the game.",WS_CHILD|WS_VISIBLE|SS_CENTER,margin,margin/2+title_height,width-2*margin,guide_height,window,(HMENU)TEXT_GUIDE,NULL,NULL);
        HWND edit=CreateWindowExW(0,L"EDIT",state->text,WS_CHILD|WS_VISIBLE|WS_TABSTOP|ES_AUTOHSCROLL|ES_CENTER|(state->numeric ? ES_NUMBER : 0)|(state->masked ? ES_PASSWORD : 0),margin*3,top_edit+edit_height/6,width-6*margin,edit_height*2/3,window,(HMENU)TEXT_EDIT,NULL,NULL);
        if (label) SendMessageW(label,WM_SETFONT,(WPARAM)font,TRUE);
        if (edit) SendMessageW(edit,WM_SETFONT,(WPARAM)(state->big ? state->big : font),TRUE);
        /* (the keys, a row a line of keys, centred; the delete key at the end of the first row) */
        int id=KEY_FIRST, row=0, first_key=0;
        for (const WCHAR *k=state->keys;k && *k;row++) {
            int n=0; while (k[n] && k[n]!=L'\n') n++;
            const int extra=row==0 ? key*2+gap : 0;
            int x=(width-(n*key+(n-1)*gap+(extra ? gap+extra : 0)))/2;
            const int y=top_grid+row*(key+gap);
            for (int i=0;i<n;i++,id++) {
                WCHAR t[2]={k[i]==L' ' ? (WCHAR)0x2423 : k[i],0};
                HWND b=CreateWindowW(L"BUTTON",t,WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,x,y,key,key,window,(HMENU)(INT_PTR)id,NULL,NULL);
                if (b) SendMessageW(b,WM_SETFONT,(WPARAM)(state->bold ? state->bold : font),TRUE);
                if (!first_key) first_key=id;
                x+=key+gap;
            }
            if (extra) {
                HWND b=CreateWindowW(L"BUTTON",L"\x232B",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,x+gap,y,extra,key,window,(HMENU)KEY_BACKSPACE,NULL,NULL);
                if (b) SendMessageW(b,WM_SETFONT,(WPARAM)(state->bold ? state->bold : font),TRUE);
            }
            k+=n; if (*k) k++;
        }
        const int buttons_y=height-button_height-margin;
        HWND okay=CreateWindowW(L"BUTTON",L"OK",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,width/2-button_width-margin/2,buttons_y,button_width,button_height,window,(HMENU)IDOK,NULL,NULL);
        HWND cancel=CreateWindowW(L"BUTTON",L"Cancel",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,width/2+margin/2,buttons_y,button_width,button_height,window,(HMENU)IDCANCEL,NULL,NULL);
        if (!label || !edit || !okay || !cancel) { EndDialog(window,0); return TRUE; }
        SendMessageW(okay,WM_SETFONT,(WPARAM)(state->bold ? state->bold : font),TRUE);
        SendMessageW(cancel,WM_SETFONT,(WPARAM)(state->bold ? state->bold : font),TRUE);
        { const int corner=MulDiv(28,dpi,96); SetWindowRgn(window,CreateRoundRectRgn(0,0,width+1,height+1,corner,corner),TRUE); }
        SendMessageW(edit,EM_SETLIMITTEXT,state->maximum,0);
        SendMessageW(edit,EM_SETSEL,0,-1);
        EnableWindow(okay,valid_text(state,window));
        state->hot=first_key ? first_key : IDOK;
        SetTimer(window,PAD_TIMER,16,NULL);
        SetFocus(edit); PostMessageW(window,FOCUS_EDIT,0,0); return FALSE;
    }
    if (!state) return FALSE;
    if (message==WM_TIMER && wparam==PAD_TIMER) { kb_pad(window,state); return TRUE; }
    if (message==WM_DESTROY) { KillTimer(window,PAD_TIMER); return FALSE; }
    if (message==WM_ERASEBKGND) {
        HDC dc=(HDC)wparam;
        RECT area; GetClientRect(window,&area); FillRect(dc,&area,state->panel);
        HPEN pen=CreatePen(PS_SOLID,3,KB_EDGE); HGDIOBJ old_pen=SelectObject(dc,pen), old_brush=SelectObject(dc,GetStockObject(NULL_BRUSH));
        RoundRect(dc,1,1,area.right-1,area.bottom-1,28,28);
        HWND edit=GetDlgItem(window,TEXT_EDIT);   /* (the field's pill, around the edit control) */
        if (edit) {
            RECT e; GetWindowRect(edit,&e); MapWindowPoints(NULL,window,(POINT *)&e,2);
            const int pad=(e.bottom-e.top)/4;
            HPEN p2=CreatePen(PS_SOLID,2,KB_EDGE);
            SelectObject(dc,state->field); SelectObject(dc,p2);
            RoundRect(dc,e.left-pad*4,e.top-pad,e.right+pad*4,e.bottom+pad,(e.bottom-e.top)+2*pad,(e.bottom-e.top)+2*pad);
            SelectObject(dc,pen); DeleteObject(p2);
        }
        SelectObject(dc,old_pen); SelectObject(dc,old_brush); DeleteObject(pen);
        return TRUE;
    }
    if (message==WM_CTLCOLORSTATIC) {
        SetTextColor((HDC)wparam,RGB(255,255,255)); SetBkMode((HDC)wparam,TRANSPARENT);
        return (INT_PTR)state->panel;
    }
    if (message==WM_CTLCOLOREDIT) {
        SetTextColor((HDC)wparam,KB_INK); SetBkColor((HDC)wparam,KB_FIELD);
        return (INT_PTR)state->field;
    }
    if (message==WM_DRAWITEM) {   /* (a pill or a key: yellow under the cursor, as the game's selected row; cream otherwise) */
        const DRAWITEMSTRUCT *item=(const DRAWITEMSTRUCT *)lparam;
        HDC dc=item->hDC; RECT r=item->rcItem;
        FillRect(dc,&r,state->panel);
        const int disabled=(item->itemState & ODS_DISABLED)!=0, hot=(int)item->CtlID==state->hot;
        HBRUSH fill=CreateSolidBrush(disabled ? KB_GREY : hot ? KB_YELLOW : KB_FIELD);
        HPEN pen=CreatePen(PS_SOLID,2,KB_EDGE);
        HGDIOBJ ob=SelectObject(dc,fill), op=SelectObject(dc,pen);
        const int round=item->CtlID>=KEY_FIRST || item->CtlID==KEY_BACKSPACE ? (r.bottom-r.top)/2 : r.bottom-r.top;
        RoundRect(dc,r.left+1,r.top+1,r.right-1,r.bottom-1,round,round);
        SelectObject(dc,ob); SelectObject(dc,op); DeleteObject(fill); DeleteObject(pen);
        WCHAR text[32]; GetWindowTextW(item->hwndItem,text,32);
        SetBkMode(dc,TRANSPARENT); SetTextColor(dc,KB_INK);
        HGDIOBJ of=SelectObject(dc,state->bold ? state->bold : state->font);
        DrawTextW(dc,text,-1,&r,DT_CENTER|DT_VCENTER|DT_SINGLELINE);
        SelectObject(dc,of);
        return TRUE;
    }
    if (message==WM_NCHITTEST) {   /* (no title bar: the panel itself moves the window) */
        LRESULT hit=DefWindowProcW(window,message,wparam,lparam);
        if (hit==HTCLIENT) { SetWindowLongPtrW(window,DWLP_MSGRESULT,HTCAPTION); return TRUE; }
        return FALSE;
    }
    if (message==WM_SHOWWINDOW && wparam) { PostMessageW(window,FOCUS_EDIT,0,0); return FALSE; }
    if (message==WM_ACTIVATE && LOWORD(wparam)!=WA_INACTIVE) { PostMessageW(window,FOCUS_EDIT,0,0); return FALSE; }
    if (message==FOCUS_EDIT) {
        HWND edit=GetDlgItem(window,TEXT_EDIT);
        if (edit && IsWindowVisible(window)) { SendMessageW(window,WM_NEXTDLGCTL,(WPARAM)edit,TRUE); SetFocus(edit); }
        return TRUE;
    }
    if (message==WM_COMMAND) {
        const int id=LOWORD(wparam);
        if (id==TEXT_EDIT && HIWORD(wparam)==EN_CHANGE) {
            HWND okay=GetDlgItem(window,IDOK); EnableWindow(okay,valid_text(state,window)); InvalidateRect(okay,NULL,TRUE); return TRUE;
        }
        if (id>=KEY_FIRST || id==KEY_BACKSPACE) {   /* (a key clicked: typed, the cursor there, the field keeps the keyboard) */
            kb_hot(window,state,id); kb_press(window,state,id); PostMessageW(window,FOCUS_EDIT,0,0); return TRUE;
        }
        if (id==IDOK) {
            if (!valid_text(state,window)) return TRUE;
            GetDlgItemTextW(window,TEXT_EDIT,state->text,1002); state->accepted=1; EndDialog(window,1); return TRUE;
        }
        if (id==IDCANCEL) { EndDialog(window,0); return TRUE; }
    }
    if (message==WM_CLOSE) { EndDialog(window,0); return TRUE; }
    return FALSE;
}
static DWORD WINAPI keyboard_thread(void *parameter) {
    KeyboardDialog *state=parameter;
    _Alignas(DWORD) unsigned char template[256]={0};
    DLGTEMPLATE *dialog=(DLGTEMPLATE *)template;
    dialog->style=WS_POPUP;
    dialog->cx=280; dialog->cy=100;
    WORD *next=(WORD *)(dialog+1); *next++=0; *next++=0; *next=0;
    DialogBoxIndirectParamW(GetModuleHandleW(NULL),dialog,state->owner,keyboard_proc,(LPARAM)state);
    if (state->font) { DeleteObject(state->font); state->font=NULL; }
    if (state->bold) { DeleteObject(state->bold); state->bold=NULL; }
    if (state->big) { DeleteObject(state->big); state->big=NULL; }
    if (state->panel) { DeleteObject(state->panel); state->panel=NULL; }
    if (state->field) { DeleteObject(state->field); state->field=NULL; }
    return 0;
}
/* (the grid's keys: digits for a number, hex digits for a colour, else letters, digits and a few marks) */
static const WCHAR KEYS_DIGITS[]=L"12345\n67890";
static const WCHAR KEYS_HEX[]=L"01234567\n89ABCDEF";
static const WCHAR KEYS_TEXT[]=L"1234567890\nQWERTYUIOP\nASDFGHJKL-\nZXCVBNM_. ";
#endif

static void show_keyboard(Ctx *c) {
    const uint64_t out=ARG(0), config=ARG(1);
    if (!out || !config) { RET(0x29f); return; }
    const uint64_t buffer=G64(out), bytes=G64(out+8);
    if (!buffer || bytes<2 || bytes>0x10000) { RET(0x29f); return; }
    memset(GP(buffer),0,(size_t)bytes);
#ifdef _WIN32
    if (InterlockedCompareExchange(&keyboard_busy,1,0)) { RET(0x29f); return; }
    const unsigned char *settings=GP(config);
    KeyboardDialog state={0};
    state.maximum=config_read(settings,940); state.minimum=config_read(settings,944);
    unsigned capacity=settings[957] ? (unsigned)(bytes-1) : (unsigned)(bytes/2-1);
    if (capacity>500) capacity=500;
    if (!state.maximum || state.maximum>capacity) state.maximum=capacity;
    if (state.minimum>state.maximum) { InterlockedExchange(&keyboard_busy,0); RET(0x29f); return; }
    state.numeric=config_read(settings,0)==1;
    state.keys=state.numeric ? KEYS_DIGITS : KEYS_TEXT;
    state.masked=config_read(settings,948)!=0 || state.numeric;
    memcpy(state.title,settings+36,65*2); state.title[65]=0;
    memcpy(state.guide,settings+424,257*2); state.guide[257]=0;
    if (state.numeric) {
        if (state.minimum==state.maximum) swprintf(state.guide,258,L"Enter exactly %u digits (0-9). Letters are not accepted.",state.maximum);
        else swprintf(state.guide,258,L"Use numbers 0-9. Enter %u to %u digits.",state.minimum,state.maximum);
    }
    EnumWindows(keyboard_owner,(LPARAM)&state.owner);
    hos_log("swkbd: PC text input opened (type %u, allowed length %u-%u)",config_read(settings,0),state.minimum,state.maximum);
    int away=hos_vcore_away();
    HANDLE thread=CreateThread(NULL,0,keyboard_thread,&state,0,NULL);
    if (thread) { WaitForSingleObject(thread,INFINITE); CloseHandle(thread); }
    if (away) hos_vcore_back();
    uint64_t result=0x29f;
    if (state.accepted) {
        if (settings[957]) {
            if (WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,state.text,-1,GP(buffer),(int)bytes,NULL,NULL)>0) result=0;
        } else {
            size_t length=wcslen(state.text);
            if ((length+1)*2<=bytes) { memcpy(GP(buffer),state.text,(length+1)*2); result=0; }
        }
    }
    SecureZeroMemory(&state,sizeof state); InterlockedExchange(&keyboard_busy,0);
    hos_log("swkbd: PC text input %s",result ? "cancelled" : "accepted");
    RET(result);
#else
    RET(0x29f);
#endif
}
/* (Wondershot) The same window for a text the host itself asks for (host/wonder_pc_menu.c: a PC Settings text row, as a Yoshi's
   hex colour): title, guide and initial text in UTF-8, at most maximum characters, its keys hex digits when hex. 1 and *out (UTF-8) when it is accepted, 0
   cancelled (or the window already open, or no window on this platform) */
int hos_text_input(const char *title, const char *guide, const char *initial, unsigned maximum, int hex, char *out, size_t cap) {
    if (!out || !cap) return 0;
    out[0]=0;
#ifdef _WIN32
    if (InterlockedCompareExchange(&keyboard_busy,1,0)) return 0;
    KeyboardDialog state={0};
    state.maximum=maximum && maximum<500 ? maximum : 500;
    state.keys=hex ? KEYS_HEX : KEYS_TEXT;
    if (title) MultiByteToWideChar(CP_UTF8,0,title,-1,state.title,79);
    if (guide) MultiByteToWideChar(CP_UTF8,0,guide,-1,state.guide,257);
    if (initial) MultiByteToWideChar(CP_UTF8,0,initial,-1,state.text,1001);
    EnumWindows(keyboard_owner,(LPARAM)&state.owner);
    int away=hos_vcore_away();
    HANDLE thread=CreateThread(NULL,0,keyboard_thread,&state,0,NULL);
    if (thread) { WaitForSingleObject(thread,INFINITE); CloseHandle(thread); }
    if (away) hos_vcore_back();
    int ok=state.accepted && WideCharToMultiByte(CP_UTF8,0,state.text,-1,out,(int)cap,NULL,NULL)>0;
    if (!ok) out[0]=0;
    SecureZeroMemory(&state,sizeof state); InterlockedExchange(&keyboard_busy,0);
    return ok;
#else
    (void)title; (void)guide; (void)initial; (void)maximum; (void)hex;
    return 0;
#endif
}

HLE(_ZN2nn5swkbd12ShowKeyboardEPNS0_6StringERKNS0_15ShowKeyboardArgE) { show_keyboard(c); }
HLE(_ZN2nn5swkbd12ShowKeyboardEPNS0_6StringERKNS0_15ShowKeyboardArgENS0_7TriggerE) { show_keyboard(c); }
