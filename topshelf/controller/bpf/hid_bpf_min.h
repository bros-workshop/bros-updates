/* SPDX-License-Identifier: GPL-2.0 */
/*
 * hid_bpf_min.h: the few kernel types a BrOS HID-BPF button-swap program needs, written by hand so the build needs
 * neither bpftool nor a running kernel. Copied in shape from include/linux/hid_bpf.h (identical in Linux 6.11, 6.18
 * and 7.3). libbpf matches every record and enum below to the running kernel's BTF by NAME at load time
 * (preserve_access_index), so a field the kernel adds changes nothing here; a field it renames or removes makes the
 * load fail loudly (hid-layout prints the reason), never silently.
 */
#ifndef HID_BPF_MIN_H
#define HID_BPF_MIN_H

#include <linux/types.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

#pragma clang attribute push (__attribute__((preserve_access_index)), apply_to = record)

enum hid_report_type {
	HID_INPUT_REPORT = 0,
	HID_OUTPUT_REPORT = 1,
	HID_FEATURE_REPORT = 2,
};

struct hid_device;

struct hid_bpf_ctx {
	struct hid_device *hid;
	__u32 allocated_size;
	union {
		__s32 retval;
		__s32 size;
	};
};

struct hid_bpf_list_head {	/* stands in for the kernel's struct list_head */
	void *next, *prev;
};

struct hid_bpf_ops {
	int hid_id;		/* hid-layout writes the device's number here before load */
	__u32 flags;
	struct hid_bpf_list_head list;
	int (*hid_device_event)(struct hid_bpf_ctx *ctx, enum hid_report_type report_type, __u64 source);
};

#pragma clang attribute pop

/* Returns a pointer to the report bytes, or NULL when the request does not fit. Always check. */
extern __u8 *hid_bpf_get_data(struct hid_bpf_ctx *ctx, unsigned int offset, const __u64 sz) __ksym;

/* Layout values hid-layout writes into each program's `layout` read-only variable. */
enum { LAYOUT_NATIVE = 0, LAYOUT_SWAP_AB = 1, LAYOUT_SWAP_BOTH = 2 };

/* Swap two bits of a byte. */
static __always_inline __u8 swap_bits(__u8 b, __u8 a, __u8 c)
{
	__u8 x = !!(b & a) ^ !!(b & c);

	return x ? b ^ (a | c) : b;
}

#endif
