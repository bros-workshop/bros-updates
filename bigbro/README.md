# Big Bro

Open **Big Bro** in the launcher, press **Super+B** on the new shortcut map, or run `bro big bro`. If you changed that key, your choice wins. Esc closes the instrument. Click the filament to fold it and stop sampling, then click again for a fresh view.

## Silent text preview

Launch `qs -p "$HYPRBRO_ROOT/bigbro/ui/film.qml"` with `FILM_REQUEST` and
`FILM_ANSWER` set to two short plain-text lines. Pass the resolved Deck's
palette object as JSON in `FILM_PALETTE`. Set `FILM_WAKE` to the desired
start time in Unix milliseconds and launch early. The click-through overlay
logs `FILM crystal painted` after the first decoded frame and a window swap.
It unfolds on cue, types the request, thinks at 1.6 s, answers at 2 s,
folds at 3 s and quits at 3.5 s. It uses the installed crystal renderer
without starting the assistant, playing sound or using the microphone.
Omit both lines to keep the original 8.35 s wake close-up.

## Hold to talk

On the new shortcut map, tap **Super+B** for the dashboard. With the local input kit, a tap also starts listening. Wait for **Mic on**, then pause to send. Hold it until **Mic on** appears, ask a question, then release. Press it again to interrupt him. Esc closes Big Bro and stops audio. Locking or suspending also ends the conversation. A hold ends on release. With the local input kit, you can also tap the microphone in the ask bar without enabling Hey Bro. Tap again to cancel. Each hold has a 55-second safety cutoff.

Try “Read my latest T3 messages.” Big Bro quotes the first line of one reply at a time. Choose **Next reply** to continue. Big Bro reads only active project IDs and names from T3’s local project directory in read-only SQLite mode. If the schema is unfamiliar, it tries the current directory. The T3 CLI lists threads, reads replies and sends approved messages.

Hold and say “Tell website try the blue header.” Check the thread and text. If several titles match, choose one first. Press **Enter** or hold again and say **“send it”** by itself. Say **“scratch that”** on another hold to discard the draft. Only the reviewed message goes to the thread’s AI provider. T3 attributes it to an agent. A waiting question may receive it as an answer.

Voice input uses the full speech kit in `~/.local/share/parakeet`. Without it, his microphone and Hey Bro offer it: the size, one button, how far it is and Stop (`speech_kit.py`, on Speak Easy’s downloader). Speech uses the offline Python 3.14 Pocket TTS kit in `~/.local/share/bros-models` and [the credited noncommercial voice](voice/CREDITS.md). When Zone detects that the computer is idle, Big Bro checks for power and enough free memory before it unpacks the kit and caches Python bytecode (about 640 MiB total). It exits without keeping a model in memory. A request before preparation finishes can take longer. Big Bro can say “Just a moment” while loading. Interrupting him keeps the model available for another request. Closing Big Bro or leaving speech idle for a minute releases it. No audio is saved. The separate waiting-line setting controls automatic clips. Typing works without either model.

## Read new T3 messages aloud

Turn on **Read new T3 messages aloud** in Toggles → Big Bro or say `bro read my new T3 messages aloud`. It starts off. You can also say “Read my new T three messages out loud.” Choose **Save change** and listen for the setting name and its new value. Use `bro stop reading my T3 messages aloud` to turn it off. Anyone nearby can hear replies. This requires the local voice kit and a running T3 Code session.

Big Bro starts with new messages only. Questions come first. If T3 reports a pending request without its wording, he says which thread needs you. For a finished reply you hear the thread name and up to three sentences covering the result and what still needs attention. Several replies together get one short announcement. Scheduled roundups and final answers after a helper finishes count. Direct messages between agent threads stay quiet. Esc stops the announcement on both shortcut maps and still reaches the focused app. Hold Super+B to interrupt and talk.

On longer jobs, Big Bro can also report progress about once a minute. After 40 seconds the reader looks for a completed message that reports a result and leaves at least 55 seconds between progress announcements across all threads. Big Bro skips stale or interrupted updates and stays quiet when the conversation might be private to an agent.

Questions and finished replies come first. When T3 keeps working with one question open, Big Bro can read new results posted at least 55 seconds after that question. Approvals, multiple requests and requests the reader cannot identify still pause progress for that thread. A progress update never changes where “reply” goes and never goes into a catch-up.

Big Bro quotes complete sentences. On longer replies the optional offline model can help pick highlights while the voice loads. It sees only eligible text, returns sentence numbers and closes after each use. Big Bro can start speaking without waiting for it. On battery, with low memory, or when the model is busy or absent, the same length limits apply to a selection made by simple rules. Questions and progress updates bypass the model.

When the same thread finishes again within a minute, its latest answer replaces the previous one without a second announcement. A pending request can still interrupt. For ten minutes after a single announcement, ask Big Bro to “read the rest,” say “next” for the next older reply in that thread, or say “reply, try the blue header.” Review the destination and message before sending. A group of finished threads has no automatic reply destination. Use “tell” with a thread name instead.

Calls, active microphones (including Hey Bro), games, Locked In, quiet time, other Big Bro speech and screen lock pause announcements. When you return, Big Bro gives one short catch-up. Apps that bypass PipeWire or hide their call status can escape detection. T3 does not reliably identify the visible thread, so Big Bro can read a reply you’re looking at. Incoming speech has a modest level and clarity boost with softened peaks. Other speech, media and Mixer settings stay unchanged.

The reader coalesces local SQLite file changes. Read-only queries check thread and parent IDs, latest and last completed run IDs, status and pending requests. For running threads, the reader also checks the latest top-level message type, status, position and time. It asks the T3 CLI for text on a new completion, request or eligible progress update, then checks that the progress message is still current. A new run can start while the voice loads without dropping the finished answer. Older stores can still report replies and questions without progress. On unfamiliar schemas, the reader uses the existing project directory and CLI scan at most once every 30 seconds while changes arrive.

Thread names and messages come from the CLI. The service journal records reasons for skipped announcements without thread names, IDs or message text. The follow-up reference in the runtime directory holds IDs, a timestamp and digests of the quoted sentences. It contains no message text. Per-thread timestamps and reply digests in the runtime directory coordinate the one-minute window with manual reads.

