// toml.c - a small, strict TOML subset parser (see toml.h). Bounded: 256 KB of text, 2048 keys, 64-deep
// arrays are not supported (one level of arrays only), strings up to 4 KB. Never reads past `len`.
// SPDX-License-Identifier: MIT
#include "toml.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_TEXT (256 * 1024)
#define MAX_KEYS 2048
#define MAX_STR 4096
#define MAX_ARR 64

struct ps {
    const char *p, *end;
    int line;
    struct tdoc *doc;
    char table[160];
};

static bool fail(struct ps *s, const char *fmt, ...) {
    if (s->doc->err[0]) return false;
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(s->doc->err, sizeof s->doc->err, fmt, ap);
    va_end(ap);
    s->doc->err_line = s->line;
    return false;
}

static bool at_end(struct ps *s) { return s->p >= s->end; }
static int peek(struct ps *s) { return at_end(s) ? -1 : (unsigned char)*s->p; }

static void skip_ws(struct ps *s) {  // spaces and tabs only
    while (!at_end(s) && (*s->p == ' ' || *s->p == '\t')) s->p++;
}
static void skip_comment(struct ps *s) {
    if (peek(s) == '#')
        while (!at_end(s) && *s->p != '\n') s->p++;
}
// whitespace, newlines and comments (inside arrays)
static void skip_all(struct ps *s) {
    for (;;) {
        skip_ws(s);
        skip_comment(s);
        if (peek(s) == '\r') {
            s->p++;
            continue;
        }
        if (peek(s) == '\n') {
            s->p++;
            s->line++;
            continue;
        }
        break;
    }
}
// end of a key/value or table line: optional comment, then newline or EOF
static bool end_of_line(struct ps *s) {
    skip_ws(s);
    skip_comment(s);
    if (peek(s) == '\r') s->p++;
    if (at_end(s)) return true;
    if (*s->p == '\n') {
        s->p++;
        s->line++;
        return true;
    }
    return fail(s, "unexpected '%c' after the value (one key = value per line)", *s->p);
}

static bool is_bare(int c) { return c >= 0 && (isalnum(c) || c == '_' || c == '-'); }

static void utf8_put(char *buf, size_t *n, unsigned cp) {
    if (cp < 0x80) buf[(*n)++] = (char)cp;
    else if (cp < 0x800) {
        buf[(*n)++] = (char)(0xC0 | (cp >> 6));
        buf[(*n)++] = (char)(0x80 | (cp & 0x3F));
    } else if (cp < 0x10000) {
        buf[(*n)++] = (char)(0xE0 | (cp >> 12));
        buf[(*n)++] = (char)(0x80 | ((cp >> 6) & 0x3F));
        buf[(*n)++] = (char)(0x80 | (cp & 0x3F));
    } else {
        buf[(*n)++] = (char)(0xF0 | (cp >> 18));
        buf[(*n)++] = (char)(0x80 | ((cp >> 12) & 0x3F));
        buf[(*n)++] = (char)(0x80 | ((cp >> 6) & 0x3F));
        buf[(*n)++] = (char)(0x80 | (cp & 0x3F));
    }
}

// "basic" (with escapes) or 'literal' single-line string; *out malloc'd
static bool parse_string(struct ps *s, char **out) {
    int q = peek(s);
    s->p++;
    char *buf = malloc(MAX_STR + 8);
    if (!buf) return fail(s, "out of memory");
    size_t n = 0;
    for (;;) {
        if (at_end(s) || *s->p == '\n') {
            free(buf);
            return fail(s, "string not closed on this line");
        }
        int c = (unsigned char)*s->p++;
        if (c == q) break;
        if (n >= MAX_STR) {
            free(buf);
            return fail(s, "string longer than %d bytes", MAX_STR);
        }
        if (q == '"' && c == '\\') {
            if (at_end(s)) break;
            int e = (unsigned char)*s->p++;
            switch (e) {
            case 'n': buf[n++] = '\n'; break;
            case 't': buf[n++] = '\t'; break;
            case 'r': buf[n++] = '\r'; break;
            case '"': buf[n++] = '"'; break;
            case '\\': buf[n++] = '\\'; break;
            case 'u':
            case 'U': {
                int digits = e == 'u' ? 4 : 8;
                unsigned cp = 0;
                for (int i = 0; i < digits; i++) {
                    if (at_end(s) || !isxdigit((unsigned char)*s->p)) {
                        free(buf);
                        return fail(s, "bad \\%c escape", e);
                    }
                    char h = *s->p++;
                    cp = cp * 16 + (unsigned)(isdigit((unsigned char)h) ? h - '0' : (tolower((unsigned char)h) - 'a' + 10));
                }
                if (cp == 0 || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
                    free(buf);
                    return fail(s, "invalid unicode escape");
                }
                utf8_put(buf, &n, cp);
                break;
            }
            default:
                free(buf);
                return fail(s, "unknown escape \\%c", e);
            }
            continue;
        }
        if (c < 0x20 && c != '\t') {
            free(buf);
            return fail(s, "control character in a string");
        }
        buf[n++] = (char)c;
    }
    buf[n] = 0;
    *out = buf;
    return true;
}

