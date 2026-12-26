# Soft Reset

Soft Reset is for a system or desktop update on the same BrOS installation. It closes ordinary windows, stops the desktop, starts system services again and returns to password sign-in. It keeps the running kernel, system uptime and the current drivers. Wi-Fi can briefly disconnect while NetworkManager starts again. Run `bro soft reset` after saving your work. Decline the administrator request to cancel. An app with unsaved work can stop the restart.

## What needs a full restart

The kernel keeps its modules, firmware, device state, memory and runtime settings. A GPU hang, driver change, Bluetooth controller problem or stuck hardware may still need a full restart. Audio streams, Bluetooth sessions, the display server and desktop seats close along with the user session. Previously mounted removable media may need reconnecting. A USB dock's screens, a USB printer and Bluetooth come back on their own. Soft Reset cannot apply a restored snapshot or change root volumes.

Ordinary package and BrOS system files can be updated in place. Restarting services loads updated libraries. Services have no boot enablement and add no idle work until requested.

## Save before you approve

This release closes T3 Code and stops its agents. It also ends ordinary terminals, tmux sessions and desktop apps, including tray downloads and background copies. Save your work and let long jobs finish first. BrOS warns when T3 Code is open. You can approve the restart or cancel it. No app server or agent is kept running in this release.

## Devices that stay plugged in

Plugging in some devices starts a service: DisplayLink for a dock's screens, ipp-usb for a printer, and Bluetooth. Soft Reset stops those services with everything else. The kernel keeps the devices, so it never announces them again, and systemd carries `systemd-udev-trigger.service` over as already finished. `10-bros-soft-reset.conf` stops that one unit on the way down. The new start then runs it and announces every device, as a full start does. Nothing extra runs in between.

## Qualification and recovery

The authenticated Peace Out helper holds the signed updater locks during submission. Its single decision checks the current root, home, password sign-in, seats, update state, running kernel, and driver packages. The desktop reads NetworkManager profile metadata before approval. It never asks for Wi-Fi secrets. A profile restricted to one user, a password available only from the desktop keyring or a VPN may require a different connection first. The normal system bus, NetworkManager and wpa_supplicant shut down. They rejoin saved networks without changing the broker's shutdown rules.

Peace Out only keeps programs with administrator-installed service declarations. They explicitly conflict with full shutdown, reboot and maintenance targets. The guard runs independently from any app server. The guard allows up to 150 seconds for the old desktop and services to stop. A new systemd soft reboot count starts a separate one-minute sign-in check. The guard checks for a greeter on seat0 and a new frame signal from the greeter account. Only if SDDM explicitly falls back to its embedded theme does the guard use the new greeter connection instead. Time spent waiting for a disk password is excluded. The animation timer cannot fake a frame. A signed-in user also ends the check. If neither appears in one minute, the guard requests a full reboot, disabling automatic kexec and soft reboot. The ordinary startup checks run again on the next boot. The BrOS ring and a short countdown use the startup console when it is idle. The guard runs independently of the renderer. There is no persistent retry flag. Repairing a damaged system volume or boot menu remains a separate operation.

## Is Soft Reset enough?

| What changed | What to do |
| --- | --- |
| The desktop, sound service or a system app was updated | Choose **Soft Reset** to load the new services and sign in again. Audio stops and Bluetooth devices may reconnect. |
| A BrOS update has just finished | Do what its last line says. Soft Reset can be the update's first start. If the new desktop does not come up after it, the next full restart brings the previous release back, as it does after a Restart. |
| A kernel, firmware or graphics driver update is waiting | **Restart** to load it. Soft Reset leaves the current kernel and its drivers in memory. |
| You chose a restore point or another system | **Restart** to start from that copy. |
| The screen, wireless adapter or Bluetooth controller is stuck | **Restart** to reset the hardware. Soft Reset only resets the software that talks to it. |
| A background app or a library it uses was updated | Let the app finish, then quit and reopen it. Choose **Restart** if you need all the old code out of memory. |
| Wi-Fi can reconnect only after you sign in | Stay signed in while online work finishes, or connect a cable first. Your Wi-Fi password stays where you saved it. |
| An app still has unsaved work, another person is signed in or an update is unfinished | Finish that work before choosing either restart. |
| Your agents are running inside the ordinary desktop window | Wait for them to finish. The restart stops them. |

## Level 3 recommendation

**Your apps come back** after a restart, a Soft Reset, a crash or a flat battery (how). Each app recovers its own unsaved files. A new kernel drops every old process and connection. T3 can restore thread history, but resuming a task safely requires a saved checkpoint and a way to tell whether the last action completed. Never replay an arbitrary terminal command or repeat a payment, upload or deletion.

**Use it for updates.** Kernel and graphics driver changes need a full restart. Verify the new versions after boot and keep the last working system available for recovery. Offer unattended overnight updates only after that works, with opt-in scheduling, reliable power, enough data and disk space, and a way to defer if someone is still working. Leave the machine at sign-in. An encrypted machine can still need its owner at boot.

**Defer kernel live fixes and kexec.** Live fixes need signed patches and testing for each supported kernel build. They cover only some defects and leave driver updates outstanding. Kexec can skip firmware startup but still loses agent processes. It would require authenticated kernel and initramfs loading, tested GPU and Wi-Fi resets, disk unlock and the normal recovery guarantees. Measure firmware time on the three laptops before deciding whether that saving is worth it.

## Guest measurements

These measurements come from an isolated 12.0 KVM guest running systemd 262.2 on the same writable overlay. The restart clock starts just before submitting the request. A new greeter's first frame ends it. The second interval starts when SDDM receives the login request and ends when Hyprland reports the bar and all six plugins. Time waiting for someone to enter a password is excluded. This is a single wired comparison, so expect different times on a laptop.

| Restart | To sign-in | Sign-in to desktop | Total |
| --- | ---: | ---: | ---: |
| Ordinary | 16.45 s | 5.91 s | 22.36 s |
| Soft Reset | 4.93 s | 6.33 s | 11.26 s |

The proof used a test-only background service with a child process. Neither ships in the base feature. Two earlier cycles with a simulated WPA2 access point took 8.25 s and 4.73 s to the greeter. NetworkManager rejoined on its own while signed out. The longest intervals between successful Wi-Fi pings were 8.73 s and 8.97 s. The sign-in screen can appear before the network returns. An agent may have to retry a request. A separate wired connection received 737 consecutive echoes across both restarts. Its process and child kept their original IDs and open home files. The kernel boot ID stayed the same until the ordinary reboot. A second account's session, a package database lock and a shutdown inhibitor each stopped a new request.

A separate failure test prevented SDDM from starting for one cycle. Both the stand-in and the T3 server were stopped. The independent guard requested a full reboot after 120.03 seconds and a fresh sign-in screen appeared after 134.69 seconds total. That first test used the longer development timeout.

With the one-minute timer, the blocked greeter test showed the BrOS countdown at 50 and 35 seconds remaining. The guard ran for 63.53 seconds including shutdown and the new sign-in screen drew 83.10 seconds after the request. Separate test mounts under the home directory and a memory-backed temporary folder kept the same mount IDs and 410 matching writes. This test used a separate program holding directory handles.
