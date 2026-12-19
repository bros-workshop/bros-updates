# Licenses

Boombox’s code, scores, synthesized instrument sounds, Little Bro foley, interface blips and waveform artwork are provided under the MIT license below. Imported packs retain the licenses of their creators.

Python, PyGObject, GLib/Gio, GUdev, PipeWire, NumPy and Pillow are external dependencies used through their installed APIs or binaries. This component bundles none of their code.

The Bro Voice, Neutral Voice and Schwomp packs are the project owner’s own recordings, captured for BrOS with `boombox/tools/record.py` on 2026-12-04: the spoken lines of the two voice packs and all 25 mouth-made cues of Schwomp. No third-party audio, voice model or sample is part of them. Each pack’s medley is its own cues joined, and the cover art is drawn by `boombox/tools/art.py`.

The owner gives these recordings to anyone who wants to use them: “They can be public, creative commons license or whatever’s most permissive. I’m giving it to anyone who wants to use it.” They are dedicated to the public domain under **CC0 1.0 Universal**: copy, change, distribute and perform them, including commercially, without asking and without credit. [CC0 1.0 legal code](https://creativecommons.org/publicdomain/zero/1.0/legalcode)

The files this covers are `packs/voice-bro/*.wav`, `packs/voice-neutral/*.wav` and `packs/schwomp/*.wav`, except the four short interface blips in the two voice packs (`window-open`, `window-close`, `workspace`, `volume-tick`), which are synthesized and stay under the MIT license below.

`boombox/tools/speech.py` remains as a developer tool that can render a synthetic Neutral pack with Kokoro-82M v1.0 (Apache 2.0) and the `bm_george` voice; none of its output ships. [Original model and license](https://huggingface.co/hexgrad/Kokoro-82M)

MIT License

Copyright (c) 2026 HyprBro contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
