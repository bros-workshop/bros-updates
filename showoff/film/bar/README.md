# The top bar and the Prism toast on the film stage

Top Shelf on Qoopa (the installed `noctalia`), with real notifications, on the rig's private headless Hyprland. The
Wi-Fi icon reads connected at full strength and the sound icon unmuted at 70 percent (see "Wi-Fi and sound").

    showoff/film/run.sh WORKDIR python3 -I -B showoff/film/bar/demo.py OUTDIR --deck hellfire \
        --spectrum spectrum.json [--viz] [--extras] [--speed 1.0] [--style prism] [--scene wallpaper] \
        [--no-network] [--no-sound] [--volume 0.7]

One demo run holds the shared lock for about 40 s. It writes `OUTDIR/DECK/`: `bar_alone.png`, `demo.mp4` (about 6 s),
`bar_right_3x.png`, `prism_NNNN.png` and `prism_strip.png` (test clock), `motion_strip.png` (frames of the recording),
`result.json` (with `memory_kb` per process),
and with `--extras` stills of three island cards and the gems.

## From the film rig

    sys.path.insert(0, str(HERE / "bar")); import bar
    b = bar.start_bar(stage, "hellfire", run / "bar", wallpaper=False, viz=True, speed=1.0)
    b.play_spectrum(spectrum_json, t0)          # t0 = wall time of film time 0, as in take.py
    b.notify("Discord", "skate crew", "session at 9, bring the long board")
    b.stop()                                    # before rig.close()

`start_bar` takes about 7 s (shell up in about 1 s, 4 s settle, one warm-up toast).

| | |
|---|---|
| `b.notify(app, title, body, icon=, urgency=, timeout_ms=, replace=, actions=)` | `notify-send` on the private bus |
| `b.msg(*args)` | `noctalia msg` to this shell |
| `b.prism_clock(ms)` `b.prism_dissolve(ms)` `b.prism_live()` `b.prism_state()` | the Prism test clock |
| `b.island(kind)` `b.card({...})` `b.island_clear()` | the morphing center island; `card` takes your own words |
| `b.gems("fake")` `b.gems("kickflip","on")` `b.gems("kfplay","1>2")` | workspace gems without a cube |
| `b.spectrum(levels)` `b.play_spectrum(json, t0)` | feed the bar's spectrum widget (`viz=True`) |
| `b.capture(png)` `b.layers()` `b.clear()` `b.warm_up()` `b.bus` | stills, geometry, tidy up, the bus address |
| `b.said()` | what the shell has logged so far (its console stream: the log file lags, it is flushed in batches) |
| `b.services.pids()` `b.services.memory()` | the Wi-Fi and sound stand-ins |

`start_bar` options: `speed`, `warm`, `settle`, `seed`, `battery`, `test_clock`, and for the config `notify_style`
(default `prism_deck`, the deck rainbow; `prism` is the product default, "angelic"), `wallpaper`, `clock`, `font`,
`viz`, `topshelf` (extra deck keys, e.g. `{"prism_glass": 80}`), `profile`, `hide_recording`, `plugin_overlay`.
For the two icons: `network=True`, `sound=True`, `volume=0.70`, `ssid="BrOS"`.

## Wi-Fi and sound

The shell has no test input for either reading, so `stage_services.py` gives each stage's shell the real thing's
shape, privately. `start_bar(network=False, sound=False)` turns them off and the icons read "Wi-Fi off" and muted.

| Icon | How the shell gets the fact | What the stage supplies |
|---|---|---|
| Wi-Fi | NetworkManager on the **system** bus (`qoopa/src/dbus/network/network_manager_service.cpp`). The full fan needs the radio enabled, an activated Wi-Fi connection and an access point of strength 80 or more | a second `dbus-daemon` with no service files, and `mock_nm.py` on it: one device, one connection `ssid`, strength 100, address 192.0.2.42 |
| Sound | the default sink named in PipeWire's `default` metadata; volume and mute through WirePlumber's mixer library, loaded **inside** the shell. The two-wave speaker needs 40 percent or more | a `pipewire` of its own with one null sink, the default, unmuted, at `volume` (cubed, the scale the shell shows). No WirePlumber daemon |

