# Little Bro

Little Bro is an optional, on-device companion for the BrOS desktop. He wears the current deck’s head and stands on a clear patch of desktop or an eligible bar.

## Turn Little Bro on

Little Bro starts off. Turn him on in Studio, in **SUPER+X → Customize → Little Bro**, from the Welcome tile, or with `bro turn Little Bro on`.

- Choose a height of 64, 72, or 80 logical pixels.
- Toggle **Idle moments** to control longer animations such as the shoe-tying routine.
- With **Normal** motion, Little Bro turns his head toward the focused window. **Reduced** motion keeps his head level, lets him glance with his eyes and fall asleep, and skips longer animations.
- **Pick him up** plays a brief animation. **Hide for now** puts him away for this session, and **Bring back** lets him return when a spot is clear.

The surface sits behind application windows and is click-through. Little Bro steps aside for fullscreen, gaming and Locked In, the screen saver, screen lock, output power changes, and Bail. Settings stay on the device. The controller reads local compositor state for placement and focus, and stores temporary pose images in the session runtime.

## Build and test

The native Wayland client uses a C compiler, Make, pkg-config, Wayland with `wayland-scanner`, and Cairo. Rendering and the offline tests use Python 3, Pycairo, NumPy, and Pillow.

From the repository root, set `BRUDDY_BUILD_DIR` and `BRUDDY_PREVIEW_DIR` to scratch paths, then run the commands you need.

```sh
make -C bruddy BUILD="${BRUDDY_BUILD_DIR:?Set a scratch build directory}"
make -C bruddy test
python3 -IB bruddy/tools/desktop-previews.py "${BRUDDY_PREVIEW_DIR:?Set a scratch preview directory}"
```

The tests cover placement, settings, deck heads, and the session lifecycle with a mock compositor and surface. The preview generator draws a synthetic desktop and renders Little Bro with the Golden Era deck. Animated tiles pair a still PNG with a WebP loop. The size choices, Off, and the still idle setting use static WebP previews.

## Source layout

| Path | Contents |
|---|---|
| `src/` | Desktop controller, Wayland surface, settings, and pose definitions |
| `rig/`, `heads/`, `clips/` | Drawing, deck head effects, skeleton, and animation data |
| `customize/`, `welcome.json`, `lingo.toml` | Desktop controls, previews, and command catalog |
| `test/`, `tools/` | Offline tests and render tools |

## Licenses

The original BrOS code is covered by the repository’s [MIT license](../LICENSE). Little Bro’s rig, renderer, heads, props, and animation data are original to BrOS. See [Little Bro’s material notices](LICENSES.md) and the repository’s [distribution notices](../THIRD-PARTY-NOTICES.md). The build uses Wayland protocol definitions from [Fluid](../fluid/LICENSES.md) and [Zone](../zone/LICENSES.md). Their copyright and license notices remain in the protocol XML files.
