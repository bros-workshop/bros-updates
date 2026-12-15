#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/Xatom.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc < 5 || argc > 6)
        return EXIT_FAILURE;
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy)
        return EXIT_FAILURE;
    Window root = DefaultRootWindow(dpy);
    unsigned width = atoi(argv[2]), height = atoi(argv[3]);
    Window win = XCreateSimpleWindow(dpy, root, 0, 0, width, height, 0, 0, 0x004c26);
    XClassHint class = {.res_name = "BrOS-fixture", .res_class = argv[1]};
    XSetClassHint(dpy, win, &class);
    XStoreName(dpy, win, argv[4]);
    if (argc == 6 && strcmp(argv[5], "dialog") == 0) {
        Atom dialog = XInternAtom(dpy, "_NET_WM_WINDOW_TYPE_DIALOG", False);
        XChangeProperty(dpy, win, XInternAtom(dpy, "_NET_WM_WINDOW_TYPE", False),
                        XA_ATOM, 32, PropModeReplace, (unsigned char *)&dialog, 1);
    } else if (argc == 6 && strcmp(argv[5], "fixed") == 0) {
        XSizeHints hints = {.flags = PMinSize | PMaxSize, .min_width = width, .max_width = width,
                            .min_height = height, .max_height = height};
        XSetWMNormalHints(dpy, win, &hints);
    } else if (argc == 6) {
        XSetTransientForHint(dpy, win, strtoul(argv[5], NULL, 16));
    }
    XMapWindow(dpy, win);
    XFlush(dpy);
    printf("%#lx\n", win);
    fflush(stdout);
    for (;;) {
        XEvent event;
        XNextEvent(dpy, &event);
    }
}
