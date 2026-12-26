# Phone and the firewall

BrOS lets no connection in. A phone has to open the first one, or it never gets the page. So one door has to open: TCP port 2767, for
the home network, while the Phone window wants it. This page says who could abuse that, what they'd gain, and what stops them.

## Off until somebody turns it on

| | Before, and after turning it off | While Phone is on |
|---|---|---|
| Root's copy of the source, and the switch, in `/usr/lib/hyprbro/phone-door` | seven files that only lie there: `phone-door.c`, `Makefile`, `switch`, three units nobody loads, and `.bros`, the lock | the same |
| The helper itself, `phone-door`, and `on`, the note that says Phone is on | no | in the same folder |
| `bros-phone-door.service`, `.socket` and `-asleep.service`, and two links that start them | no | in `/etc/systemd/system` |
| `/run/bros-phone-door.sock` | no | yes, and nothing runs until somebody connects |
| An account, a firewall table, a line in ufw's chain | no | only while a line is held |
| Phone's port, its page server, your phone's notices | no | when you open Phone, or asked for the notices |
| This PC in the Bluetooth list of phones that don't know it | no | while Phone's iPhone page is open, and until your iPhone's notices come in |

An update only follows that note. It never writes one, it brings the helper up to date where there is one, and it takes away what an
earlier build put into every PC.

**The switch** (`door/switch`, 74 lines of bash) is what the password is for. Phone starts it through `pkexec`, like the password settings
and Soft Reset, so there's no polkit rule, sudoers line or setuid program of Phone's own. It takes one word and reads nothing from the
person: no path, no settings, no environment. The password counts for that one run and isn't kept. `on` is written last and goes first, and
no unit starts with the PC without it. A power cut halfway leaves files that do nothing. If only the switch was stopped on its way out, the
socket can still wait until the PC restarts. Turning Phone off again, or the next update, clears the rest.

**Root's copy** is what gets built and run, never a file of your account's:

| PC | How the copy gets there | What that's worth |
|---|---|---|
| Updated | The updater checks the release's signature, unpacks it where only root can look, and copies it from there | The signed files. Nobody but root could change them since |
| New | The end of the setup does the same, with the release from the USB drive | The same |
| `bro install` from your own checkout | `sudo` runs the checkout | Whatever the checkout held at that moment. **Nobody signed it**, and any program of yours could have changed it before. Afterward the copy is as closed as the others |

Every folder on the way to the copy has to belong to root and be closed to everyone else, or it isn't put there. So between the check and
the click there's nothing to swap, for anybody but root. The copy isn't checked against the signature again at the click, the same as every
other program in `/usr`.

**The password card** is the desktop's own and shows the command: `/usr/lib/hyprbro/phone-door/switch on`. Exactly that line runs exactly that
program. Three things stay possible, as with every password card on a PC:

- Any program of yours can open that very card. A yes then turns Phone's helper on or off, and does nothing else.
- It can open a card for a program of its own at the moment you expect Phone's. The card shows the path the way the caller wrote it (a very
  long one loses its middle), so one
  like `/usr/lib/hyprbro/phone-door/../../../../home/you/switch on` starts with our name and ends somewhere else. **A password there gives
  that program everything.** Phone's window shows the whole line to expect, and says that it's no longer than that.
- It can draw something that looks like the card, and keep what you type.

**Off is off at once.** Phone shuts its port, stops the notices and forgets that you wanted it, all before the card comes up. Close the card, and the
helper stays: a socket that opens nothing by itself. Phone says so, and has a button that asks again.

**Two people on one PC.** The helper is the PC's, and Phone's switch is each person's own. When one of them has the helper in, the other one's
Phone still starts off, and turning it on takes no second password. Whoever turns Phone off with the password takes the helper out for both.

Undoing an update puts root's folders back the way they were before it, so the helper can come or go with that. Your own switch stays as you
left it. Phone only runs when both are on.

## The door has two halves

| | What it says | Who keeps it |
|---|---|---|
| In ufw's own chain | let a packet in if it's for port 2767 **and** carries our mark | nobody has to: alone it matches nothing |
| In a table of our own | put the mark on a new connection from a home network to this PC's address there, on that Wi-Fi or cable, for port 2767, if a program of the signed-in person is listening | the kernel, tied to the helper's open socket |

Nothing else on the PC marks packets that way. The second half is an nftables table with the `owner` flag: when the program that made it
ends, however it ends, the kernel removes the table in the same moment. No stop step has to run, and no clock is involved. What's left in
ufw's chain is a sentence about packets that don't exist anymore, and systemd removes that too. firewalld and other firewalls don't look at
the mark, so there the port stays shut.

