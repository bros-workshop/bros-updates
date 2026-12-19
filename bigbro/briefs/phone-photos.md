+++
id = "phone-photos"
kind = "knowledge"
topic = "phone"
checked = "2026.12.1+2bb59e04"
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
  { card = "make room", use = "storage.home", back = "nothing" },
  { card = "copy them", when = "it's an Android phone", use = "by hand: plug it in, unlock it and choose file transfer on the phone", back = "by hand: delete the copies" },
  { card = "copy them", when = "it's an iPhone", use = "by hand: download them from the phone's photo website", back = "by hand: delete the copies" },
  { card = "keep them safe", when = "they're about to delete from the phone", use = "backup.run", back = "backup.stop" },
]

[facts]
"opens an Android phone over a cable" = ["installer/factory/target-packages.txt", "kio-extras"]
+++
# Photos from a phone

## What they're after

The pictures somewhere safe, or room on the phone, and often both. Ask: **iPhone or Android?** It changes everything that follows, so it's worth the one question.

## Look first

1. `storage.home`. A few years of photos and video can be bigger than the space left here. Find out before an hour of copying.
2. The phone's own screen. When it's plugged in, it asks a question, and the computer sees nothing until somebody answers it.

## Think

"Nothing happened" almost always means the phone is locked, or it's only charging. That's the phone being careful. Some cables carry power and nothing else, too, so a second cable is a fair test.

**Android** is the easy one. Files opens an Android phone over a cable, like a slow USB drive.

**iPhone** is the honest one. BrOS doesn't have a way to open an iPhone's photos over a cable. Say so at the start. The phone's photo website works in Firefox, if their pictures already go there. For a handful, a message or an email to themselves is quicker than any of it.

The tempting answer is to move the photos. Copy them. Moving deletes as it goes, and if the cable slips halfway there's a hole in someone's summer.

One copy on this computer isn't a backup once the phone is cleared. It's the only copy, in a new place.

## Do

1. **Make room.** `storage.home` shows what's filling Home if it's tight.
2. **Android.** Plug it in and unlock it. Touch the USB notice on the phone and choose file transfer. Open Files, find the phone on the left, open DCIM and copy the folder to Pictures. Keep the phone unlocked until it finishes.
3. **iPhone.** Sign in to the phone's photo website in Firefox, choose the pictures and download them. Big collections go better a few hundred at a time.
4. **Check.** Open a few, from the beginning, the middle and the end, before deleting anything.
5. **Make a second copy** before clearing the phone. After the photos are in Pictures, `backup.run` copies that folder to a USB drive. Turn on Check every file and wait for the files to match. `backup.stop` leaves an incomplete copy.

Sending a file the other way over a cable works for Android: copy it into the phone's Download folder.

## Say

**Spoken:** iPhone or Android? One of them is easy.

**Written:** With an Android, plug it in, unlock it and choose file transfer when the phone asks. It'll appear in Files, and your pictures are in the folder called DCIM. Copy them, don't move them, and open a few before you clear the phone. There's plenty of room for them here.
