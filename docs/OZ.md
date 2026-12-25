# HyprBro desktop quickstart

For a fresh installation, [follow the BrOS USB guide](INSTALL.md). Full Send erases the selected internal drive. If you already have BrOS, use **Toggles → Updates**.

## Using the desktop

At the BrOS login screen, choose **HyprBro desktop** with the **UWSM** label and sign in. Other greeters may list this session as **Hyprland (uwsm-managed)**. Open a terminal with **Super + Return**. Run `bro about` to see the installed version and `bro doctor` to check the desktop. If your shell cannot find `bro`, use `~/.local/bin/bro`.

| To do this | Use |
|---|---|
| Find a keyboard shortcut | **Super + ?** |
| Open the app launcher | **Super + Space** |
| Choose a desktop theme | `bro deck pick` |
| Check for a signed release | `bro update check` |
| Install the available release | `bro update` |

If effects make the desktop hard to use, press **Super + Ctrl + Alt + B**. From a text console, log in and run `~/.local/bin/bro bail`. Run `bro doctor` to investigate and `bro unbail` when you are ready to enable effects again.

The USB installer configures the stable release source. If `bro update check` reports that no source is configured, run `bro use the signed update source` and check again.

If the update times out, check whether the [public BrOS update repository](https://github.com/bros-workshop/bros-updates) opens in your browser. If it does not, complete any Wi-Fi sign-in or try a different connection. If it opens, save the exact update error for support.

See the [signed update guide](UPDATES.md) for update setup and rollback.
