/* GTK stays optional and outside the game's SDL process. The child receives only
   the translated labels and controller edges over its inherited local socket. */
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
extern char **environ;

#define GTK_SYMBOLS(X) \
    X(int, gtk_init_check, (int *, char ***)) \
    X(void *, gtk_window_new, (int)) X(void, gtk_window_set_title, (void *, const char *)) \
    X(void, gtk_window_set_default_size, (void *, int, int)) X(void, gtk_window_set_position, (void *, int)) \
    X(void, gtk_window_set_decorated, (void *, int)) X(void, gtk_widget_set_size_request, (void *, int, int)) \
    X(void *, gtk_box_new, (int, int)) X(void, gtk_box_pack_start, (void *, void *, int, int, unsigned)) \
    X(void *, gtk_button_new_with_label, (const char *)) X(void *, gtk_label_new, (const char *)) \
    X(void *, gtk_event_box_new, (void)) X(void, gtk_label_set_text, (void *, const char *)) \
    X(void, gtk_image_set_from_pixbuf, (void *, void *)) \
    X(void, gtk_label_set_ellipsize, (void *, int)) X(void, gtk_label_set_max_width_chars, (void *, int)) \
    X(void, gtk_container_add, (void *, void *)) X(void, gtk_container_set_border_width, (void *, unsigned)) \
    X(void, gtk_widget_show_all, (void *)) X(void, gtk_widget_destroy, (void *)) X(void, gtk_widget_set_name, (void *, const char *)) \
    X(void, gtk_widget_add_events, (void *, int)) X(int, gtk_window_is_active, (void *)) \
    X(void *, gtk_css_provider_new, (void)) X(int, gtk_css_provider_load_from_data, (void *, const char *, long, void *)) \
    X(void *, gdk_screen_get_default, (void)) X(void, gtk_style_context_add_provider_for_screen, (void *, void *, unsigned)) \
    X(void *, gdk_pixbuf_new_from_data, (const unsigned char *, int, int, int, int, int, int, void *, void *)) \
    X(void *, gtk_image_new_from_pixbuf, (void *)) X(void, g_object_unref, (void *)) \
    X(unsigned long, g_signal_connect_data, (void *, const char *, void *, void *, void *, int)) \
    X(void *, gtk_entry_new, (void)) X(void, gtk_entry_set_text, (void *, const char *)) X(const char *, gtk_entry_get_text, (void *)) \
    X(void, gtk_entry_set_max_length, (void *, int)) X(void, gtk_entry_set_visibility, (void *, int)) \
    X(void, gtk_entry_set_alignment, (void *, float)) X(void, gtk_editable_set_position, (void *, int)) \
    X(void, gtk_widget_set_sensitive, (void *, int)) X(void, gtk_widget_set_can_focus, (void *, int)) \
    X(void, gtk_widget_set_halign, (void *, int)) X(void, gtk_widget_grab_focus, (void *)) \
    X(void, gtk_window_set_keep_above, (void *, int)) \
    X(unsigned, g_timeout_add, (unsigned, int (*)(void *), void *)) X(void, gtk_main, (void)) X(void, gtk_main_quit, (void))
