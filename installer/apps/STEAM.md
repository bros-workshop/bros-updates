# Steam in BrOS

Every BrOS PC has Steam. There are three parts, and only the first two are in a release or on a stick:

1. **The 32-bit libraries** Steam and older games need, locked like every other package (one set for every PC). `lib32-nvidia-utils` always has the driver's version.
2. **The launcher**, [`steam`](steam), at `/usr/local/bin/steam`. `release-app-routes` puts it there with the update and never over a file somebody wrote themselves. It sets the NVIDIA card on a two-card laptop, hands a request to a Steam that is already open, finds Steam's folder and starts Valve's `steam.sh` in it.
3. **Valve's own files.** Valve's Subscriber Agreement (2.G) forbids passing them on without written consent, so BrOS doesn't. On the first start, [`apps/lib/steam_start.py`](../../apps/lib/steam_start.py) fetches Valve's starter, 20 MB, over HTTPS into the person's own folder. It needs no system rights, and nothing is unpacked before the file matches the SHA-256 in that script. The starter then brings Valve's current client by itself, as it does on every Linux.

## The first start

A card says "Setting up Steam" and shows how far it is. Offline it says Steam needs the internet once, with Try again, and goes on by itself when a connection comes back. A cut download goes on where it stopped. Two starts share one download.

The starter comes from Valve's address for version 1.0.0.87. The day Valve takes that version away, the same file still comes out of Arch's package in the Arch Linux Archive, which keeps every package. Any later starter would update itself to the same client, so the pin never makes Steam old.

At the installed account's first session, `app-queue first-session` starts Steam with `-silent` on a hidden workspace when there is a connection, so most of the wait is over before the person opens it. Welcome shows that and offers sign-in. Steam's own window takes the password and Steam Guard. [Steam Guard mobile authenticator](https://help.steampowered.com/en/faqs/view/7EFD-3CAE-64D3-1C31)

## A PC that had Steam before

- **The distribution's `steam` package:** the update takes the package off and the launcher takes over. The games, the sign-in and the client are in `~/.local/share/Steam` and stay, so nothing is fetched again. One undo brings the package back.
- **Flathub's Steam from Apps:** it keeps working until the person chooses "Use the Steam in BrOS" (Apps). The first opening of BrOS's Steam asks the same question before it sets anything up. [steam_move.py](../../apps/lib/steam_move.py) moves the games, saves and sign-in with renames on the same drive.

## A newer starter

Take the version from the distribution's `steam` package, and set `SOURCES`, `SIZE` and `SHA256` in `steam_start.py` and `STEAMSCRIPT_VERSION` in the launcher together. Steam warns about a launcher that is much too old, so look once per release.
