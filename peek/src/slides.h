// slides.h - the part of office.c that draws PowerPoint and OpenDocument slides. Units on a slide are points.
// SPDX-License-Identifier: MIT
#pragma once

#define PT(emu) ((emu) / 12700.0)
struct place { double x, y, w, h; int turn; bool ok, fh, fv; };       // turn: 60000ths of a degree
struct ink_ { struct rgb c; double a; };
static struct deck_slide { struct part *p; struct node *t; struct part *lp, *mp; struct node *lay, *master, *theme; } *slides;
static double sw, sh;
static struct node *scheme, *cmap;                                    // the colors of the slide being drawn
static char face_big[80], face_small[80];

// ---- colors
static struct ink_ color_of(const struct node *k) {
    struct ink_ r = {{0, 0, 0}, 1};
    const struct node *c = NULL;
    for (struct node *q = k ? k->down : NULL; q && !c; q = q->next)
        if (q->name && g_str_has_suffix(q->name, "Clr")) c = q;
    if (!c) return (struct ink_){{0, 0, 0}, 0};
    long v = -1;
    const char *n = att(c, "val");
    if (is(c, "srgbClr")) v = rgb_of(n);
    else if (is(c, "sysClr")) v = rgb_of(att(c, "lastClr"));
    else if (is(c, "prstClr") && n) v = !strcmp(n, "white") ? 0xffffff : !strcmp(n, "red") ? 0xff0000 : !strcmp(n, "gray") ? 0x808080 : 0;
    else if (is(c, "schemeClr") && n) {
        const char *m = att(cmap, n);
        if (!m) m = !strcmp(n, "tx1") ? "dk1" : !strcmp(n, "bg1") ? "lt1" : !strcmp(n, "tx2") ? "dk2" : !strcmp(n, "bg2") ? "lt2" : n;
        struct node *s = kid(scheme, m), *q = s ? s->down : NULL;
        while (q && !q->name) q = q->next;
        v = q ? rgb_of(att(q, is(q, "sysClr") ? "lastClr" : "val")) : -1;
        if (v < 0) v = m[0] == 'l' ? 0xffffff : 0;
    }
    if (v < 0) v = 0;
    r.c = (struct rgb){(float)(v >> 16 & 255) / 255, (float)(v >> 8 & 255) / 255, (float)(v & 255) / 255};
    for (struct node *q = c->down; q; q = q->next) {
        float f = (float)(num(att(q, "val"), 100000) / 100000);
        if (is(q, "alpha")) r.a = f;
        else if (is(q, "lumMod") || is(q, "shade")) r.c.r *= f, r.c.g *= f, r.c.b *= f;
        else if (is(q, "lumOff")) r.c.r = MIN(1, r.c.r + f), r.c.g = MIN(1, r.c.g + f), r.c.b = MIN(1, r.c.b + f);
        else if (is(q, "tint")) r.c = blend((struct rgb){1, 1, 1}, r.c, f);
    }
    return r;
}
static long as_long(struct rgb c) { return (long)(c.r * 255 + .5f) << 16 | (long)(c.g * 255 + .5f) << 8 | (long)(c.b * 255 + .5f); }

