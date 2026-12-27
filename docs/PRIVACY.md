# What BrOS sends over the internet

Open **Toggles → Privacy** or say `bro privacy` to see the three desktop settings. A fresh installation uses the choices below. An update keeps explicit settings. Features that relied on older defaults can change. If the desktop shell is unavailable, the command shows defaults. An **unknown** value means that setting could not be read.

When a service receives a request, it can see your public IP address. A DNS or network provider can often see the service name. Turning off a feature can stop future requests. It cannot recall information already sent.

## Desktop choices

| Choice | Fresh setting | When it connects |
| --- | --- | --- |
| Pictures from the internet | On | A media player or notification can supply an image address. The desktop can also request a YouTube video thumbnail. The image host sees which file was requested. Local pictures still work with this off. |
| Weather | Off | Open-Meteo receives latitude and longitude rounded to two decimal places, roughly a kilometer. The usual refresh interval is 30 minutes. A change of location can trigger a refresh. |
| Currency rates | Off | The calculator downloads rates from the European Central Bank, Coinbase and jsDelivr. |

Say `bro stop loading pictures from the internet` to turn off online artwork. Say `bro turn weather on` to allow forecasts. The shorter weather command only changes whether the bar shows the widget.

### Clipboard, notification and calendar history

This history stays on this computer. The desktop encrypts it with a key in a file only your account can read, `~/.local/state/noctalia/storage.key`, beside the history. It works with or without a keyring. Say `bro forget my clipboard when I restart`, or turn on **Forget the clipboard when I restart** in Toggles → Privacy, and the clipboard history starts empty each time you restart or sign in. Anything you pinned stays.

### Existing locations and themes

Weather uses the coordinates you set. If you previously saved an address, the desktop can use an exact match from its local cache when no coordinates are set. BrOS never looks up your IP address to find a location. Afterglow uses the place you chose for sunset times. Neither setting requires a forecast.

BrOS can use colors and templates already on disk. It no longer downloads community templates or palettes. Local templates can run their own commands.

### Plugins and calendars

BrOS loads installed plugins from disk. It no longer checks repositories for updates or contacts a plugin store. A plugin or a program it starts can still make its own connections.

Calendar reads local folders of .ics files. BrOS leaves saved online accounts on disk and no longer connects to Google Calendar, CalDAV, iCloud or calendar subscription URLs.

## Big Bro

Big Bro runs on this computer. Speech is turned into words here, the wake phrase is matched here, and his voice is made here. No audio is saved. **Listen for “Hey Bro”** starts off. With it off, the microphone opens when you hold Super+B, tap it, click the microphone in his window, or start the ten-second microphone test. After a tap or a click he keeps listening for a follow-up until eight quiet seconds pass. With it on, words close to the phrase can wake him too. A message you dictate for T3 Code goes to that thread’s AI provider only after you approve it.

Speak Easy types what you say while you hold **Super+E**. The microphone opens after its sign is on the screen and closes when you let go, after a minute at most. The sound stays in memory and is gone once the words are typed. The words go into the box you’re in and nowhere else: not to a file, not to the clipboard.

## The camera

High Five reads your hand on this computer. No picture is saved or sent. It starts off. **An open palm stops Big Bro** opens the camera while he talks. **Turn the cube by hand** opens it until a minute passes without a raised hand. Top Shelf shows **Camera** the whole time, and one click on it turns the camera off. The camera also goes off when you lock the screen, when the PC sleeps and when another app opens it.

## Your phone

**Phone** is off until you turn it on. Until then it opens no port, and no helper of its own is in this PC. Turning it on takes your password once and puts in a small firewall helper. `bro turn off phone` shuts everything at once, and your password takes the helper out again.

It sends photos, files, links and text between your phone and this PC over your own network. None of it goes over the internet. The PC listens on port 2767 while the Phone window is open and until a running transfer is done. Five minutes without a phone, and it stops until you click. The firewall opens for that port only while Phone listens, and only for your own network. Everything on the way is encrypted with a key that only the code on your screen holds. The page your phone opens is not, so on a Wi-Fi without a password Phone shows no code until you say so. A phone you chose to remember keeps its key in `~/.local/state/hyprbro/phone/`, readable only by your account. `bro forget my phone` removes it. Small pictures of what the window shows are kept in `~/.cache/hyprbro/phone/`.

Your phone's notices are off until you turn them on. An iPhone sends them over Bluetooth. While they are on and no iPhone is connected, this PC announces itself to Bluetooth devices nearby. An Android phone sends them over your Wi-Fi through its KDE Connect app. While those are on, this PC asks the network for KDE Connect, and tells the phone's address this PC's name. BrOS writes no log of them. They go into the desktop's notification history like any other notice.