- **Private.** Sockets live in the stage's runtime dir as `bar-sys-<wl>`, `bar-pw-<wl>` and `bar-bus-<wl>`: every
  stage of a rig shares that dir, so names carry the stage's Wayland socket. The shell is pointed at them by
  `DBUS_SYSTEM_BUS_ADDRESS`, `PIPEWIRE_RUNTIME_DIR` and `PIPEWIRE_REMOTE`; other stage clients are not told.
- **Silent.** The private PipeWire loads no ALSA, BlueZ, camera, network or D-Bus module. Measured: no device file
  and no TCP or UDP socket open in any of the three processes, and none in the shell but the GPU render node.
- **No host events.** With any PipeWire the shell scans the real `/proc` for apps holding a camera; the film config
  sets the three `shell.privacy` filters to `.*` so none of it can raise a card.
- **Checked at start.** `start_bar` raises `BarError` if the sink does not read back `volume`, the mock does not own
  its name, or the shell does not log that it took both up.
- **Cleanup.** `Bar.stop()` ends them and removes their sockets; `stage.stop()` ends them too if `stop()` is skipped;
  if the director is killed outright (bars started from its main thread), `setpriv --pdeathsig` takes them with it.
- **Cost per stage.** Three processes, about 21 MB proportional memory (18 MB private, nearly all of it the Python
  mock), 0 CPU ticks over 4 s idle. They start in 0.15 s (0.4 s cold); the bar is ready about 0.35 s later than
  without them (measured alternating on one warm stage, 3.9 s against 3.55 s with a 1 s settle).

## Timing

- **The product forms a toast slowly.** Top Shelf's `prism_speed` defaults to 25 percent
  (`topshelf/tools/prism-controls.json:2`), so the designed 960 ms takes about 3.8 s (measured rate 0.25).
  `speed=1.0` gives the 960 ms formation; `speed` sets `NOCTALIA_PRISM_SPEED`.
- The first toast a shell ever draws starts about 0.2 s late. `warm=True` spends one first; after it the formation
  clock starts within about 50 ms of `notify()`. The first 60 to 90 formation ms are only a glint, so at the
  default speed the glass is clearly there about 0.35 s after the call.
- The installed binary has the test clock. Formation times in `prism_clock(ms)` are designed milliseconds,
  whatever the speed. `notify()` asks for a 60 s timeout, so stills have time.

## What it needs

- `/usr/bin/noctalia` from `bros-qoopa` (tested with 5.6.0-1.8) with `/usr/share/noctalia/bros-capabilities`
  listing `prism_toast 1` and `prism_controls 1`.
- `dbus-daemon`, `dbus-send`, `notify-send`; for the stand-ins `pipewire` (tested with 1.6.11), `wpctl`, `setpriv`
  and Python's `gi`; the demo also `qs`, `grim`, `wf-recorder`, `ffmpeg`, PIL, VAAPI.
- From the repo only: `core/base/noctalia/config.toml` (in place of the owner's `config.toml`), LongBoard's deck
  resolver and Noctalia writer, `topshelf/tools/gen-noctalia.py`, `topshelf/plugin/`, fonts from `/usr/share/fonts`.
  Nothing from the real home was needed.

Config layers in the stage's sandbox home, in merge order: `config.toml` (repo base), `hyprbro.toml` (LongBoard, the
deck), `topshelf.toml` (the generator, told the stage has one 1920x1080 monitor at 1.5, so the compact laptop lanes),
`zz-testbed-film.toml` (offline, no polkit, no sounds, no app templates, Inter), `settings.toml` (plugin, wallpaper,
clock).

## Isolation

The shell gets its own `dbus-daemon` with **no service directories** (nothing can be activated on it), the private
system bus and PipeWire above in place of the real ones, and a `PATH` whose `systemctl`, `sudo`, `udevadm`, `pactl`,
`nmcli`, `bro` and the rest are logging stubs (`run_dir/stubs.log`). `TOPSHELF_TESTBED=1` keeps the plugin's own
actions dry.
In these runs the shell itself called `bro help`, `pactl subscribe`, `wpctl get-volume` and `udevadm monitor`; all
four hit stubs. `bar.py` refuses to run outside `run.sh` or on anything but a headless stage.

## What is faked or altered (stand-ins)

- Wi-Fi and sound: there is no radio, link or audio device; the two icons show what the stand-ins say. The network
  name shows only in a tooltip and as the label on wide-monitor lanes. The NET meter beside it stays this machine's
  live traffic.
