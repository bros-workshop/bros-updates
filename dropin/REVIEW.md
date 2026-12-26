# Drop In — reviewer's sheet (read before running install-root on a real machine)

## What install-root changes (and nothing else)

| stage | files | how it is undone |
|---|---|---|
| limine | `$ESP/limine.conf`: a managed block of **global** options at the top; earlier copies of the same global keys are commented out with `#hyprbro-dropin-was# `. New files `$ESP/hyprbro/dropin-wallpaper.png` and `$ESP/hyprbro/limine.conf.before-dropin` (rescue copy). | block removed, commented lines restored, both files removed |
| plymouth | `/usr/share/plymouth/themes/hyprbro/` (new); `/etc/plymouth/plymouthd.conf` (`Theme=hyprbro`, via `plymouth-set-default-theme`, which also rewrites `plymouthd.confe`; `UseSimpledrm=1` unless the file already decides that or the drive is encrypted); initramfs images rebuilt by `limine-mkinitcpio` | both conf files restored byte-for-byte from `original/`, images rebuilt, theme dir removed |
| greeter | `/usr/share/sddm/themes/hyprbro/` (new); `/etc/sddm.conf.d/zz-hyprbro-dropin.conf` (new: `[Theme] Current=hyprbro`) | both removed |
| sign-in displays | `/etc/sddm.conf.d/05-bros-displays.conf` (new: `[X11] ServerArguments`) and `/usr/lib/hyprbro/sign-in/sign-in-displays.conf` (new). Only the sign-in screen's Xorg reads them. Skipped when `/etc/X11/xorg.conf` exists. | both removed |
| handover | One bounded step before the splash quits: it clears the old picture (Intel graphics), and with `finish` also waits for the animation. It is in `/etc/systemd/system/plymouth-quit.service.d/zz-hyprbro-dropin.conf`. Every apply retires the old BrOS SDDM override before generating images. |

Never touched: kernel command lines (`/etc/default/limine` `KERNEL_CMDLINE`, `/etc/kernel/cmdline`), the
mkinitcpio HOOKS, `/etc/sddm.conf`, any boot entry, snapshot entries or their files, the Limine binary, NVRAM.
If `splash` or the plymouth hook is missing, install-root says so and leaves it to you.

Backups: `/var/lib/hyprbro/backup/dropin/original/` (first-ever copies: limine.conf, plymouthd.conf,
plymouthd.confe, and copies of the current initramfs images; never overwritten by later runs) and
`/var/lib/hyprbro/backup/dropin/<timestamp>/` per run. State: `/var/lib/hyprbro/dropin/installed.json`
(world-readable; `bro doctor` reads it).

## Conflicts with what is already in limine.conf

limine.conf is not ours. install-root only validates the keys **it adds**; everything else in the header
(`comment: machine-id=…` that limine-entry-tool keeps above the OS entry, `timeout`, `default_entry`,
`remember_last_entry`, unknown future options) is left byte for byte where it is. When the header already
sets one of our keys, ours take precedence: the old line is commented out with `#hyprbro-dropin-was# ` (never
two active values: Limine would pick a random wallpaper) and restored exactly on uninstall. The run lists
every conflict. On the dev machine that is the third-party "CachyOS Limine theme" by diegons490: its
`wallpaper: boot():/limine-splash.png`, the 8+8 palette, `term_*` colors and the empty `interface_branding:`
(8 lines). Its `limine-splash.png` stays on the ESP untouched. CRLF files stay CRLF; non-UTF-8 bytes survive.

## limine-snapper-sync over time

Snapshot entries boot deduplicated copies of the kernel and initramfs kept in `$ESP/<machine-id>/limine_history/`,
taken when the snapshot was made. So: snapshots from before the install keep the splash of their day
(on the dev machine: cachyos-bootanimation, abstract_ring_alt); the first snapshot after the install adds the
HyprBro images to the history (~23 MB per kernel, deduplicated by hash), and every later deck change applied
with `bro dropin apply` produces new images that the next snapshot copies again. Restoring a snapshot from
before the install brings back that system's /etc/plymouth/plymouthd.conf and theme too (it is the whole
root subvolume), i.e. the old splash, until `bro dropin apply` runs again. install-root never verifies or
touches limine_history (it lists the count for information). ESP space is managed by limine-snapper-sync
(`LIMIT_USAGE_PERCENT=85`: oldest snapshot entries go first); the dev ESP is 4.9 GB, 8 % used.

## Run it

