# Hardware services

See [Printing from an app](print/WINDOWS.md) for BrOS Print, app support, setup and recovery.

## Arrange your screens

Open **Toggles → Hardware → Displays** or search Studio for **Displays**.
Choose **Identify** to match each screen to its number. Drag the screens into
place, then pick a screen to change resolution, refresh rate or zoom.
Choose **Try changes**. If the pointer crosses at the right place and
the picture looks good, choose **Keep** within 15 seconds. Let the timer
run out to go back.
BrOS remembers layouts for sets of screens it recognizes.

### Fit to TV

If the TV cuts off part of the desktop, leave it at the resolution you like.
Use **Fit to TV** in Displays or say `bro fit my TV`. The TV needs to be awake
and showing its own desktop. Finish any layout changes first.

1. Choose the TV if BrOS asks. Drag each of the four lines just inside the
   visible picture. You can also press **1**, **2**, **3** or **4** to select
   left, top, right or bottom. Move that edge with the arrow keys.
   Hold **Shift** to move ten pixels at a time.
2. Choose **Try desktop fit**. Check the corners, bar and pointer.
   Choose **Keep** within 15 seconds or the previous picture comes back.
3. Fullscreen games use the same area. BrOS keeps the proportions of the
   desktop, so you may see a narrow black strip. Other screens stay as they were.

Say `bro show my TV fit` to check the current picture without opening a window.
Screen numbers match **Identify** in Displays. When BrOS recognizes your TV,
it lists the resolutions and refresh rates with saved fits for its current
rotation, even if the current mode has no fit. An active fit shows the safe
area in TV pixels. If the desktop needs a narrower or shorter picture to
keep its shape, you’ll see that size too. A saved fit can differ from the
edges being tried. If the mode changed or BrOS needs you to confirm the
screen, use `bro fit my TV` to check the edges. A desktop with only virtual
screens reports that no external screen is connected. If BrOS cannot read
the displays, the command prints an error and exits with status 1.

BrOS remembers the fit separately from your desk layout. A TV with a unique
identity can move to a different port and keep its fit at the same display
mode and orientation. If BrOS cannot tell two TVs apart, open **Fit to TV**
again on the same port to check and confirm the saved edges.

If you change the resolution or refresh rate, open **Fit to TV** again.
A TV with a unique ID can borrow starting edges from a previous fit with
the same aspect ratio and orientation. For example, a 1080p fit can help you
set up 720p. If the saved fits disagree, BrOS starts with the default edges.
Press **R** for the defaults at any time on the initial grid. Check the lines,
choose **Try desktop fit**, then **Keep**. BrOS saves each fit separately.
Only a fit saved for the current display mode comes back automatically.

You can do the whole adjustment from the keyboard. Press **Tab** to reach
**Try desktop fit**, then press and release **Enter**. The preview starts
on **Adjust** for a new fit or **Undo** for an existing one. Press **Tab**
to reach **Keep**, then **Space** to confirm. Press **Esc** during a
preview to go back.

To change a fit, choose **Adjust**. The original picture returns for up to
three minutes while you move the edges. **Cancel** restores the previous fit.
To forget the fit for this resolution and refresh rate, choose **Try reset**,
then **Keep reset**. Other saved fits can still suggest edges next time you
open the grid.

## Equipment

`readings.collect` refreshes an open inventory on request. It uses the kernel device tree, the existing rig snapshot where supplied, NetworkManager's cached information and read-only Bluetooth and audio operations where available. Call it off the UI thread. Refresh after changes to both parent and child devices. A removable drive can appear after its USB parent.

`Inventory` gives each item a session handle. Never use the display name, a position in a list, or the session handle as authorization. A visible queue tells us about the print scheduler. It cannot establish that the physical printer is connected. A detected camera does not need to be opened. A reported network link does not prove internet reachability.

Big Bro’s **See in Hardware** link requests the status view. That window reads connections and existing local queues. It leaves printer discovery, automatic setup and print actions out of the worker. Opening Hardware normally keeps its full controls.

## USB drives

`drives.py` is `bro eject` and the drive buttons in Hardware. It asks UDisks, with the calls and rights Files uses: unmount, then eject the media or switch the disk off. It never forces a drive closed. When one is busy, it names this person's programs that have a file open there. It leaves alone a drive the running system is mounted from. In Hardware a drive that isn't open yet is opened by the person in Files, because the first mount is their choice (`docs/decisions/drive-access.md`).

## Approval

