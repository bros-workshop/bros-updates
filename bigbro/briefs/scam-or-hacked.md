+++
id = "scam-or-hacked"
kind = "judgment"
topic = "security"
checked = "2026.12.1+0cea652d"
say = [
  "I think I've been hacked",
  "a pop-up says my computer has a virus",
  "someone called and said they're from Microsoft",
  "I clicked on something I shouldn't have",
  "is this email real",
  "I gave someone my password",
  "do I need antivirus",
]
near = { "the mouse moves by itself" = "something-off", "what does the desktop send out" = "is-it-private", "a notice keeps popping up" = "none", "I forgot my password" = "none" }
shortcuts = ["Super+Q", "Super+X"]
abilities = ["changes.recent"]
missing = []
do = [
  { card = "stop it", when = "a page is shouting at them", use = "bro close firefox", back = "by hand: open Firefox again and don't restore that page" },
  { card = "stop it", when = "somebody is controlling the computer", use = "click Wi-Fi", back = "click Wi-Fi" },
  { card = "look around", use = "changes.recent", back = "nothing" },
  { card = "look around", when = "they installed something", use = "bro what apps do i have", back = "nothing" },
]

[labels]
"Wi-Fi" = "topshelf/plugin/panel_shelf.luau"

[commands]
"bro what changed" = "changes"
"bro what apps do i have" = "apps list"
"bro close firefox" = "kill firefox"
+++
# A scam, or worse

## What they're after

To know how bad it is, and not to be made to feel stupid. Scams work on clever people who are busy. Ask two things: **Did you type a password or a card number? Did you let anyone control the computer?** Those answers decide everything.

## Look first

1. The page or message itself, if it's still there. A phone number in a virus warning is a scam. Real warnings don't take calls.
2. `bro what changed`, then `bro what apps do i have`, if they installed something or let somebody in.

Don't tell them it's clean. Nothing Big Bro reads can prove that, and it's the one promise that could hurt them.

## Think

Sort it by what left their hands.

- **They saw something.** A web page that shouts is only a web page. Close it. It's over.
- **They clicked something.** Probably over too. A Windows virus download won't run by itself here.
- **They gave something.** Now the danger isn't on this computer. It's in the account, and minutes matter.
- **They let someone in.** Treat everything typed since as seen.

The tempting answer is a virus scan. It feels like action, and it looks in the wrong place while somebody is in their email. The password comes first.

Email before bank, oddly, because whoever holds the email can reset everything else. If money has already moved, the bank goes first.

## Do

1. **Close it.** `bro close firefox`, or Super+Q. If it returns, don't reopen the old tabs.
2. **Someone's in the computer?** Open the shelf with Super+X and click **Wi-Fi** to turn it off. Pull the network cable too. The same tile turns it on again later.
3. **Change the password** from a different device, such as their phone. Email first, then anywhere that shared it. Turn on two-step sign-in.
4. **Card or bank details?** Call the bank on the number printed on the card, never the one in the message.
5. **Then look around.** `bro what changed` and `bro what apps do i have`. `changes.recent` shows recorded changes on this computer. A gap in those records can’t rule out unwanted access. If somebody had control, put their own files on a drive and reinstall.

## Say

**Spoken:** Did you type a password or let anyone in? If not, you're very likely fine.

**Written:** That page is a scam, and closing it ends it. Microsoft doesn't put a phone number in a warning, and it doesn't call. Since you did type your email password, change it now from your phone, then turn on two-step sign-in. You caught it quickly, and that's most of the battle.
