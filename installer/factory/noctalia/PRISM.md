# BrOS Noctalia and Prism notifications

The package recipe pins Noctalia 5.6.0 and applies the cue, history, and Prism patches in order. These files are sufficient source inputs for a clean Arch package build. Use a generic x86-64 build environment with the dependencies in the recipe.

BrOS Stable updates the desktop source independently of system packages. Studio saves Prism settings on stock Noctalia and indicates that the BrOS Noctalia package is needed to use them. Install that package through the trusted package channel for your system.

Open **Studio → Top Shelf → Prism** or **Typeset** for speed, material, motion, and text controls. **Test a notification** sends a transient card with the saved settings. The equivalent command is `bro shelf try notification`. For example:

```bash
bro shelf set notify_style prism
bro shelf set prism_speed 25
bro shelf set prism_title loom
bro shelf get prism_speed
bro shelf unset prism_title
```

The speed is relative to the original animation. Urgent alerts and notifications with short timeouts may form faster. Send and reduced motion can simplify the effect.

## Clicking a notification

In Qoopa builds with notification activation, a primary click invokes the sender’s default action, focuses its running window, or launches its installed desktop entry. Kickflip handles cross-workspace animation when enabled. In Top Shelf history, the chevron opens the full text and action buttons. Middle-click or the close button dismisses the card.

Change this under **Studio → System Notices → Notification clicks** or run `bro notices set click open` or `bro notices set click dismiss`.
