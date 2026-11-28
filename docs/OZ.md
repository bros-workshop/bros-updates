# HyprBro desktop quickstart

HyprBro adds the BrOS desktop to an installed CachyOS system. Start in a disposable CachyOS installation. Open a terminal as your regular user and run the following command from the public checkout.

```sh
bin/bro install --dry-run
```

Review the planned file changes and commands. When you are ready to apply them, run `bin/bro install`. To keep an existing hand-built Hyprland setup, preview with `bin/bro install --adopt --dry-run`, then apply with `bin/bro install --adopt`.

At the login screen, select **Hyprland (uwsm-managed)** and sign in. Open a terminal with **Super + Return**. Run `bro about` to see the installed version and `bro doctor` to check the desktop. If your shell cannot find `bro`, use `~/.local/bin/bro`.

| To do this | Use |
|---|---|
| Find a keyboard shortcut | **Super + /** |
| Open the app launcher | **Super + Space** |
| Choose a desktop theme | `bro deck pick` |
| Check the configured release source for signed updates | `bro update check` |

If effects make the desktop hard to use, press **Super + Ctrl + Alt + B**. From a text console, log in and run `~/.local/bin/bro bail`. Run `bro doctor` to investigate and `bro unbail` when you are ready to enable effects again.

The USB installer configures the stable release source. If `bro update check` reports that no source is configured, run `bro update set-source https://github.com/bros-workshop/bros-updates.git` and check again.

See the [signed update guide](UPDATES.md) for update setup and rollback.
