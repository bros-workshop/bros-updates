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

At 100%, info cards last six seconds. Heads-up and problem cards last ten. Click a card to open its details in the notice log. The × button and middle-click dismiss the card. Change the shared notification click preference under **System Notices → Notification clicks**. A maximum of three share the stack. Problems take priority, including during Do Not Disturb. A problem's edge brightens once on arrival when full motion is enabled.

The active deck supplies the colors. The card summarizes what happened and gives a next step. The original message goes into a private, rotating log at `$HYPRBRO_STATE/notices.jsonl` (by default `~/.local/state/hyprbro/notices.jsonl`). The log command reads both the current file and its preceding generation. The log window (`bro notices log --dialog`) lists the same notices by day, newest first: what happened, the next step, when, and the original message.

Studio's System Notices page shows the real cards. `bin/cards.py` prints two of them, drawn by `core/lib/notices/render.py` in the Deck's colors, and `studio/ui/NoticeSample.qml` puts them on the wallpaper with the receiver's margins and times. The still pictures and `swipe.mp4` were recorded from the desktop itself.

## How Hyprland hands off notices

The compositor plugin targets Hyprland 0.57.2 with matching headers and ABI. At pre-render it inspects native notice handles and forwards each notice over a per-session Unix socket. The receiver acknowledges after Wayland accepts the card, or after it records an intentional suppression such as Do Not Disturb. Only the acknowledged native handle is dismissed. If the receiver or plugin is unavailable, native notices remain visible.

Config errors have a separate path. The receiver subscribes to socket2 and queries `hyprctl -j configerrors` on connection and config reload. The pinned bridge tracks the corresponding parser banner so a late acknowledgement cannot dismiss a subsequent, unrelated banner. Hyprland keeps its emergency key instructions when config errors leave the session without bindings. The original banner can appear briefly during handoff or when an early startup error prevents the bridge loading.

The shell sends desktop failures through the same receiver. When Noctalia disables a failing plugin, the maintained Qoopa source tries the receiver and falls back to its existing critical notification. This producer takes effect with a Qoopa build containing that source change.