#define DECL(ret, name, args) static ret (*name) args;
GTK_SYMBOLS(DECL)
#undef DECL
static int start_gtk(void) {
    void *lib=dlopen("libgtk-3.so.0",RTLD_NOW|RTLD_GLOBAL);
    if (!lib) return 0;
#define BIND(ret, name, args) if (!(name=dlsym(lib,#name))) return 0;
    GTK_SYMBOLS(BIND)
#undef BIND
    return gtk_init_check(NULL,NULL);
}
enum { GTK_LABELS = 23, GTK_LABEL_CAP = 256 };
typedef struct { char label[GTK_LABELS][GTK_LABEL_CAP]; } LocalText;
static int recv_all(void *data, size_t n) {
    unsigned char *p=data;
    while(n) {
        ssize_t r=read(STDIN_FILENO,p,n);
        if(r<0 && errno==EINTR) continue;
        if(r<=0) return 0;
        p+=r; n-=(size_t)r;
    }
    return 1;
}
typedef struct GtkBrowser GtkBrowser;
typedef struct { GtkBrowser *gui; int row, input; } GtkItem;
struct GtkBrowser {
    Browser *b;
    void *win, *body, *preview_image, *zoom_text, *caption;
    unsigned key_held, key_released, key_time;
    int preview_now, dragging, drag_x, drag_y;
    double mouse_x, mouse_y;
    GtkItem item[SHOWN+3];
};
static void redraw(GtkBrowser *g);
static void update_picture(GtkBrowser *g) {
    Browser *b=g->b;
    void *pix=gdk_pixbuf_new_from_data(b->image.rgba,0,1,8,WONDER_AVATAR_SIDE,WONDER_AVATAR_SIDE,
                                      4*WONDER_AVATAR_SIDE,NULL,NULL);
    if (pix && g->preview_image) gtk_image_set_from_pixbuf(g->preview_image,pix);
    if (pix) g_object_unref(pix);
    if (g->zoom_text) { char text[20]; snprintf(text,sizeof text,"%u%%",b->crop.zoom); gtk_label_set_text(g->zoom_text,text); }
    if (g->caption) gtk_label_set_text(g->caption,browser_caption(b));
}
static int after_input(GtkBrowser *g) {
    if (g->b->finished) { gtk_main_quit(); return 0; }
    if (g->b->preview && g->preview_now && g->preview_image) update_picture(g);
    else redraw(g);
    return 1;
}
static void on_click(void *button, void *data) {
    (void)button; GtkItem *i=data;
    if (i->row>=0) i->gui->b->selected=i->row;
    browser_input(i->gui->b,i->input); after_input(i->gui);
}
static void on_close(void *window, void *data) {
    (void)window; GtkBrowser *g=data;
    browser_exit(g->b,0); gtk_main_quit();
}
static unsigned event_key(void *event) {
    static int (*keyval)(void *, unsigned *);
    if(!keyval) keyval=dlsym(RTLD_DEFAULT,"gdk_event_get_keyval");
    unsigned key=0;
    if(keyval) keyval(event,&key);
    return key;
}
static unsigned event_time(void *event) {
    static unsigned (*time_of)(void *);
    if(!time_of) time_of=dlsym(RTLD_DEFAULT,"gdk_event_get_time");
    return time_of?time_of(event):0;
}
static int on_key_up(void *window, void *data, void *ctx) {
    (void)window; GtkBrowser *g=ctx;
    const unsigned key=event_key(data);
    if (key==g->key_held) {
        g->key_held=0; g->key_released=key; g->key_time=event_time(data);
    }
    return 0;
}
static int on_key(void *window, void *data, void *ctx) {
    (void)window; GtkBrowser *g=ctx;
    const unsigned key=event_key(data);
    int input=-1;
    switch(key) {
    case 0xff08: case 0xff1b: input=WMP_BACK; break;
    case 0xff0d: case 0xff8d: case 0x20: input=WMP_OK; break;
    case 0xff51: case 0xff55: input=WMP_LEFT; break;
    case 0xff52: input=WMP_UP; break;
    case 0xff53: case 0xff56: input=WMP_RIGHT; break;
    case 0xff54: input=WMP_DOWN; break;
    case 0xff50: input=WMP_RESET; break;
    case '+': case '=': case 0xffab: input=WMP_ZOOM_IN; break;
    case '-': case 0xffad: input=WMP_ZOOM_OUT; break;
    }
    if(input<0) return 0;
    if (input==WMP_OK || input==WMP_BACK) {
        // Suppress held keys (Wayland) and X11's repeat release/press pair with one timestamp.
        const unsigned now=event_time(data);
        if (g->key_held==key || (now && g->key_released==key && now==g->key_time)) return 1;
        g->key_held=key;
    }
    browser_input(g->b,input); after_input(g); return 1;
}
static int on_mouse(void *window, void *data, void *ctx) {
    (void)window; GtkBrowser *g=ctx;
    static int (*button)(void *, unsigned *);
    if(!button) button=dlsym(RTLD_DEFAULT,"gdk_event_get_button");
    unsigned val=0;
    if(!button || !button(data,&val) || val!=3) return 0;
    browser_input(g->b,WMP_BACK); after_input(g); return 1;
}
static int on_scroll(void *window, void *data, void *ctx) {
    (void)window; GtkBrowser *g=ctx;
    static int (*direction)(void *, int *);
    static int (*deltas)(void *, double *, double *);
    if(!direction) direction=dlsym(RTLD_DEFAULT,"gdk_event_get_scroll_direction");
    if(!deltas) deltas=dlsym(RTLD_DEFAULT,"gdk_event_get_scroll_deltas");
    int dir=-1, amount=0; double x=0,y=0;
    if (direction && direction(data,&dir) && (dir==0 || dir==1)) amount=dir==0?-2:2;
    else if (deltas && deltas(data,&x,&y) && y!=0) amount=y<0?-1:1;
    if (!amount) return 0;
    if (g->b->preview) {
        if (g->b->existing || g->dragging) return 0;
        browser_input(g->b,amount<0?WMP_ZOOM_IN:WMP_ZOOM_OUT);
    } else browser_move(g->b,amount);
    after_input(g); return 1;
}
static int drag_coord(void *event,double *x,double *y) {
    static int (*coords)(void *,double *,double *);
    if (!coords) coords=dlsym(RTLD_DEFAULT,"gdk_event_get_coords");
    return coords && coords(event,x,y);
}
static int on_drag_start(void *box,void *event,void *ctx) {
    (void)box; GtkBrowser *g=ctx;
    static int (*button)(void *,unsigned *);
    if (!button) button=dlsym(RTLD_DEFAULT,"gdk_event_get_button");
    unsigned n=0;
    if (!button || !button(event,&n) || n!=1 || !drag_coord(event,&g->mouse_x,&g->mouse_y)) return 0;
    g->dragging=1; g->drag_x=g->b->crop.pan_x; g->drag_y=g->b->crop.pan_y;
    return 1;
}
static int on_drag_move(void *box,void *event,void *ctx) {
    (void)box; GtkBrowser *g=ctx; double x,y;
    if (!g->dragging || !drag_coord(event,&x,&y)) return 0;
    Browser *b=g->b;
    const int dx=(int)((x-g->mouse_x)*b->crop.drag_x/WONDER_PICTURE_SIDE);
    const int dy=(int)((y-g->mouse_y)*b->crop.drag_y/WONDER_PICTURE_SIDE);
    browser_crop(b,b->crop.zoom,g->drag_x-dx,g->drag_y-dy);
    update_picture(g); return 1;
}
static int on_drag_end(void *box,void *event,void *ctx) {
    (void)box; (void)event; GtkBrowser *g=ctx;
    int was=g->dragging; g->dragging=0; return was;
}
static int poll_parent(void *data) {
    GtkBrowser *g=data; unsigned flags; ssize_t n;
    while((n=recv(STDIN_FILENO,&flags,sizeof flags,0))>0) {
        if (n!=sizeof flags) continue;
        if (!gtk_window_is_active(g->win)) continue;
        browser_buttons(g->b,flags);
        if(!after_input(g)) return 0;
    }
    if(n==0) { browser_exit(g->b,0); gtk_main_quit(); return 0; }
    return 1;
}
static void *add_label(void *box, const char *text, const char *name) {
    void *l=gtk_label_new(text);
    gtk_label_set_max_width_chars(l,55); gtk_label_set_ellipsize(l,3);
    if(name) gtk_widget_set_name(l,name);
    gtk_box_pack_start(box,l,0,0,1);
    return l;
}
static void add_button(GtkBrowser *g, void *box, int slot, const char *text, int row, int input, int selected) {
    void *button=gtk_button_new_with_label(text);
    GtkItem *item=&g->item[slot]; *item=(GtkItem){g,row,input};
    void *(*get_child)(void *)=dlsym(RTLD_DEFAULT,"gtk_bin_get_child");
    if(get_child) {
        void *l=get_child(button);
        if(l) { gtk_label_set_max_width_chars(l,52); gtk_label_set_ellipsize(l,3); }
    }
    gtk_widget_set_size_request(button,48,37);
    if(selected) gtk_widget_set_name(button,"hot");
    g_signal_connect_data(button,"clicked",on_click,item,NULL,0);
    gtk_box_pack_start(box,button,1,1,1);
}
static void redraw(GtkBrowser *g) {
    Browser *b=g->b;
    if(g->body) gtk_widget_destroy(g->body);
    g->body=gtk_box_new(1,5);
    gtk_container_set_border_width(g->body,17); gtk_container_add(g->win,g->body);
    g->preview_now=b->preview; g->preview_image=g->zoom_text=g->caption=NULL; g->dragging=0;
    add_label(g->body,b->preview?(b->existing?b->label.preview:b->label.adjust):b->label.choose,"heading");
    if(b->preview) {
        g->preview_image=gtk_image_new_from_pixbuf(NULL);
        if (b->existing) gtk_box_pack_start(g->body,g->preview_image,1,1,3);
        else {
            void *line=gtk_box_new(0,0), *cut=gtk_event_box_new();
            gtk_box_pack_start(g->body,line,1,1,3);
            void *left=gtk_box_new(0,0), *tools=gtk_box_new(1,3);
            gtk_widget_set_size_request(left,125,1); gtk_widget_set_size_request(tools,125,1);
            gtk_box_pack_start(line,left,1,1,0); gtk_box_pack_start(line,cut,0,0,0); gtk_box_pack_start(line,tools,1,1,0);
            gtk_container_add(cut,g->preview_image);
            gtk_widget_add_events(cut,(1<<2)|(1<<8)|(1<<9));
            g_signal_connect_data(cut,"button-press-event",on_drag_start,g,NULL,0);
            g_signal_connect_data(cut,"motion-notify-event",on_drag_move,g,NULL,0);
            g_signal_connect_data(cut,"button-release-event",on_drag_end,g,NULL,0);
            g->zoom_text=add_label(tools,"","zoom");
            add_button(g,tools,SHOWN+2,b->label.reset,-1,WMP_RESET,0);
            add_label(tools,b->label.reset_hint,NULL);
            add_label(g->body,b->label.move,NULL); add_label(g->body,b->label.zoom,NULL);
        }
        update_picture(g);
    } else {
        add_label(g->body,b->list.location[0]?b->list.location:b->label.locations,"path");
        for(int i=0;i<SHOWN;i++) {
            int row=b->first+i;
            if(row<b->row_count) add_button(g,g->body,i,browser_row(b,row),row,WMP_OK,row==b->selected);
            else { void *gap=gtk_box_new(0,0); gtk_widget_set_size_request(gap,1,37); gtk_box_pack_start(g->body,gap,1,1,1); }
        }
    }
    g->caption=add_label(g->body,browser_caption(b),NULL);
    void *line=gtk_box_new(0,8);
    gtk_box_pack_start(g->body,line,0,0,2);
    add_button(g,line,SHOWN,b->existing?b->label.close:b->preview?b->label.use:b->label.open,-1,WMP_OK,b->preview);
    add_button(g,line,SHOWN+1,b->label.back,-1,WMP_BACK,0);
    gtk_widget_show_all(g->win);
}
static int text_child(void);   /* (wonder_text_dialog_gtk.inc) */
/* Called at process entry, before loading game resources or saves. */
int wonder_avatar_helper_main(int argc,char **argv) {
    if(argc==2 && !strcmp(argv[1],"--wonder-text")) return text_child();
    if(argc!=2 || strcmp(argv[1],"--wonder-controller-picture")) return -1;
    if(!start_gtk()) return 2;
    LocalText t; unsigned char op;
    if(!recv_all(&op,1) || (op!=WONDER_PICTURE_OPEN && op!=WONDER_PICTURE_CURRENT) || !recv_all(&t,sizeof t)) return 2;
    for(int i=0;i<GTK_LABELS;i++) t.label[i][GTK_LABEL_CAP-1]=0;
    WonderPictureLabels l={t.label[0],t.label[1],t.label[2],t.label[3],t.label[4],t.label[5],t.label[6],t.label[7],
        t.label[8],t.label[9],t.label[10],t.label[11],t.label[12],t.label[13],t.label[14],t.label[15],t.label[16],t.label[17],
        t.label[18],t.label[19],t.label[20],t.label[21],t.label[22]};
    if(fcntl(STDIN_FILENO,F_SETFL,O_NONBLOCK)<0) return 2;
    Browser *b=calloc(1,sizeof *b); if(!b) return 2;
    int r=browser_start(b,op,&l);
    if(r<=0) { wonder_avatar_picker(WONDER_PICTURE_CLOSE,NULL,0); free(b); return r==0?1:2; }
    GtkBrowser g={0};
    g.b=b;
    g.win=gtk_window_new(0);
    gtk_window_set_title(g.win,"Wondershot");
    gtk_window_set_default_size(g.win,620,450);
    gtk_window_set_position(g.win,1);
    gtk_window_set_decorated(g.win,0);
    gtk_widget_set_name(g.win,"picture_browser");
    gtk_widget_add_events(g.win,(1<<8)|(1<<21)|(1<<23));
    void *css=gtk_css_provider_new();
    gtk_css_provider_load_from_data(css,
        "#picture_browser {background:#282a28;border:2px solid #101210;border-radius:14px;color:#faf6ea;}"
        "#heading {font-size:20px;font-weight:bold;padding:6px;} #zoom {color:#ffd426;font-weight:bold;}"
        "#path {background:#fcf8ea;color:#3e342a;border-radius:18px;padding:10px;}"
        "button {background-image:none;background:#fcf8ea;color:#3e342a;border:2px solid #101210;"
        "border-radius:14px;text-shadow:none;box-shadow:none;padding:3px;} button:hover {background:#f8e9b9;}"
        "#hot {background:#ffd426;}",-1,NULL);
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(),css,701);
    g_object_unref(css);
    g_signal_connect_data(g.win,"destroy",on_close,&g,NULL,0);
    g_signal_connect_data(g.win,"key-press-event",on_key,&g,NULL,0);
    g_signal_connect_data(g.win,"key-release-event",on_key_up,&g,NULL,0);
    g_signal_connect_data(g.win,"button-press-event",on_mouse,&g,NULL,0);
    g_signal_connect_data(g.win,"scroll-event",on_scroll,&g,NULL,0);
    redraw(&g);
    g_timeout_add(16,poll_parent,&g);
    gtk_main(); r=b->result;
    wonder_avatar_picker(WONDER_PICTURE_CLOSE,NULL,0); free(b);
    return r>0?0:r==0?1:2;
}
static int send_all(int fd,const void *data,size_t n) {
    const unsigned char *p=data;
    while(n) {
        ssize_t r=send(fd,p,n,MSG_NOSIGNAL);
        if(r<0 && errno==EINTR) continue;
        if(r<=0) return 0;
        p+=r; n-=(size_t)r;
    }
    return 1;
}
static uint64_t elapsed_ms(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t)) return 0;
    return (uint64_t)t.tv_sec*1000+(uint64_t)t.tv_nsec/1000000;
}
static int modal_run_linux(int op,const WonderPictureLabels *l) {
    const char *labels[]={l->choose,l->preview,l->locations,l->parent,l->empty,l->more,l->open,l->use,l->back,l->close,
        l->privacy,l->error,l->pictures,l->downloads,l->home,l->filesystem,l->previous,l->next,
        l->adjust,l->move,l->zoom,l->reset,l->reset_hint};
    LocalText text={0};
    for(int i=0;i<GTK_LABELS;i++) snprintf(text.label[i],GTK_LABEL_CAP,"%s",labels[i]);
    int sock[2];
    if(socketpair(AF_UNIX,SOCK_SEQPACKET|SOCK_CLOEXEC,0,sock)) return -1;
    posix_spawn_file_actions_t actions;
    if(posix_spawn_file_actions_init(&actions)) { close(sock[0]); close(sock[1]); return -1; }
    char *args[]={(char *)"/proc/self/exe",(char *)"--wonder-controller-picture",NULL};
    pid_t pid;
    int error=posix_spawn_file_actions_adddup2(&actions,sock[1],STDIN_FILENO);
    if(!error) error=posix_spawn(&pid,args[0],&actions,NULL,args,environ);
    posix_spawn_file_actions_destroy(&actions);
    close(sock[1]);
    if(error) { close(sock[0]); return -1; }
    unsigned char operation=(unsigned char)op;
    int ready=send_all(sock[0],&operation,1)&&send_all(sock[0],&text,sizeof text);
    WonderModalPad p={0}; int status=0; pid_t w;
    while((w=waitpid(pid,&status,WNOHANG))==0 || (w<0 && errno==EINTR)) {
        const unsigned key=wonder_modal_input(&p,elapsed_ms());
        if(ready && key) ready=send(sock[0],&key,sizeof key,MSG_NOSIGNAL|MSG_DONTWAIT)==sizeof key || errno==EAGAIN;
        if(!ready) shutdown(sock[0],SHUT_WR);
        struct timespec delay={0,16000000}; nanosleep(&delay,NULL);
    }
    close(sock[0]);
    for(int i=0;i<25 && wonder_modal_raw();i++) { struct timespec delay={0,10000000}; nanosleep(&delay,NULL); }
    return w==pid && WIFEXITED(status) ? (WEXITSTATUS(status)==0?1:WEXITSTATUS(status)==1?0:-1) : -1;
}
