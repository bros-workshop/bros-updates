// test/toml_fuzz.c - throws random and mutated inputs at the TOML reader (build with ASan/UBSan: make fuzz).
// Never installed. SPDX-License-Identifier: MIT
#include "toml.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint64_t rs = 0x9e3779b97f4a7c15ull;
static uint32_t rnd(void) {
    rs ^= rs << 13;
    rs ^= rs >> 7;
    rs ^= rs << 17;
    return (uint32_t)rs;
}

static const char *SEEDS[] = {
    "preset = \"neon\"\n[look]\nbands = \"glass\"\n[clock]\nstyle = 'glitch'\nseconds = true\n",
    "[colors]\nrainbow = [\"#ff0000\", \"#00ff00\",\n  \"#0000ff\", ] # comment\naccent = \"#38d9de\"\n",
    "[outputs.\"DP-1\"]\nbackground = \"rainglass\"\n[crt]\nbloom = 0.5\naberration = 1e-1\n",
    "a.b.c = \"\\u00e9\\t\\\"x\\\"\"\n[x]\ny = -12_000\nz = +3.5\n",
    "[text]\ncopy = \"plain\"\nprompt = \"let yourself in \\u2728 {tries} {time}\"\ncaps = 'caps lock is on. no cap.'\n"
    "success = \"welcome home, bro\"\n[fonts]\npair = \"orbitron\"\nlabel_case = \"as-written\"\n[crt]\nlevel = \"medium\"\n",
};

int main(int argc, char **argv) {
    int iters = argc > 1 ? atoi(argv[1]) : 20000;
    char buf[4096];
    int ok = 0, bad = 0;
    for (int it = 0; it < iters; it++) {
        size_t n;
        if (it % 3 == 0) {  // pure noise from a TOML-ish alphabet
            static const char AL[] = "ab=[]{}\"'\\#.,\n \t-+_0123456789eEtruefalsu\xc3\xa9";
            n = rnd() % 600;
            for (size_t i = 0; i < n; i++) buf[i] = AL[rnd() % (sizeof AL - 1)];
        } else {  // a seed with mutations: flips, deletions, duplications, truncation
            const char *s = SEEDS[rnd() % (sizeof SEEDS / sizeof SEEDS[0])];
            n = strlen(s);
            memcpy(buf, s, n);
            int muts = 1 + rnd() % 8;
            for (int m = 0; m < muts && n > 0; m++) {
                size_t at = rnd() % n;
                switch (rnd() % 4) {
                case 0: buf[at] = (char)(rnd() & 0xff); break;
                case 1: memmove(buf + at, buf + at + 1, n - at - 1); n--; break;
                case 2:
                    if (n + 8 < sizeof buf) {
                        memmove(buf + at + 8, buf + at, n - at);
                        memcpy(buf + at, "\"[\\u12\n", 8 > n - at ? n - at : 8);
                        n += 8;
                    }
                    break;
                default: n = at; break;
                }
            }
        }
        struct tdoc d;
        if (toml_parse(buf, n, &d)) ok++;
        else bad++;
        toml_free(&d);
    }
    printf("toml fuzz: %d inputs, %d parsed, %d rejected, no crash\n", iters, ok, bad);
    return 0;
}
