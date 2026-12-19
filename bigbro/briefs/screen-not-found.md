+++
id = "screen-not-found"
kind = "troubleshooting"
topic = "monitor"
checked = "2026.12.1+b67e9890"
say = [
  "my second monitor isn't showing anything",
  "the TV says no signal",
  "it won't find my other screen",
  "the projector isn't picking up my laptop",
  "the external display is black",
  "how do I use two screens",
  "I plugged in a monitor and nothing happened",
]
near = { "my own screen is too dim" = "easier-at-night", "the picture flickers" = "slow", "I need the same picture on both for my talk" = "none", "put a film on the television" = "movie-night" }
shortcuts = ["Super+Shift+Right", "Super+Shift+Left"]
missing = ["screen.list", "screen.mirror"]
do = [
  { card = "find it", use = "screen.list", until = "bro open hardware", back = "nothing" },
  { card = "use it", when = "the screen is on and empty", use = "Super+Shift+Right", back = "Super+Shift+Left" },
  { card = "use it", when = "they want the same picture twice", use = "screen.mirror", until = "by hand: put the window on the big screen and watch that one", back = "nothing" },
]

[facts]
"takes any screen it's given" = ["hypr/config/monitors.lua", "preferred"]

[commands]
"bro open hardware" = "hardware"
+++
# The other screen stays black

## What they're after

A bigger picture, usually with someone waiting. Ask: **Is the other screen on, and does it say anything?** "No signal" means it's awake and looking in the wrong place. Plain black means it may not be on at all.

## Look first

Can BrOS see the screen at all? That settles half of this. `bro open hardware` lists the connected displays. Or slide the pointer off the edge of the laptop's screen. If it disappears, the other screen is there and simply empty.

## Think

BrOS takes any screen it's given, picks its best size and puts it beside the others. There's no button to press first. So when nothing happens, the trouble is nearly always between the two machines:

1. **The wrong input.** A television with three sockets is watching one of them.
2. **The cable.** Half in, or it's a charging cable. Many USB-C cables carry power and no picture, and they look the same.
3. **The adapter.** Cheap ones fail quietly and often.

An empty second screen looks broken too. It shows wallpaper and no windows, because BrOS extends the desktop. It can't show the same picture on both yet, and people who expect that think it failed.

The tempting answer is to restart. Reseat the cable first. It's the same cure without losing anything.

## Do

1. **See if it's there.** `bro open hardware` lists the displays. `screen.list` would say it in a sentence. If it's missing, carry on down.
2. **Input.** With the screen's own remote or buttons, choose the socket the cable is in.
3. **Cable.** Unplug both ends, wait five seconds and push them home. Try another cable or another socket if there is one.
4. **Order.** Turn the screen on first, then plug in the laptop.
5. **Fill it.** When it's on and empty, focus a window and press Super+Shift+Right to carry it over. Super+Shift+Left brings it back.
6. **Same picture on both?** `screen.mirror` would do that. For now, put the window on the big screen and watch that one yourself.

## Say

**Spoken:** Does the other screen say "no signal", or is it just black?

**Written:** "No signal" means the TV is awake but watching a different socket. Use its remote to change the input until your desktop appears. When it does, it'll look empty, because it's extra room rather than a copy. Press Super+Shift+Right to carry your window across.
