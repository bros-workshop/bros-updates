# Pair a controller and check its buttons

## Connect it

Open **Bluetooth** beside Wi-Fi on the bar. Studio and Customize also have **Open Bluetooth** under **Top Shelf → Layout**. Choose **Find devices** when you are ready to start a scan.

1. Turn Bluetooth on if needed. BrOS starts the Bluetooth service once on a fresh installation or the first update carrying this feature. Turning the service off later is respected.
2. Put the controller in pairing mode. Choose **Find devices** and select the controller under **Nearby**. If two devices have the same name, open the arrow beside each name and compare the address.
3. Respond only to a pairing request you recognize. Compare any numbers on both devices before choosing **Pair**. A PIN or passkey belongs to the device. BrOS does not need your login password to pair it.
4. Look for the controller under **Connected**. A battery appears when the device reports one. For a remembered controller, turn it on and select its name to reconnect.

**Disconnect** keeps the saved pairing. **Forget** asks before removing it. After forgetting, put the controller back in pairing mode to use it again. A device can pair successfully and still have no profile Linux can connect to. The panel explains a failed connection on the device row.

If a physical switch blocks the radio, use that switch first. If the service is off, **Turn on Bluetooth** uses the local service helper. A shell-only update can lack the helper and its permission policy. Install a full BrOS update to get them.

## Button layout

Open **Bluetooth → Controllers**, including for a wired controller. A connected gamepad also has **Button layout** in its details. Select a controller to see whether BrOS recognizes the exact model and connection. Only the synthetic BrOS test pad has layout programs in this tree today. A real controller can still pair and work with a game even when BrOS cannot change its buttons.

For a supported controller the diagram shows the expected game input at each thumb position, using Xbox button names. It is a preview. It cannot see Steam settings, game-specific bindings or a live button press.

| Layout | Bottom | Right | Left | Top |
| --- | --- | --- | --- | --- |
| Native | A | B | X | Y |
| Swap A and B | B | A | X | Y |
| Swap both pairs | B | A | Y | X |

Review the preview and select **Apply**. A swap changes gameplay and menus in every game. If Steam's Nintendo button layout is on, turn it off to avoid a second swap. **Native** restores the original positions. **Undo** goes back one change on the selected controller. To revert a default for all supported controllers, choose the previous layout and apply it again.

A controller's own saved layout wins over the default for supported controllers. BrOS keeps USB and Bluetooth connections separate until you explicitly choose **Share layout** on the connection without a setting. Check the other connection's name and short identifier before linking. **Separate layouts** undoes the link. An Xbox-mode USB controller on the `xpad` driver cannot use this mapping. A different connection needs its own supported program.

## Sentences

- `bro bluetooth` lists devices and radio state.
- `bro show Bluetooth controls` opens the panel.
- `bro find nearby devices` starts discovery.
- `bro pair my controller` pairs a nearby controller. Answer prompts on the bar.
- `bro connect my controller` reconnects a remembered pad.
- `bro controller` lists connected and saved controllers.
- `bro swap A and B on my controller` changes a supported pad.
- `bro put my controller back to normal` and `bro restore my previous controller layout` restore layouts.

When several controllers match, include part of the name or say **wired** or **Bluetooth**. To share one setting, use `bro controller link wired to bluetooth`. Undo that with `bro controller unlink`.

## Qualification

A private BlueZ fixture covers the panel and sentences. A separate fixture supplies synthetic controller identities and a private store with a recording permission stub. Its loader accepts only the apply request and never loads a program. The [controller implementation](../topshelf/controller/README.md) describes per-model work.

Installation, update, undo, service authorization and virtual-controller input checks still require the isolated release guest. For a real pad, record its model, connection, firmware and preferred positions. Check USB and Bluetooth separately in Linux input, Steam and a game. Verify one event per press, sticks, rumble, battery when available, a second pad, reconnect after a fresh login and both power-on orders. A mock pairing or a saved layout cannot establish those results.
