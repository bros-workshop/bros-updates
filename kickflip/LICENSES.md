# kickflip — licenses

Our code (everything in `kickflip/` unless listed below): MIT, like the rest of HyprBro.

## Third-party material and prior art
| what | where | license | how it is used |
|---|---|---|---|
| hyprutils 0.14.4 `Animation::advanceSpring` | `plugin/physics.hpp` (`springStep`) | BSD-3-Clause, © 2024 Hypr Development | the closed-form damped-oscillator formula is re-implemented in double precision so kickflip settles on exactly the spring Hyprland uses; `test/physics_test.cpp` compares against it |
| HyprBro shared safety module (drip's, which started as hypr-burn: this project's own earlier work, relicensed into HyprBro under MIT — see drip/LICENSES.md) | `plugin/safety.{hpp,cpp}` | MIT (HyprBro) | copied verbatim, configured with `-DSAFETY_*` |
| GL state guard (same origin) | `plugin/gl_state.hpp` | MIT (HyprBro) | copied, extended to texture unit 1 |
| house-style CRT scanlines | `plugin/scanlines.glsl` | MIT (HyprBro bouncer) | verbatim copy of `bouncer/shaders/scanlines.glsl`, compiled into the face shader; `make test` warns when it drifts |
| Hyprland 0.57.2 headers | build time only | BSD-3-Clause | the plugin is compiled against the installed `/usr/include/hyprland` |
| hyprgraphics (image decoding) · cairo (scaling) | system libraries Hyprland already loads | BSD-3-Clause · LGPL-2.1/MPL-1.1 | per-face wallpapers: called at run time, nothing copied or linked statically |
| omarchy-cube (sterlingmchase) | not copied | BSD-3-Clause | read as prior art only (that 0.56 plugins hook `renderWorkspace` and use the event bus); no code taken |
| dmty/hypr-cube | not used | no license | not read, not used |

The holographic foil, light shafts and embers/rain backdrops (round 2) are original code written for kickflip.

Test-only (not shipped in the plugin): `test/shell.qml` runs under Quickshell (LGPL-3.0, system package) in
the nested test compositor; the test wallpaper and the screenshots in `shots/` use the deck wallpapers and
per-workspace panels in `longboard/decks/*/` from this repo.

## hyprutils spring notice

The following notice accompanies the spring implementation in `plugin/physics.hpp`.

BSD 3-Clause License

Copyright (c) 2024, Hypr Development

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
