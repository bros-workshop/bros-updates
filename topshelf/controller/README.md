# Controller button layout

Per-controller choice of `native`, `swap-ab` (lower and right buttons) or `swap-both` (also left and upper), done in the
kernel's HID layer so every game, Steam and the desktop see the same buttons. See [the controller guide](../../docs/CONTROLLER.md) for the panel and test boundaries.

Pieces: `hid-layout.c` (loader, installed as /usr/lib/hyprbro/hid-layout; the udev rule `70-hyprbro-hid-layout.rules`
runs it on HID add and remove; it attaches a pinned program and exits, nothing stays running), `controller-layout`
(root helper behind pkexec: validates arguments, writes /var/lib/bros-controller-layouts/current/controller-layouts.json and the plain
`.map` the loader reads, then runs `hid-layout apply`), `bpf/` (one program per model and connection), and
`bin/bro-controller` (the user side).

## Keeping layouts through Undo

The first install imports a valid old record from /var/lib/hyprbro and rebuilds the loader map.
Old release clients can restore that whole directory. The new record lives beside it and takes
precedence on every later install. A single directory rename publishes the record and map together.
The old files stay in place for older releases. A malformed record stops migration without erasing it.

## Adding a controller is one .bpf.c file plus one test case

1. Write `bpf/<vid>-<pid>-<bus>.bpf.c` (lowercase hex ids; bus `usb` or `bt`). Copy `1d6b-0bb0-usb.bpf.c`: a
   `const volatile int layout` and a `hid_device_event` that swaps the face-button bits of that model's input
   report (check the report id and size first; `hid_bpf_get_data` can return NULL). The report layout is firmware, so
   write it from the device's own report descriptor and a real capture, never from a guess.
2. Run `make -C controller/bpf` and commit the new `bpf/prebuilt/*.bpf.o` beside the source.
3. Add the model to `MODELS` in `test/vpad.py` (descriptor, report builder, the evdev code each position gives).
   `test/controller-guest.sh` then proves it in a VM guest. `test/controller-programs-test.sh` fails if a program has no
   source, no committed object that matches a rebuild byte for byte, or no `MODELS` entry.

No loader, rule, helper or panel change is needed: the loader finds a program by name from the device's ids, and the
panel offers the choices for any controller that has one. A controller with no program says so on screen.

## Unreachable controllers

A pad on the `xpad` driver (Xbox protocol over USB) is outside the HID path, so this cannot swap it. A different mode
or a Bluetooth connection needs its own tested program. Only the synthetic BrOS test pad has one today.
The panel and `bro controller` show the reason when a layout is unavailable.

## Kernel updates

`bpf/hid_bpf_min.h` mirrors three kernel structs; libbpf matches them by name against the running kernel's BTF. A
kernel that renames `hid_id`, `hid_device_event` or `hid_bpf_get_data` makes loads fail loudly (a journal line from
`hid-layout`), never silently. After each kernel bump, run the guest proof once.
