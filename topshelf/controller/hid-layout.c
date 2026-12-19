// SPDX-License-Identifier: GPL-2.0
/*
 * hid-layout: attach a prebuilt HID-BPF face-button swap to one HID device, then exit. Nothing stays running: the
 * kernel keeps the program while its link is pinned in bpffs, and drops it when the pin is removed.
 *   hid-layout add <sysname>      run by udev when a HID device appears (sysname like 0005:1D6B:0BB0.0007)
 *   hid-layout remove <sysname>   run by udev when it goes away: drops the pin
 *   hid-layout apply              after a setting change: redo every HID device that is present now
 * Exit codes: 0 done or nothing to do, 1 failed (reason on stderr, which goes to the journal), 2 bad arguments.
 */
#define _GNU_SOURCE
#include <bpf/libbpf.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef ROOT
#define ROOT ""	/* the dry-run test build points this at a fake tree */
#endif
#define SYSFS ROOT "/sys/bus/hid/devices/"
#define PROGS ROOT "/usr/lib/hyprbro/hid-bpf/"
#define LAYOUTS ROOT "/var/lib/bros-controller-layouts"
#define STORE LAYOUTS "/current/controller-layouts.map"	/* "<key> <layout>" lines, written by controller-layout */
#define PINS ROOT "/sys/fs/bpf/hyprbro-hid"
/* bpffs reserves periods. Only the pin name uses a dash, never the HID sysname. */
#define PIN_DIR PINS "/%.14s-%.4s"

static int fail(const char *what, const char *why)
{
	fprintf(stderr, "hid-layout: %s: %s\n", what, why);
	return 1;
}

static int valid(const char *s)	/* BBBB:VVVV:PPPP.IIII, hex digits only */
{
	if (strlen(s) != 19)
		return 0;
	for (int i = 0; i < 19; i++)
		if (i == 4 || i == 9 ? s[i] != ':' : i == 14 ? s[i] != '.' : !isxdigit((unsigned char)s[i]))
			return 0;
	return 1;
}

/* Only the root helper publishes these directories. Skip unsafe files, including
 * non-regular entries, before opening. Pin the chosen file through a revision swap. */
static FILE *open_map(void)
{
	const char *dirs[] = { ROOT "/var", ROOT "/var/lib", LAYOUTS, LAYOUTS "/current" };
	struct stat st;
	int fd;
	FILE *f;
	for (size_t i = 0; i < sizeof dirs / sizeof *dirs; i++)
		if (lstat(dirs[i], &st) || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 07022))
			return NULL;
	if (lstat(STORE, &st) || !S_ISREG(st.st_mode))
		return NULL;
	fd = open(STORE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0)
		return NULL;
	if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 07022) ||
	    st.st_nlink != 1 || st.st_size > 1024 * 1024 || !(f = fdopen(fd, "r"))) {
		close(fd);
		return NULL;
	}
	return f;
}

static int layout_for(const char *key)	/* explicit entry (own key or alias), else the "all" line, else native */
{
	char line[512], k[400], v[32];
	int all = 0, hit = -1, n;
	FILE *f = open_map();

	if (!f)
		return 0;
	while (fgets(line, sizeof line, f))
		if (sscanf(line, "%399s %31s", k, v) == 2) {
			n = !strcmp(v, "swap-ab") ? 1 : !strcmp(v, "swap-both") ? 2 : 0;
			if (!strcmp(k, "all"))
				all = n;
			else if (!strcmp(k, key))
				hit = n;
		}
	fclose(f);
	return hit >= 0 ? hit : all;
}

static void unpin(const char *sys)
{
	char dir[128], link[140];

	snprintf(dir, sizeof dir, PIN_DIR, sys, sys + 15);
	snprintf(link, sizeof link, "%s/link", dir);
	unlink(link);
	rmdir(dir);
}