A docked laptop with its Wi-Fi on is on two home networks, and the table covers both. Phone listens on one. So while it's open it also holds
port 2767 on every other address (`network.claim`), without listening there: a caller is refused, and no other program can take the port,
not even on an address the PC gets later.

## The helper

While Phone is on, `bros-phone-door.socket` waits. Nothing runs until somebody connects. **Connected means open, hung up means shut.** Not a byte is read, so
there's nothing to send it. It looks at the kernel and at logind itself, says `open`, and goes when the line ends.

- 161 lines of C (`door/phone-door.c`), plus three fixed `iptables` lines in the unit (one takes away what a failed start left), and a unit that stops it before sleep, as root. No shell,
  Python, polkit rule or setuid. Root compiles it on the PC, in a folder only root can write, from a copy only root can write.
- An account that exists only for that run, with one right, CAP_NET_ADMIN. It drops that right as soon as the door is open: from then on it
  only holds a socket. No home folders, no devices, no writable files, no internet sockets, a short list of system calls. None of
  those starts a process or a thread. The unit allows two all the same, because systemd still counts its own finished step when it starts the next.
- For the few milliseconds before that, the right is real: it could change any firewall rule. That's why it takes no input.
- It opens only for the person whose session is on the screen, on a real network card (never a VPN, container, bridge, virtual PC or a
  phone on a USB cable), with a private address (10., 172.16. to 172.31., 192.168.) in a network of at most 65,536.

## Who could attack, and what they'd get

| Who | What they could try | What they get |
|---|---|---|
| Another program of the same person | Knock, and hold the line, while the helper is in | Port 2767 reachable from the home network, only for a program of that same person. It could already call out to anyone. Knocking all day starts one tiny program a second at most |
| | Send bytes, half a line, a hundred lines | Nothing reads them. One line is served, the rest hang up with it |
| | Listen on 2767 at the PC's address on another home network | Nothing while IPv6 is on. Phone holds the port on every address. With IPv6 turned off, a program that acts in the very instant Phone takes the port can listen there too. Phone looks every two seconds, and shuts the door and the port when it finds one. One that listens only now and then can be missed for longer. It's still reachable only from that other network |
| | Read the remembered phones' keys, or the files that arrive | Yes. It could read those files anyway: it's the same account |
| | Start the switch, or the card for it | The card. Without the password, nothing. With it, Phone's helper goes in or out |
| | Put files, settings or an environment in the switch's way | Nothing. It looks at none of them |
| | Turn Phone on for you, once the helper is in | Your notices, if you had asked for them, and a window that listens. Nothing it couldn't start before |
| A second user on the PC | Knock while somebody else is on the screen | Nothing. Not theirs to open |
| | Knock without a pause, to keep the first one out | Nothing. The helper hangs up on them and takes the next in line |
| | Listen on 2767 first, to pose as Phone or to be let in | Phone finds the port taken and shows no code. The door doesn't open for their program, whoever knocks |
| Somebody on the same Wi-Fi | Find the port | A closed line and not one byte, unless they have the code's address. Even that gives only the page |
| | Listen in | Sizes and times. Everything after the page is sealed with a key only the camera saw. Whoever gets that key later can read what they recorded before, because every other key comes from it |
| | Say a phone's hello again after hearing it | An answer they can't read. Phone hears of a phone only after a message that takes the key, and until then the phone that's there stays. A hello that nobody follows up is over in ten seconds. It would take 64 recorded ones, all in the instant between the phone's hello and its first message, to make the phone say hello again |
| | Send the page server something nasty | At worst that server is theirs. It sits in a room with no files, no programs and no way out (below) |
| | Swap the page on its way to the phone | **Yes, if they can change traffic on that Wi-Fi.** A plain `http` page can't prevent it. So: no code on a Wi-Fi without a password unless the person insists |
| | Answer in the Android phone's place, or say "no" for it | They're hung up on. The key decides whose word it is, before any word counts |
| | Take the Android phone's address, and say yes when you turn its notices on | Nothing, unless you say that your phone shows the same eight letters when it doesn't. The phone's yes alone keeps nothing: Phone saves its key only after yours, for the letters it showed you. A no tells the other end too. Somebody who sits between your PC and your phone while you pair, and came prepared, can make them match. Eight letters are all the app allows |
| | Use up the connections | Phone gets slow or stops answering until they stop. Nothing is lost |
| Somebody near, over Bluetooth | See this PC, and ask to pair with it | They see its name, only while Phone's iPhone page is open or Bluetooth's own panel shows it. Pairing takes a yes on this PC. A device that isn't paired is never asked for notices, and none of its own are shown |
| | Hear that this PC is here | Yes, while your iPhone is paired and its notices aren't coming in. The PC calls it then, with its name and its Bluetooth address, which is how the iPhone knows it |
| A web page open in the PC's browser | Call `http://192.168.1.23:2767` | A closed line. It has no code, and its own name in `Origin` or `Host` gives it away |
| A guest network | Reach over from the router's other network | Nothing. Only addresses in the PC's own network are marked |
| Somebody else's Wi-Fi | Pose as this PC to a phone it remembers | **The key, if the page is opened there, from the icon, a tab or the history.** See "The page on another Wi-Fi" |
| Somebody who steals the laptop, or restarts it | Find the door open | Nothing is stored. It's shut at every start |

