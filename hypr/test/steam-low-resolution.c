#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/extensions/Xrandr.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
    assert(argc == 3);
    Display *dpy = XOpenDisplay(NULL);
    assert(dpy);
    unsigned width = atoi(argv[1]), height = atoi(argv[2]);
    Window root = DefaultRootWindow(dpy);
    XRRScreenResources *res = XRRGetScreenResourcesCurrent(dpy, root);
    assert(res && res->noutput == 1);
    XRROutputInfo *out = XRRGetOutputInfo(dpy, res, res->outputs[0]);
    assert(out);
    RRMode mode = None;
    for (int i = 0; i < res->nmode; i++)
        if (res->modes[i].width == width && res->modes[i].height == height)
            mode = res->modes[i].id;
    assert(mode && XRRSetCrtcConfig(dpy, res, out->crtc, CurrentTime, 0, 0, mode, RR_Rotate_0,
                                   res->outputs, 1) == Success);

    XRRFreeOutputInfo(out);
    XRRFreeScreenResources(res);

    /* Paint only the emulated mode, even if the window manager resizes us. */
    Window win = XCreateSimpleWindow(dpy, root, 0, 0, width, height, 0, 0, 0x490049);
    Atom fullscreen = XInternAtom(dpy, "_NET_WM_STATE_FULLSCREEN", False);
    XChangeProperty(dpy, win, XInternAtom(dpy, "_NET_WM_STATE", False), XA_ATOM, 32,
                    PropModeReplace, (unsigned char *)&fullscreen, 1);
    XClassHint class = {.res_name = "resolution", .res_class = "steam_app_42"};
    XSetClassHint(dpy, win, &class);
    XStoreName(dpy, win, "Low-res fullscreen");
    XMapWindow(dpy, win);
    XFlush(dpy);
    sleep(1);

    XWindowAttributes attrs;
    XGetWindowAttributes(dpy, win, &attrs);
    printf("X11 drawable %dx%d; painted %ux%u\n", attrs.width, attrs.height, width, height);
    fflush(stdout);
    GC gc = XCreateGC(dpy, win, 0, NULL);
    XSetForeground(dpy, gc, 0x006000);
    XFillRectangle(dpy, win, gc, 0, 0, width, height);
    XSetForeground(dpy, gc, 0xff0000);
    XFillRectangle(dpy, win, gc, width - 32, height - 32, 32, 32);
    XFlush(dpy);
    sleep(6);
    XFreeGC(dpy, gc);
    XCloseDisplay(dpy);
}
