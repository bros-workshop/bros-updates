+++
id = "wifi-no-pages"
kind = "troubleshooting"
topic = "internet"
checked = "2026.12.1+b67e9890"
say = [
  "I'm on the Wi-Fi but nothing loads",
  "the internet isn't working",
  "websites won't open",
  "it says connected but there's no internet",
  "I can't get online at the hotel",
  "the login page for this network won't show up",
  "the Wi-Fi is broken",
  "the browser just spins and nothing opens",
]
near = { "what's my Wi-Fi password" = "none", "turn off the Wi-Fi" = "none", "is my Wi-Fi safe" = "none", "log in to my email" = "none", "open my pictures" = "none", "an app takes forever to load" = "slow" }
shortcuts = ["Super+X"]
missing = ["network.status"]
do = [
  { card = "sign in", use = "bro sign in to this network", back = "nothing" },
  { card = "this computer", use = "bro check my wifi bars", back = "nothing" },
  { card = "this computer", use = "click Wi-Fi", back = "click Wi-Fi" },
  { card = "the network", when = "the phone fails too", use = "by hand: restart the router, or ask the front desk", back = "nothing" },
  { card = "the network", when = "only this computer fails", use = "by hand: try a phone's hotspot", back = "by hand: go back to the usual Wi-Fi" },
]

[labels]
"Check for sign-in" = "topshelf/plugin/panel_wifi.luau"
"Wi-Fi" = "topshelf/plugin/panel_shelf.luau"

[facts]
"makes one plain web request, to Arch Linux's server" = ["core/libexec/bro-signin", "http://ping.archlinux.org/nm-check.txt"]

[commands]
"bro sign in to this network" = "signin"
"bro check my wifi bars" = "roam status"
+++
# Connected, but nothing loads

## What they're after

To get online, often in a lobby with a suitcase. Ask: **Does anything else work here, like your phone on the same Wi-Fi?** That one answer splits the problem in half.

## Look first

1. **Where are they?** A hotel, an airport, a train or a café almost always wants a sign-in. Go straight to the first step below.
2. **Is it one site or all of them?** One site down is that site's bad day.
3. **Are they on the network they think?** Click the network icon in the bar to see its name and its bars. The neighbor's network with a similar name fools people more than you'd expect.

Big Bro's own network reading counts traffic at this computer. It can't tell whether the internet is there, so don't use it as proof either way. `network.status` would be that proof.

## Think

"Connected" means the computer can talk to the Wi-Fi box. It says nothing about whether the box can talk to the world. That's two connections, and the Wi-Fi symbol only knows about the first.

So the tempting answer, forgetting the network and typing the password again, fixes the connection that was already working. It also leaves them hunting for the password.

If the phone fails too, the trouble is past this computer, and nothing on it will help. If the phone works and the computer doesn't, it's here.

The phone has to be on the same Wi-Fi for this to mean anything. Phones quietly switch to mobile data and make everyone look bad.

## Do

1. **Try the sign-in page.** Choose **Check for sign-in** in that same panel, or use `bro sign in to this network`. It makes one plain web request, to Arch Linux's server, and sees whether this network answers in its place. If it does, the sign-in page opens in the browser. Mention the request before they run it.
2. **Read the result.** Already online means the trouble is the site or the browser. Couldn't reach anything means keep going.
3. **Check the signal.** `bro check my wifi bars` shows how strong it is. Two bars at the end of the hall won't carry a web page.
4. **Turn Wi-Fi off and on.** Open the shelf with Super+X and click the **Wi-Fi** tile twice. It takes ten seconds and loses nothing but a download.
5. **Phone fails too:** restart the router at home, or ask the front desk. Give the router two full minutes.
6. **Only this computer fails:** try a phone's hotspot. If that works, the computer is fine and this network is refusing it.

None of this changes a saved setting, so there's nothing to put back.

## Say

**Spoken:** Connected only means it reached the router. Does your phone work on the same Wi-Fi?

**Written:** Networks in hotels and cafés usually want a sign-in, and the page doesn't always show up by itself. I can show you how to call it up. If your phone can't get online here either, the trouble is the network, and you can stop being polite to your laptop.
