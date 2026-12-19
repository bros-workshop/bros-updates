+++
id = "game-lag-spikes"
kind = "troubleshooting"
topic = "ping"
checked = "2026.12.1+fb110388"
say = [
  "I keep rubber banding",
  "my ping spikes every couple minutes",
  "full bars and I'm still lagging out",
  "I teleport around in every match",
  "my speed test is fine but the game lags",
  "voice chat cuts out when I play",
  "everyone says I'm the one lagging",
]
near = { "the frames are dropping" = "game-choppy", "I can't get online at all" = "wifi-no-pages", "download speeds are slow" = "none", "my headset sounds awful in voice chat" = "headset-went-muddy" }
abilities = ["controller.status"]
missing = ["network.status"]
do = [
  { card = "clear the air", when = "Wi-Fi is on 2.4 GHz and a controller or headset is on Bluetooth", use = "by hand: plug the controller in with its cable", back = "by hand: unplug it" },
  { card = "clear the air", when = "a 5 or 6 GHz radio is listed", use = "bro find me better wifi", back = "itself" },
  { card = "sit still", when = "it keeps changing radios", use = "bro stop hopping", back = "bro start hopping" },
  { card = "for good", when = "there's a router within reach", use = "by hand: use a network cable", back = "by hand: unplug it" },
]

[facts]
"prints the signal and the band" = ["roam/roam.py", "% at {band(radio.get_frequency())} GHz"]
"holds a steady link during a game" = ["roam/README.md", "At 128 KiB/s combined or in locked-in, it holds a link at 30% or better."]

[commands]
"bro check my wifi bars" = "roam status"
"bro why is my wifi slow" = "roam why"
"bro find me better wifi" = "roam now"
"bro stop hopping" = "roam off"
"bro start hopping" = "roam on"
+++
# Lag spikes with full bars

## What they're after

To stop dying to people they shot first. Ask: **Is anything wireless in your hands or on your head?** It sounds like a joke. It's the best question on this page.

## Look first

1. `bro check my wifi bars`. It prints the signal and the band in GHz, and any other radio on the same network. The band matters more than the bars. `network.status` would add how far the connection really gets.
2. `controller.status`. It says whether the controller is on USB or Bluetooth.
3. `bro why is my wifi slow`. Roam explains its last few decisions. "Handoff request accepted" means the laptop moved to another radio, and each move can be felt in a match.

## Think

Bars measure how loud the router is. Games need steady, and those are different things. A loud connection that stumbles for a fifth of a second looks perfect in a speed test and gets you killed.

Now the link nobody makes. Bluetooth and 2.4 GHz Wi-Fi share the same stretch of air. With the Wi-Fi on 2.4 and a controller and a headset both on Bluetooth, the laptop is shouting over itself, and it gets worse exactly when they're playing.

The other cause is moving between radios. BrOS looks for a stronger one, and holds a steady link during a game, but only when it knows there's a game running.

The tempting answer is to buy faster internet. A match uses less than a song does. Speed was never the trouble.

Somebody else in the house starting a big download looks the same from here. If the spikes keep dinner hours, ask.

## Do

1. **On 2.4 GHz with Bluetooth in use.** Plug the controller in with its cable and play one match. It's a free test.
2. **A 5 or 6 GHz radio is listed.** `bro find me better wifi` checks for a stronger one. Moving the laptop into the router's room does more.
3. **It keeps changing radios.** `bro stop hopping` for the night, and `bro start hopping` after.
4. **The real fix** is a network cable. It's ugly and it wins.

## Say

**Spoken:** Your Wi-Fi and your controller are fighting over the same air. Plug the controller in and play one match.

**Written:** Your signal is strong, but it's on 2.4 GHz, and so is Bluetooth. Your controller and your headset are talking over your match. Plug the controller in with its cable and try one game. If the spikes stop, we've found it, and the next step is getting the laptop onto 5 GHz.
