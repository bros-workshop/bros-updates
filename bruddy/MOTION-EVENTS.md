# Little Bro motion events

Foley, speech, particles and window response share these events. The controller dispatches them as an animation crosses its markers. Rendering, rest poses and geometry refreshes do not dispatch events. New clips put the event on the marker that drives the corresponding action.

```json
{
  "markers": [
    {"t": 0.24, "name": "toe_off", "event": "jump"},
    {"t": 0.81, "name": "heel_on_rail", "event": "land", "data": {"impact": 0.42}},
    {"t": 1.26, "name": "umbrella_opens", "event": "prop_out", "data": {"prop": "umbrella"}}
  ]
}
```

`t` is seconds from clip entry. `name` is the designer's marker name and `event` is the public name below. An event can replace the default meaning of an existing marker. The walk and wall solvers compute contacts from the route, and those contacts use the same vocabulary. A new event with a fixed time can also be put on a procedural clip's lead-in. When two events share a moment, give them two differently named markers at that time. `authored.markers()` still exposes raw contacts for diagnostics. `authored.events()` projects the same markers onto this contract.

| Name | Beat and event-specific data |
| --- | --- |
| `footstep` | A foot takes weight on a surface. |
| `bounce` | Contact as he springs away again. Includes `impact`. |
| `land` | First weight-bearing foot contact after flight. Includes `impact`. A ledge grab is a separate event. |
| `slide_start`, `slide_stop` | First and last intentional sliding contact. |
| `jump`, `catch`, `mantle` | Toe-off, secure ledge grip, and the knee hooking onto the ledge for the mantle. |
| `sit`, `stand` | Hips settle onto a support, or the legs take the weight again. |
| `prop_out`, `prop_away` | A prop is ready to use or stowed. Includes `prop` with its rig identifier, such as `book`, `plank`, `longboard`, `petal`, `umbrella`, `letter` or `portal`. |
| `board_push`, `board_roll`, `board_stop` | Foot push, rolling onset or speed change, and wheel stop. `board_roll` includes `phase` (`start` or `update`) and speed normalized from 0 to 1. An update alone does not start a loop. |
| `sack_kick`, `sack_catch` | Foot-to-sack contact and the catch. |
| `magic_move_start`, `magic_move_end` | First and last visible beats of a deliberate magical transfer. An output fold can begin on one output and end on another. |
| `effect_reaction` | The first visible reaction to a known effect. Includes `effect` (`hellfire`, `dry_ice`, `zalgo`, `sakura`, `window_burn` or `code_rain`). |
| `wall_step`, `phone_key` | A planted foot on the wall, and a distinct finger contact with the phone. |
| `float_start`, `float_continue` | Lift into drift and a later authored beat that sustains it. Keep these on deliberate movement cues. |
| `cancel` | Controller lifecycle event. Clear active effects and loops. It has no motion fields. |

`impact` runs from 0 to 1. Author it by the contact's perceived weight, or let the controller use the computed fall speed for a physical drop and 0.45 for other legacy contacts. `surface` is resolved by the controller as `window`, `bar`, `floor` or `air`. Quiet window interiors can have an air berth.

## Request a move

People ask with `bro ask Little Bro to play hacky sack`, `bro ask Little Bro to ride his longboard`
and `bro ask Little Bro to nod`. Programs can write the same request directly. After the worker is up, atomically replace
`$XDG_RUNTIME_DIR/hyprbro/bruddy-action.$HYPRLAND_INSTANCE_SIGNATURE`
with one JSON object, for example `{"action":"hacky sack"}`. The worker consumes
and removes it. Send one at a time. The short names `sack` and `board` work too.

* `hacky sack` plays the six-second routine. Allow 1.1 seconds to stand up if seated.
* `longboard` rides the clear upper edge for 12 seconds, from the hop on to putting the board away.
  It can follow the sack once the bag stops moving, 4.5 seconds into the trick.
* `nod` plays the 0.6-second nod in place.