## Hey Bro

**Listen for “Hey Bro”** in Toggles → Big Bro is off by default. The same switch answers to `bro turn on Hey Bro`, `bro turn off Hey Bro`, `bro is Hey Bro on` and `bro reset Hey Bro`. It needs the optional English wake model and the prepared voice kit. Nothing downloads automatically.

**Wake phrase**, just below it, changes the words. Type your own, like “Hey Computer”, or say `bro set wake phrase to Hey Computer`. `bro reset wake phrase` brings back “Hey Bro”. Big Bro takes the same sentences himself (“what’s your wake phrase?”, “change your wake phrase to Hey Computer”) and shows the new words for you to save. The listener picks up a new phrase within a second, and every label that names the phrase shows yours. Big Bro refuses phrases the wake model handles badly and says why: one short word, everyday words like “thank you”, numbers, non-English letters, and more than five words. [WAKE-PHRASE.md](WAKE-PHRASE.md) has the measurements behind those limits.

A dot on the Top Shelf microphone means Hey Bro is listening. Capture requires a visible icon on the focused screen. A hidden bar or missing icon pauses listening. On shells without frame confirmation, the next widget update after drawing the dot stands in for a frame, with separate checks for bar visibility and reserved space on the focused screen. Say “Hey Bro,” wait for **Mic on** in the dashboard, then ask a question. Pause for 1.2 seconds to finish. After a wake, Super+B tap or microphone tap, wait for him to finish and **Mic on** to return. Try “What’s filling my disk?”, “Open the biggest one” and “Go back.” Eight quiet seconds end the conversation. Each automatic recording has a 30-second safety cutoff. Review a draft and use Enter or a separate Super+B hold to confirm. You can say “Hey Bro” again while the dashboard is open.

This is experimental. “Hey bruh,” “hey brother” and someone quoting “Hey Bro” can all open the dashboard. Use Super+B when an unintended start would matter.

The detector processes 80 ms of local audio at a time. It saves nothing and passes no wake audio into the request. The detector, microphone button, holds and follow-ups all depend on an active, unlocked local session, a clear sleep state, Send’s game status and an unmuted default input. PipeWire input streams from other apps and phone, communication or game roles pause listening. A call with no capture stream or identifiable role is invisible to this check. Turn the switch off for apps that bypass PipeWire.

