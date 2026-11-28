# Licenses

Boombox’s code, scores, synthesized instrument sounds, interface blips and waveform artwork are provided under the MIT license below. Imported packs retain the licenses of their creators.

Python, PyGObject, GLib/Gio, GUdev, PipeWire, NumPy and Pillow are external dependencies used through their installed APIs or binaries. This component bundles none of their code.

The Bro pack uses the original pre-rendered Piper Bryce performance. Bryce Beattie identifies the voice model and its recording dataset as public domain. [Voice author’s terms](https://brycebeattie.com/files/tts/) · [Pinned model card](https://huggingface.co/rhasspy/piper-voices/blob/5ec43b186ef915a195d3ddbcfd9916e76c503c3f/en/en_US/bryce/medium/MODEL_CARD)

The Neutral pack uses Kokoro-82M v1.0 and the `bm_george` voice to read HyprBro’s scripts. The upstream model is licensed under Apache 2.0. Generation uses the FP16 ONNX conversion and the v1.0 voice bank. Only the resulting audio and picker assets are required for playback. The developer renderer pins both input files by SHA-256. [Original model and license](https://huggingface.co/hexgrad/Kokoro-82M) · [Upstream voice list](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) · [ONNX renderer and published assets](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0)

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