## What shuts it

| It happens | What shuts the door |
|---|---|
| Phone is turned off | Phone hangs up first, then root's switch stops the helper and takes it out |
| The window closes, crashes or is killed | the line ends, the helper goes, the kernel drops its table |
| The helper is killed, crashes or is stopped | the kernel drops its table |
| `ufw reload`, or ufw off and on | ufw empties its chain |
| Sleep | a small unit stops it first, and leaves a note so it can't open again until the PC is awake |
| Another Wi-Fi, a cable out, a new address | the helper sees that the network isn't the one it opened for, and goes |
| Sign-out, or somebody else signs in on the screen | the helper sees who's on the screen, and goes |
| Soft Reset, shutdown, restart | systemd stops it, and nothing was ever written down |
| Fifteen minutes, whatever happens | systemd ends it. Phone knocks again if it's still listening |
| The page server dies or talks nonsense, or anything goes wrong in Phone while it reads from it | Phone hangs up, and ends the server and the port |
| Five minutes without a phone | Phone hangs up, stops listening, and offers a button to open it again |

Phone keeps the port until the helper has hung up, for a second at most. Only when Phone itself is killed, or lets go while the helper is still starting, is there an instant, a few
milliseconds long, when the table is still there and the port is nobody's. A program of the same person that takes it right then can be
reached until the helper goes. A connection that's already up may finish after the door shuts.
When Phone itself ends, it takes its connections along. IPv6 stays shut the whole time.

## The page server is the real target

Behind the door is one program that strangers can talk to. It is taken apart:

- **The server** (`lib/server.py`) speaks to phones and does nothing else. It lives in an empty room (`lib/room.py`): no home folder, no
  files at all once it has started, a network with nothing in it, and a list of system calls without open, connect, socket, fork or exec.
  A send passes only without flags and without an address, because one flag makes it connect first.
  Phone hands it a listening socket and one pipe. Taken over, it could lie to Phone about what a phone said, keep the keys of the phones
  that may come in, and read what is held out to the phone. It couldn't look at a file, start a program or call anybody.
- **Phone** (`app.py`, `lib/front.py`) owns the files, the window and the notices, and treats every word from the server as a stranger's. It
  picks the file's name and place itself, checks sizes and counts, and writes the bytes. A phone's request that makes no sense gets a no.
  If the server itself makes no sense, it's gone, and the port with it.
- **Pictures** from a phone are decoded by ffmpeg in a room of its own (`lib/previews.py`), and come out as plain pixels. The window and the
  desktop's notices only show those, and Phone reads one picture's worth and no more. The original
  opens when somebody clicks it, in the app they use for photos. Anything that could be a program shows its folder instead.
- Per connection: ten seconds to show a valid address, one megabyte a request, a minute of quiet. 24 connections, 8 from one address, and
  whoever has shown a valid address goes before somebody who hasn't. `Host` must be this PC's address, and `Origin`, if there is one, this
  page.
- The code on the screen works for five minutes and one phone, then it's gone. A new one takes a click.

## The page on another Wi-Fi

A remembered phone's page has a plain `http` address on a home network, with the lasting key in it. That address is in the icon on the Home
Screen, in the open tab and in the browser's history. Addresses like 192.168.1.23 are the same on millions of networks. So if the icon is
tapped on somebody else's Wi-Fi, the address is picked from the history there, or the browser reloads the tab, which it also does by
itself, and somebody there waits at that address, their page runs and reads the key.

**Whoever gets it has the phone's key to this PC.** When they're on your Wi-Fi and Phone is open, they're the phone: they can send files and
texts, and get what's held out. And they can read whatever they recorded on your Wi-Fi before.