// ---- shapes
static void outline(cairo_t *cr, const struct node *pr, struct place p) {
    const char *g = att(kid(pr, "prstGeom"), "prst");
    struct node *own = way(pr, "custGeom/pathLst/path");
    double x = p.x, y = p.y, w = p.w, h = p.h;
    cairo_new_path(cr);
    if (own) {
        double kx = w / MAX(1, num(att(own, "w"), 1)), ky = h / MAX(1, num(att(own, "h"), 1));
        for (struct node *c = own->down; c; c = c->next) {
            double v[6] = {0};
            int n = 0;
            for (struct node *q = c->down; q && n < 6; q = q->next)
                if (is(q, "pt")) v[n++] = x + num(att(q, "x"), 0) * kx, v[n++] = y + num(att(q, "y"), 0) * ky;
            if (is(c, "moveTo")) cairo_move_to(cr, v[0], v[1]);
            else if (is(c, "lnTo")) cairo_line_to(cr, v[0], v[1]);
            else if (is(c, "cubicBezTo") && n == 6) cairo_curve_to(cr, v[0], v[1], v[2], v[3], v[4], v[5]);
            else if (is(c, "quadBezTo") && n >= 4) cairo_curve_to(cr, v[0], v[1], v[0], v[1], v[2], v[3]);
            else if (is(c, "close")) cairo_close_path(cr);
        }
    } else if (g && !strcmp(g, "ellipse") && w > 0 && h > 0) {
        cairo_save(cr);
        cairo_translate(cr, x + w / 2, y + h / 2), cairo_scale(cr, w / 2, h / 2);
        cairo_arc(cr, 0, 0, 1, 0, 2 * M_PI);
        cairo_restore(cr);
        cairo_close_path(cr);
    } else if (g && !strncmp(g, "round", 5) && w > 0 && h > 0) {
        double r = MIN(w, h) * MIN(num(NULL, .1667), .5);
        cairo_arc(cr, x + w - r, y + r, r, -M_PI / 2, 0), cairo_arc(cr, x + w - r, y + h - r, r, 0, M_PI / 2);
        cairo_arc(cr, x + r, y + h - r, r, M_PI / 2, M_PI), cairo_arc(cr, x + r, y + r, r, M_PI, M_PI * 1.5);
        cairo_close_path(cr);
    } else if (g && strstr(g, "riangle")) {
        cairo_move_to(cr, x + (strstr(g, "rt") ? 0 : w / 2), y), cairo_line_to(cr, x + w, y + h), cairo_line_to(cr, x, y + h);
        cairo_close_path(cr);
    } else if (g && (!strcmp(g, "line") || strstr(g, "Connector"))) {
        cairo_move_to(cr, x, y + (p.fv ? h : 0)), cairo_line_to(cr, x + w, y + (p.fv ? 0 : h));
    } else if (g && !strcmp(g, "diamond")) {
        cairo_move_to(cr, x + w / 2, y), cairo_line_to(cr, x + w, y + h / 2), cairo_line_to(cr, x + w / 2, y + h), cairo_line_to(cr, x, y + h / 2);
        cairo_close_path(cr);
    } else if (g && !strcmp(g, "rightArrow")) {
        double a = MIN(h / 2, w);
        cairo_move_to(cr, x, y + h / 4), cairo_line_to(cr, x + w - a, y + h / 4), cairo_line_to(cr, x + w - a, y), cairo_line_to(cr, x + w, y + h / 2);
        cairo_line_to(cr, x + w - a, y + h), cairo_line_to(cr, x + w - a, y + h * .75), cairo_line_to(cr, x, y + h * .75);
        cairo_close_path(cr);
    } else cairo_rectangle(cr, x, y, w, h);
}
static void lay_picture(cairo_t *cr, cairo_surface_t *s, struct place p, const struct node *crop) {
    if (!s || p.w <= 0 || p.h <= 0) return;
    double iw = cairo_image_surface_get_width(s), ih = cairo_image_surface_get_height(s);
    double l = num(att(crop, "l"), 0) / 1e5, t = num(att(crop, "t"), 0) / 1e5, r = num(att(crop, "r"), 0) / 1e5, b = num(att(crop, "b"), 0) / 1e5;
    if (l + r >= 1 || t + b >= 1) l = t = r = b = 0;
    cairo_save(cr);
    cairo_clip(cr);
    cairo_translate(cr, p.x, p.y);
    cairo_scale(cr, p.w / (iw * (1 - l - r)), p.h / (ih * (1 - t - b)));
    cairo_set_source_surface(cr, s, -l * iw, -t * ih);
    cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
    cairo_paint(cr);
    cairo_restore(cr);
}
// fills the path that is there with what `pr` asks for; false when it asks for nothing
static bool fill(cairo_t *cr, const struct node *pr, struct place p, const char *from, const struct node *style) {
    struct node *k;
    if (kid(pr, "noFill")) return true;
    if ((k = kid(pr, "solidFill"))) {
        struct ink_ c = color_of(k);
        use(cr, c.c, c.a);
        cairo_fill_preserve(cr);
        return true;
    }
    if ((k = kid(pr, "gradFill"))) {
        double a = num(att(kid(k, "lin"), "ang"), 5400000) / 60000 * M_PI / 180, cx = p.x + p.w / 2, cy = p.y + p.h / 2;
        double hx = cos(a) * p.w / 2, hy = sin(a) * p.h / 2;
        cairo_pattern_t *q = cairo_pattern_create_linear(cx - hx, cy - hy, cx + hx, cy + hy);
        for (struct node *s = kid(k, "gsLst") ? kid(k, "gsLst")->down : NULL; s; s = s->next)
            if (is(s, "gs")) {
                struct ink_ c = color_of(s);
                cairo_pattern_add_color_stop_rgba(q, num(att(s, "pos"), 0) / 1e5, c.c.r, c.c.g, c.c.b, c.a);
            }
        cairo_set_source(cr, q);
        cairo_fill_preserve(cr);
        cairo_pattern_destroy(q);
        return true;
    }
    if ((k = kid(pr, "blipFill"))) {
        lay_picture(cr, picture(rel(from, att(kid(k, "blip"), "r:embed"))), p, kid(k, "srcRect"));
        return true;
    }
    if ((k = kid(style, "fillRef")) && num(att(k, "idx"), 0) > 0) {
        struct ink_ c = color_of(k);
        use(cr, c.c, c.a);
        cairo_fill_preserve(cr);
        return true;
    }
    return false;
}
static void edge(cairo_t *cr, const struct node *pr, const struct node *style) {
    struct node *l = kid(pr, "ln"), *r = kid(style, "lnRef");
    struct ink_ c = {{0, 0, 0}, 0};
    if (kid(l, "noFill")) return;
    if (kid(l, "solidFill")) c = color_of(kid(l, "solidFill"));
    else if (r && num(att(r, "idx"), 0) > 0) c = color_of(r);
    if (c.a <= 0) return;
    use(cr, c.c, c.a);
    cairo_set_line_width(cr, MAX(.5, PT(num(att(l, "w"), 9525))));
    cairo_stroke_preserve(cr);
}

