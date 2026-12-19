+++
id = "only-on-battery"
kind = "knowledge"
topic = "plug"
checked = "2026.12.1+fb110388"
say = [
  "why does it only do that when it's unplugged",
  "everything looks flatter on battery",
  "my desktop changes when I pull the charger",
  "it locks way faster at the coffee shop",
  "it only gets weird when I'm not at my desk",
  "the blur looks different on the couch",
  "animations stop when I unplug it",
]
near = { "make the battery last longer" = "make-battery-last", "what does Chill mean" = "power-levels", "it's plugged in and the battery still drops" = "losing-charge", "use lighter effects now" = "none" }
do = [
  { card = "keep the full look", when = "it's the look they miss", use = "bro full send on battery", back = "bro use lighter effects on battery" },
  { card = "keep it open", when = "it's the lock that bothers them", use = "bro stay awake for 3 hours", back = "bro let it sleep" },
]

[facts]
"Chill comes on when the charger comes out" = ["send/README.md", "on battery (or power-profiles-daemon in `power-saver`)"]
"three minutes without a touch" = ["zone/config/zone.example.toml", "battery.idle", 180]
"goes straight to the lock" = ["zone/config/zone.example.toml", "battery.saver", 0]
"five minutes, then a minute of screensaver" = ["zone/config/zone.example.toml", "ac.idle", 300]

[commands]
"bro why this level" = "send why"
"bro what would auto pick" = "send predict"
"bro show me my idle timings" = "zone get"
"bro full send on battery" = "send set auto.on_battery full-send"
"bro use lighter effects on battery" = "send set auto.on_battery chill"
"bro stay awake for 3 hours" = "zone inhibit 10800"
"bro let it sleep" = "zone inhibit off"
+++
# It only does that on battery

## What they're after

They've noticed a pattern, and that's most of the work. Ask: **What's the thing it does?** Then treat "only on battery" as evidence, because it is.

## Look first

1. `bro why this level`. It says the level, the reason, and lists exactly what that level changes compared with the full look. If they're at a desk right now, `bro what would auto pick` shows the choice BrOS would make.
2. `bro show me my idle timings`. It shows the two sets side by side, one for the charger and one for battery.

Read both lists, and find *their* thing in one of them.

## Think

The computer really is two computers. Pulling the cord changes the effects and the clock on the same second, and BrOS doesn't announce either one.

**The effects.** Chill comes on when the charger comes out. Some blur and some movement get trimmed.

**The clock.** On the charger, nothing happens for five minutes, then a minute of screensaver, then the lock. On battery it's three minutes without a touch, and it goes straight to the lock. So "it logs me out at the coffee shop" and "the screensaver never shows up on the couch" are the same fact seen from two chairs.

The tempting answer is a bad battery, or a bug. It's neither. The other one is "that's just power saving", which is true and tells them nothing. The good answer names their exact thing and the line it came from.

If their thing is in neither list, be honest about that. Wi-Fi that's only bad on the couch is the couch. It's far from the router, and the charger is at the desk. A lot of battery mysteries are really about where people sit.

## Do

1. **They miss the look.** `bro full send on battery` keeps everything on. It costs some battery, and they should hear that once. `bro use lighter effects on battery` goes back.
2. **They hate the quick lock.** `bro stay awake for 3 hours` covers a session, and `bro let it sleep` ends it early.
3. **They just wanted to know.** Then they know. Plenty of people stop here, pleased.

## Say

**Spoken:** You pulled the plug, so it went to Chill and the lock got quicker. Want the full look back?

**Written:** It's doing that on purpose. When the charger comes out, BrOS trims the blur and the animations, and the screen locks after three minutes instead of showing the screensaver first. I can keep the full look on battery if you miss it. You'd give up a little time away from the outlet.