Our page sends nothing but a sealed hello until the PC has shown that it knows the key. That stops a PC that isn't yours from getting files
out of our page. It can't stop somebody else's page, which does what it likes. Only `https` could, and a phone doesn't accept that from a
PC at home without a certificate installed by hand. So the page says it where the icon is offered: open or reload it only on your own Wi-Fi.
`bro forget my phone` ends the key.

## What it can't do

- Protect a phone or a PC that's already taken over.
- Hide from the Wi-Fi that a phone and this PC are talking.
- Prevent a swapped page on a Wi-Fi somebody else controls.
- Keep yesterday's traffic secret from somebody who recorded it and gets the key today.
- Vouch for a checkout. `bro install` from one runs what's in it.
- Keep a program of your own account from knocking, or from reading what Phone keeps. It could already read your files.

## What was tried

None of it touched a real firewall, phone or Wi-Fi. **Kernel** means the real helper as an ordinary user with that one right, ufw's own start
script and rules, and a phone in a second network (`test/t_door.py`). **systemd** means the real installer, units, helper and Phone under a
systemd of their own in a container, with made-up network cards and sign-ins, and with the units' limits on memory and processes enforced. **Pretend PC** means `test/t_first.py`: the real switch as root over folders
of the test's own, with a stand-in for systemctl and for the password card. **Loopback** means `test/t_phone.py`,
`test/t_room.py` and `test/t_android.py`.

| Tried | Where | What happened |
|---|---|---|
| Installed and never turned on, then a start of the PC | systemd, pretend PC | no unit, socket, account, table or line; the seven files |
| The real units on a real PC, with a real iPhone | by hand | **found:** no start ever got past its first step, because the unit allowed one process, and each try left a line in ufw's chain. The container hadn't enforced that limit. Fixed: two, and a start takes an old line away first. The container enforces it now, showed the same fault, and everything marked systemd ran again with the fix |
| Lines in ufw's chain that failed starts left | systemd, pretend PC, kernel | never more than one, and the switch and every update take them all out. Other lines stay |
| Turned on | systemd | half a second, the socket waits, and the port is still shut |
| Turned off with the line held | systemd | two seconds, and nothing left but the seven files |
| An update while it's off, on, and on with the line held; over an earlier build with its door open | systemd, pretend PC | off stays off, on stays on with a fresh helper, and the earlier build's parts are gone |
| Uninstalled while on | systemd, pretend PC | nothing left. On a PC with signed updates Phone asks for the password itself, and root's seven files stay |
| The card closed, a wrong password, the window closed under the card | pretend PC | off, and no part |
| The switch killed at 16 moments on its way in and 8 on its way out | pretend PC | without the note nothing starts with the PC, and another "off" or the next update clears the rest |
| Five switches at once, on and off | pretend PC | one after another; all in or all out |
| The switch started with somebody else's `PATH`, `BASH_ENV`, `MAKEFLAGS`, functions, folder and umask | pretend PC | none of it used |
| A folder on the way that others can write to, or a link in its place | pretend PC | not put there, and Phone can't be turned on |
| A second person | pretend PC | off until they turn it on; no second password |
| ufw's half alone, nobody knocking | kernel, systemd | shut |
| Another port; a phone from the router's other network | kernel | shut |
| 100 KB of commands and zeros at the helper's socket, before and during | kernel | never read; the sender gets an error; the rule is the same |
| A hundred lines at once from two people | systemd | one opened, for the right person; the rest were hung up on; it still worked afterward |
| Knocking for ten seconds without a pause | systemd | eight starts, and it still worked afterward |
| A second person knocking from four programs without a pause | systemd | **found:** the first one couldn't get in for 25 seconds. Fixed: 0.1 seconds |
| `kill -9`, a crash and a stop of the helper | kernel, systemd | the table went with it, 17 ms after the kill on a busy PC |
| Killed at twelve random moments while starting | systemd | nothing left behind, in either half |
| `ufw reload`, ufw off and on, with the line held | kernel, systemd | shut |
| Sleep | systemd | the table was gone before the sleep step ran, and it opens again after waking |
| A knock while the PC falls asleep | systemd | **found:** it canceled the sleep, because the helper was set to conflict with it. Fixed: it's refused, and the sleep goes on |
| The time limit | systemd | shut (tried with three seconds instead of fifteen minutes) |
| Soft Reset with the line held | systemd | afterward: no table, no line in ufw, only the waiting socket |
| Two home networks, and another program after the port on the second one, four ways; one more address while it's open | kernel | refused, and the new address shut the door |
| Uninstalled while open | systemd | shut, and no file left |
| Another Wi-Fi with the same numbers, a second address, the card down | kernel | shut |
| Somebody else signs in, the sign-in screen itself, the person who just left | kernel, systemd | shut |
| A tunnel or container, three kinds of phone on a USB cable, a public address, a mobile network's, a network of 16 million | kernel | never opened |
| A second person listening on 2767, before Phone or after it stopped | systemd | not reachable, whoever knocks |
| Port 2767 taken | loopback | no code, no knock, and the window says why |
| Phone killed with `-9` | systemd | port and door shut |
| Only the page server killed | loopback, systemd | port and door shut, and the window offers to open them again |
| | loopback | **found:** the port outlived a killed server by a moment. Fixed: Phone waits until the last process is gone |
| Only the helper killed | systemd | Phone knocked again by itself |
| From inside the server's room: files, folders, sockets, fork, exec, ptrace, other processes, namespaces, io_uring, bpf, keyrings, memory that runs, and eight ways to call out over a socket it was given | loopback | none of it, since the review (below) |
| From inside the helper's: the same, and home folders, `/etc`, the system bus | systemd | none of it, except the firewall right in its first moment |
| A server that lies: 660 messages with wrong types, numbers, paths and names | loopback | nothing outside the folder was touched, nothing opened |
| A web page's `Origin` or `Host`, two `Host` lines, none | loopback | not one byte |
| Forty silent connections from seven addresses | loopback | the phone got in at once, and they were all gone soon after |
| A request sent twice, a wrong key, a code that's over, a second phone on one code | loopback | refused |
| An overheard hello sent again, on the same evening and after Phone was closed and opened | loopback | refused, and an answer that leads nowhere. No key and number ever sealed two messages |
| A decoder that never stops | loopback | stopped after one picture's size |
| A stranger at the Android phone's address: with a no, with notices, with a yes at the next sign-in | loopback | hung up on, and nobody was asked |
| Broken pictures, a 60,000 by 60,000 one, playlists that point at a file | loopback | a plain sign instead of a picture |