// ---- words
struct tl { float size, before, lines; int how, align; long color; double left, hang; char mark[16]; bool numbered; const char *face; };
static void run_props(struct tl *t, const struct node *r) {
    if (!r) return;
    const char *v;
    if ((v = att(r, "sz"))) t->size = (float)num(v, 1800) / 100;
    if ((v = att(r, "b"))) t->how = strcmp(v, "0") ? t->how | T_BOLD : t->how & ~T_BOLD;
    if ((v = att(r, "i"))) t->how = strcmp(v, "0") ? t->how | T_ITALIC : t->how & ~T_ITALIC;
    if ((v = att(r, "u"))) t->how = strcmp(v, "none") ? t->how | T_UNDER : t->how & ~T_UNDER;
    if ((v = att(r, "strike"))) t->how = strcmp(v, "noStrike") ? t->how | T_STRIKE : t->how & ~T_STRIKE;
    if ((v = att(r, "baseline")) && num(v, 0)) t->how |= num(v, 0) > 0 ? T_SUPER : T_SUB;
    if (kid(r, "solidFill")) t->color = as_long(color_of(kid(r, "solidFill")).c);
    if ((v = att(kid(r, "latin"), "typeface"))) t->face = !strcmp(v, "+mj-lt") ? face_big : !strcmp(v, "+mn-lt") ? face_small : v;
}
static void para_props(struct tl *t, const struct node *p) {
    if (!p) return;
    const char *v;
    struct node *k;
    if ((v = att(p, "algn"))) t->align = !strcmp(v, "ctr") ? 1 : !strcmp(v, "r") ? 2 : 0;
    if ((v = att(p, "marL"))) t->left = PT(num(v, 0));
    if ((v = att(p, "indent"))) t->hang = PT(num(v, 0));
    if (kid(p, "buNone")) t->mark[0] = 0, t->numbered = false;
    if ((k = kid(p, "buChar"))) snprintf(t->mark, sizeof t->mark, "%s", att(k, "char") && (unsigned char)att(k, "char")[0] != 0xef ? att(k, "char") : "•"), t->numbered = false;
    if (kid(p, "buAutoNum")) t->numbered = true;
    if ((v = att(way(p, "lnSpc/spcPct"), "val"))) t->lines = (float)(num(v, 100000) / 100000);
    if ((v = att(way(p, "spcBef/spcPts"), "val"))) t->before = (float)num(v, 0) / 100;
    if ((v = att(way(p, "spcBef/spcPct"), "val"))) t->before = (float)(t->size * num(v, 0) / 100000);
    run_props(t, kid(p, "defRPr"));
}
static void level_props(struct tl *t, const struct node *list, int lv) {
    char n[24];
    snprintf(n, sizeof n, "lvl%dpPr", lv + 1);
    para_props(t, kid(list, n));
}
// the paragraphs of one box, one under the other, held where it holds them
struct pile { struct block k[120]; double gap[120]; int n; };
static void pile_show(cairo_t *cr, struct pile *q, struct place p, int hold, double in_x, double in_y, double shrink) {
    double all = 0, w = MAX(4, p.w - 2 * in_x);
    PangoLayout *l[120];
    int h[120];
    for (int i = 0; i < q->n; i++) {
        q->k[i].size *= (float)shrink;
        for (unsigned r = 0; r < q->k[i].nruns; r++) q->k[i].runs[r].size *= (float)shrink;
        l[i] = rich_lay(cr, &q->k[i], MAX(4, w - q->k[i].indent));
        pango_layout_get_size(l[i], NULL, &h[i]);
        all += h[i] / (double)PANGO_SCALE + (i ? q->gap[i] * shrink : 0);
    }
    double y = p.y + in_y + (hold ? (p.h - 2 * in_y - all) / (hold == 1 ? 2 : 1) : 0);
    if (all > p.h && !hold) y = p.y + in_y;
    for (int i = 0; i < q->n; i++) {
        struct block *k = &q->k[i];
        if (i) y += q->gap[i] * shrink;
        struct rgb c = {(float)(k->color >> 16 & 255) / 255, (float)(k->color >> 8 & 255) / 255, (float)(k->color & 255) / 255};
        use(cr, c, 1);
        if (k->mark[0] && k->n) {
            struct block m = {.size = k->size, .weight = 400, .color = k->color, .text = k->mark, .n = (unsigned)strlen(k->mark), .face = k->face, .lines = k->lines};
            PangoLayout *ml = rich_lay(cr, &m, 0);
            cairo_move_to(cr, p.x + in_x + k->indent + k->pw, y);
            pango_cairo_show_layout(cr, ml);
            g_object_unref(ml);
        }
        cairo_move_to(cr, p.x + in_x + k->indent, y);
        pango_cairo_show_layout(cr, l[i]);
        y += h[i] / (double)PANGO_SCALE;
        g_object_unref(l[i]);
        rich_free(k);
    }
    q->n = 0;
}
static void words_in(cairo_t *cr, const struct node *body, struct place p, struct tl base, const struct node *const *lists, int nlists, int hold) {
    static struct pile q;
    struct node *bp = kid(body, "bodyPr"), *fit_ = kid(bp, "normAutofit");
    const char *v = att(bp, "anchor");
    if (v) hold = !strcmp(v, "ctr") ? 1 : !strcmp(v, "b") ? 2 : 0;
    double shrink = num(att(fit_, "fontScale"), 100000) / 100000;
    int count = 0;
    for (struct node *a = body ? body->down : NULL; a && q.n < 120; a = a->next) {
        if (!is(a, "p")) continue;
        struct node *pr = kid(a, "pPr");
        int lv = MIN(MAX((int)num(att(pr, "lvl"), 0), 0), 8);
        struct tl t = base;
        for (int i = 0; i < nlists; i++) level_props(&t, lists[i], lv);
        level_props(&t, kid(body, "lstStyle"), lv);
        para_props(&t, pr);
        struct block *b = &q.k[q.n];
        *b = (struct block){.size = t.size, .weight = 400, .color = t.color, .align = t.align, .indent = (float)t.left, .pw = (float)t.hang, .lines = t.lines > 0 ? t.lines : 1, .face = t.face};
        count = t.numbered ? count + 1 : 0;
        if (t.numbered) snprintf(b->mark, sizeof b->mark, "%d.", count);
        else snprintf(b->mark, sizeof b->mark, "%s", t.mark);
        float tallest = 0;
        for (struct node *r = a->down; r; r = r->next) {
            struct tl u = t;
            run_props(&u, kid(r, "rPr"));
            if (is(r, "br")) block_say(b, "\n", 1, 0, -1, 0);
            else if (is(r, "r") || is(r, "fld")) {
                struct node *w = kid(r, "t"), *x = w ? w->down : NULL;
                if (kid(kid(r, "rPr"), "hlinkClick")) u.how |= T_UNDER;
                if (x) block_say(b, x->text, x->len, u.how, u.color, u.size), tallest = MAX(tallest, u.size);
                if (u.face != t.face) b->face = u.face;
            }
        }
        if (tallest > 0) b->size = tallest;                     // the bullet, and the line's own height
        else {
            struct tl u = t;
            run_props(&u, kid(a, "endParaRPr"));
            b->size = u.size;
        }
        q.gap[q.n++] = t.before;
    }
    pile_show(cr, &q, p, hold, PT(num(att(bp, "lIns"), 91440)), PT(num(att(bp, "tIns"), 45720)), shrink);
}

