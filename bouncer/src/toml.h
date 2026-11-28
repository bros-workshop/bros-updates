// toml.h - the TOML subset Bouncer's config uses: [tables] and [dotted.tables] (bare or "quoted" names),
// key = string | integer | float | bool | array (of those, may span lines), comments. Strict: any syntax
// error rejects the whole file (the caller reports it and uses the other layers).
// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>

enum tval_type { TV_STR = 0, TV_INT, TV_FLOAT, TV_BOOL, TV_ARR };
struct tval {
    enum tval_type t;
    char *s;                 // TV_STR (UTF-8, unescaped)
    double d;                // TV_INT, TV_FLOAT
    bool b;
    struct tval *arr;        // TV_ARR
    int n;
};
struct tkv {
    char key[192];           // full dotted path, e.g. "clock.style", "outputs.DP-1.background"
    struct tval v;
    int line;
};
struct tdoc {
    struct tkv *kv;
    int n, cap;
    char err[200];
    int err_line;
};

bool toml_parse(const char *text, size_t len, struct tdoc *doc);  // false: doc->err / err_line say why
void toml_free(struct tdoc *doc);
void tval_free(struct tval *v);
const char *tval_type_name(enum tval_type t);
