# Apps

Open **Apps** from the launcher or SUPER+X, or choose **Open Apps** in Welcome or Studio. Discover
starts with a short list of picks. Search, open an app's details, and choose Install. The details
card shows the publisher and Flathub verification when supplied, the app's download size when
available, and a summary of Flatpak's declared access. After installation, Open is on the same card.
To launch the Steam client installed with BrOS, choose **Your apps** and then **Open** next to
Steam. Searching for Steam also brings up the native client when it is available.

Use **Import** in **Your apps** for a portable Wayland application. Apps keeps
the launch wrapper and app data in the signed-in user's account. Review the
requested access before importing a package and use **Your apps** to open or
remove it later.

- `bro get discord` installs Discord.
- `bro drop discord` removes it and keeps its app data.
- `bro what apps do I have` lists installed Flatpaks.
- `bro update my apps` updates the Flatpaks in your account. For one, say `bro update app discord`.

Apps sets up Flathub for the signed-in user and refreshes its catalog on demand. The catalog
refresh is at most daily after a successful refresh. Local copies of app icons live under
`$XDG_CACHE_HOME/hyprbro/apps/icons`. Edit [featured.json](featured.json) to change the front page.
It maps categories to Flathub IDs with a display name and short summary for use before the catalog
is available. No account or external verification request is needed to browse the catalog.

All app changes run in the user's Flatpak installation. Your apps can also show and open an
existing system Flatpak. The native package fallback is disabled at both the Apps dispatcher
and the installed helper entry point.

## Release integration

Use the normal BrOS release process to ship the Apps, Welcome, and Top Shelf files together.
The Apps user hook publishes the desktop entry, per-user launcher and autostart overrides,
and Apps' Studio and Customize action. An integrator can install or roll back those user files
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