// ---- PowerPoint
static struct place place_of(const struct node *x) {
    struct node *o = kid(x, "off"), *e = kid(x, "ext");
    if (!o || !e) return (struct place){0};
    const char *fv = att(x, "flipV"), *fh = att(x, "flipH");
    return (struct place){PT(num(att(o, "x"), 0)), PT(num(att(o, "y"), 0)), PT(num(att(e, "cx"), 0)), PT(num(att(e, "cy"), 0)), (int)num(att(x, "rot"), 0), true, fh && *fh == '1', fv && *fv == '1'};
}
static struct node *seat(const struct node *tree_, const struct node *ph, bool master) {      // the same placeholder one floor up
    if (!ph) return NULL;
    const char *type = att(ph, "type"), *idx = att(ph, "idx");
    if (!type) type = "body";
    bool title = !strcmp(type, "title") || !strcmp(type, "ctrTitle");
    struct node *soft = NULL;
    for (struct node *s = tree_ ? tree_->down : NULL; s; s = s->next) {
        struct node *q = way(s, "nvSpPr/nvPr/ph");
        if (!q) continue;
        const char *t = att(q, "type"), *i = att(q, "idx");
        if (!t) t = "body";
        bool other = !strcmp(t, "title") || !strcmp(t, "ctrTitle");
        if (title && other) return s;
        if (title || other) continue;
        if (!master && idx && i && !strcmp(idx, i)) return s;
        if (!soft && (!strcmp(t, type) || (master && !strcmp(t, "body") && strcmp(type, "dt") && strcmp(type, "ftr") && strcmp(type, "sldNum")))) soft = s;
    }
    return master || !idx ? soft : NULL;
}
static void draw_tree(cairo_t *cr, const struct deck_slide *d, const struct node *t, const char *from, bool top, int deep);
static void draw_shape(cairo_t *cr, const struct deck_slide *d, const struct node *s, const char *from, bool top) {
    struct node *pr = kid(s, "spPr"), *style = kid(s, "style"), *ph = way(s, "nvSpPr/nvPr/ph");
    if (ph && !top) return;                                      // an empty seat of the layout's
    struct node *ls = seat(way(d->lay, "cSld/spTree"), ph, false), *ms = seat(way(d->master, "cSld/spTree"), ph, true);
    struct place p = place_of(kid(pr, "xfrm"));
    if (!p.ok) p = place_of(way(ls, "spPr/xfrm"));
    if (!p.ok) p = place_of(way(ms, "spPr/xfrm"));
    if (!p.ok) return;
    cairo_save(cr);
    if (p.turn) {
        cairo_translate(cr, p.x + p.w / 2, p.y + p.h / 2);
        cairo_rotate(cr, p.turn / 60000.0 * M_PI / 180);
        cairo_translate(cr, -p.x - p.w / 2, -p.y - p.h / 2);
    }
    outline(cr, pr, p);
    if (!fill(cr, pr, p, from, style) && !fill(cr, kid(ls, "spPr"), p, d->lp ? d->lp->name : from, NULL)) fill(cr, kid(ms, "spPr"), p, d->mp ? d->mp->name : from, NULL);
    outline(cr, pr, p);
    edge(cr, pr, style);
    cairo_new_path(cr);
    struct node *body = kid(s, "txBody");
    if (body) {
        const char *type = att(ph, "type");
        bool title = type && (!strcmp(type, "title") || !strcmp(type, "ctrTitle"));
        bool small_ = type && (!strcmp(type, "dt") || !strcmp(type, "ftr") || !strcmp(type, "sldNum"));
        struct node *ts = kid(d->master, "txStyles");
        const struct node *lists[] = {kid(ts, title ? "titleStyle" : ph && !small_ ? "bodyStyle" : "otherStyle"), way(ms, "txBody/lstStyle"), way(ls, "txBody/lstStyle")};
        struct tl base = {.size = 18, .color = as_long(color_of(way(style, "fontRef")).c), .face = title ? face_big : face_small, .lines = 1};
        if (!kid(style, "fontRef")) {
            struct node *dk = kid(scheme, att(cmap, "tx1") ? att(cmap, "tx1") : "dk1"), *q = dk ? dk->down : NULL;
            while (q && !q->name) q = q->next;
            long v = q ? rgb_of(att(q, is(q, "sysClr") ? "lastClr" : "val")) : 0;
            base.color = v < 0 ? 0 : v;
        }
        const char *a = att(way(ls, "txBody/bodyPr"), "anchor");
        if (!a) a = att(way(ms, "txBody/bodyPr"), "anchor");
        words_in(cr, body, p, base, lists, 3, a ? !strcmp(a, "ctr") ? 1 : !strcmp(a, "b") ? 2 : 0 : 0);
    }
    cairo_restore(cr);
}
static void draw_table(cairo_t *cr, const struct node *t, struct place p, const char *from) {
    double w[40], y = p.y, all = 0;
    int n = 0;
    for (struct node *g = kid(t, "tblGrid") ? kid(t, "tblGrid")->down : NULL; g && n < 40; g = g->next)
        if (is(g, "gridCol")) all += w[n++] = PT(num(att(g, "w"), 0));
    if (!n || all <= 0) return;
    bool first = att(kid(t, "tblPr"), "firstRow") != NULL;
    struct ink_ head = color_of(&(struct node){.down = &(struct node){.name = (char *)"schemeClr", .att = (char *[]){(char *)"val", (char *)"accent1", NULL}}});
    int row = 0;
    for (struct node *r = t->down; r; r = r->next) {
        if (!is(r, "tr")) continue;
        double h = PT(num(att(r, "h"), 370840)), x = p.x;
        int c = 0;
        for (struct node *q = r->down; q && c < n; q = q->next) {
            if (!is(q, "tc")) continue;
            struct place at = {x, y, w[c], h, 0, true, false, false};
            cairo_rectangle(cr, x, y, w[c], h);
            if (!fill(cr, kid(q, "tcPr"), at, from, NULL)) {
                use(cr, first && !row ? head.c : blend(head.c, (struct rgb){1, 1, 1}, row % 2 ? .82f : .92f), 1);
                cairo_fill_preserve(cr);
            }
            use(cr, (struct rgb){1, 1, 1}, 1);
            cairo_set_line_width(cr, 1);
            cairo_stroke(cr);
            struct tl base = {.size = 18, .color = first && !row ? 0xffffff : 0, .face = face_small, .lines = 1, .how = first && !row ? T_BOLD : 0};
            words_in(cr, kid(q, "txBody"), at, base, NULL, 0, 0);
            x += w[c++];
        }
        y += h, row++;
    }
}
static void draw_tree(cairo_t *cr, const struct deck_slide *d, const struct node *t, const char *from, bool top, int deep) {
    for (struct node *s = t && deep < 12 ? t->down : NULL; s; s = s->next) {
        if (is(s, "sp") || is(s, "cxnSp")) draw_shape(cr, d, s, from, top);
        else if (is(s, "pic")) {
            struct node *pr = kid(s, "spPr"), *f = kid(s, "blipFill");
            struct place p = place_of(kid(pr, "xfrm"));
            if (!p.ok) p = place_of(way(seat(way(d->lay, "cSld/spTree"), way(s, "nvPicPr/nvPr/ph"), false), "spPr/xfrm"));
            cairo_save(cr);
            if (p.turn) {
                cairo_translate(cr, p.x + p.w / 2, p.y + p.h / 2);
                cairo_rotate(cr, p.turn / 60000.0 * M_PI / 180);
                cairo_translate(cr, -p.x - p.w / 2, -p.y - p.h / 2);
            }
            outline(cr, pr, p);
            lay_picture(cr, picture(rel(from, att(kid(f, "blip"), "r:embed"))), p, kid(f, "srcRect"));
            outline(cr, pr, p);
            edge(cr, pr, NULL);
            cairo_new_path(cr);
            cairo_restore(cr);
        } else if (is(s, "grpSp")) {
            struct node *x = way(s, "grpSpPr/xfrm"), *o = kid(x, "chOff"), *e = kid(x, "chExt");
            struct place p = place_of(x);
            double cw = PT(num(att(e, "cx"), 0)), ch = PT(num(att(e, "cy"), 0));
            cairo_save(cr);
            if (p.ok && cw > 0 && ch > 0) {
                cairo_translate(cr, p.x, p.y);
                cairo_scale(cr, p.w / cw, p.h / ch);
                cairo_translate(cr, -PT(num(att(o, "x"), 0)), -PT(num(att(o, "y"), 0)));
            }
            draw_tree(cr, d, s, from, top, deep + 1);
            cairo_restore(cr);
        } else if (is(s, "graphicFrame")) {
            struct place p = place_of(kid(s, "xfrm"));
            struct node *tb = way(s, "graphic/graphicData/tbl");
            if (tb) draw_table(cr, tb, p, from);
            else if (p.ok) {                                     // a chart or a diagram: where it is
                cairo_rectangle(cr, p.x, p.y, p.w, p.h);
                use(cr, (struct rgb){.5f, .5f, .55f}, .14);
                cairo_fill(cr);
                struct block b = {.size = 16, .weight = 500, .color = 0x808088, .align = 1, .text = (char *)(find(s, "chart") ? "Chart" : "Diagram"), .face = face_small};
                b.n = (unsigned)strlen(b.text);
                PangoLayout *l = rich_lay(cr, &b, p.w);
                use(cr, (struct rgb){.5f, .5f, .54f}, 1);
                cairo_move_to(cr, p.x, p.y + p.h / 2 - 10);
                pango_cairo_show_layout(cr, l);
                g_object_unref(l);
            }
        } else if (is(s, "AlternateContent")) draw_tree(cr, d, kid(s, "Choice"), from, top, deep + 1);
    }
}
static void slide_ready(struct deck_slide *d) {
    if (d->t) return;
    d->t = tree(d->p)->down;
    static struct { struct part *p; struct node *t; } had[64];
    static int n;
    struct part *q[] = {d->lp = rel_kind(d->p->name, "/slideLayout"), NULL, NULL};
    q[1] = d->mp = d->lp ? rel_kind(d->lp->name, "/slideMaster") : NULL;
    q[2] = d->mp ? rel_kind(d->mp->name, "/theme") : NULL;
    struct node **to[] = {&d->lay, &d->master, &d->theme};
    for (int i = 0; i < 3; i++) {
        if (!q[i]) continue;
        for (int k = 0; k < n; k++)
            if (had[k].p == q[i]) *to[i] = had[k].t;
        if (*to[i]) continue;
        for (*to[i] = tree(q[i])->down; *to[i] && !(*to[i])->name;) *to[i] = (*to[i])->next;
        if (n < 64) had[n].p = q[i], had[n++].t = *to[i];
    }
}
static bool pptx_draw(int i, cairo_t *cr, double w, double h) {
    struct deck_slide *d = &slides[i];
    slide_ready(d);
    while (d->t && !d->t->name) d->t = d->t->next;
    if (!d->t) return true;
    cairo_scale(cr, w / sw, h / sh);
    scheme = way(d->theme, "themeElements/clrScheme"), cmap = kid(d->master, "clrMap");
    const char *a = att(way(d->theme, "themeElements/fontScheme/majorFont/latin"), "typeface"), *b = att(way(d->theme, "themeElements/fontScheme/minorFont/latin"), "typeface");
    snprintf(face_big, sizeof face_big, "%.30s, Carlito, Liberation Sans, sans-serif", a && *a ? a : "Calibri");
    snprintf(face_small, sizeof face_small, "%.30s, Carlito, Liberation Sans, sans-serif", b && *b ? b : "Calibri");
    struct place all = {0, 0, sw, sh, 0, true, false, false};
    const struct { struct node *k; struct part *p; } floor_[] = {{d->t, d->p}, {d->lay, d->lp}, {d->master, d->mp}};
    for (int k = 0; k < 3; k++) {
        struct node *bg = way(floor_[k].k, "cSld/bg");
        if (!bg) continue;
        cairo_rectangle(cr, 0, 0, sw, sh);
        if (kid(bg, "bgPr")) fill(cr, kid(bg, "bgPr"), all, floor_[k].p->name, NULL);
        else {
            struct ink_ c = color_of(kid(bg, "bgRef"));
            use(cr, c.c, c.a);
            cairo_fill(cr);
        }
        cairo_new_path(cr);
        break;
    }
    const char *m = att(d->t, "showMasterSp"), *lm = att(d->lay, "showMasterSp");
    if (!(m && *m == '0')) {
        if (!(lm && *lm == '0')) draw_tree(cr, d, way(d->master, "cSld/spTree"), d->mp ? d->mp->name : "", false, 0);
        draw_tree(cr, d, way(d->lay, "cSld/spTree"), d->lp ? d->lp->name : "", false, 0);
    }
    draw_tree(cr, d, way(d->t, "cSld/spTree"), d->p->name, true, 0);
    return true;
}
static void slide_words(void) { P.b = B, P.paper = true, P.exact = true, P.zoom = 1, snprintf(P.face, sizeof P.face, "Carlito, Liberation Sans, sans-serif"); }
_Noreturn static void pptx(void) {
    struct node *d = kid(tree(part("ppt/presentation.xml")), "presentation"), *z = kid(d, "sldSz"), *list = kid(d, "sldIdLst");
    sw = PT(num(att(z, "cx"), 12192000)), sh = PT(num(att(z, "cy"), 6858000));
    if (sw < 10 || sh < 10) fail("It looks damaged");
    int n = 0;
    for (struct node *k = list ? list->down : NULL; k; k = k->next) {
        struct part *p = is(k, "sldId") ? rel("ppt/presentation.xml", att(k, "r:id")) : NULL;
        if (!p) continue;
        if (!(slides = realloc(slides, (size_t)(n + 1) * sizeof *slides))) _exit(1);
        slides[n++] = (struct deck_slide){.p = p};
    }
    if (!n) fail("It has no slides");
    slide_words();
    struct stack s = {.b = B, .n = n, .w = sw, .h = sh, .one = "slide", .draw = pptx_draw};
    pages_show(&s);
}