Each worker owns its outstanding review. Discard a review when leaving it, when the owner disconnects or when the selection changes. Confirmations are single use. After an error, show what the owner reports now. Never repeat a write automatically.

- `PrintDesk.local()` selects the local CUPS socket. Ask it for a setup session with `setup()`. Discovery and checking an individual printer are separate user actions. Checking may contact the selected device. A discovered IPP service can use its current local IPv4 address only by explicit choice. Show the fixed-address warning during review. A subsequent address change can require setting up the queue again. Keep IPPS on its original encrypted route. Adding a queue leaves the default alone and sends no document. A test page has a separate review.
- Before offering an action, keep `seen = desk.observe(name)` inside the worker. Show only `seen.view`. Pass the observation to `desk.preview(request, observed=seen)` so a reused number or a changed destination requires a new selection. A private comparison protects against destination changes within one scheduler timestamp. Without a readable destination, the worker omits test pages, job releases and queue resumes.
- `PrintDesk.preview` distinguishes a whole-queue change from a job action. Show the shared status, including unknown, and the full scope before pausing. Only use supported actions for that person's jobs. Do not request titles, paths or document data. Completion of the review means the scheduler was checked. It does not guarantee paper output.
- `Bindings` accepts named controls from an eligible attachment. No raw text, generic event listener or shell command is part of the interface. An adapter must report the actual control and a unique stable identity. Withdraw support if it cannot do so. Renew the seat generation when access changes. The all-keyboard Caps Lock rule requires every keyboard to support it.
- `DockSetups` stores only explicitly selected workspaces and output choices. Reconnects use the verified owners with no assistant session. Skip ambiguous or missing equipment. Microphone settings never participate.

The UI and local assistant must use the same underlying approvals and post-action checks. Device and job identities stay on the machine. Treat all external labels as plain text.

## Local actions

Use one serial `actions.Hardware` worker per active login. The supervisor supplies the same opaque `actions.Session` instance while the person owns the seat. Revoke it at lock, logout or loss of access. On a device change or service disconnect call `changed()` and discard all outstanding choices. Keep the worker off the drawing thread. The supervisor owns the deadline timer and guards the underlying writes against a disconnect during a call.

Give `HardwareGUI` and `HardwareAssistant` separate ports from `open()`. Each new read replaces the previous review across both ports. A choice opens a single-use review, with the affected device, operation, consequences and verification method. Only the current review can be accepted. The assistant takes a short local phrase and the exact reply the person saw. A question, an interruption or a different turn withdraws permission. A preview, card handle or device label cannot approve a change.

The returned proof tells the presenter what was verified. A saved assignment still needs an active input adapter. For print jobs, `Denied` means the request was refused. `Unverified` after a write means the scheduler may have accepted it. Check the queue before any new attempt. Never resubmit an uncertain operation automatically.

## Named buttons

A trusted worker asks `Bindings.routes()` for the controls to register. An untouched profile has none. Register only those controls on their exact attachments. Honor the compositor’s locked, protected, inhibited and conflict states. Ordinary input belongs to the application. If an attachment, the worker or its authorization goes away, stop consuming its events.

During an explicit listening session, enforce the monotonic deadline at the input source. Stop listening at the first selected press, Cancel, Escape, a change in access, or timeout. Refresh the routes on those changes and after each edit. Do this on events and one deadline timer. No polling is required.

Pass a compositor’s single press callback to `Bindings.trigger(route)` on the worker. Keep the exact route captured by the registration until the worker handles the press. A stale event must never activate a newer assignment. An adapter with separate press and release events uses `press` and `release` instead. Never use both paths for one press. These routes and device identities stay inside the worker. Only the returned named action can go to the desktop’s existing action handler.

## Caps Lock

The Caps Lock row affects all keyboards. Offer Escape only on a seat that can map the actual key through XKB. No regular press or route will dispatch Escape. A one-shot listening request can still identify the control. Off must suppress both the lock change and the key event.

The keyboard worker can read `Bindings.caps_policy()` without interrupting a pending review. Recheck the returned policy with `caps_current()` before changing a keymap and after reading it back. A changed preference, keyboard attachment or seat invalidates the previous answer. The policy records what was saved. Verify the active map and each keyboard’s selected layout separately before reporting success. Leave personal shortcuts, keyboard files and existing remaps alone. No live keyboard adapter is installed yet.

## Tests

Run `tools/testguard run python3 -IB -m unittest discover -s hardware/test` in the checkout. The tests use invented devices and local owners. The real scheduler, printer emulator, hotplug and network tests belong in an isolated guest. Do not point tests at a user's printers or devices.
