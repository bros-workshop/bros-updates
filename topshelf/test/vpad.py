#!/usr/bin/python3 -IB
# testguard: not-an-entry-point. GUEST ONLY: this makes virtual input devices (uhid); run it only inside the test VM.
"""vpad.py: a scripted virtual HID gamepad (uhid) and an evdev reader, for the controller layout guest proof.

  vpad.py create --model 1d6b-0bb0 --bus usb|bt --name NAME --uniq UNIQ [--vid HEX --pid HEX]
      Creates the pad, prints "ready" once the kernel has started it, then reads commands from stdin, one per line:
        press POS | release POS | tap POS | sleep SECONDS | destroy      (POS: lower right left upper)
      End of input also destroys the pad. --vid/--pid override the model's ids (a pad with no program, for contrast).
  vpad.py watch --uniq UNIQ --presses N [--timeout SECONDS]
      Reads the pad's evdev node and prints the evdev key codes (hex) of the first N button presses, in order.

Adding a controller model: add its entry to MODELS (report descriptor, a report builder, the evdev code each physical
position gives when nothing is swapped). controller-guest.sh then runs every layout against it.
Refuses to run unless systemd-detect-virt --vm names a VM and BROS_GUEST_TEST=1: virtual pads on the real host would
reach the owner's live desktop.
"""
import argparse
import os
import select
import struct
import subprocess
import sys
import time

UHID_DESTROY, UHID_START, UHID_STOP, UHID_CREATE2, UHID_INPUT2 = 1, 2, 3, 11, 12
EVENT_SIZE = 4 + 4372  # sizeof(struct uhid_event): type + the largest member (create2)
BUS = {"usb": 3, "bt": 5}
POSITIONS = ("lower", "right", "left", "upper")
EV_KEY = 1


def descriptor_testpad():
    return bytes([
        0x05, 0x01, 0x09, 0x05, 0xA1, 0x01,              # Generic Desktop, Game Pad, Application collection
        0x05, 0x09, 0x19, 0x01, 0x29, 0x08,              # Buttons 1..8
        0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,   # 8 x 1 bit, variable
        0x75, 0x08, 0x95, 0x01, 0x81, 0x03,              # one constant padding byte
        0x05, 0x01, 0x09, 0x30, 0x09, 0x31,              # X, Y
        0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x02, 0x81, 0x02,   # 2 x signed byte
        0xC0])


def report_testpad(held):
    """4 bytes: buttons (usage 1..4 = lower, right, left, upper = bits 0..3), padding, stick X, stick Y."""
    return bytes([sum(1 << POSITIONS.index(p) for p in held), 0, 0, 0])


# model "vid-pid" -> descriptor, report builder, name, and the evdev key code each position gives unswapped
MODELS = {
    "1d6b-0bb0": {"name": "BrOS test pad", "descriptor": descriptor_testpad(), "report": report_testpad,
                  "codes": {"lower": 0x130, "right": 0x131, "left": 0x132, "upper": 0x133}},
}


def guest_only():
    if os.environ.get("BROS_GUEST_TEST") != "1":
        sys.exit("vpad: refusing: BROS_GUEST_TEST=1 is not set. This makes virtual input devices; run it only in the test VM.")
    try:
        done = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True, timeout=10)
        kind = done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        kind = "none"
    if done.returncode != 0 or kind in ("", "none"):
        sys.exit("vpad: refusing: this is not a virtual machine guest (systemd-detect-virt --vm says %r)." % (kind or "none"))


def write_event(fd, kind, body=b""):
    os.write(fd, (struct.pack("<I", kind) + body).ljust(EVENT_SIZE, b"\0"))


def drain(fd, until=None):
    """Read and discard what the kernel sent; return True once UHID_START was seen."""
    started = False
    while True:
        ready, _, _ = select.select([fd], [], [], 0 if until is None else until)
        if not ready:
            return started
        data = os.read(fd, EVENT_SIZE)
        if len(data) >= 4 and struct.unpack_from("<I", data)[0] == UHID_START:
            started = True
            if until is not None:
                return True


def cmd_create(args):
    model = MODELS[args.model]
    vid, pid = (int(x, 16) for x in args.model.split("-"))
    vid, pid = int(args.vid, 16) if args.vid else vid, int(args.pid, 16) if args.pid else pid
    fd = os.open("/dev/uhid", os.O_RDWR | os.O_CLOEXEC)
    rd = model["descriptor"]
    # uhid_create2_req ends its fixed header with vendor, product, version and country.
    body = struct.pack("<128s64s64sHHIIII", args.name.encode(), b"", args.uniq.encode(),
                       len(rd), BUS[args.bus], vid, pid, 0, 0) + rd
    write_event(fd, UHID_CREATE2, body)
    if not drain(fd, until=10):
        sys.exit("vpad: the kernel never started the pad")
    print("ready", flush=True)
    held = set()

    def send():
        report = model["report"](held)
        write_event(fd, UHID_INPUT2, struct.pack("<H", len(report)) + report)
        drain(fd)

    try:
        for line in sys.stdin:
            word = line.split()
            if not word:
                continue
            if word[0] == "destroy":
                break
            if word[0] == "sleep":
                time.sleep(float(word[1]))
            elif word[0] in ("press", "release", "tap") and len(word) == 2 and word[1] in POSITIONS:
                if word[0] != "release":
                    held.add(word[1])
                    send()
                if word[0] != "press":
                    held.discard(word[1])
                    send()
                    time.sleep(0.05)
            else:
                sys.exit("vpad: unknown command: " + line.strip())
    finally:
        write_event(fd, UHID_DESTROY)
        os.close(fd)


def find_event_node(uniq):
    base = "/sys/class/input/"
    for name in sorted(os.listdir(base)):
        if not name.startswith("input"):
            continue
        try:
            with open(base + name + "/uniq") as fh:
                if fh.read().strip() != uniq:
                    continue
            events = [e for e in os.listdir(base + name) if e.startswith("event")]
        except OSError:
            continue
        if events:
            return "/dev/input/" + events[0]
    return None


def cmd_watch(args):
    deadline = time.monotonic() + args.timeout
    node = None
    while node is None and time.monotonic() < deadline:
        node = find_event_node(args.uniq)
        if node is None:
            time.sleep(0.1)
    if node is None:
        sys.exit("vpad: no input device with uniq %s appeared" % args.uniq)
    fd = os.open(node, os.O_RDONLY | os.O_NONBLOCK)
    size = struct.calcsize("llHHi")  # struct input_event on 64-bit Linux: timeval, type, code, value
    codes = []
    print("watching", flush=True)
    while len(codes) < args.presses and time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if not ready:
            continue
        data = os.read(fd, size * 64)
        for off in range(0, len(data) - size + 1, size):
            _s, _u, etype, code, value = struct.unpack_from("llHHi", data, off)
            if etype == EV_KEY and value == 1:
                codes.append(code)
    print(" ".join("%x" % c for c in codes[:args.presses]))
    sys.exit(0 if len(codes) >= args.presses else 1)


def main():
    parser = argparse.ArgumentParser(prog="vpad.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--model", required=True, choices=sorted(MODELS))
    c.add_argument("--bus", required=True, choices=sorted(BUS))
    c.add_argument("--name", required=True)
    c.add_argument("--uniq", required=True)
    c.add_argument("--vid")
    c.add_argument("--pid")
    w = sub.add_parser("watch")
    w.add_argument("--uniq", required=True)
    w.add_argument("--presses", type=int, required=True)
    w.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args()
    guest_only()
    {"create": cmd_create, "watch": cmd_watch}[args.cmd](args)


if __name__ == "__main__":
    main()