The local wake kit is [k2-fsa’s English GigaSpeech Zipformer](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/), archive `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2` in [kws-models](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models). The [published inventory](https://huggingface.co/ipsilondev/sherpa-onnx-kws-zipformer) reports Apache 2.0 in the model card, 17,626,723 bytes and SHA-256 `f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a`. The speech kit brings the five files it needs, and SentencePiece. A PC that has the archive’s own folder under `~/.local/share/bros-models/speech/` can use that instead. The switch verifies the three int8 networks, tokens and BPE model before enabling.

## Do it when you say it

A spoken request happens at once when the words came out as one thing, “put it back” returns it, nothing is lost, sent, bought, installed or shown to anyone, and no guard goes down. Everything else waits for a hand, with one line that says why. When he isn’t sure he asks, and “yes”, “no”, “the second one” or a name answers.

[The registry](abilities.py) holds that answer for each ability in its `said` field: `STARTS`, `TIGHTENS`, or the reason it waits, a key of `WAITS` in [words.py](words.py). An ability that says nothing waits. `TIGHTENS` is for a guard, which has a direction: turning the microphone off, lowering the sound or locking sooner starts, and the way back waits. A change whose direction depends on its values carries its own reason in `guard`.

“Put it back” works by voice for 15 minutes after a change, also once the card is gone ([put_back.py](put_back.py)). It checks that nobody changed the same thing since. After changes of three different kinds without a fresh “Hey Bro” or a tap he asks before the next one, so a film can’t run through your settings. A recording that began in the middle of somebody’s sentence gets a question too. [doing.py](doing.py) has the short everyday ones: pause, play, a desktop, an app, a screenshot, lock and sleep. [plugged.py](plugged.py) has Wi-Fi, airplane mode and ejecting a drive.

**Do it when I say it**, in Toggles → Big Bro, is on by default. `bro turn off do it when I say it` brings the review back for every spoken change.

After “Hey Bro” the answer is drawn to be read from three meters, and it closes by itself. “A bit louder” goes on from the last change. “Thanks” or “that’s all” ends it.

**With a controller.** While a card waits, hold the bottom button for yes or the right one for no. On a Nintendo pad those two are the other way around, and the card shows the buttons as yours prints them. The D-pad moves between choices. [pad_answer.py](pad_answer.py) opens the pad when such a card appears and closes it with the card. It counts as a hand for anything that waits. It never answers a password. While Send says a game is running it stays out of it, because the game would get the same presses.

## Try it without typing

- In **Toggles → Backpack**, open a mounted USB drive and choose **Use as Backpack** to create a new backup folder. Only pair a drive you trust. Anyone with access to it can read the copies. A paired drive gets one quiet offer when mounted in Files. Nothing starts copying until you approve. Ask `bro back up my files`, `bro get back a file I deleted` or `bro when was my last backup`.
- Choose **Storage → Back up a folder** or **Big Bro** in Toggles. Open a USB drive in Files, choose one folder in Home and review the drive, count and size. Once you approve, you can ask another question or close Big Bro. Reopen him to check progress. **Stop** leaves unfinished work marked **Incomplete**. Use **Eject** in Files and wait for the all clear before unplugging.
- Pick a point on the graph or a process to inspect that reading. Scroll the process list and choose **CPU per core** or **Memory** to sort it. The CPU graph shows the whole machine. A process shows CPU use as a share of one core and can exceed 100%.
- Big Bro stays out of the process list until you ask “What are you using, Big Bro?” His work still counts in the whole-machine graph. Select **App caches** in the folder list to see what it holds and the real folder name.
- Pick Storage, then **What’s filling my disk?** Choose a folder to see the next level. Use **Back** or **Open in Files**. Pick CPU temp to investigate a fan, or choose **Why is it slow?** to check for apps waiting on memory, storage or CPU time. After trying the suggested step, choose **Check again**.
- With sound playing, choose **Where’s my sound going?**, pick an app, then choose an output. The app moves for 20 minutes. Choose **Put back** to end the move early.
- Say “Use my headphones” or “Play sound on the TV” to move all sound at once. **Put back** returns the output you had. Apps with their own output keep it, and Big Bro names them.
- Try “Make Discord quieter,” “Set the volume to 40%,” “Mute my mic” or “Who’s using my microphone?” The volume and mute controls use Mixer. **Put back** restores the earlier level or mute switch if it still matches. Big Bro asks before opening a muted microphone or raising a level above 100%.
- Choose **Settings** to try a longer notice, move it to a corner, or pick a different look for the bar. A clear, reversible choice takes effect immediately. **Put back** restores the exact previous choice, including whether your Deck or a default supplied it. The latest setting receipt lasts until you fold or close the instrument.
- **Pointer, text and appearance** offers larger text, a different Deck, pointer sizes that fit this display and more opaque windows. The preview uses the local Studio pictures, sample lettering or a small example of the window shape. No desktop change is needed to see an example.
- Choose **One at a time** to see the choices in turn. Click the picture or press Enter to try the one on screen. **Keep going** picks up from there. **Put back** returns to the setting you had when the list started, even if you tried several.
- Choose **Afterglow** under **Pointer, text and appearance**. See what is warming the screen and pick a timer to warm it or see the original colors. **Put back** ends the timer early.
- In **Settings**, choose **Movie, presentation or bedtime**. Tell Big Bro “We’re watching a movie,” “I’m presenting” or “Let me sleep.” Choose a length or a sound output if he needs one. Watch the checklist fill in and use **Put back** to end it early. A later manual change wins.
- **Hold a scene** keeps the current screen colors and quiets ordinary notices. Choose the length and review the two changes together.
- Choose **Settings**, **Device checks**, then **Game controllers**. Select the controller if there’s more than one. Choose **Test buttons** and press a button. **Stop test**, typing, leaving the card and closing Big Bro all end the test.
- Choose **Settings → Device checks → Desk setup**, or **Big Bro → Remember this desk setup** in Toggles. Pick each workspace and the sound output separately. **Save for next time** takes effect when these screens reconnect. You can change the saved choices or turn them off from the same card.
- Pick **Network** to see the default connection, then Wi-Fi, Ethernet or Bluetooth. **Check again** compares two recent readings on the same Wi-Fi network. **See in Hardware** opens the status view for that device.
- Under **Device checks**, **Printers** shows queue problems and your active jobs. **Screen brightness** compares the requested and reported backlight levels. If Afterglow is dimming the screen, you can pause it to compare. Try a brightness key, then choose **Check again**.
- **Settings → Speak while I wait** lets Big Bro speak during longer checks. Type to interrupt him. The default is off. Use `bro set bigbro voice on` or `bro reset bigbro voice`. [Voice credits](voice/CREDITS.md) cover the bundled noncommercial recordings.
- **Show command** reveals the exact Lingo command for a supported action. Copy puts text on the clipboard. Neither button runs the command.

Ask “Move Discord to my headset for 20 minutes” or “Hide the battery” to make a change. Ask “What would dark mode look like?” for a preview or “What’s the command to hide the battery?” to copy a sentence. “Review” before a request lets you inspect a change before you apply it.

“I can’t hear anything” checks the output level and mute switch. “Why can’t I hear Discord?” checks where Discord is playing. A complaint can bring up a reading or a picker. “Don’t change it” and “Leave it alone” stop there.

## Interrupt a list

Ask “What Decks are there?”, “Read me the mouse effects” or “What can the battery look like?” Big Bro names what you’re using and shows a picture when the owner supplies one. Long lists start with three different choices. Pick **More** for the next group.

Typing freezes the list at your first keystroke. Try “ooh, that one”, “the one before”, “the second one” or part of a name. If two names fit, Big Bro asks which one. If a picture just changed, “that one” refers to the one you were reacting to. Clicking a picture always picks the picture you clicked.

“Slower”, “go back”, “stop”, “no”, “not that one” and “skip” only move or pause the list. Browsing never writes a preference. A manual change takes precedence over a later try or a return.

## What it checks

The microphone meter runs only when you start a test. Open **Settings → Device checks → Microphone level → Test microphone**, or ask “Test my mic.” The level belongs to one input, checked by name, node number and serial. The meter stops after ten seconds or on Stop test, typing, changing inputs, leaving the card, losing focus, folding or closing. The window reports only whether a signal reached BrOS, hit the limit or stayed quiet. The result and levels stay out of history. There is no audio file, playback, speech input or background recorder.

The live graph keeps a minute in memory. [Recent readings](recent_readings.py) reuses those frames while the instrument is open. It saves one sample every 15 seconds and on a change of power source reported by Send. Folding or closing the instrument stops sampling. No timer or service runs for history.

Up to 64 samples from the last 15 minutes can be read in this login. A sample contains the time, power connection, CPU and memory percentages, a gap marker and the name of a recognized app when one led CPU use. It omits process arguments, window titles, filenames, URLs and battery charge. The private file `$XDG_RUNTIME_DIR/bros-bigbro-readings.json` has mode 0600. Expired samples are pruned on opening and during use. Logout clears the runtime directory. If the directory isn’t private, the history stays in memory for this window.

Ask “Why?” after a battery estimate or a peak to see which readings led to it. “What about yesterday?” can use a sample from just before midnight if it still falls within the 15-minute window. There’s no saved log of battery charge.

The graph leaves missing intervals empty. An available GPU clock is labeled in MHz, with a utilization trace only when the device supplies a percentage. Traffic uses local interface counters.

Storage shows the space used and free on the drive containing Home. A low-priority worker counts allocated blocks in Home, including hidden folders, without reading file contents. It skips links and nested mounts and counts hard links once. The list shows the 48 largest directories at each level and combines the rest with files in that folder. Selecting a directory starts a fresh count there. Back restores a finished count or restarts an unfinished one. Closing, folding or asking something else stops the worker. No list is saved.

Choose **Storage → Disks and partitions** or say `bro show my disks`. Select a disk to see its partitions, then choose **Count files** on a mounted volume. Open a folder to count just that folder. **Stop** cancels the count. **Refresh** on the disk map checks for newly connected drives.

On the disk map, press **Alt+Up** to go up a folder or **Alt+Left** to go back. Press **F5** to refresh the map or count the current folder again. F5 leaves a running count alone. Finish or clear any message you’re typing first.

After the count finishes, click a row marked **Show in Files** to highlight that file in its folder. You can also press Tab to reach the list, use the arrow keys and press Enter. Big Bro checks that the file and drive still match the count. If they changed, choose **Refresh**. If Files didn’t respond, try the row again. When Big Bro can’t identify a drive, you can still read the list. Selecting a row never asks Files to open or run the file.

**Up one folder** can bring back a recent count of a large folder. **Snapshot** shows when Big Bro counted it. A file deeper in the folder may have changed since then. Choose **Refresh** in the folder to count it again. Big Bro keeps at most one previous count in memory and reuses it only within five minutes. He checks the drive, folder and listed items before showing it again. Closing the disk explorer drops that count.

Apps and system includes readable parts of /usr, /opt, /etc and /var/lib. Package downloads covers the pacman cache. Each starts at a separate verified root on the Home filesystem. Other is the positive balance against reported use. Allocations can exceed reported use when blocks are shared. The negative balance is the net difference, not a measurement of shared space or a promise of what removal would free. Restore points have no separate estimate.

A timed move covers the selected app’s playback, including its saved output. Mixer owns the change and timer, so the move can finish with Big Bro closed. It leaves the microphone and default output alone. A later manual choice takes precedence. An ambiguous app, split route or changed endpoint needs another look. The result checks playback links and the saved choice, which cannot establish whether a listener hears sound.

Hardware can identify a controller without opening it. Only a visible button test opens a read-only joystick connection for up to 12 seconds. It ignores stick movement and buttons already held down. The first new press ends the test. Big Bro never opens a keyboard, mouse or general input event stream. The game still decides which controller is player one.

The investigator’s answers are in [words.py](words.py) and the [waiting lines](voice/README.md) have their own recordings. Each answer holds its short spoken line and fuller written version. The field uses local Lingo as a parser. No text is passed to a shell.

## Abilities and settings

[The registry](abilities.py) describes each ability’s typed inputs, requirements, effect, verification and way back. Storage, performance and playback own the first five journeys. The settings family uses `settings.read`, `settings.choices`, `settings.list`, `settings.change`, `settings.reset` and `settings.restore`. Abilities can observe or propose. Only the backend can commit a proposal.

[The list](listing.py) takes a clock, presentation events and interruptions. A player reports when the next item appears. The 0.8-second reaction window lives in one constant. A stale advance, a delayed button or a second choice during a save cannot move the selection. A verified return restores the original saved or inherited value.

[Follow-ups](turns.py) use the current card, its choices and the last verified selection in this window. Try “Why?”, “A little more” or “No, the other one.” When two choices fit, Big Bro asks which one you mean. “Undo that and try the second one” offers one replacement for the same setting. **Put back** then restores the value from before the first choice. Closing the window clears this context. Conversation history stays out of files and model prompts.

[One decision](decision.py) separates explicit reversible actions from questions, previews, ambiguous requests and broader changes. If two choices fit, Big Bro names them. A review expires after 45 seconds and takes a hand on that card: a click, Enter or a held controller button. No sentence can accept a pending review. [What starts when you say it](#do-it-when-you-say-it) is written next to each ability. After a change the backend checks the owner again. A failed check triggers a return while the change can still be identified as ours. A newer manual choice wins.

[The adapter](controls.py) joins Lingo’s setting index and Studio controls. Each supported owner supplies its saved value and the default underneath it. Top Shelf checks both the Deck and the saved choice under its writer lock. System Notices checks the expected value under its own lock. When either one has changed, the newer choice wins. A return to an inherited choice removes only the override that Big Bro added. An unconfirmed return points you to the owner for a check.

Try “Make the notices stay longer,” “Hide the battery,” or “What’s the command to hide the battery?” A precise request can also use an existing Lingo sentence such as `bro set bar meter style ring`. The card shows a preview when Studio ships one. The receipt checks the saved choice and the owner’s output. A screen preview cannot confirm what a person saw.

Fit saves pointer and font settings across Decks. A window change affects the named Deck only. LongBoard checks the reviewed layers, resolved Deck and current marker under its publication lock. A Deck switch uses the same installed picker choices as Studio, limited to built-in Decks that resolve cleanly and need no special consent.

| Left to its owner | Why |
| --- | --- |
| Sign-in, passwords, boot, administrator actions and updates | Open the relevant page for its own review. |
| Deletion, recording, reporting and network features | Outside this version. Folder inspection is read-only. |
| Linked choices, compound values and free-form fields | The adapter needs a bounded value with independent readback and return. |
| Unavailable devices, inactive Prism controls and unresolved values | No reliable active choice to verify. |
| Parked, personal or opt-in Decks, conflicting per-Deck choices and held components | Review with the owner to preserve the current setup and any required consent. |
| A temporary setting without an owner timer | Big Bro can close at any time. Mixer, Afterglow and Notices keep their own timers. |

### Reminders, timers and alarms

“Remind me at 6 to call Oz”, “set a timer for ten minutes”, “wake me at 7”, “what timers are running?”, “move Oz to 7”, “cancel the pizza timer”. A clear request is carried out at once, spoken or typed, and Put back undoes it. Removing one is the same. Clearing several waits for Enter. A time that could be two is a question with both as answers. A reminder without a subject is set, and he asks what it is about. `timer_cards.py` turns the plans of [reminders](../reminders/README.md) into his cards and lines. The list, the times and the ringing are there, so closing Big Bro or restarting the bar takes nothing away.

## Briefs

Plain commands and existing abilities get first choice. For an unresolved request, [the finder](briefs.py) can select one of the [briefs](briefs/README.md) or decline. [Plans](plans.py) handles game stutter and power, recent changes, a busy fan, an earlier look and screen comfort. For other topics, [the shared answer](advice.py) looks up the brief’s checks and offers one next step. It uses current readings, a named page, an unconditional instruction or a keyboard shortcut. Example answers and commands are never run. A change reached through a follow-up menu still needs approval. A loose match can offer a review. Only the person can approve it. **Put back** checks the last card’s changes in reverse order and skips any setting that no longer matches.

The checks use current pressure, Send’s prediction, active playback routes and the open graph. Deck history records switches. It cannot recover edits to individual overrides. A release link and a power pin carry file times. BrOS has no general device history or time of charger connection. If there are several possible earlier Decks, choose one. The built-in screen reports brightness when the driver supports it. Super+X opens the shelf for manual adjustments. Afterglow has a timer.

[The optional reader](thinking.py) looks in `$XDG_DATA_HOME/bros-models` for Qwen3.5 4B and a local llama.cpp runtime. A request can start the reader only with a prepared list and at least 3.5 GiB available. The server runs at low priority in a private network and PID namespace, with a private Unix socket. One copy of the fixed prompt goes in `$XDG_CACHE_HOME/hyprbro/bigbro/briefs/briefs.slot`. Only the brief ID comes back to the planner. Words answer while it starts, when memory is tight or when the reader is unavailable. The server stops after five idle minutes or when the worker exits.

### Preparing an offline model

The desktop checks every three minutes for installed weights. With a local runtime, confirmed wall power and an idle report from Zone, the user timer runs `python3 -IB bigbro/thinking.py --prepare` in the background. A first read can take several minutes. Input or loss of power pauses the private server. After six minutes paused or when memory is tight, it exits and a later idle check can try again. A new prompt, replacement model or damaged list also triggers preparation. Questions use word matching until the list is ready. This step does not acquire the model.

## Tiny miracles

| Cataloged | Built | Passed on a fresh install |
| ---: | ---: | ---: |
| 204 | 67 | 5 |

[Read the requests by family](journeys/README.md). Each has a stable number and a way to tell when it works.

BB001–BB004 and BB016 passed at 58e00316 on a clean BrOS 2026.12.0 Full Send guest with the branch components installed through their hooks. The guest ran Hyprland and had no network. It used two silent app streams, two virtual outputs and the real Mixer timer. Files opened the selected folder and the test file kept its checksum. A missing fan sensor exercised the fallback. That guest predates the direct-action rule. The new policy is covered in the guarded desktop and playback checks. A physical headset and fan still need a check on hardware.

**BB001 · “Move Discord to my headset for 20 minutes.”** Mixer reads active streams and the saved output. Big Bro checks the live route, saved choice and timer, then offers early return. Two matching headsets produce a question naming both. The private playback tests also force a failed check and confirm restoration. Discovery, teaching and undo count as part of the same journey.

**BB002 · “What’s filling my disk?”** Show space for the Home drive first, then rank folders as the count grows. Name the two largest measured items in the short answer. Stop on request. Recheck the directory identity before passing a local URI to Files. Guarded fixtures cover skipped mounts, symlinks, a changed folder and partial results. A private desktop bus received the selected URI.

**BB003 · “Why is it slow?”** Compare the open graph’s last ten readings with the pressure counters used by `bro load`. Name the observed wait, show the relevant process where available, and suggest a specific check. **Check again** compares readings without changing anything. Guarded fixtures exercise memory, storage, CPU, GPU and interrupted sampling.

**BB004 · “Why is it loud?”** Read the fan counters used by `bro heat`, alongside CPU temperature and use. Report the fastest fan or a missing sensor, then offer an app or CPU view and a repeat measurement. Guarded fixtures cover a slower fan and missing sensors. A physical fan has not been tested.

**BB012–BB013 · Earlier readings.** Pick a point in the graph and ask “What happened at this peak?” The card stays with that exact second. For a longer view, choose **Settings → Recent readings**. Ask “Was it like this before I opened you?” or “When did I plug it in?” and choose **Compare with now**. The charger answer names the interval between two observations. A break in coverage is marked explicitly.

**BB015 · “Which app is using the most memory?”** Rank whole apps by their combined resident memory and open the first result. The list groups related programs using a shared catalog and the app’s own launch information. Ask about a name or process number to see what a particular helper does. Only the selected reading shows the system names and numbers. A missing description is labeled as such.

**BB016 · “What are you using, Big Bro?”** Group the worker and glass, then show their total CPU, resident memory and raw process numbers on request. The nested desktop check showed both processes in the detail view and neither in the default list.

**BB058, BB087–BB089, BB091, BB112, BB118, BB120–BB121 · Appearance.** Preview a bigger pointer, interface or terminal text, the active window’s opacity, a wider outline, another Deck, dark apps, square corners or blur. Guarded checks used the real Fit and LongBoard commands, including the earlier choice, an absent override, a display cap and a conflicting manual change. The pointer check uses an installed Adwaita theme to exercise sizing without generating cursor art. Desktop previews use the active Deck’s palette.

**BB074 · Power level.** Open Battery and select **Power level**, or ask “Which power mode am I in, and why?” Send checks the rule it applied. “Use Chill for 30 minutes” leaves your usual rule intact. Its timer keeps running when Big Bro closes. **Put back** ends it early. A manual switch cancels it. Locked In also affects automatic locking, so Big Bro asks first. Guarded tests cover a watcher restart, changed power source, a failed hook, the old pin and a later manual switch.

**BB204 · “Test my microphone.”** Quickshell’s peak meter opens only on the visible test card and never changes the selected input. In the private desktop a generated tone moved the meter and a silent input exercised the quiet result. A physical microphone and headset still need a listener.

**BB042–BB044 and BB047–BB048 · Volume, mute and microphone connections.** Mixer identifies live app streams and device serial numbers. Ask which microphone a call would use to see the default input and connected apps. “I can’t hear anything” checks the output, mute switch and playback links. Mixed levels, unbalanced channels, replaced devices and later manual changes stop a write. The guarded audio graph exercises two playback streams and one microphone link for Discord alongside Firefox, including failure between stream writes and restoration after a failed check. Physical sound quality still needs a listener.

**BB054 and BB057 · Game controllers.** Ask “Is my controller connected and are its buttons reaching BrOS?” or “How much battery does my controller have left?” Hardware matches the joystick and the device battery to the selected attachment. Guarded tests used an invented device tree and a pipe carrying Linux joystick events. They checked two matching controllers, device replacement, expired access, held buttons, timeout, a press arriving with Stop and closing the worker. A physical controller still needs a check.

**BB069 · Mouse effects.** Ask “Turn off the trail behind the pointer.” Fluid checks the current Deck and the effect’s revision under its own lock. Put back restores your saved effect or lets the Deck choose again. The guarded test exercised Fluid’s real store and renderer file with a simulated installed renderer. It did not change a live pointer.

**BB070–BB072 · Battery.** Choose **Settings → Device checks → Battery** or ask “Can I watch a two-hour movie without plugging in?” Big Bro estimates time at the current discharge rate and compares it with the length of the movie. **Check again** measures the new rate once playback starts. “Is my charger keeping up?” compares external power with the direction of charge. **Battery health** compares full charge with design capacity.

`battery.read` and `battery.inspect` share Lingo’s `bro battery` counters. Guarded checks used simulated battery and charger readings, including a draining laptop on external power, two packs of unequal size, a peripheral, absent counters and a charge-based device. Time until full comes from the charging rate. A missing discharge rate leaves runtime unknown. A physical battery still needs a check.

**BB077 · “Keep my screen on for this presentation.”** Choose **Settings → Keep the screen on for a while**, pick a length or say “45 minutes.” The result shows when automatic locking and sleep resume. **Put back** ends that timer early. **Lock the screen** asks separately before locking. Leave the lid open if you step away.

The private desktop exercised Zone’s real watcher through a close, reopen and early return. Bouncer’s test build locked that desktop and unlocked it with the test credential. Zone held the timer throughout. Separate runs covered expiry during an idle countdown, the card refreshing at the deadline, and a later manual timer taking precedence even at the same length.

**BB082–BB083 and BB085 · Screen color.** “Turn the screen warmer” offers three durations. “Why is my screen orange?” checks the warmth the shell reports, the timer and the evening schedule. “Can I see the real colors for the next hour?” pauses a scheduled adjustment. Big Bro leaves other timers alone. The native Afterglow engine passed warming, pausing, early return and expiry with a test display and clock. A private desktop refused the color change and Big Bro verified that the original settings were back. No physical display was changed.

**BB086 · Built-in screen brightness.** Choose **Settings → Device checks → Screen brightness** or ask “Dim just the laptop screen for 20 minutes.” Top Shelf adjusts only the built-in backlight. A brightness key ends the timer. **Put back** restores the original hardware step. The lowest level is 20% or the higher minimum set in Top Shelf. When this control is unavailable, Big Bro still checks the driver and Afterglow and offers Hardware.

A private desktop exercised the real owner logic with a simulated panel. The tests covered a shell restart, a missed deadline, a newer choice, a failed check and exact restoration of step 573 out of 937. A physical panel still needs a check.

**BB096–BB098 · System Notices.** Choose a longer duration, a corner or the original renderer. Guarded tests checked the real notice owner, explicit and inherited values, stale approvals, readback failures and undo. The private desktop ran the full duration change and return through the keyboard.

**BB100–BB106 and BB109–BB110 · Top Shelf.** Change battery visibility and skin, meter shape, numeric labels, history lines, fullscreen pausing, icon colors, island pop-ups and Prism motion. The tests check owner writes on a disposable profile, including the actual shell preference for fullscreen pausing and the generated notification filters. The private desktop used Top Shelf’s battery fixture and verified the widget disappeared and returned. No physical battery was required.

**BB139 · “Remember this setup.”** Ask Big Bro or run `bro remember this desk setup`. Hardware recognizes a desk by the connected external screens. A distinct serial lets a screen change ports. If two screens report the same identity, the card names their ports. The saved record holds only display and output keys, numbered workspace placements and rule state. A visible Hardware card can offer to remember the setup once after both a workspace destination and the chosen output change.

Send’s existing monitor listener handles actual arrivals, with no startup replay. Unplugging returns the changes still owned by this visit. A manual move or sound choice wins. The private desktop ran two reconnects with Big Bro closed, real Sway workspaces, an adapter for Hyprland events and a private WirePlumber graph. The first unplug returned the laptop speakers and workspace. The second preserved a later choice of headset and third display. Send had one thread and used zero CPU ticks in a two-second idle sample. Physical docking under Hyprland still needs a fresh-install check.

**BB140–BB147 · Connections.** “My Wi-Fi isn’t working” checks the radio, switch, connection and the signal in NetworkManager’s cache. A comparison covers the last two local checks within a minute. The Ethernet answer distinguishes cable speed from the route BrOS uses. The Bluetooth answer lists connected devices. Tests used invented adapters, local routes and owner replies, including two default routes, hard and soft radio blocks, a cable taking over and a weaker Wi-Fi signal. No discovery, pairing or internet tests run here.

**BB149–BB151 · Printers.** “My printer won’t print” checks the local queue and offers a next step for the reported problem. See your active jobs or the default printer. An app can choose another printer. Tests used Hardware’s real queue reader against a simulated local scheduler, including out of paper, a held job, multiple printers and an unreadable queue. Document names and printer addresses stay out of the answer.

**BB157 · Computer model.** “What model of computer is this?” reads the make and model in Spotter’s local record and leaves out serial numbers. The checks also cover missing data and a repeated manufacturer. Device checks can list camera inputs without opening them. The camera request still needs a reliable hardware switch reading.

**BB126 · “Where did my browser window go?”** Choose **Settings → Find a window** for the open apps. Pick one to go to its workspace. A window tucked away or stranded on an unplugged screen can come to you. Big Bro checks the window, the process that owns it and the connected screens before acting, then checks which window is visible and active. Window titles stay out of the results.

Guarded tests cover minimized windows, ambiguous names, stale choices and a screen disappearing. Hyprland accepted the dispatcher forms in its configuration check. The private software desktop used an adapter to visit and recover a real Dolphin window. A physical display disconnect and the handoff under Hyprland still need a fresh-install check.

**BB164 · “Where did my screenshot go?”** Choose **Storage → Screenshots** to see the latest saved picture. **Open** uses the picture viewer, **Copy** puts the full image on the clipboard and **Show in folder** selects it in Files. **Save locations** explains the current shortcuts. Asking about Print on its own explains how to paste a selection.

The preview reads only recognized PNG or JPEG captures in the configured local folders. It skips links, checks the file again before use and keeps no picture history. The private desktop test compared all pasted bytes with a capture saved by Top Shelf and checked both handoffs. The image viewer was a test handler.

The catalog is a starting list. Each request counts once, regardless of its number of choices, commands or ways back. Guarded checks and nested desktop sessions do not count as fresh installs.

Tell Big Bro “I’m in a meeting” or “The baby is asleep” to review muting the default output and quieting ordinary notices for an hour. Priority alerts can still appear. Sound stays muted until you turn it back on. **Put back** restores only the switches Big Bro changed.

**BB201 · Quiet notifications.** Ask “Quiet notifications for 25 minutes” or choose a duration. The shell owns the deadline. Priority notices can still appear. The native test covers expiry, lock-screen quiet and a later manual change. The worker checks the shell’s timer and can end just that hold early. On an older shell, Big Bro opens the regular Do Not Disturb switch on request.

**BB202 · Hold this scene.** “Hold this scene for an hour” uses a shared end time and timer identifier in Afterglow and Do Not Disturb. The shell holds both timers when the window closes. You can ask to end the scene in a new window. A later manual choice wins even if it has the same deadline.

**Movie, presentation or bedtime.** These combine existing abilities in one checklist. Movie Night keeps the screen on through pauses, holds true colors, dims a bright laptop panel to 55%, quiets ordinary notices and checks the film’s sound. It can lower the film to 55% and move it to the selected output. Presentation uses true colors and at least 70% brightness. Bedtime dims to 25% or less, uses your usual warmth and leaves the ordinary sleep timer alone. Both quiet ordinary notices. Priority alerts still come through.

Each step checks its own result. A failed step leaves the successes in place. If you press play later, choose **Check sound** to add the film to the same checklist for the remaining time. A clear reply like “Through my headphones” picks one of the outputs on screen. **Pause** is a separate choice. Only an explicit return can restart the same player on the same paused track.

The private session receipt holds owner tickets and fingerprints. The existing timers work while the window is closed. If the film needs a lower level, a one-time user timer restores it through Mixer. Big Bro leaves the volume alone if he can’t arrange the return. Ask “Show my checklist” after reopening, or use `bro put the room back` to review an early return.

### Backpack and Restore

Backpack uses the same pinned drive, checked copier and personal preference as the one-folder action. It never mounts, formats, repairs or claims a drive on insertion. It recognizes one explicitly chosen USB volume under Files by its filesystem UUID, physical USB serial, partition facts, filesystem and size. Opening a different drive for recovery does not replace that choice. Only the paired computer holds the key for retiring its old versions. A fresh computer can read the dated indexes and recover files without that key.

- Select Home folders, including projects with local Git history. BrOS settings includes Deck preferences and the saved Deck, Big Bro, Top Shelf, Files and GTK settings when present. Downloads are optional. Links, other mounts, game libraries, caches and credential folders are skipped. A selection is limited to 100,000 entries. The first estimate uses a temporary 2 MiB sample. Small-file overhead and retries can change the actual time.
- A backup writes only changed files. When checks are on, unchanged copies are compared again too. Each date is a JSON index referencing immutable files. A keyed receipt records the exact new file names before writing. BrOS flushes and directly verifies the index before publishing it without replacement. A failed run can leave extra files until the next review. After a disconnect, leave the window open and reconnect the same drive to retry the approved set. Signed checkpoints also survive closing the window or restarting. The next review counts only the files left to copy. With checks enabled BrOS reads back reused objects against their recorded hashes. A sudden stop can cost up to one unfinished batch (64 files or 8 MiB, plus the file in progress).
- You can keep working. BrOS retries a moving file twice, then lists it at the end and keeps its previous copy if one exists. Deleted files drop out of the new date. New arrivals and edits after a file’s turn wait for the next backup.
- History defaults to 10% of the volume. The newest date stays intact. Older dates retire oldest first when their unique data and indexes exceed the selected space, or the index set reaches 128 MiB. Deleted files live in the dates that still contain them. Only authenticated retirement records can authorize cleanup, and only for files no surviving date uses. Allow room for the new copy before old versions retire.
- **Stop using a Backpack** with “stop using my Backpack” or from **Change**. The drive doesn’t have to be there. Offers stop and its backups stay. BrOS remembers the keys of the last five drives, so **Use again** goes on where a drive stopped, and changing to a new drive keeps the old one good for a restore. **Delete backups** is a separate page, for a drive that was let go and is plugged in. It counts the files that are no longer on this computer first. It removes only what this computer signed, oldest date first.
- Restore puts missing files back with their owner read, write and execute permissions. Group, other and special mode bits stay off. Existing files, paths through links and untrusted hidden configuration go to a new dated folder under Home. If a new file wins the race at the final rename, restore stops safely. Recheck the selection. On a separate computer, choose **Find backups** on the mounted drive. An unpaired index provides corruption detection only. Use trusted media.

**BB190 and BB203 · USB copies.** “Is my backup drive ready?” checks the mount, write access and room. “Back up my documents” opens the same review as `bro back up my documents`. Big Bro can also copy Pictures, Videos, Music, Desktop or Downloads. He uses ordinary removable drives mounted by Files under the current user’s media directory. Links, other mounts and special files stop the check. On FAT32 the check names incompatible files before writing. It reserves 2% for free space and directory growth, with a 64 MiB minimum and a 1 GiB maximum.

The copy owner writes to a new dated folder and keeps the originals. By default it verifies file contents with direct reads and SHA-256 after flushing all files. It checks the source snapshot, mount and free space again before removing the Incomplete label. An unsupported direct read fails the copy. Stop cancels work in progress. Manage a finished copy in Files. The check covers contents and directory structure. File permissions and the operating system fall outside this copy.

Guarded checks used disposable folders and simulated mount discovery. The private desktop copied twelve real files, refused incompatible names and showed a failed check after repeated bad reads. The tests also exercise an oversized sparse file, two drives, a replaced drive, full and read-only media, cancellation, name collisions and a changed source. A physical removable drive and safe removal still need a hardware check.

**Check every file.** Toggles → Big Bro and `bro turn off Check every file` use the same setting as the backup review. Turn it on with `bro turn on Check every file`. With the switch off Big Bro flushes each file, compares sizes and reports only those checks. Each review takes a snapshot of the choice. A change before work starts requires a new review. A change during a copy applies to the next copy.

Before a copy, Big Bro estimates the checking time from that volume’s last successful transfer, if available. During a copy he first uses write speed, then the actual direct read speed. The private rate file stores at most 32 hashed volume identifiers with bytes per second. No file or folder names are saved there. The standard-library owner in `core/lib/copy_checks.py` provides `enabled()`, `save("check_every_file", value)` and `reset()` to other local copy tools.

`local_copy.copy_file(source_fd, destination_fd, *, check=True, progress=None)` uses only the Python standard library. Open a regular source and an exclusive, empty destination on pinned mounts. A callback receives immutable block progress and can raise to stop. The returned receipt records both file identities, size, check mode, passes and repairs. Each bad block gets a rewrite from the original, followed by another direct check. Only a complete clean pass within six passes can confirm the contents. With checking off, the receipt confirms a flush and equal sizes. An exception means keep the source.

Call `receipt.source_matches(fd)` and `receipt.destination_matches(fd)` before publication. `local_copy.publish(parent_fd, temporary, final)` refuses collisions and flushes the parent. A rename can change the file timestamp used in the receipt. A move owner needs its own durable journal, mount and path revalidation, and a final check that the source is unchanged and idle. Big Bro never removes the source.

**BB183 · Recent changes.** Choose Settings → Recent changes, or ask “What changed today?” Filter the last 72 hours by day, app installs, settings or updates. Big Bro reads the local Deck and power histories, package log, Flatpak transactions, settings timestamps and updater record on demand. He distinguishes when a record was saved from when a release was installed. Only a confirmed choice in this open window can offer Put back, and its owner checks again before restoring it. Missing logs and partial histories are labeled.

The private desktop used a disposable package history, simulated Flatpak rows, and the real Top Shelf setting and restore path. The Flatpak executable was unavailable in the test bed.

## While a copy runs

Try “Make the text bigger” and then “How’s the backup going?” The strip shows the active copy, progress, time left and **Stop**. Choose **Show my jobs** to see a queue. “Stop the backup” asks which one if there are two. A plain “Stop” ends the current check first.

When the window is closed, a notice offers **Show in Files** or **Try again**. Do Not Disturb holds the announcement for the next visit. A retry needs a new review. Big Bro checks the drive and folder again before opening a copy. Signing out stops the copy. Peace Out names the folder before sign-out.

Each approval starts one low-priority [worker](job_runner.py). Workers for the same drive wait in order. The copy holds sleep while it uses the drive. The [job list](jobs.py) reads private receipts and live progress through `jobs.list`, `jobs.status`, `jobs.stop` and `jobs.retry`. A missing worker leaves a stopped receipt. Only the approval pipe can start work. The last worker exits after reporting its result.

The private desktop run used a simulated mount and login manager, native Notices and Dolphin. Three copies passed an independent file comparison. A fourth failed repeated readback and remained Incomplete. Closing the window left just the copy worker. No Big Bro processes remained after the last copy.

## Guarded checks

From the project checkout, run each check in a fresh sandbox. The playback check uses private virtual audio endpoints, silent streams and stand-ins for the user timer commands.

```sh
tools/testguard run python3 -IB bigbro/test/t_instrument.py -v
tools/testguard run python3 -IB bigbro/test/t_desk.py -v
tools/testguard run python3 -IB core/test/t_places.py -v
tools/testguard run python3 -IB hardware/test/test_desk_events.py -v
tools/testguard run python3 -IB hardware/test/t_desk_daemon.py -v
tools/testguard run bash mixer/test/graph.sh python3 -IB hardware/test/t_desk_audio.py -v
tools/testguard run python3 -IB bigbro/test/t_preferences.py -v
tools/testguard run python3 -IB bigbro/test/t_briefs.py -v
tools/testguard run python3 -IB bigbro/test/t_plans.py -v
tools/testguard run python3 -IB bigbro/test/t_decision.py -v
tools/testguard run python3 -IB bigbro/test/t_deck_choices.py -v
tools/testguard run python3 -IB bigbro/test/t_mouse_choices.py -v
tools/testguard run python3 -IB bigbro/test/t_listing.py -v
tools/testguard run python3 -IB bigbro/test/t_browse.py -v
tools/testguard run python3 -IB bigbro/test/t_screen.py -v
tools/testguard run python3 -IB bigbro/test/t_quiet.py -v
tools/testguard run python3 -IB bigbro/test/t_scene.py -v
tools/testguard run python3 -IB bigbro/test/t_routines.py -v
tools/testguard run python3 -IB bigbro/test/t_players.py -v
tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_movie_audio.py -v
tools/testguard run python3 -IB bigbro/test/t_backup.py -v
tools/testguard run python3 -IB bigbro/test/t_backpack.py -v
tools/testguard run python3 -IB bigbro/test/t_job_runner.py -v
tools/testguard run python3 -IB bigbro/test/t_jobs.py -v
tools/testguard run python3 -ISB bigbro/test/t_local_copy.py -v
tools/testguard run python3 -IB bigbro/test/t_copy_checks.py -v
tools/testguard run python3 -IB bigbro/test/t_recent.py -v
tools/testguard run python3 -IB bigbro/test/t_devices.py -v
tools/testguard run python3 -IB bigbro/test/t_battery.py -v
tools/testguard run python3 -IB bigbro/test/t_backlight.py -v
tools/testguard run python3 -IB bigbro/test/t_power.py -v
tools/testguard run python3 -IB bigbro/test/t_history.py -v
tools/testguard run bash send/test/run.sh daemon
tools/testguard run python3 -IB bigbro/test/t_connections.py -v
tools/testguard run python3 -IB bigbro/test/t_printers.py -v
tools/testguard run python3 -IB hardware/test/test_gamepads.py -v
tools/testguard run python3 -IB hardware/test/test_inventory.py -v
tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_playback.py -v
tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_sound.py -v
tools/testguard run bash mixer/test/graph.sh python3 -IB bigbro/test/t_speakers.py -v
```