## The screen

Word Grab reads the words in the part of the screen you drag over, on this computer. The picture stays in memory, the program that reads it can’t reach the network, and both are gone when you’re done. The words you pick go to the clipboard. It doesn’t work while the screen is locked, and a window that hides itself from screenshots stays hidden from it.

## Search and media

* The inline web overview sends the query to DuckDuckGo. If it returns no results, Wikipedia can supply a fallback. If the Claude command-line app is available and signed in, automatic overviews can send the query and up to six top results to Claude for a summary. Set `overview = "snippet"` in `~/.config/hypr/search.toml` to use result text instead.
* Press **Super+G** and type `bros:` to search release notes on this PC. Look for **BrOS releases** and **Offline** before entering a topic. Even **Ctrl+Enter** stays on this PC in that mode. If you assigned `bros:` to another search engine in `~/.config/hypr/search.toml`, your choice still applies.
* In web search, **Ctrl+Enter** opens the configured browser search, Google by default. Dictionary and etymology lookups can use Wiktionary and Wikipedia when the local dictionary has no entry.
* YouTube search requests results and thumbnails. Previewing a result can start a request before playback. The player can ask SponsorBlock about segments to skip.

## The clock

BrOS asks no time server until you turn it on: **Set it from the internet** on setup’s clock page or in **Toggles → Clock**, or `bro set the clock from the internet`. A PC where it was already on stays on, and Toggles says so.

While it is on, the system’s time service asks time.cloudflare.com for the time when this PC goes online, then about every half minute at first and every 34 minutes once the clock is steady. Cloudflare sees your public IP address and when you were online. The request carries no name, account or PC details. BrOS names no other server. A file of your own in `/etc/systemd/timesyncd.conf.d/` with a higher number can name yours. Setting the time by hand turns it off, and so does `bro stop setting the clock from the internet`.

On the USB installer, the time service waits until you choose it there.

## Wi-Fi, apps, updates and installation

* BrOS turns off NetworkManager's recurring Arch Linux connectivity probe by default. On a connected open network, choose **Check for sign-in** or say `bro sign in to this network`. Each check requests `http://ping.archlinux.org/nm-check.txt` once. Plain HTTP lets a hotel or café intercept the probe. If the network answers instead, the browser can make separate requests to show its sign-in page. Check the address before entering information. A failed probe alone cannot establish that every service is offline.
* Opening Apps can add Flathub for your account and refresh its catalog if missing or more than a day old. Installing or updating an app requests files from the selected repository. When a BrOS update changes the NVIDIA driver and your Flathub apps need matching graphics files, the update asks Flathub for their size and downloads them.
* Turning on **Read Aloud** downloads its voice from archive.archlinux.org. While it’s on, an update that needs a newer voice downloads that too, at the next sign-in. Everything it reads stays on this computer.
* Checking for releases contacts GitHub. Daily checks are off by default. On the edge channel, viewing status can refresh the stable comparison at most once every 15 minutes. Applying a release can fetch packages from Arch and CachyOS archives. Offline media can provide local files. Show Off uses only the media shipped with BrOS.
* The installer can ask KDE to estimate the time zone. The USB installer can check CachyOS availability and use package mirrors. At the first session after setup, BrOS starts Steam early in the background. Steam's first start fetches its starter from Valve, or from the Arch Linux Archive if Valve no longer has that version, and then its client from Valve.
* BrOS disables the stock mirror ranking timer and installs Firefox policies that limit telemetry, sponsored content and suggestions. Existing policies, local edits and custom timer links can change that behavior. Firefox can still use services such as Safe Browsing.

## Support and reports

**Report a problem** saves a ticket locally. Review its description, optional diagnostics and each image. Export creates a ZIP. If enrolled for private delivery, queuing authorizes uploading the reviewed copy to your private GitHub repository. Authorized BrOS developers, GitHub and the configured T3 Code model provider can process the report. Queued tickets can retry automatically on an unmetered connection after the window closes. You can authorize one metered send. Check for replies on an unmetered connection. See [Support tickets](../report/TICKETS.md).

**BrOS Signal** starts off. With enrollment and permission it can send weekly and crash reports to a separate private GitHub repository using a random installation ID. Sharing your name is a separate choice. Reports can include hardware details, command names, check results and selected crash information. Use `bro signal preview` to review the report. Before queuing, a preview reflects current information and can change. A queued report has a fixed body. Say `bro signal off` to withdraw permission. See [Signal](../report/README.md).