static int load(const char *sys, const char *prog, int layout)
{
	struct bpf_object *obj;
	struct bpf_map *m, *ops = NULL, *ro = NULL;
	struct bpf_link *link;
	char dir[128], pin[140];
	size_t sz;

#ifdef HL_DRY	/* test build: say what would happen, touch nothing */
	printf("load %s layout %d for %s\n", prog, layout, sys);
	return 0;
#endif
	if (!(obj = bpf_object__open_file(prog, NULL)))
		return fail(prog, "cannot open the program object");
	bpf_object__for_each_map(m, obj) {
		if (bpf_map__type(m) == BPF_MAP_TYPE_STRUCT_OPS)
			ops = m;
		else if (strstr(bpf_map__name(m), ".rodata"))
			ro = m;
	}
	if (!ops || !ro)
		return fail(prog, "not a button-swap program");
	*(int *)bpf_map__initial_value(ops, &sz) = (int)strtol(sys + 15, NULL, 16);	/* hid_id is the first field */
	*(int *)bpf_map__initial_value(ro, &sz) = layout;
	if (bpf_object__load(obj))
		return fail(prog, "the kernel refused the program (see the lines above; a kernel update may have changed HID-BPF)");
	if (!(link = bpf_map__attach_struct_ops(ops)))
		return fail(sys, "could not attach to the device");
	if (mkdir(PINS, 0700) && errno != EEXIST)
		return fail(PINS, strerror(errno));
	snprintf(dir, sizeof dir, PIN_DIR, sys, sys + 15);
	snprintf(pin, sizeof pin, "%s/link", dir);
	if (mkdir(dir, 0700))
		return fail(dir, strerror(errno));
	int err = bpf_link__pin(link, pin);
	if (err) {
		rmdir(dir);
		return fail(pin, strerror(-err));
	}
	return 0;
}

static int add(const char *sys)
{
	char path[160], line[300], uniq[130] = "", key[200], prog[200];
	unsigned bus, vid, pid;
	FILE *f;

	sscanf(sys, "%x:%x:%x", &bus, &vid, &pid);
	if (bus != 3 && bus != 5)
		return 0;
	snprintf(prog, sizeof prog, PROGS "%04x-%04x-%s.bpf.o", vid, pid, bus == 3 ? "usb" : "bt");
	if (access(prog, R_OK))
		return 0;	/* no program for this model: nothing is loaded */
	snprintf(path, sizeof path, SYSFS "%s/uevent", sys);
	if (!(f = fopen(path, "r")))
		return fail(path, "cannot read the device");
	while (fgets(line, sizeof line, f))
		if (!strncmp(line, "HID_UNIQ=", 9))
			sscanf(line + 9, "%127[^\n]", uniq);
	fclose(f);
	for (char *p = uniq; *p; p++) {	/* keys hold only letters, digits and . _ : - (other characters become _); same rule as controller-layout */
		if (bus == 5)
			*p = tolower((unsigned char)*p);
		if (!isalnum((unsigned char)*p) && !strchr("._:-", *p))
			*p = '_';
	}
	if (bus == 5)
		snprintf(key, sizeof key, "bt:%s", uniq);
	else
		snprintf(key, sizeof key, "usb:%04x:%04x:%s", vid, pid, uniq);
	int layout = layout_for(key);
	return layout ? load(sys, prog, layout) : 0;	/* native: nothing is loaded */
}

int main(int argc, char **argv)
{
	if (argc == 3 && valid(argv[2]) && !strcmp(argv[1], "add"))
		return (unpin(argv[2]), add(argv[2]));	/* unpin first: a stale pin from a missed remove */
	if (argc == 3 && valid(argv[2]) && !strcmp(argv[1], "remove"))
		return (unpin(argv[2]), 0);
	if (argc == 2 && !strcmp(argv[1], "apply")) {
		DIR *d = opendir(SYSFS);
		struct dirent *e;
		int rc = 0;

		if (!d)
			return fail(SYSFS, "cannot list HID devices");
		while ((e = readdir(d)))
			if (valid(e->d_name))
				unpin(e->d_name), rc |= add(e->d_name);
		closedir(d);
		return rc;
	}
	fprintf(stderr, "usage: hid-layout add SYSNAME | remove SYSNAME | apply\n");
	return 2;
}
