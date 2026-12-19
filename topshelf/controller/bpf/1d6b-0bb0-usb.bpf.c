// SPDX-License-Identifier: GPL-2.0
/*
 * BrOS test pad (vendor 1d6b, product 0bb0), connected over USB. A made-up device that exists only as a scripted
 * uhid gamepad in topshelf/test/vpad.py; no real controller has this id.
 *
 * Input report, 4 bytes, no report id:
 *   byte 0   buttons, HID Button usages 1..8 = bits 0..7. Face buttons: usage 1 lower, 2 right, 3 left, 4 upper
 *   byte 1   padding
 *   byte 2   left stick X (signed)      byte 3   left stick Y (signed)
 * Layout 1 swaps lower and right; layout 2 also swaps left and upper.
 */
#include "hid_bpf_min.h"

const volatile int layout = LAYOUT_NATIVE;

SEC("struct_ops/hid_device_event")
int BPF_PROG(testpad_event, struct hid_bpf_ctx *hctx, enum hid_report_type type, __u64 source)
{
	__u8 *report = hid_bpf_get_data(hctx, 0, 4);

	if (!report || type != HID_INPUT_REPORT || hctx->size < 4)
		return 0;
	if (layout >= LAYOUT_SWAP_AB)
		report[0] = swap_bits(report[0], 0x01, 0x02);	/* lower <-> right */
	if (layout >= LAYOUT_SWAP_BOTH)
		report[0] = swap_bits(report[0], 0x04, 0x08);	/* left <-> upper */
	return 0;
}

SEC(".struct_ops.link")
struct hid_bpf_ops testpad_ops = {
	.hid_device_event = (void *)testpad_event,
};

char LICENSE[] SEC("license") = "GPL";
