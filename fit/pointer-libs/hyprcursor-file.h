// SPDX-License-Identifier: MIT
#pragma once
#include <stdio.h>

// Opens the pointer `name` of the theme folder `theme_dir` from its Hyprcursor files, as an XCursor file in memory
// with the frames of the size nearest to `size`. NULL when the folder has no such pointer, or has XCursor files.
__attribute__ ((visibility ("hidden")))
FILE *hyprcursor_open (const char *theme_dir, const char *name, int size);

// 1 when the theme folder `theme_dir` keeps its pointers as Hyprcursor files only.
__attribute__ ((visibility ("hidden")))
int hyprcursor_has (const char *theme_dir);