- Clock: fixed text `SAT 9:00 PM`, so two takes can be wiped into each other (`clock=None` for the real one).
- Battery widget: a fake uevent file (64 percent, discharging, 3h38).
- Base bar config: the repo's fresh-install baseline, not the owner's own bar. Font: Inter, set explicitly.
- Meter sparklines start from Top Shelf's seeded synthetic history (`seed=False` to skip).
- Spectrum widget (`viz=True`): `viz.luau` here, a copy that takes levels over IPC, replaces the original in the
  **sandbox copy** of the plugin. It plays the score's precomputed levels, not captured audio.
- `hide_recording`: one line of the sandbox copy of `pulse.luau` is changed so the recorder does not raise a
  "screen is being recorded" card or REC mark.
- Island events `charging` and `recording` are off, so the host cannot put a card into a take. Island cards and the
  `fake` gem ring appear only when called, and are scripted. `island("media")` names a real song and "Spotify": use
  `card()` instead.
- `peace` is off in the generated layer.

Real: the shell, the plugin, the deck colors, the gems on the stage's four workspaces, the notification and its
toast. **The CPU, GPU, RAM, temperature, network and watt meters are this machine's live readings**, so they differ
between takes and a wipe between two decks can show two different numbers at the seam.

## What stays empty

- Tray: empty. Media widget: hidden (no MPRIS player; one could be put on `b.bus`, none is written here).
- The island's `volume` card shows any level you ask for; it does not follow the private sink (`pactl` is a stub).
- Expected log warnings: UPower, BlueZ and logind names not provided (nothing but the mock is on the system bus),
  secret store unavailable, storage key file missing, offline downloads skipped.

## Recording: two traps found here (they apply to `take.py` too)

1. **`wf-recorder` mislabels color range.** It writes limited-range pixels flagged full range, so decoders lift black:
   on `take.py`'s own master the darkest 1 percent reads 20 against 6 in a `grim` still (mean error 9.9; 1.8 after
   the fix). `cut.py:33` decodes takes this way. Fix, a stream copy with no re-encode:
   `ffmpeg -i take.mkv -c copy -bsf:v h264_metadata=video_full_range_flag=0 fixed.mkv`. A decode-side
   `scale=in_range=tv` does **not** fix it. `demo.py` applies the fix.
2. **A recording can come out short, silently.** One hellfire run with `libx264` wrote 4.0 s of 6 s on a busy
   machine (probably the encoder falling behind and the backlog being dropped on stop; the cause is not proven).
   `demo.py` records with `h264_vaapi` and `-D` (every frame, even of a still screen), checks the length and exits 1
   when short. The three full-length runs since support this but do not prove it.

## Not tried

The Wi-Fi and sound stand-ins were rendered on golden-era (also with `--viz`) and hackerman (single demos, and both
at once on two stages nested on an outer one). Not with them: the other decks, the wide-monitor lanes, the bar's network and audio panels,
or a whole six-stage show.

Styles `prism` (angelic), `island` and `classic` can be selected but were not rendered, and `demo.py --scene
wallpaper` was not run (the shell drawing the wallpaper itself was, in a probe). Full demos: golden-era and
hellfire. Zalgo: stills only. Other decks, the wide-monitor lanes, the cube-style workspace widget and the bar's
panels were not rendered.

## Requests to other owners (nothing here blocks the film)

- Qoopa: a test input for the network and audio readings (say `msg test-state wifi 100` and `msg test-state volume
  0.7`, gated by an environment flag like the Prism test clock). It would retire `mock_nm.py`, `stage_services.py`
  and three processes per stage.
- Qoopa, `src/pipewire/pipewire_service.cpp:1052`: a test-bed switch for the camera-user scan, so a stage needs no
  privacy filters to ignore it.
- Top Shelf, `plugin/viz.luau:46`: its only input is Noctalia's PipeWire analyzer. A test-bed IPC for levels would
  retire the copy here.
- Top Shelf, `plugin/pulse.luau:383`: a test-bed switch to ignore `screencast` events would retire the patch.
- Top Shelf, `plugin/rack.luau:539` (and its direct `/sys` reads): no way to supply fixed meter readings. Film takes
  would match across decks with one.
- Top Shelf, `tools/gen-noctalia.py:568`: writes `charger_sound` into the plugin settings, which `plugin.toml` does
  not declare, so Noctalia warns "unknown setting" on every load.
