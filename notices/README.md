# System Notices

Open **System Notices** in BrOS Studio or SUPER+X → Customize to choose the BrOS cards or the original style, pick a corner or change reading time. Quiet time and the local details log are in **Toggles → Notices**. From the console:

```sh
bro show my notice settings
bro show notices in the bottom left
bro set notice duration to 125 percent
bro notices set enabled off
bro just dismiss notifications when I click them
bro notices log
bro quiet notifications for 25 minutes
bro are notifications quiet
bro resume notifications
```

The desktop shell owns the Do Not Disturb timer. Choose from one minute to seven days. Closing Big Bro leaves the timer with the shell. A manual switch in Top Shelf replaces it. Signing out ends it. A separate lock screen preference can keep notifications quiet while locked. The timer never replaces an existing Do Not Disturb choice.

At 100%, info cards last six seconds. Heads-up and problem cards last ten. Click a card to open its details in the notice log. A card that would send you to `bro doctor` opens the Doctor’s answer in a window instead. The × button and middle-click dismiss the card. Change the shared notification click preference under **System Notices → Notification clicks**. A maximum of three share the stack. Problems take priority, including during Do Not Disturb. A problem's edge brightens once on arrival when full motion is enabled.

The active deck supplies the colors. The card summarizes what happened and gives a next step. The original message goes into a private, rotating log at `$HYPRBRO_STATE/notices.jsonl` (by default `~/.local/state/hyprbro/notices.jsonl`). The log command reads both the current file and its preceding generation. The log window (`bro notices log --dialog`) lists the same notices by day, newest first: what happened, the next step, when, and the original message.

Studio's System Notices page shows the real cards. `bin/cards.py` prints two of them, drawn by `core/lib/notices/render.py` in the Deck's colors, and `studio/ui/NoticeSample.qml` puts them on the wallpaper with the receiver's margins and times. The still pictures and `swipe.mp4` were recorded from the desktop itself.

## Who draws a notice

Halfpipe offers each of its messages to the receiver over a per-session Unix socket, with the words for the card. The receiver acknowledges after Wayland accepts the card, or after it records an intentional suppression such as Do Not Disturb. When the receiver isn't there (at sign-in, while the shell restarts, after a crash) or doesn't answer within 1.1 seconds, Halfpipe draws the same card itself, in the Deck's colors and the chosen corner, and adds the raw message to the same log. A receiver that is too busy to draw in time says so without showing or logging anything, and BrOS’s own tools then offer their notice once more. Nobody should be able to tell who drew it: `core/lib/notices/render.py` and Halfpipe's `src/notification/Card.cpp` change together.

Mistakes in the settings have a second path. The receiver subscribes to socket2 and queries `hyprctl -j configerrors` on connection and config reload. Halfpipe tells about the mistake itself. The receiver adds a card only when it put the last working settings back, and then sends `hyprctl dismissnotify settings`, so the two don't stand there together. When the mistakes leave the session without shortcuts, Halfpipe keeps a card with the emergency keys until the settings load again. Nothing dismisses that one. The shell's card about a setting goes away when a reload finds the mistake fixed. A message is shown once: if Halfpipe has stopped waiting for an answer, it drew the card itself and the receiver leaves it alone.

The original style still exists for whoever picks it in Studio.

The shell sends desktop failures through the same receiver. When Noctalia disables a failing plugin, the maintained Qoopa source tries the receiver and falls back to its existing critical notification. This producer takes effect with a Qoopa build containing that source change.
