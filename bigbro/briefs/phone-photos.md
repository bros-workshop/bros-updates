+++
id = "phone-photos"
kind = "knowledge"
topic = "phone"
checked = "2026.12.5+de0faa54"
say = [
  "get the photos off my phone",
  "connect my phone to this",
  "how do I copy pictures from my iPhone",
  "my phone is full of photos",
  "I plugged in my phone and nothing happened",
  "send a file to my phone",
  "move my videos from my Android",
]
near = { "copy everything to a hard drive" = "back-it-up", "my phone won't pair with Bluetooth" = "headphones-wont-connect", "edit my photos" = "none", "use my phone as a hotspot" = "none" }
abilities = ["storage.home", "backup.run", "backup.stop"]
missing = []
do = [
  { card = "make room", when = "there are years of them", use = "storage.home", back = "nothing" },
  { card = "copy them", use = "bro get the photos off my phone", back = "by hand: delete the copies" },
  { card = "see them", use = "bro show what my phone sent", back = "nothing" },
  { card = "send one back", when = "it goes the other way", use = "bro send a file to my phone", back = "by hand: delete it on the phone" },
  { card = "copy everything", when = "it's an Android phone and the Wi-Fi is slow", use = "by hand: plug it in, unlock it and choose file transfer on the phone", back = "by hand: delete the copies" },
  { card = "keep them safe", when = "they're about to delete from the phone", use = "backup.run", back = "backup.stop" },
]

[commands]
"bro get the photos off my phone" = "phone"
"bro show what my phone sent" = "phone folder"
"bro send a file to my phone" = "phone send"

[facts]
"they land in Downloads, From phone" = ["phone/lib/inbox.py", "From phone"]
"opens an Android phone over a cable" = ["installer/factory/target-packages.txt", "kio-extras"]
+++
# Photos from a phone

## What they're after

The pictures somewhere safe, or room on the phone, and often both. Sometimes it's one file going the other way. Phone does all of it, for an iPhone and an Android alike, over the Wi-Fi they're already on. No app, no account, no cable.

## Look first

1. `storage.home`, when it's a whole camera roll. A few years of photos and video can be bigger than the space left here. Find out before an hour of copying.
2. Is the phone on the home network? The PC itself can be on a cable. A phone on mobile data can't find the page.

## Think

A cable is where most people start, and "nothing happened" is where it ends: the phone is locked, or only charging, or the cable carries power and nothing else. Skip all that. Start with Phone.

On a Wi-Fi without a password, Phone shows no code, since anybody on it could swap the page. It suggests the phone's own hotspot, and that works.

**Android** has a second way. Files opens an Android phone over a cable, like a slow USB drive. It's worth it for thousands of files, or where the Wi-Fi crawls.

**iPhone** photos don't open here over a cable. Phone is the way.

The tempting answer is to move the photos. Phone only copies, and that's the right thing: clearing the phone is a separate step, for after somebody has looked at the copies.

One copy on this computer isn't a backup once the phone is cleared. It's the only copy, in a new place.

## Do

1. **Make room.** `storage.home` shows what's filling Home if it's tight.
2. **Copy them.** `bro get the photos off my phone` opens Phone. The first time, it has one button, Turn on Phone, and asks for the password once. Then there's a code on it. Point the phone's camera at the code, tap the line that pops up and pick the photos. They fly in, and they land in Downloads, From phone. A phone that locks halfway goes on when it's unlocked.
3. **Look at them.** `bro show what my phone sent` opens the folder. Open a few, from the beginning, the middle and the end, before deleting anything.
4. **The other way.** `bro send a file to my phone` holds files out on the phone's page. Dropping them on Phone's window does the same.
5. **Android over a cable.** Plug it in and unlock it. Touch the USB notice on the phone and choose file transfer. Open Files, find the phone on the left, open DCIM and copy the folder to Pictures. Keep the phone unlocked until it finishes.
6. **Make a second copy** before clearing the phone. `backup.run` copies the folder to a USB drive. Turn on Check every file and wait for the files to match. `backup.stop` leaves an incomplete copy.

Next time goes quicker if they choose Remember this phone. That phone's page is then for their own Wi-Fi only, and the phone says so.

## Say

**Spoken:** Leave the cable in the drawer. Open Phone on this PC, and point your phone's camera at the code.

**Written:** Open Phone, point your phone's camera at the code and tap the line that pops up. Pick your photos there, and they land in Downloads, From phone. iPhone or Android, no app and no cable, only the same network as this PC. You have 212 GB free, so the whole camera roll fits. They're copies, so open a few before you clear the phone.