// one key segment: bare or quoted; appended to dst (with a '.' if dst isn't empty)
static bool parse_key_part(struct ps *s, char *dst, size_t dn) {
    char part[160];
    if (peek(s) == '"' || peek(s) == '\'') {
        char *str = NULL;
        if (!parse_string(s, &str)) return false;
        if (!str[0] || strlen(str) >= sizeof part) {
            free(str);
            return fail(s, "empty or too long quoted key");
        }
        snprintf(part, sizeof part, "%s", str);
        free(str);
    } else {
        size_t n = 0;
        while (is_bare(peek(s)) && n + 1 < sizeof part) part[n++] = *s->p++;
        part[n] = 0;
        if (!n) return fail(s, at_end(s) ? "expected a key" : "expected a key, found '%c'", at_end(s) ? ' ' : *s->p);
    }
    size_t used = strlen(dst);
    if (used + strlen(part) + 2 > dn) return fail(s, "key too long");
    if (used) strcat(dst, ".");
    strcat(dst, part);
    return true;
}

static bool parse_dotted_key(struct ps *s, char *dst, size_t dn) {
    for (;;) {
        skip_ws(s);
        if (!parse_key_part(s, dst, dn)) return false;
        skip_ws(s);
        if (peek(s) != '.') return true;
        s->p++;
    }
}

static bool parse_value(struct ps *s, struct tval *v, int depth);

static bool parse_number(struct ps *s, struct tval *v) {
    char num[64];
    size_t n = 0;
    while (!at_end(s) && n + 1 < sizeof num && (isalnum((unsigned char)*s->p) || *s->p == '+' || *s->p == '-' || *s->p == '.' || *s->p == '_')) {
        if (*s->p != '_') num[n++] = *s->p;
        s->p++;
    }
    num[n] = 0;
    char *e;
    bool flt = strpbrk(num, ".eE") != NULL;
    double d = strtod(num, &e);
    if (!n || *e) return fail(s, "not a value: '%s' (strings need quotes)", num);
    v->t = flt ? TV_FLOAT : TV_INT;
    v->d = d;
    return true;
}

static bool parse_value(struct ps *s, struct tval *v, int depth) {
    memset(v, 0, sizeof *v);
    int c = peek(s);
    if (c == '"' || c == '\'') {
        if (s->p + 2 < s->end && s->p[1] == c && s->p[2] == c) return fail(s, "multi-line strings are not supported");
        v->t = TV_STR;
        return parse_string(s, &v->s);
    }
    if (c == '[') {
        if (depth > 0) return fail(s, "nested arrays are not supported");
        s->p++;
        v->t = TV_ARR;
        v->arr = calloc(MAX_ARR, sizeof *v->arr);
        if (!v->arr) return fail(s, "out of memory");
        for (;;) {
            skip_all(s);
            if (peek(s) == ']') {
                s->p++;
                return true;
            }
            if (v->n >= MAX_ARR) return fail(s, "array longer than %d", MAX_ARR);
            if (!parse_value(s, &v->arr[v->n], depth + 1)) return false;
            v->n++;
            skip_all(s);
            if (peek(s) == ',') {
                s->p++;
                continue;
            }
            if (peek(s) == ']') {
                s->p++;
                return true;
            }
            return fail(s, "expected ',' or ']' in the array");
        }
    }
    if (c == '{') return fail(s, "inline tables are not supported (use a [table])");
    if (s->end - s->p >= 4 && !strncmp(s->p, "true", 4) && !is_bare(s->end - s->p > 4 ? (unsigned char)s->p[4] : -1)) {
        s->p += 4;
        v->t = TV_BOOL;
        v->b = true;
        return true;
    }
    if (s->end - s->p >= 5 && !strncmp(s->p, "false", 5) && !is_bare(s->end - s->p > 5 ? (unsigned char)s->p[5] : -1)) {
        s->p += 5;
        v->t = TV_BOOL;
        v->b = false;
        return true;
    }
    if (c == '+' || c == '-' || c == '.' || (c >= '0' && c <= '9') || c == 'i' || c == 'n') return parse_number(s, v);
    if (c < 0 || c == '\n') return fail(s, "missing value after '='");
    return fail(s, "not a value (strings need quotes): '%c'", c);
}

