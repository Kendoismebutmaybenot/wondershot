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
#include "wonder_modal_pad.h"
#include "wonder_modal_win.h"
enum { TEXT_EDIT=101, TEXT_GUIDE=102, TEXT_TITLE=103, KEY_FIRST=200, KEY_BACKSPACE=199, FOCUS_EDIT=WM_APP+42, PAD_TIMER=7 };
typedef struct {
    HWND owner;
    HFONT font, bold, big;
    HBRUSH panel, field;
    WCHAR title[80], guide[258], text[1002];
    const WCHAR *keys;   /* (the keys of the grid, rows split by '\n') */
    unsigned minimum, maximum;
    int numeric, masked, accepted;
    int hot;
    WonderModalPad pad;
} KeyboardDialog;
static volatile LONG keyboard_busy;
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
    const unsigned press=wonder_modal_input(&state->pad,GetTickCount64());
    static const int dirs[4][2]={{-1,0},{1,0},{0,-1},{0,1}};
    for (int i=0;i<4;i++) if (press>>i & 1u) kb_move(window,state,dirs[i][0],dirs[i][1]);
    if (press>>WMP_OK & 1u) kb_press(window,state,state->hot);
    if (press>>WMP_BACK & 1u) {
        if (GetWindowTextLengthW(GetDlgItem(window,TEXT_EDIT))>0) kb_press(window,state,KEY_BACKSPACE);
        else SendMessageW(window,WM_COMMAND,MAKEWPARAM(IDCANCEL,BN_CLICKED),0);
    }
    if (press>>WMP_START & 1u) SendMessageW(window,WM_COMMAND,MAKEWPARAM(IDOK,BN_CLICKED),0);
}
static INT_PTR CALLBACK keyboard_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    KeyboardDialog *state=(KeyboardDialog *)GetWindowLongPtrW(window,DWLP_USER);
    if (message==WM_INITDIALOG) {
        state=(KeyboardDialog *)lparam; SetWindowLongPtrW(window,DWLP_USER,(LONG_PTR)state);
        SetWindowTextW(window,state->title[0] ? state->title : L" ");
        UINT dpi=wonder_modal_dpi(state->owner ? state->owner : window);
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
#else
#include <stdio.h>
/* (wonder_text_dialog_gtk.inc: the same window with GTK) */
int hos_text_dialog(const char *title, const char *guide, const char *initial, const char *keys, unsigned minimum, unsigned maximum,
                    int masked, int numeric, char *out, size_t cap);
static const char KEYS_DIGITS[]="12345\n67890";
static const char KEYS_HEX[]="01234567\n89ABCDEF";
static const char KEYS_TEXT[]="1234567890\nQWERTYUIOP\nASDFGHJKL-\nZXCVBNM_. ";
static void utf8_of(const uint16_t *in, unsigned count, char *out, size_t cap) {
    size_t n=0;
    for (unsigned i=0;i<count && in[i] && n+5<cap;i++) {
        uint32_t v=in[i];
        if (v>=0xd800 && v<0xdc00 && i+1<count && in[i+1]>=0xdc00 && in[i+1]<0xe000) v=0x10000+((v-0xd800)<<10)+(in[++i]-0xdc00u);
        if (v<0x80) out[n++]=(char)v;
        else if (v<0x800) out[n++]=(char)(0xc0|v>>6), out[n++]=(char)(0x80|(v&63));
        else if (v<0x10000) out[n++]=(char)(0xe0|v>>12), out[n++]=(char)(0x80|(v>>6&63)), out[n++]=(char)(0x80|(v&63));
        else out[n++]=(char)(0xf0|v>>18), out[n++]=(char)(0x80|(v>>12&63)), out[n++]=(char)(0x80|(v>>6&63)), out[n++]=(char)(0x80|(v&63));
    }
    out[n]=0;
}
/* UTF-16 of valid UTF-8 (GTK's); 0 when it does not fit */
static int utf16_of(const char *in, uint16_t *out, size_t cap) {
    const unsigned char *s=(const unsigned char *)in;
    size_t n=0;
    while (*s) {
        const int more=*s<0x80 ? 0 : *s<0xe0 ? 1 : *s<0xf0 ? 2 : 3;
        uint32_t v=more ? *s&(0x3f>>more) : *s;
        s++;
        for (int i=0;i<more;i++) { if ((*s&0xc0)!=0x80) return 0; v=v<<6|(*s++&63); }
        if (n+3>cap) return 0;
        if (v>=0x10000) v-=0x10000, out[n++]=(uint16_t)(0xd800|v>>10), out[n++]=(uint16_t)(0xdc00|(v&0x3ff));
        else out[n++]=(uint16_t)v;
    }
    out[n]=0;
    return 1;
}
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
    EnumWindows(wonder_modal_find_owner,(LPARAM)&state.owner);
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
    const unsigned char *settings=GP(config);
    unsigned maximum=config_read(settings,940), minimum=config_read(settings,944);
    unsigned capacity=settings[957] ? (unsigned)(bytes-1) : (unsigned)(bytes/2-1);
    if (capacity>500) capacity=500;
    if (!maximum || maximum>capacity) maximum=capacity;
    if (minimum>maximum) { RET(0x29f); return; }
    const int numeric=config_read(settings,0)==1;
    uint16_t wide[257];
    char title[256], guide[1024], text[1024];
    memcpy(wide,settings+36,65*2); utf8_of(wide,65,title,sizeof title);
    memcpy(wide,settings+424,257*2); utf8_of(wide,257,guide,sizeof guide);
    if (numeric && minimum==maximum) snprintf(guide,sizeof guide,"Enter exactly %u digits (0-9). Letters are not accepted.",maximum);
    else if (numeric) snprintf(guide,sizeof guide,"Use numbers 0-9. Enter %u to %u digits.",minimum,maximum);
    const int away=hos_vcore_away();
    const int ok=hos_text_dialog(title,guide,"",numeric ? KEYS_DIGITS : KEYS_TEXT,minimum,maximum,config_read(settings,948)!=0 || numeric,numeric,text,sizeof text);
    if (away) hos_vcore_back();
    uint64_t result=0x29f;
    if (ok) {
        if (settings[957]) { if (strlen(text)<bytes) { hos_guest_copy(buffer,text,strlen(text)+1); result=0; } }
        else {
            uint16_t units[1002];
            if (utf16_of(text,units,1002)) {
                size_t length=0;
                while (units[length]) length++;
                if ((length+1)*2<=bytes) { hos_guest_copy(buffer,units,(length+1)*2); result=0; }
            }
            explicit_bzero(units,sizeof units);
        }
    }
    explicit_bzero(text,sizeof text);
    RET(result);
#endif
}
/* (Wondershot) The same window for a text the host itself asks for (host/wonder_pc_menu.c: a PC Settings text row, as a Yoshi's
   hex colour): title, guide and initial text in UTF-8, at most maximum characters, its keys hex digits when hex. 1 and *out (UTF-8) when it is accepted, 0
   cancelled (or the window already open; Linux: or no GTK 3) */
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
    EnumWindows(wonder_modal_find_owner,(LPARAM)&state.owner);
    int away=hos_vcore_away();
    HANDLE thread=CreateThread(NULL,0,keyboard_thread,&state,0,NULL);
    if (thread) { WaitForSingleObject(thread,INFINITE); CloseHandle(thread); }
    if (away) hos_vcore_back();
    int ok=state.accepted && WideCharToMultiByte(CP_UTF8,0,state.text,-1,out,(int)cap,NULL,NULL)>0;
    if (!ok) out[0]=0;
    SecureZeroMemory(&state,sizeof state); InterlockedExchange(&keyboard_busy,0);
    return ok;
#else
    const int away=hos_vcore_away();
    const int ok=hos_text_dialog(title,guide,initial,hex ? KEYS_HEX : KEYS_TEXT,0,maximum && maximum<500 ? maximum : 500,0,0,out,cap);
    if (away) hos_vcore_back();
    if (!ok) out[0]=0;
    return ok;
#endif
}

HLE(_ZN2nn5swkbd12ShowKeyboardEPNS0_6StringERKNS0_15ShowKeyboardArgE) { show_keyboard(c); }
HLE(_ZN2nn5swkbd12ShowKeyboardEPNS0_6StringERKNS0_15ShowKeyboardArgENS0_7TriggerE) { show_keyboard(c); }
