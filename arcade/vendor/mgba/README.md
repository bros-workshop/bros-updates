# mGBA 0.10.5 for BrOS Arcade

These are the Linux GB and GBA cores from [Debian’s upstream source repack](https://deb.debian.org/debian/pool/main/m/mgba/mgba_0.10.5+dfsg.orig.tar.xz)
`mgba_0.10.5+dfsg.orig.tar.xz`, 7,660,860 bytes, SHA-256
`8aee6705d2dd0fa1cbfdba2c2c475f630001d855b384849a1a6288e9aa376680`.
The digest matched Debian’s source description. Its signature was not checked.

Arcade’s [Makefile](../../Makefile) compiles 76 C files and 104 headers directly.
The link uses mGBA’s software renderers, built-in startup code, memory files and
blip_buf. We omitted frontends, other platforms, build tools, tests, media,
networking, debugger, scripting, FFmpeg and unused utilities. The two local
changes remove the inih include and INI readers from `src/util/configuration.c`
(Arcade sets options in memory) and make `dotPoint` const in `src/util/vfs.c`.

To refresh, verify the new repack, unpack it separately and copy the same relative
paths, including both license texts. Reapply those two edits. Build in a fresh
directory with `make -C arcade -j2` and run the guarded Arcade and player tests.
For source changes, compare the linker map with the objects in `build/mgba` and
the compiler’s `.d` files with the headers here. Add required inputs, drop unused
ones, and update the counts, digest and [notices](../../LICENSES.md).
