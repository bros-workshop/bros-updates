# Walk Through: licenses

| what | license | notes |
|---|---|---|
| everything here except the recordings below | MIT (ours) | original work, the words in `voice/house.toml` included |
| `voice/*.opus`, the guide’s lines in Show Me Around | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | We synthesized the [tour script](voice/house.toml) with [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) by Kyutai (model CC BY 4.0), trimmed and leveled the recordings, then encoded them as Opus. |

Kyutai’s **Michael** voice comes from speaker p360 of the VCTK corpus, Centre for Speech Technology Research, University of Edinburgh ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).

The tour plays the recordings directly. The [recording tool](tools/voice.py) uses separately supplied model weights and a Michael voice embedding to make new lines. Neither is included with the tour.
