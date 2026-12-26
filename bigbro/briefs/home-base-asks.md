+++
id = "home-base-asks"
kind = "troubleshooting"
topic = "swipe"
checked = "2026.12.5+d9dd76e7"
say = [
  "it asks for my password at home again",
  "swipe to unlock stopped working",
  "I set up Home Base and it still wants my password",
  "why am I typing my password on my own couch",
  "it let me swipe in yesterday and today it won't",
  "Home Base forgot my Wi-Fi",
  "it only wants the password right after I open the lid",
  "new router and now the lock screen wants my password",
  "Home Base isn't working",
]
near = { "it won't accept my password" = "typing-wrong", "make this my home base" = "none", "turn off the lock screen" = "none", "the Wi-Fi keeps dropping at home" = "wifi-no-pages", "I forgot my charger at home" = "make-battery-last", "I swiped and my window went away" = "lost-window" }
abilities = ["network.wifi"]
do = [
  { card = "make it home", when = "this network isn't one they picked", use = "bro make this my home base", back = "bro this is not my home base" },
  { card = "make it home", when = "the names match and it's timing", use = "by hand: open the lid, count to three, then swipe", back = "nothing" },
]

[facts]
"has to be picked again" = ["bouncer/README.md", "A network that is forgotten and saved again has a new UUID and has to be picked again."]
"just woke" = ["bouncer/README.md", "Wi-Fi off, just woke, half connected, forgotten, no answer in time"]
"home wherever the phone is" = ["bouncer/README.md", "is home wherever the phone is"]
"Nearby networks can be imitated" = ["bouncer/lingo.toml", "Nearby networks can be imitated, and then anyone with your PC could swipe in."]

[commands]
"bro what is my home base" = "home-base list"
"bro make this my home base" = "home-base set connected here"
"bro this is not my home base" = "home-base set off here"
+++
# It asks for the password at home

## What they're after

The swipe. They set up Home Base so the couch would feel like the couch, and the lock screen wants a password anyway. Ask: **Does it ask every time, or only right after you open it?**

## Look first

1. `bro what is my home base`. It lists the networks they picked, with the rule for each.
2. `network.wifi`. Which network is this computer on right now?

Put the two names side by side. Nearly everything follows from whether they match.

## Think

Home Base opens with a swipe on a clear yes: this computer is connected, at that moment, to a network they picked. Anything less gets the password field. There are three ordinary ways to fall short, and the two readings tell them apart.

**This network isn't on the list.** Maybe it never was. More often the Wi-Fi was forgotten and joined again, after a new router or a changed Wi-Fi password. Home Base remembers the saved network itself, never its name, so a network that was saved a second time is a stranger with a familiar face and has to be picked again.

**The list has a different name.** Many routers hand out two, one of them ending in 5G, and the laptop wandered to the twin. Or it's riding the phone's hotspot today.

**The names match.** Then it's timing. A laptop that just woke hasn't found its Wi-Fi yet, and a swipe in those first seconds gets the password. Wi-Fi switched off because there's a cable at the desk does the same thing all day.

So the link is: *it asks at home* and *what the laptop is connected to isn't what they picked*.

The tempting answer is to turn the password off everywhere. That ends tonight's annoyance and leaves the laptop open at the coffee shop, which is the exact thing Home Base was for. The second temptation is the looser rule, While in range. Nearby networks can be imitated, and then anybody holding the laptop swipes in.

## Do

1. **Not on the list.** Connected to the home Wi-Fi, `bro make this my home base`. It counts from the next time the screen locks. `bro this is not my home base` takes it off again.
2. **On the twin.** The same sentence while they're on the twin, so both count.
3. **On the phone's hotspot.** Tell them before they add it: a hotspot is home wherever the phone is, the bus included.
4. **Timing.** Open the lid, count to three, then swipe. At a desk with a cable, leave the Wi-Fi on as well.

## Say

**Spoken:** You're on the 5G twin of your home Wi-Fi, and Home Base only knows the other one. Want this one to count too?

**Written:** Home Base knows Grind Box, and right now you're on Grind Box 5G. Same router, different network, so the lock screen asked for your password the way it would anywhere else. Say the word and this one is home too. The coffee shop still gets the password.
