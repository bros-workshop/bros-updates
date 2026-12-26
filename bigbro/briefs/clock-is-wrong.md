+++
id = "clock-is-wrong"
kind = "troubleshooting"
topic = "clock"
checked = "2026.12.5+d9dd76e7"
say = [
  "every website says my connection isn't private",
  "certificate errors on every single page",
  "Steam and Discord both won't let me log in tonight",
  "my two-factor codes never work on this PC",
  "it says the site's certificate is not valid yet",
  "the year on my bar is way off",
  "nothing secure loads but my phone is fine on the same Wi-Fi",
  "my clock is wrong again",
  "my computer thinks it's the wrong year",
]
near = { "the internet isn't working" = "wifi-no-pages", "a pop-up says I have a virus" = "scam-or-hacked", "what time is it" = "none", "show seconds on the bar clock" = "none", "I forgot my Steam password" = "none" }
do = [
  { card = "set the clock", when = "it's set by hand and it's off", use = "bro set the clock from the internet", back = "bro set the clock by hand" },
  { card = "set the clock", when = "they'd rather ask nobody", use = "bro set the time to 9:41 PM", back = "by hand: set it again" },
  { card = "set the clock", when = "the minutes are right and the hours aren't", use = "bro set the time zone to Chicago", back = "by hand: pick the old city again" },
]

[facts]
"asks no time server" = ["docs/PRIVACY.md", "BrOS asks no time server until you turn it on"]
"one time server, Cloudflare's" = ["docs/PRIVACY.md", "asks time.cloudflare.com for the time when this PC goes online"]
"sees their public address and when they were online" = ["docs/PRIVACY.md", "Cloudflare sees your public IP address and when you were online."]

[commands]
"bro who sets the clock" = "clock status"
"bro set the clock from the internet" = "clock set internet on"
"bro set the clock by hand" = "clock set internet off"
"bro set the time to 9:41 PM" = "clock set time 9:41 PM"
"bro set the time zone to Chicago" = "clock set zone Chicago"
+++
# Every site says it isn't safe

## What they're after

Their accounts back, and to stop feeling hunted. A wall of red warnings reads like an attack. Ask one thing: **What time does your phone say?**

## Look first

1. `bro who sets the clock`. It prints the time this computer believes, its time zone, and whether the clock is set by hand or from the internet.
2. Hold that against the phone. Is it off by minutes, by whole hours or by years? Each points somewhere different.
3. Did everything secure fail together: every site, Steam, Discord? One site alone is that site.

## Think

Every secure page shows a certificate with a first day and a last day, and the browser checks them against this computer's clock. A wrong clock makes all of them look expired or not valid yet, at once. Sign-in codes from a phone are stricter still. Each is good for about half a minute, so a clock two minutes slow turns every one of them down.

So the link is: *everything secure broke together* and *the clock is off*. The trouble shows in the browser, in Steam and in Discord, and none of them started it.

Why would the clock be off? BrOS asks no time server until somebody turns that on. So a clock set by hand keeps whatever was typed and wanders a little every week. A desktop that sat unplugged with a tired coin battery on its motherboard can wake up years ago.

The tempting answer is to click through the warning. It opens one page and teaches a habit that costs them on the day a warning is real. The others cost an evening: reinstalling the browser, resetting the router, changing every password because somebody must be in.

If the clock matches the phone, it isn't this. One site with a warning is that site's trouble. Every site with a warning on hotel or café Wi-Fi is a sign-in page, and `brief wifi-no-pages` has that.

## Do

1. **Set by hand, and off by minutes or years.** `bro set the clock from the internet`. It asks for their password. From then on the clock is set from one time server, Cloudflare's, whenever this PC is online. That server sees their public address and when they were online, and they should hear that once. `bro set the clock by hand` stops it.
2. **They'd rather ask nobody.** `bro set the time to 9:41 PM`, read off the phone. It stays where they put it.
3. **Minutes right, hours wrong.** That's the time zone. `bro set the time zone to Chicago`, with a city that keeps their time.
4. **Prove it.** Reload one page that failed, then sign in again. Codes work on the next one the phone shows.
5. **Wrong again after the PC was unplugged?** The coin battery on the motherboard is finished. A new one costs less than a coffee.

## Say

**Spoken:** Your clock says 2019. Every secure site checks the date, so they all turned you away. Want me to set it?

**Written:** This computer thinks it's March 2019. Every secure site checks its certificate against your clock, so they all look like they're from the future, and your sign-in codes run out before they arrive. BrOS doesn't ask the internet for the time unless you say so. I can have one time server set it from now on, or you can set it by hand from your phone.
