# BrOS recovery artwork

The [renderer](../tools/lock-art.py) makes both pictures offline from the same
Drop In artwork used for sign-in. Run it from the repository root with
`python3 -I bouncer/tools/lock-art.py OUT`, where OUT is an existing scratch
directory. Only `lockdead.png` and `lockdead2.png` ship as textures. The other
outputs simulate the two target displays and include small JPEG proofs.

## Matching another recovery screen

- Start with [Drop In’s keyframe](../../dropin/lib/brandart.py), using
  `keyframe_full(short_side, short_side, DEFAULT_PALETTE)`. Keep the ring,
  bloom and centered BrOS letters together. The backdrop is #0b0d12.
- Center the group and keep the corners clear. On the 2560 × 1518 master
  the ring sits 244 px above center. The title sits 36 px below center and
  the message 126 px below. Scale from the shorter side on a live screen.
- Use Inter Bold 64 for a short statement of what is safe, Inter Regular
  39 for what happened and what BrOS is doing, and 32 for the retry cue.
  Use #f3f6ff and #b9c4d9. Keep details and technical names in the log.
- The selected shelf follows [startup recovery](../../dropin/lib/recovery.py).
  Use a #161a22 fill, clipped corners, a narrow #86faff edge with a local
  cyan glow, and #58e4e4 keycaps with #0b171d letters. State one action.
  Only show keys that work in the failure state. Keep retry text true even
  when automatic attempts have stopped.
- Check the whole screen at 1920 × 1200 and 2560 × 1440. Hyprland fills the
  output with one texture, so the master splits the difference between the
  two shapes. Its console label is a separate overlay at top left.
  The secondary picture is for an output without a surface while another
  output still has one. Other screens should fit the ring without stretching.