## What a review found

The list above was longer than it was complete. On December 25, 2026, an AI agent that hadn't built any of this attacked it, and wrote a
working proof for all but the last. The helper itself held. Each of these is closed, with a test, except where it says otherwise.

| Found by that review | What this page said before | Now |
|---|---|---|
| A taken-over page server could call out: `shutdown()`, then a send with `MSG_FASTOPEN` | "no way out" | A send only sends |
| Anybody at the Android phone's address could unpair it with one packet, and be taken for it at the next sign-in | nothing | The key first. Pairing takes a click every time |
| An overheard hello threw the phone out, looked like the phone on another evening, and got answers sealed with a used key and number | "a request sent twice: refused" | A hello alone changes nothing |
| The port was open on the PC's other home networks, for any program of the same person | nothing | Phone holds it there |
| One odd message stopped Phone listening to its server, and left the port open | "the server and the port are gone" | They are |
| A taken-over picture decoder could fill the memory | nothing | One picture's size, then it's stopped |
| The Home Screen icon carries the key to every Wi-Fi, and old recordings open with it | only the Wi-Fi in use | **Still so.** This page and the phone say it |

A second AI agent checked all that the same day, and found five smaller things. Each has a test now, except the last.

| Found by the second review | Now |
|---|---|
| With IPv6 off, a program could get onto the port on another home network in the instant Phone took it | Phone looks every two seconds, and shuts |
| Eight hellos recorded on other evenings pushed a phone out as it arrived | 64 fit, for ten seconds |
| Between Phone's end and the helper's, the port was nobody's | Phone waits for the helper |
| Whoever had the Android phone's address when you turned its notices on only had to say yes | You say yes too, for the same letters |
| The key also leaves through a reload and the history, not only the icon | **Still so.** This page and the phone say it |

Not tried, because it takes the real thing: the real password card, a real phone and Wi-Fi card, a real night's sleep, signing out of the real desktop, and the icon
on a stranger's Wi-Fi.

## Ways not taken

- **The helper in every PC from the first update:** the smallest code, and a door in PCs whose owners never asked for one.
- **A polkit action of our own:** a nicer sentence on the card, and one more rule in every PC.
- **Checking the release's signature again at the click:** a much bigger program run as root, to check files only root can change.
- **A permanent rule in ufw:** simplest, and open for whatever listens on 2767 for as long as the PC exists.
- **One rule, removed at the end:** open for good if the removal doesn't run.
- **A rule that expires by the clock:** the clock can be set back.
- **Asking firewalld or ufw through polkit:** a general way to change the firewall, to get one fixed change.
