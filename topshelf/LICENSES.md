# Top Shelf — licenses

Top Shelf uses the project's MIT license except where a file carries its own notice.

The [controller loader](controller/hid-layout.c), [HID header](controller/bpf/hid_bpf_min.h),
[USB program](controller/bpf/1d6b-0bb0-usb.bpf.c) and
[Bluetooth program](controller/bpf/1d6b-0bb0-bt.bpf.c) carry the `GPL-2.0` identifier.
The same [GNU General Public License, version 2](controller/COPYING) covers their
compiled files in `controller/prebuilt/` and `controller/bpf/prebuilt/`.
The [controller build rules](controller/Makefile) and [BPF build rules](controller/bpf/Makefile)
are included with the sources.

| Thing | Use | License |
|---|---|---|
| Noctalia 5.6.0 source + docs | read for research only (`~/.cache/hyprbro/tmp/topshelf/ref`, not in the repo); the plugin targets its public plugin API | MIT |
| Tabler icon names (`rocket`, `leaf`, `crosshair`, …) | referenced by name; glyphs come from Noctalia's bundled font at runtime | MIT (Tabler Icons, shipped by Noctalia) |
| Noto Sans | rendering the labels on the concept boards in `shots/` (tools/compose-shots.sh) | OFL-1.1 (system font, not shipped) |

Studio decision samples in `plugin/assets/customize/examples/` use an isolated Noctalia session with synthetic telemetry, media and notifications. The lossless capture sheet contains bar details, event cards, the Top Shelf audio panel, and the two Noctalia control-center styles. The renderer combines those captures with original diagrams for timing, sizing and routing. Run `python3 -IB topshelf/tools/make-studio-previews.py` to rebuild the posters and event loops. Text uses the system DejaVu Sans font.
