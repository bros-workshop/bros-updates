# Phone

Photos, files, links and text between a phone and this PC, over your own Wi-Fi. No app, no account, no cable. Your phone's notices can show up here too.

    bro phone                             the window, with the code (also Alt+P)
    bro turn on phone                     the same window; its button turns Phone on
    bro turn off phone                    no port, no notices, no firewall helper
    bro send a file to my phone           right-click in Files and choose Send to phone does the same
    bro show what my phone sent           Downloads, From phone
    bro show my iphone notices here       over Bluetooth, no app
    bro show my android notices here      over Wi-Fi, with the free app KDE Connect
    bro forget my phone                   every remembered phone

## On and off

Phone is off until somebody presses its one button. That takes the password once and puts in the firewall helper, and Phone goes on with
whatever it was opened for: files to send, or a phone's notices. Turning it off stops everything at once, and the password takes the helper out.

| Half | Where | What it says |
|---|---|---|
| Yours | `~/.local/state/hyprbro/phone/on` | you want Phone |
| The PC's | `/usr/lib/hyprbro/phone-door/on` | the helper is in |

`app.py` asks for both (`is_on`), and so do the units of the notices. Remembered phones outlast an off and on. [SECURITY.md](SECURITY.md) has
the exact list of what's in the PC when.

## Sending

The window draws a phone with a code on its screen. The phone's camera reads it and opens a page this PC serves. Files land in
`Downloads/From phone` under their own names. Nothing is overwritten, nothing gets the right to run, no name can leave the folder,
and 2 GB of the disk always stays free. A phone that locks halfway goes on from where it stopped.

`app.py` owns the window, the files and the port. It listens on port 2767 while its window is open, and stops after five minutes without a
phone until somebody clicks. Close the window and a running transfer finishes first, then it's gone. If a tunnel is up, it still uses the
Wi-Fi or the cable.

A photo or a film shows as a picture, an iPhone's HEIC too, and flies from the drawn phone to its place. With less motion it fades in.

| File | What it does |
|---|---|
| `lib/server.py` | the web server, in a locked room; a request that isn't ours gets a closed line and not one byte |
| `lib/front.py` | Phone's end of the pipe to it, which believes nothing |
| `lib/room.py` | the locked rooms |
| `lib/previews.py` | small pictures of what came in, made by ffmpeg in a room of its own |
| `lib/sealed.py`, `page/sealed.js` | the same encryption on both ends |
| `lib/inbox.py` | names, room and the folder |
| `lib/phones.py` | codes, and the phones you chose to remember |
| `lib/network.py` | which address, and whether the Wi-Fi has a password |
| `lib/android.py` | which Android phone to ask for its notices |
| `page/` | what the phone shows |
| `ui/` | the window; its glass comes from Hardware and Studio |

### What the code protects

Phone browsers keep their own encryption away from plain `http` pages. A home-made certificate would greet people with a warning.
So the page brings its own: ChaCha20-Poly1305, with keys made from a 256-bit secret in the code. The secret sits after the `#`, and a
browser never sends that part. It goes from this screen to the phone's camera.

Somebody listening on the Wi-Fi sees sizes and times, nothing else. Nobody can guess the address. A code lasts five minutes and
belongs to the first phone that opens it. A repeated request is refused.

One thing it can't do: the page itself arrives in the clear. Somebody able to *change* traffic on that Wi-Fi could swap it for a page
that steals the secret. On a Wi-Fi without a password the window therefore shows no code. It suggests the phone's own hotspot, and
leaves **Show the code here anyway** to the person.

### The firewall

BrOS's firewall lets nothing in, so a phone can't reach the page until something opens port 2767. `app.py` connects to
`/run/bros-phone-door.sock` and holds the line. While it does, a small helper (`door/`) keeps that one port open to the home network, and
the kernel shuts it the moment either of them ends. The helper takes no input. [SECURITY.md](SECURITY.md) says who could attack all this
and what stops them.

| File | What it does |
|---|---|
| `door/install` | runs with every update: root's own copy of the source, and `switch update` |
| `door/switch` | `on` builds the helper and starts its socket, `off` takes it out, `update` follows what was chosen |
| `door/phone-door.c` | the helper |

## Notices

Both are off until asked for, and stop while Phone is off. They arrive through the desktop's own notices, so quiet time counts and the lock screen shows only how
many there are. Clear one on either side and it's cleared on the other. What was on the phone before it came near stays there.

| | iPhone | Android |
|---|---|---|
| Program | `notices/iphone.c` | `notices/android.c` |
| Way | Bluetooth, Apple's notification service | your Wi-Fi, KDE Connect's app on the phone |
| Once | pair, then tap Allow | pair, say that both show the same letters, then let the app read notifications |
| Runs while | notices are on and Bluetooth is | notices are on and you're signed in |
| Own memory | about 220 KB | about 1.4 MB |
| Wakes | for a notice | for a notice; every three minutes while the phone is away |

Neither can start on demand. An iPhone sends only to a program that's already subscribed, and comes back only to a PC that announces
itself. The Android app pushes only down an open line, and the firewall stops it from opening one, so the PC does.

Things that just stay on an Android phone, like a song or a route, are left out. So are calls, for now.

### An iPhone, step by step

New phones can find this PC while Phone's iPhone page is open, and at no other time. How soon it shows up in the iPhone's list after that is
up to the iPhone, which only looks while its own Bluetooth screen is open.

An iPhone has two kinds of Bluetooth, and its notices can come over both. Over low energy they always do. Over the regular kind, the one for
sound, they rarely do on a later connection (iOS 27.2). So "connected" isn't enough. Until the line for the notices is open, `notices/iphone.c`
announces this PC over low energy. A phone that comes back from a walk takes the regular kind for its music, and may not look at that for as long
as it stays, so after four seconds the PC calls the phone itself. It does so five times at most, over four minutes, for a phone at the edge of
range. The song plays on. With the iPhone page open, it also hangs up once and lets the phone start over.

**Once each.** The iPhone sends its whole list every time that line opens. It marks what's old in it, but some apps' notices never get the mark.
So one that comes with the list and is older than what this PC has already heard stays quiet, by the phone's own time for it. The rest go by a
number made from their app, time and words, which is kept in memory for the last 128 and written nowhere. One without a time shows.

| What it finds | What the page says |
|---|---|
| no iPhone here | Looking for your iPhone |
| here, and nobody has tapped Allow yet | One tap to go. While the page is open it asks again every four seconds, because the iPhone never says that somebody did |
| it answers | Your iPhone said yes |
| a notice came | Your iPhone is here and sharing |
| connected, and no line for notices | Connected for sound only, and what to do about it |
| Bluetooth is off | Bluetooth is off, and the button for it |

All of an iPhone's words are in one table, `IPHONE` in `app.py`. To try it, send yourself a message. A timer that rang on the phone didn't come over.

## Not here yet

- A Live Photo arrives as its still.
- A plain page can't keep a phone awake or open its share sheet. Hold a picture to save it to Photos.
- Calls, messages, a shared clipboard. New kinds of request in `lib/front.py` and new kinds of notice have room for them.

## Tests

`tools/testguard run make -C phone test`. A pretend phone, a pretend iPhone behind a pretend Bluetooth, and a pretend KDE Connect, all on
the loopback address. The firewall helper runs in a network of the test's own, with ufw's real rules. `test/t_first.py` turns Phone on and off
in a PC of its own.