For an isolated stage, start the installed plugin and `python3 -IB bruddy/src/desktop.py`
with a private runtime, config and state. Use `bruddy.json` with
`{"enabled":"on","interactivity":"edges","getting_around":"on-foot","head":"match","talk":"off"}`.
Use a tiled window with room for the board. A narrow gap puts him in front of
Top Shelf at his chosen height. From there he takes 1.1 seconds to hop down
inside the window for a standing trick and 1.24 seconds to spring back to his
quiet spot. The board can still follow the sack directly. Keep overlay windows
sized to their content. Geometry treats even a transparent panel as an obstacle.
The worker skips unsafe moves, sampled camps, games and reduced motion. It never
queues a trick to play later on a different window.

## Places kept for apps

While BrOS brings the apps of the last session back, `peaceout/lib/bring_back.py` keeps a place in the split for each one.
It writes the ones that are still empty to `$XDG_RUNTIME_DIR/hyprbro/kept-places.$HYPRLAND_INSTANCE_SIGNATURE`:

```json
{"open": [{"place": 2, "screen": 0, "box": [963, 44, 949, 511], "since": 512.4, "until": 532.4}]}
```

`box` is in the compositor's logical pixels and the times are on the system monotonic clock. The file changes when a place
fills or closes and is gone when the return is over. It names no app. The worker already watches that folder, so hearing
about a place costs nothing until there is one.

## Local subscription

Connect a Linux `AF_UNIX`, `SOCK_SEQPACKET` client to the address returned by `motion_events.address(signature)`, where signature is the active compositor's `HYPRLAND_INSTANCE_SIGNATURE`. The abstract address starts with a NUL and is scoped by UID and the first 32 hexadecimal characters of SHA-256 of the UTF-8 signature. The listener checks the peer UID with `SO_PEERCRED`. Subscribers only read. There is no request, replay, or persistent queue.

Each packet is one UTF-8 JSON object. A motion packet has version `v: 1`, an increasing `seq`, `t` on the system monotonic clock in seconds, `name`, and any fields in the table. It also includes `surface`, the compositor output ID in `output`, the opaque terrain counter in `window` or null, and `x` and `y` in output-local logical pixels. The point is the support anchor at a contact or transfer. Moving events use the actor's anchor. It is sufficient for placement and effects near Little Bro. For a window impulse, resolve the counter against the current compositor window and verify the contact point again. Surface IDs can change on compositor restart. Cancel packets consist of version, sequence, time and name.

### Window context for speech

With Screen awareness on, the same local stream may carry `window_context` with `v`, `seq`, `t`, `output`, the opaque `window`, and `expires` on the same monotonic clock. It includes the app ID as `app`, the current window label as `title`, and `kind` (`conversation`, `photo`, `video`, or `window` when the type is unknown). Title and app ID are NFC plain text with control characters removed and lengths bounded to 192 and 96 code points. Never evaluate title strings or treat them as speech, markup or instructions. Pixel and texture data, typed content, caret text, clipboard, and process or pointer data stay out of the event payload.

The lease expires after 1.25 seconds and refreshes while the same window remains eligible. A repeated packet renews the lease and represents the same context. Discard it on `window_context_clear`, `cancel`, expiry or disconnect. Studio's switch clears the lease and stops context publication. No titles are written to disk or logged, and the speech lane retains its own decisions about whether a remark is appropriate. The ordinary sampled mode uses the compositor's window eligibility gate for each context response. The opt-in, stock geometry visit recognizes the exact T3 app ID and sends only context for the selected visible window.

The controller ignores transients more than 100 ms late. Stop events still go out after a late frame so a slide or wheel loop can end. The controller consumes marker crossings while suppressed so they cannot play after resuming. Hiding, lock, display sleep, game entry and an interrupted route clear active events. A stalled subscriber is disconnected. Consumers should clear state on stop, cancel or disconnect and place their own time limit on any sustained effect. The live socket accepts up to eight same-user readers. Boombox uses a compatibility adapter to the existing local receiver, which keeps its own game, lock and sound preferences.

The current controller emits reviewed motion cues from the existing tracks and route solver. Future board, slide, prop and reaction choreography can use the same names as it is qualified. Availability in the vocabulary does not enable a clip.