// ---- OpenDocument slides and drawings
static struct node **odp_pages, *odp_masters;
static double pt(const char *s, double other) { return s ? len_px(s, other / .75) * .75 : other; }
static struct node *graphic(const struct node *k) {
    const char *a = att(k, "presentation:style-name"), *b = att(k, "draw:style-name");
    struct node *s = a ? odf_style(a, "presentation") : NULL;
    return s ? s : odf_style(b, "graphic");
}
static const char *graphic_att(const struct node *k, const char *name) {
    struct node *s = graphic(k);
    for (int i = 0; s && i < 10; i++) {
        const char *v = att(kid(s, "graphic-properties"), name);
        if (v) return v;
        const char *up = att(s, "parent-style-name"), *f = att(s, "family");
        s = up ? odf_style(up, f) : NULL;
    }
    return NULL;
}
static void odp_paras(struct pile *q, const struct node *body, struct look l, int depth, const char *mark, int deep) {
    for (struct node *k = body && deep < 30 ? body->down : NULL; k && q->n < 120; k = k->next) {
        if (is(k, "p") || is(k, "h")) {
            struct look m = l;
            odf_dress(&m, att(k, "style-name"), "paragraph", 0);
            struct block *b = &q->k[q->n];
            *b = (struct block){.size = m.size, .weight = 400, .color = m.color < 0 ? 0 : m.color, .align = m.align, .indent = depth ? 18.f * (float)depth : 0, .lines = 1};
            if (depth) b->pw = -14, snprintf(b->mark, sizeof b->mark, "%s", mark ? mark : ""), mark = NULL;
            odf_words(b, k, m, 0);
            for (unsigned i = 0; i < b->nruns; i++)
                if (b->runs[i].size > 0 && (i == 0 || b->runs[i].size > b->size)) b->size = b->runs[i].size;
            q->gap[q->n++] = m.before;
        } else if (is(k, "list")) odp_paras(q, k, l, depth + 1, "•", deep + 1);
        else if (is(k, "list-item") || is(k, "list-header")) odp_paras(q, k, l, depth, "•", deep + 1);
    }
}
static cairo_surface_t *odp_fill_picture(const char *name) {
    for (struct node *k = odf_named && name ? odf_named->down : NULL; k; k = k->next)
        if (is(k, "fill-image") && att(k, "draw:name") && !strcmp(att(k, "draw:name"), name)) return picture(part_from("styles.xml", att(k, "href")));
    return NULL;
}
static void odp_shapes(cairo_t *cr, const struct node *page, bool top, int deep) {
    for (struct node *k = page && deep < 12 ? page->down : NULL; k; k = k->next) {
        if (is(k, "g")) {
            odp_shapes(cr, k, top, deep + 1);
            continue;
        }
        if (!k->name || is(k, "notes") || (!top && att(k, "presentation:class"))) continue;
        bool line = is(k, "line") || is(k, "connector");
        double x = pt(att(k, line ? "svg:x1" : "svg:x"), 0), y = pt(att(k, line ? "svg:y1" : "svg:y"), 0);
        struct place p = {x, y, line ? pt(att(k, "svg:x2"), x) - x : pt(att(k, "svg:width"), 0), line ? pt(att(k, "svg:y2"), y) - y : pt(att(k, "svg:height"), 0), 0, true, false, false};
        const char *f = graphic_att(k, "draw:fill"), *c = graphic_att(k, "draw:fill-color"), *s = graphic_att(k, "draw:stroke"), *sc = graphic_att(k, "svg:stroke-color");
        if (line) cairo_move_to(cr, p.x, p.y), cairo_line_to(cr, p.x + p.w, p.y + p.h);
        else if (is(k, "ellipse") || is(k, "circle") || (kid(k, "enhanced-geometry") && att(kid(k, "enhanced-geometry"), "type") && !strcmp(att(kid(k, "enhanced-geometry"), "type"), "ellipse"))) {
            cairo_save(cr);
            cairo_translate(cr, p.x + p.w / 2, p.y + p.h / 2), cairo_scale(cr, MAX(.01, p.w / 2), MAX(.01, p.h / 2));
            cairo_new_path(cr), cairo_arc(cr, 0, 0, 1, 0, 2 * M_PI);
            cairo_restore(cr);
        } else cairo_rectangle(cr, p.x, p.y, p.w, p.h);
        bool shape = is(k, "custom-shape") || is(k, "rect") || is(k, "ellipse") || is(k, "circle") || is(k, "frame");
        if (shape && c && (f ? !strcmp(f, "solid") : !is(k, "frame"))) {
            long v = rgb_of(c);
            use(cr, (struct rgb){(float)(v >> 16 & 255) / 255, (float)(v >> 8 & 255) / 255, (float)(v & 255) / 255}, num(graphic_att(k, "draw:opacity"), 100) / 100);
            cairo_fill_preserve(cr);
        }
        if (shape && f && !strcmp(f, "bitmap")) {
            cairo_path_t *was = cairo_copy_path(cr);
            lay_picture(cr, odp_fill_picture(graphic_att(k, "fill-image-name")), p, NULL);
            cairo_new_path(cr), cairo_append_path(cr, was), cairo_path_destroy(was);
        }
        if ((shape || line) && (line || (s && strcmp(s, "none"))) && (!is(k, "frame") || (s && strcmp(s, "none") && sc))) {
            long v = MAX(0, rgb_of(sc));
            use(cr, (struct rgb){(float)(v >> 16 & 255) / 255, (float)(v >> 8 & 255) / 255, (float)(v & 255) / 255}, 1);
            cairo_set_line_width(cr, MAX(.6, pt(graphic_att(k, "svg:stroke-width"), .6)));
            cairo_stroke_preserve(cr);
        }
        struct node *im = kid(k, "image"), *tb = kid(k, "text-box");
        if (im) lay_picture(cr, picture(part_from("content.xml", att(im, "href"))), p, NULL);
        cairo_new_path(cr);
        const struct node *words = tb ? tb : is(k, "custom-shape") || is(k, "rect") || is(k, "ellipse") ? k : NULL;
        if (words) {
            static struct pile q;
            struct look l = {.color = -1, .size = 18};
            const char *a = att(k, "presentation:style-name");
            if (a) odf_dress(&l, a, "presentation", 0);
            else odf_dress(&l, att(k, "draw:style-name"), "graphic", 0);
            // in OpenDocument these come in px of 1/96 in; a slide here is in points
            odp_paras(&q, words, l, 0, NULL, 0);
            for (int i = 0; i < q.n; i++) {
                q.k[i].size *= .75f, q.gap[i] *= .75;
                for (unsigned r = 0; r < q.k[i].nruns; r++) q.k[i].runs[r].size *= .75f;
            }
            const char *v = graphic_att(k, "textarea-vertical-align");
            pile_show(cr, &q, p, v && !strcmp(v, "middle") ? 1 : v && !strcmp(v, "bottom") ? 2 : 0, 7, 3.6, 1);
        }
    }
}
static bool odp_ground(cairo_t *cr, const char *style) {
    struct node *s = odf_style(style, "drawing-page"), *d = kid(s, "drawing-page-properties");
    const char *f = att(d, "draw:fill"), *c = att(d, "draw:fill-color");
    if (d && f && !strcmp(f, "bitmap") && odp_fill_picture(att(d, "fill-image-name"))) {
        cairo_rectangle(cr, 0, 0, sw, sh);
        lay_picture(cr, odp_fill_picture(att(d, "fill-image-name")), (struct place){0, 0, sw, sh, 0, true, false, false}, NULL);
        cairo_new_path(cr);
        return true;
    }
    if (!d || !c || !f || strcmp(f, "solid")) return false;
    long v = MAX(0, rgb_of(c));
    use(cr, (struct rgb){(float)(v >> 16 & 255) / 255, (float)(v >> 8 & 255) / 255, (float)(v & 255) / 255}, 1);
    cairo_paint(cr);
    return true;
}
static bool odp_draw(int i, cairo_t *cr, double w, double h) {
    cairo_scale(cr, w / sw, h / sh);
    struct node *p = odp_pages[i], *m = NULL, *own = odf_auto;
    const char *n = att(p, "master-page-name");
    for (struct node *k = odp_masters ? odp_masters->down : NULL; k && n; k = k->next)
        if (is(k, "master-page") && att(k, "style:name") && !strcmp(att(k, "style:name"), n)) m = k;
    static struct node *master_auto;
    if (!master_auto) master_auto = kid(odp_masters ? odp_masters->up : NULL, "automatic-styles");
    bool done = odp_ground(cr, att(p, "draw:style-name"));
    odf_auto = master_auto;
    if (!done && m) odp_ground(cr, att(m, "draw:style-name"));
    if (m) odp_shapes(cr, m, false, 0);
    odf_auto = own;
    odp_shapes(cr, p, true, 0);
    return true;
}
_Noreturn static void odp(void) {
    struct node *body = odf_open(), *in = kid(body, "presentation") ? kid(body, "presentation") : kid(body, "drawing");
    struct node *s = odf_named ? odf_named->up : NULL, *z = NULL;
    odp_masters = kid(s, "master-styles");
    int n = 0;
    for (struct node *k = in->down; k; k = k->next)
        if (is(k, "page")) {
            if (!(odp_pages = realloc(odp_pages, (size_t)(n + 1) * sizeof *odp_pages))) _exit(1);
            odp_pages[n++] = k;
        }
    if (!n) fail("It has no slides");
    // the size: the page layout its master names
    const char *mn = att(odp_pages[0], "master-page-name"), *ln = NULL;
    for (struct node *k = odp_masters ? odp_masters->down : NULL; k; k = k->next)
        if (is(k, "master-page") && (!mn || !att(k, "style:name") || !strcmp(att(k, "style:name"), mn))) ln = att(k, "page-layout-name");
    for (struct node *k = kid(s, "automatic-styles") ? kid(s, "automatic-styles")->down : NULL; k; k = k->next)
        if (is(k, "page-layout") && (!z || (ln && att(k, "style:name") && !strcmp(att(k, "style:name"), ln)))) z = kid(k, "page-layout-properties");
    sw = pt(att(z, "fo:page-width"), 793.7), sh = pt(att(z, "fo:page-height"), 446.5);
    if (sw < 10 || sh < 10) fail("It looks damaged");
    slide_words();
    struct stack st = {.b = B, .n = n, .w = sw, .h = sh, .one = kid(body, "presentation") ? "slide" : "page", .draw = odp_draw};
    pages_show(&st);
}