bool toml_parse(const char *text, size_t len, struct tdoc *doc) {
    memset(doc, 0, sizeof *doc);
    struct ps s = {text, text + len, 1, doc, ""};
    if (len > MAX_TEXT) return fail(&s, "file larger than %d KB", MAX_TEXT / 1024);
    if (len >= 3 && (unsigned char)text[0] == 0xEF && (unsigned char)text[1] == 0xBB && (unsigned char)text[2] == 0xBF) s.p += 3;
    for (;;) {
        skip_all(&s);
        if (at_end(&s)) break;
        if (*s.p == '[') {
            s.p++;
            if (peek(&s) == '[') return fail(&s, "arrays of tables ([[...]]) are not supported");
            s.table[0] = 0;
            if (!parse_dotted_key(&s, s.table, sizeof s.table)) return false;
            skip_ws(&s);
            if (peek(&s) != ']') return fail(&s, "expected ']' to close the table name");
            s.p++;
            if (!end_of_line(&s)) return false;
            continue;
        }
        if (doc->n >= MAX_KEYS) return fail(&s, "more than %d keys", MAX_KEYS);
        char key[192];
        snprintf(key, sizeof key, "%s", s.table);
        int line = s.line;
        if (!parse_dotted_key(&s, key, sizeof key)) return false;
        skip_ws(&s);
        if (peek(&s) != '=') return fail(&s, "expected '=' after the key");
        s.p++;
        skip_ws(&s);
        struct tval v;
        if (!parse_value(&s, &v, 0)) {
            tval_free(&v);
            return false;
        }
        for (int i = 0; i < doc->n; i++)
            if (!strcmp(doc->kv[i].key, key)) {
                tval_free(&v);
                return fail(&s, "'%s' is set twice", key);
            }
        if (doc->n == doc->cap) {
            int nc = doc->cap ? doc->cap * 2 : 32;
            struct tkv *nk = realloc(doc->kv, sizeof *nk * nc);
            if (!nk) {
                tval_free(&v);
                return fail(&s, "out of memory");
            }
            doc->kv = nk;
            doc->cap = nc;
        }
        struct tkv *kv = &doc->kv[doc->n++];
        snprintf(kv->key, sizeof kv->key, "%s", key);
        kv->v = v;
        kv->line = line;
        if (!end_of_line(&s)) return false;
    }
    return true;
}

void tval_free(struct tval *v) {
    if (v->t == TV_STR) free(v->s);
    if (v->t == TV_ARR && v->arr) {
        for (int i = 0; i < v->n; i++) tval_free(&v->arr[i]);
        free(v->arr);
    }
    memset(v, 0, sizeof *v);
}

void toml_free(struct tdoc *doc) {
    for (int i = 0; i < doc->n; i++) tval_free(&doc->kv[i].v);
    free(doc->kv);
    doc->kv = NULL;
    doc->n = doc->cap = 0;
}

const char *tval_type_name(enum tval_type t) {
    return t == TV_STR ? "a string" : t == TV_INT ? "a whole number" : t == TV_FLOAT ? "a number" : t == TV_BOOL ? "true/false" : "a list";
}
