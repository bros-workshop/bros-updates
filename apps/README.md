# Apps

Open **Apps** from the launcher or SUPER+X, or choose **Open Apps** in Welcome or Toggles. Discover
starts with picks including Discord and game tools. Search by app name or what you want to do,
open an app's details, and choose Install. The details
card shows the publisher and Flathub verification when supplied, the app's download size when
available, and a summary of Flatpak's declared access. After installation, Open is on the same card.
Steam is part of BrOS: open it from the launcher, or from **Your apps**. Whoever has games in the Steam from
Flathub gets **Use the Steam in BrOS** there, which moves them over.

- `bro get discord` installs Discord.
- `bro drop discord` removes it and keeps its app data.
- `bro what apps do I have` lists installed Flatpaks.
- `bro update my apps` updates the Flatpaks in your account. For one, say `bro update app discord`.

Apps sets up Flathub for the signed-in user and refreshes its catalog on demand. The catalog
refresh is at most daily after a successful refresh. Local copies of app icons live under
`$XDG_CACHE_HOME/hyprbro/apps/icons`. Edit [featured.json](featured.json) to change the front page.
It maps categories to Flathub IDs with a display name and short summary for use before the catalog
is available. Installed apps, bundled picks, and cached search results are available offline. You can retry the
catalog when connected. In Your apps, **Manage** shows an installed app's declared access. Local
overrides and permissions granted while using an app can change what it actually has access to.

Flatpak changes run in the signed-in user's installation. Your apps can also show and open an
existing system Flatpak. The native package fallback is disabled.

If Flatpak is missing, Discover still shows the built-in picks. Search also checks portable
apps and the last saved Flathub index. Apps can’t tell which Flatpaks are installed or manage
them. Those rows say **Needs Flatpak**. Once Flatpak is available, choose **Check again**
to refresh the current page. You can also search again or reopen Discover.

In **Your apps**, choose **Add portable app** to copy a Type 2 AppImage or the folder containing
an unpacked app's executable, then open it from Apps or the desktop launcher. Portable apps
need Wayland and run offline with their own data directory. **Remove app** removes the copy and
launcher. Saved files stay under `$XDG_DATA_HOME/hyprbro/portable/data`, with
`~/.local/share` used when `XDG_DATA_HOME` is unset.

## Release integration

Use the normal BrOS release process to ship the Apps, Welcome, and Top Shelf files together.
The Apps user hook publishes the desktop entry, per-user launcher and autostart overrides,
and Apps' Toggles and Customize action. An integrator can install or roll back those user files
with the component hook from the activated release root.

```sh
HYPRBRO_ROOT=/path/to/active/release /path/to/active/release/apps/hooks/install
HYPRBRO_ROOT=/path/to/active/release /path/to/active/release/apps/hooks/install --uninstall
```

Rollback restores previously backed-up desktop entries where applicable. Flathub, installed
apps, and app data stay in the account. Rolling back Welcome or Top Shelf uses the matching
previous release. The dormant helper is installed by the existing root hook and needs no
configuration for this release.

## Offline tests

Set `APPS_TEST_SCRATCH` to a disposable per-task directory. Run `python3 -IB apps/test/run.py`
for the CLI and hook tests, `python3 -IB apps/test/native-plan.py` for the disabled native entry
point and libalpm solver, and `python3 -IB apps/test/render.py "$APPS_TEST_SCRATCH/shots"` for
the Quickshell flow. These tests use no package servers and set up isolated user directories.
