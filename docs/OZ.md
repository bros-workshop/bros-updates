# HyprBro desktop quickstart

## Starting from the BrOS USB

Open **START.html** on the **BROS-START** partition for the boot and key-enrollment steps. The installer prepares the BrOS desktop before the first login. Sign in with the password you chose during setup to open Welcome. You can install offline and connect later for updates and Steam’s first download.

**Acer Nitro 5:** If you see **Security Boot Fail** before the blue enrollment screen, press **F2** at startup and enable **F12 Boot Menu**. Set a temporary supervisor password if required to unlock firmware options. Choose **Select an UEFI file as trusted for executing**, then **EFI → BOOT → BOOTX64.EFI** on the verified USB. Name the entry **BrOS Installer**, save, restart, and select the named entry with **F12**. Compare the USB fingerprint if prompted. At the end of a Secure Boot installation, photograph the computer fingerprint on **Done** and compare it when enrolling **BROSBOOT → BROS-PC.CER**. [Acer firmware guidance](https://community.acer.com/en/kb/articles/88-enable-or-disable-secure-boot-on-an-acer-notebook)

**Disk:** Choose **Keep my Steam games** only if it shows the library size you expect. This option requires a supported, unencrypted Bazzite layout. **Full send** erases the whole selected drive, including Windows if present. Back up first if you want to keep files or start with encryption. To keep Windows on the same disk, stop before confirming the drive. The direct installer cannot install alongside it yet.

On a newer USB that offers **Keep my personal files**, that option retains one eligible Bazzite account under **Previous files** in your new home. The old settings stay in that folder. Use **Keep my Steam games** to register the preserved Steam library automatically.

If an older installer ignores clicks, use **Tab** or **Shift+Tab**, the arrow keys, and **Space**. Hold **Enter** on **Check** only after reviewing the disk plan. If installation stops after starting, leave the live session open and save `/run/bros-install-last.log`.

## Adding the desktop to an existing CachyOS installation

Open a terminal as your regular user and run the following command from the public checkout.

```sh
bin/bro install --dry-run
```

Review the planned file changes and commands. When you are ready to apply them, run `bin/bro install`. To keep an existing hand-built Hyprland setup, preview with `bin/bro install --adopt --dry-run`, then apply with `bin/bro install --adopt`.

## Using the desktop

At the BrOS login screen, choose **HyprBro desktop** with the **UWSM** label and sign in. Other greeters may list this session as **Hyprland (uwsm-managed)**. Open a terminal with **Super + Return**. Run `bro about` to see the installed version and `bro doctor` to check the desktop. If your shell cannot find `bro`, use `~/.local/bin/bro`.

| To do this | Use |
|---|---|
| Find a keyboard shortcut | **Super + /** |
| Open the app launcher | **Super + Space** |
| Choose a desktop theme | `bro deck pick` |
| Check for a signed release | `bro update check` |
| Install the available release | `bro update` |

If effects make the desktop hard to use, press **Super + Ctrl + Alt + B**. From a text console, log in and run `~/.local/bin/bro bail`. Run `bro doctor` to investigate and `bro unbail` when you are ready to enable effects again.

The USB installer configures the stable release source. If `bro update check` reports that no source is configured, run `bro update set-source https://github.com/bros-workshop/bros-updates.git` and check again.

If the update times out, check whether the [public BrOS update repository](https://github.com/bros-workshop/bros-updates) opens in your browser. If it does not, complete any Wi-Fi sign-in or try a different connection. If it opens, save the exact update error for support.

See the [signed update guide](UPDATES.md) for update setup and rollback.
