# Big Bro's waiting lines

[lines.json](lines.json) holds what Big Bro says while a person waits. The lines are fixed, so they can be recorded ahead of time and start without waiting for a model.

Each line has an `id`, its `words`, a `kind`, a `mood`, a `when` and the facts it `needs`.

| Kind | What it does | `when` |
| --- | --- | --- |
| `heard` | Shows he heard, within a second. | command, question, worried or neutral |
| `checking` | Names a check that is running. | which check |
| `waking` | Covers a slow start. One per start. | cold-start |
| `working` | Fills a long think. | the silence so far: 8s, 20s, 40s or 70s |
| `got-it` | Turns into the answer. | answer |
| `stuck` | Says plainly that it isn't working. | stuck |
| `done` | Confirms a simple request. | done |

## Rules for choosing a line

- **Every fact in `needs` must be true at the moment the line plays.** The `facts` list in the file says what each one means. A fact nobody can establish counts as false, so its lines stay silent.
- A `heard` line approves nothing and reports nothing. If the request is hard to read, use `neutral`.
- When the person sounds worried, play `calm` lines first and `plain` ones after. Never play a `dry` one.
- Prefer the line with the most facts behind it. “The disk has room” beats “Still thinking.”
- Lines that need `can-reply` invite an answer. Play one, then leave room for it.
- Don’t repeat a line in a session until the rest of its group has played.
- Skip the line if the answer is ready. Stop at once if the person speaks.
- If work stalls, switch to `stuck`. A `working` line may play only while `thinking` is true.
- Many `done` requests need no words. If the person can see it happen, silence is fine.

Several `done` lines are for abilities Big Bro doesn’t have yet. Their facts stay false until he does.

## Changing a line

Write for Jean’s voice: two to six plain words, one thought and clear consonants. He mumbles long lines, so cover a long wait with several short ones and silence between them. Leave out jokes that need a setup and reassurance nobody asked for. Once a release has shipped, give a new line a new `id` and keep retired ids retired. Then run:

```sh
tools/testguard run python3 -IB bigbro/test/t_voice_lines.py
```

Recordings use Kyutai’s Jean voice, which is licensed for noncommercial use only (CC BY-NC 4.0). See [credits and changes](CREDITS.md). Keep the credits with the clips.

## Timing and playback

[The chooser](../waiting.py) keeps a session history. Call `begin(words)` at the end of a turn, then `tick(facts)` with the current set of facts. A cue has an id, a monotonic start time in seconds and a reason. The first 350 ms stay quiet for quick answers. At least 0.8 seconds separate the end of one line from the start of the next. An interruption stops him at once. Nothing is selected in advance. Answer and completion facts cancel the wait. The answer path owns any spoken transition or confirmation.

[The player](../speaker.py) has a separate input pipe so typing can interrupt a blocked request. Send one JSON object per line. The glass sends `{"begin":"…"}`, then complete snapshots such as `{"facts":["turn-over","check:disk"]}`, and `{"stop":true}` on interruption or completion. An input source can send `{"speaking":true}` at speech onset. Each new request needs a fresh begin. The glass currently knows about folder scans. A future model driver must send progress facts, including `thinking` only with recent output, and report stalls explicitly. Refresh thinking within five seconds or it expires. Supply `problem` for complaints, even when the words are ambiguous.

The player sends a number from zero to one per line, returning to zero on stop. [clips.json](clips.json) stores 40 ms RMS samples from decoded Opus, scaled to full motion at twice the target RMS. The clock starts at player launch. It does not measure speaker latency. Boombox supplies the master switch, volume, inhibition and Do Not Disturb policy. Unknown policy stays quiet.

Repack with `python3 -IB bigbro/voice/pack.py /path/to/selected/clips` using the selected WAV files, clips.json and CREDITS.md. Keep the full decay of the last word in each clip, and 0.55 seconds between sentences. The guarded test below uses only a private PipeWire graph.

```sh
tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_waiting.py
```