```sh
bro dropin apply --dry-run            # as you: full plan, block text, smoke tests; changes nothing
sudo env HYPRBRO_ROOT=$HOME/.local/src/hyprbro HYPRBRO_USER=$USER HYPRBRO_USER_HOME=$HOME \
     $HOME/.local/src/hyprbro/dropin/hooks/install-root --dry-run     # as root: also reads /boot/limine.conf
bro dropin apply                      # = the same with sudo and without --dry-run
```
Stage by stage if you prefer: `--only limine`, then `--only plymouth`, then `--only greeter`.

What to read in its output before rebooting:
1. `limine.conf updated and verified (entries byte-identical)` and the list of commented-out lines.
2. `script smoke test in the installed Plymouth engine: ok` (the theme ran in this machine's script.so and drew a picture).
3. `ok: /boot/<machine-id>/<kernel>/initramfs (theme hyprbro inside, N bytes)` for every kernel.
4. `limine.conf kept every entry through the rebuild` and `the Limine theme block survived the rebuild`.
5. `QML load check ... no errors` for the greeter.
6. `done: 0 failure(s)`. Any FAILED line: the stage rolled itself back; read it before rebooting.

Check by hand (optional): `sudo head -30 /boot/limine.conf`, `sudo limine-entry-tool --tree`,
`plymouth-set-default-theme`, `lsinitcpio /boot/$(cat /etc/machine-id)/linux-cachyos/initramfs | grep hyprbro | head -3`.

## First reboot: what you should see

1. **Limine**: dark background, a large dim rainbow ring around the centered menu, "HyprBro" in cyan at the
   top, help text in gray, the countdown. Entries unchanged (CachyOS, linux-cachyos, linux-cachyos-lts,
   Snapshots). If the wallpaper is missing but colors changed: the hash/path is off, harmless.
2. **Kernel start**: a second or two of black (a text cursor top-left is Limine's, normal).
3. **Splash**: the big ring collapses, a white comet draws the rainbow ring clockwise from 12 o'clock, a
   flash, then one of five acts (it changes from boot to boot). With LUKS: "Please enter passphrase..." in
   a rainbow capsule, rainbow dots as you type.
4. **Greeter** (plain handover): a short dark moment, then the ring at the center, which rises to frame
   your avatar/initial; clock above, name and password capsule below; session pill bottom-left, power
   buttons bottom-right. Type the password, Enter: the form fades, the ring returns to the center.
5. **Desktop**: the ring is there again, then opens like an iris and the desktop blooms through it
   (or the CRT warm-up). If nothing happens the desktop simply appears: the overlay is gone after ≤ ~8 s
   in any case (watchdog).
6. **Shutdown**: "peace out", the ring unwinds into the dim tube.

## If something is wrong

* **Splash looks wrong / no splash / text boot**: harmless for booting. Roll back just the splash:
  `sudo .../install-root --uninstall --only plymouth` (restores plymouthd.conf exactly, rebuilds images).
* **Cannot see the boot at all because of the splash** (e.g. a black screen with a LUKS prompt you cannot
  see): at the Limine menu select the entry, press `E`, remove `splash` (or append `plymouth.enable=0`) on
  the `cmdline:` line, `F10` to boot. Systemd then asks for the passphrase on the text console.
* **Limine menu broken or missing**: choose `linux-cachyos-lts` or a **Snapshots** entry (snapshot
  entries carry their own kernel/initramfs copies and never contain the HyprBro theme). From the running
  system: `sudo .../install-root --uninstall --only limine`.
* **Greeter fails to load**: SDDM falls back to its built-in theme (you can still log in). Roll back:
  `sudo .../install-root --uninstall --only greeter`, or `sudo rm /etc/sddm.conf.d/zz-hyprbro-dropin.conf`.
* **Frozen on an older splash**. Press Ctrl+Alt+F3 for a text login. VT2 may belong to the frozen display server.
  On the installed system, run `bro boot set handover plain` and check for a successful apply. Avoid restarting SDDM
  while anyone is signed in. Another way in is a working entry under Snapshots in the boot menu. A change to a
  snapshot's temporary system overlay does not repair the normal root.
* **From a live USB** (nothing boots, very unlikely: no entry, kernel or snapshot is modified):
  ```sh
  mount /dev/<esp> /mnt                                  # the FAT32 ESP (lsblk -f)
  cp /mnt/hyprbro/limine.conf.before-dropin /mnt/limine.conf   # the pre-dropin limine.conf
  # optional, to undo the splash in the images too: mount the root btrfs subvol @ at /mnt2, then
  arch-chroot /mnt2 sh -c 'mount /boot; cp /var/lib/hyprbro/backup/dropin/original/plymouthd.conf /etc/plymouth/; limine-mkinitcpio'
  ```
  Copies of the pre-dropin initramfs images are in `/var/lib/hyprbro/backup/dropin/original/initramfs/`
  (names = ESP path with `/` → `_`), if you want to put one back on the ESP by hand.

## The dev machine after the 03:04 run (round 1), and the round-2 re-run

State left by that run (both failed stages rolled back safely):
* limine.conf: untouched (the stage stopped before writing). `original/limine.conf` was not saved yet; the
  re-run saves the real original first.
* Plymouth: theme back to abstract_ring_alt, images rebuilt (26,313,372 bytes = the original). Left over,
  all harmless: `/usr/share/plymouth/themes/hyprbro/` (the re-run replaces it; a rollback now removes a dir
  it created), `/etc/plymouth/plymouthd.confe` holds the pre-run plymouthd.conf (written by
  plymouth-set-default-theme's `sed -ie`; `--uninstall` restores the original from `original/`), and
  `/var/lib/hyprbro/backup/dropin/original/initramfs/` holds copies of the 8 limine_history images (240 MB,
  checked; the old image finder included them) and, unexplained, no copy of the two kernel images. The
  re-run adds copies of today's kernel images (back at the original size, 26,313,372 / 26,404,510 bytes).
  The history copies are safe to delete:
  `sudo sh -c 'rm -f /var/lib/hyprbro/backup/dropin/original/initramfs/*_limine_history_*'`
* Greeter: installed and live (`Current=hyprbro`).

Re-run only the two stages that failed (the greeter is not touched):
```sh
sudo env HYPRBRO_ROOT=$HOME/.local/src/hyprbro HYPRBRO_USER=$USER HYPRBRO_USER_HOME=$HOME \
     $HOME/.local/src/hyprbro/dropin/hooks/install-root --only limine,plymouth
```
Expect at the end:
```
== result
   limine:   ok
   plymouth: ok
   greeter:  not run (--only/--skip)
   handover: not run (--only/--skip)
```
and in the Plymouth stage `ok: …/linux-cachyos/initramfs (theme hyprbro inside, ~23.2 MB)`, the same for
`linux-cachyos-lts`, `limine_history: 8 older images … left alone`, `the Limine theme block survived the rebuild`.

## The greeter on this machine (what the user sees at the next reboot/logout)

SDDM 0.21 here runs its greeter on **Xorg** (`DisplayServer=x11` from /usr/lib/sddm/sddm.conf.d, nothing
overrides it; `[X11] EnableHiDPI=true`). Hyprland's 1.5× on eDP-1 does not apply there: Qt 6 on Xorg uses
Xft.dpi (unset → 96) so the greeter renders 1920×1080 at a device pixel ratio of 1. Checked on Qt's xcb
platform (nested Xwayland, 1920×1080): loads with no QML warnings, the real `primaryScreen` property
(SDDM 0.21 provides it) puts the form on the primary screen, Inter renders; the same at a forced 1.5 scale
gives an identical layout (everything is sized from the screen's short side). Typing → gems, Enter →
keyframe → `sddm.login`; if SDDM never answers, the form comes back after 12 s ("no answer, try again").
Risks, none verified on real Xorg:
* Multi-monitor: each X screen gets its own view (ring + bloom); the form is only on the one Xorg marks
  primary. If that is an external monitor, the form appears there (still usable). Displays on a USB dock
  or a second graphics card stay dark until someone signs in.
* No GPU GL in the greeter (e.g. a broken driver): Qt falls back to software rendering; the circular
  avatar crop (MultiEffect) would not draw, the initial letter still does.
* A QML error at runtime: SDDM shows its built-in fallback form (login still works).
Fallback to the old greeter, any time:
```sh
sudo rm /etc/sddm.conf.d/zz-hyprbro-dropin.conf            # theme back to local-wallpaper at the next greeter start
# or: sudo .../install-root --uninstall --only greeter
# stuck at a black screen: Ctrl+Alt+F3, log in, run the above. Restart only when no one else is using the machine.
```

## Known limits of the evidence (read with the REPORT)

* Real Limine 12.11 menu + real Plymouth boot + real LUKS prompt: verified in QEMU/OVMF with this
  machine's kernel and a test initramfs, not on the laptop's panel/i915.
* install-root ran for real (uid 0 in a user namespace) against scratch copies of /boot, /etc/plymouth,
  the theme dirs, sddm.conf.d and /etc/systemd/system, with the real limine-mkinitcpio/mkinitcpio/
  limine-entry-tool — install, reinstall (no-op), uninstall (byte-exact). Two test shims were needed there
  only: `findmnt` says vfat for the scratch /boot, and `cp` drops ownership preservation (userns root cannot
  chown to the host's root). Not run as real root on the real ESP.
* The greeter ran in `sddm-greeter-qt6 --test-mode` in a nested Hyprland (Wayland), not under SDDM's X11
  greeter on a VT. The old retained-frame option was retired after three observed stalls before sign-in.
