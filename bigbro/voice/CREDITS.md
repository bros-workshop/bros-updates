# Credits for these recordings

Big Bro’s [waiting lines](lines.json) were made for BrOS on December 16, 2026. The original takes were 24 kHz mono WAV files. The distributed recordings are the Opus files listed in [clips.json](clips.json).

- Kyutai’s **Jean** voice comes from EARS speaker p010, `ears/p010/freeform_speech_01_enhanced.wav` in [Kyutai’s voice collection](https://huggingface.co/kyutai/tts-voices). [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) permits **noncommercial use only**.
- The speech model is [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) 100M by Kyutai, `kyutai/pocket-tts-without-voice-cloning`, revision `0fc18535ef60b43603130f82832a2b6dbbe6b04b` ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- We synthesized new speech, trimmed the initial silence, kept the full decay after each last word, set sentences 0.55 seconds apart, evened out the loudness and encoded mono Opus at 48 kb/s.

These clips play without the [optional speech kit](../README.md). Keep this credit with the recordings.
