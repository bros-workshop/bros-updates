# Cartridges qualification log · December 17, 2026

Arcade supports [six free games](#free-games) and [three local patches](#verified-local-patches).
The [community vote](https://www.reddit.com/r/PokemonROMhacks/comments/1wk7cbz/rpokemonromhacks_alltime_top_30_hack_rankings_day/)
put Unbound first and Emerald Rogue ninth. Start with those two. Gaia is the next choice for
a traditional adventure. Radical Red is the pick for difficult battles.

## Originals

Match the exact 16,777,216 bytes by SHA-1. The scanner ignores filenames.

* Emerald in English — f3ae088181bf583e55daf962a92bb46f4f1d07b7
* FireRed in English — revision 0 is 41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc.
  Revision 1 is dd5945db9b930750cb39d00c84da8571feebf417 and is a different game file.

## Verified local patches

All three entries in [the catalog](cartridges/catalog.json) use `local_only`. Each
author link documents provenance. The worker makes no request for these files.
A ZIP or 7z can contain the patch and unrelated files. Only the exact member matching
the pinned byte count and SHA-256 enters the patch cache. The shelf shows installed
game size, measured in decimal MB.

| Game and author release | Original | Local patch bytes | Installed bytes |
|---|---|---:|---:|
| [Gaia 3.2 by Spherical Ice](https://www.pokecommunity.com/threads/pok%C3%A9mon-gaia-version.326118/) | English FireRed revision 0 | 25,656,435 UPS | 33,554,432 |
| [Emerald Legacy 1.1.4 by TheSmithPlays and team](https://pokemonlegacy.com/emerald-legacy/download) | English Emerald | 10,787,058 BPS | 16,777,216 |
| [The Morrow’s Golden Country by Retina](https://feuniverse.us/t/16284), July 25, 2026 | US The Sacred Stones | 17,260,280 UPS | 28,710,960 |

* The [Gaia author ZIP](https://sphericalice.com/romhacking/hacks/gaia/pokemon_gaia_v3.2.zip)
  is 13,045,092 bytes. Its bundled utilities are ignored. The catalog pins the archive
  and the UPS member separately.
* The [Legacy release](https://github.com/cRz-Shadows/Pokemon_Emerald_Legacy/releases/tag/V1.1.4)
  is a 6,287,130-byte archive. Only its BPS member was verified. The catalog records
  that member’s size and digest and leaves the direct download field empty.
* Retina’s post links a single UPS file. Its Drive link identifies the author’s copy.
  No automated transfer or redistribution permission was established for these titles.

Checks on December 16, 2026 covered the input, output and patch CRCs, independent
reconstruction of each output, SHA-256 comparison, and a first launch from one click
in an isolated offscreen Arcade window with dummy audio. All three ran for 1,920
emulated frames, paused, reloaded a quick save after reopening and kept running.
A second inspection with the input files disconnected found all three games ready.
These are startup and save checks. A full playthrough and physical controller,
sound and display checks remain open.

## Remaining patches

The [Hackdex terms](https://www.hackdex.app/terms) require permission for automated
access. Keep interactive downloads outside the worker. Accept only an author’s patch
with a reviewed digest. A size from a page or HTTP header helps plan a download.

| Game | Evidence | Qualification needed |
|---|---|---|
| Emerald Rogue | [Pokabbie](https://www.pokecommunity.com/threads/pokemon-emerald-rogue.479406/) directs players to [Hackdex](https://www.hackdex.app/hack/emerald-rogue). v2.2.1-EX uses XDELTA on Emerald. [Host policy](https://www.hackdex.app/faq) confirms patch-only hosting and local application. | Get a supported standalone patch route and check compression. The GitHub assistant is a separate program. |
| Unbound | [Skeli](https://www.pokecommunity.com/threads/382178/) links the [official 2.1.1+ patch ZIP](https://www.mediafire.com/file/1utikbeymc5b2by/Pokemon_Unbound_Official_Patch_2.1.1%252B.zip/file), listed as 16.2 MB. [Thread guidance](https://www.pokecommunity.com/threads/pok%C3%A9mon-unbound-completed-download.382178/page-106) points to FireRed revision 0. | Interactive download. Confirm UPS member and base against the patch. |
| Emerald Seaglass | [Nemo622](https://ko-fi.com/s/4a1535f351) offers 3.0 IPS and documentation for Emerald. | Keep the creator checkout. Verify exact base and output because IPS carries no checksum. |
| Radical Red | [soupercell](https://www.pokecommunity.com/threads/pok%C3%A9mon-radical-red-version-4-1-released-gen-9-dlc-pokemon-character-customization-now-available.437688/) specifies FireRed 1.0 in the 4.1 [web patcher](https://patch.radicalred.net/) instructions. | Hold for a standalone patch and format confirmation. |
| Celia's Stupid Romhack | [CeliaDawn](https://www.pokecommunity.com/threads/celias-stupid-romhack-a-pokemon-puzzle-adventure.534489/) points to [Hackdex 1.1.4](https://www.hackdex.app/hack/celias-stupid-romhack), a BPS patch for FireRed revision 0. | Browser patcher. No standalone author release asset confirmed. |
| Super Mariomon | [Kobazco for Too Many Productions](https://www.pokecommunity.com/threads/super-mariomon-anniversary-update.535764/) specifies US/EU Emerald and mGBA. The 1.5.2 Anniversary BPS attachment is listed at 17.8 MB. | The attachment returned HTTP 403 to a signed-out HEAD request. Wait for supported direct access. |

## Other candidates and the player

* [Celeste Classic GBA](https://github.com/JeffRuLz/Celeste-Classic-GBA/releases/tag/v1.2)
  by JeffRuLz, direct 5,418,424-byte homebrew asset. No digest or explicit license found. Hold.
* [Apotris](https://akouzoukos.com/apotris/downloads) by akouzoukos offers v4.2.0 directly.
  [Old repository](https://github.com/akouzoukos/apotris) no longer carries source.
  License, bytes and digest for this build still need verification.
* [Tuxemon](https://github.com/Tuxemon/Tuxemon) is a standalone alpha creature RPG.
  GPL-3.0-or-later code with library exceptions. Review asset credits separately.
  [Linux guide](https://github.com/Tuxemon/Tuxemon/blob/development/docs/installation.md)
  lists Python 3.10+, Pygame, Pillow and Pydantic among its dependencies.
  No Linux asset in v0.5 release metadata. [Flathub](https://flathub.org/en/apps/org.tuxemon.Tuxemon)
  lists an unverified 186 MiB download before missing runtimes. Defer pending a qualified runtime.
* [mGBA 0.10.5](https://github.com/mgba-emu/mgba/releases/tag/0.10.5) is MPL-2.0.
  The [Debian source repack](https://packages.debian.org/en/source/trixie/mgba) is
  7,660,860 bytes. Its digest matched the Debian listing. The signature was unchecked.
  The built-in GB and GBA cores passed generated and Mooneye playback tests.
  See the [source](vendor/mgba/README.md) and [notices](LICENSES.md#cartridges).

## Free games

The [catalog](cartridges/catalog.json) pins the author URLs, byte counts and SHA-256
digests. The first five games run unchanged. Waternet’s ZIP and GBC member have
separate pins. See [author and asset credits](LICENSES.md#optional-author-downloads).
No game files, game images or other release assets ship with Arcade.

| Author release | Download bytes | Installed bytes | Digest record |
|---|---:|---:|---|
| [Skyland](https://github.com/evanbowman/skyland-beta/releases/tag/2026.12.13.0) | 26,890,280 | 26,890,280 | Matches the recorded publisher digest. |
| [Dustline](https://github.com/abhuva/dustline/releases/tag/latest) | 1,975,140 | 1,975,140 | Matches the prior catalog pin. Reject changes to this moving tag. |
| [Kakuro GB](https://github.com/ifilot/kakuro-gb/releases/tag/v1.0.0) | 32,768 | 32,768 | Matches the recorded publisher digest. |
| [Blind Jump](https://github.com/evanbowman/blind-jump-portable/releases/tag/2021.11.20.0) | 16,565,008 | 16,565,008 | Measured locally. |
| [Gematrix](https://github.com/Issung/Gematrix/releases/tag/v1) | 1,184,496 | 1,184,496 | Measured locally. |
| [Waternet](https://github.com/joyrider3774/waternet/releases/tag/v1.0) | 4,632,116 | 32,768 | Both hashes measured locally. |

On December 17 the six author files passed size, SHA-256 and cartridge header checks.
The two Game Boy files also passed their global checksums. Python’s ZIP reader
verified all four Waternet CRCs. The worker’s libarchive output matched the single
`waternet.gbc` byte for byte. The license, PDF and PNG stayed outside the game cache.

Each game launched with one click in the offscreen SDL shelf with dummy audio.
One pass supplied the files in place of the HTTP responses. Another used local
discovery with transfers forbidden. Each ran for 1,920 emulated frames with scripted
input, paused, saved and restored the exact frame, closed and reopened the player,
restored the same frame again and ran 240 more frames. Missing or damaged copies
failed without changing existing saves. No live HTTP, physical controls, speakers,
full playthroughs or per-title in-game save paths were tested in this pass.

[Infinity](https://github.com/jkarneges/infinity) is a separate RPG prospect. Affinix's
incomplete preview was offered by the authors for free play. Its project page lists
CC BY-NC-ND 4.0 and BY-NC-SA 4.0 with exceptions, plus GPL-3.0-or-later for code.
The original download site could not be verified. No direct URL, automation permission,
size or digest established. Excluded from the six.

## Fire Emblem classics

Start with Vision Quest and Sacred Echoes. Both are complete and rank near the top of
[Fire Emblem Universe projects](https://feuniverse.us/c/projects/17/l/top) by community
activity. That measures interest, not a critic score. All five below use FE8.
The US original of The Sacred Stones has SHA-1 c25b145e37456171ada4b0d440bf88a19f4d509f.
Confirm the region against each patch before qualification.

* [Vision Quest](https://feuniverse.us/t/3815) by Pandan and friends, v3 by Pushwall.
  An original campaign about a farmer turned bandit. The author specifies UPS via Dropbox.
* [Sacred Echoes](https://feuniverse.us/t/4523) by HyperGammaSpaces.
  All five acts of Valentia on the GBA. English v1.1 is in a multilingual Dropbox folder.
* [The Morrow’s Golden Country](https://feuniverse.us/t/16284) by Retina.
  Campaign with customizable rules, tested primarily in mGBA. Google Drive patch dated July 25, 2026.
* [Bells of Byelen](https://feuniverse.us/t/17648) by LegendofLoog and collaborators.
  A 24-chapter relay campaign. Version 1 is in a Drive folder with separate credits.
* [Shackled Power](https://feuniverse.us/t/9254) by Sphealnuke.
  33 chapters with an easy mode. Author specifies US FE8 and v1.334.

The Morrow’s Golden Country passed the local checks above. The other four still
need exact author patches and playback tests. The full Vision Quest folder was listed
at 96,273,102 bytes. A single US original can serve multiple campaigns. The Virtual
Console edition (SHA-1 `48671a710cab196cdddd1560e76ef1edfb689943`) is different.
