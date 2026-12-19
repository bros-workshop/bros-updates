+++
id = "typing-wrong"
kind = "troubleshooting"
topic = "keyboard"
checked = "2026.12.1+b67e9890"
say = [
  "my keyboard is typing the wrong letters",
  "everything I type is in capitals",
  "some keys stopped working",
  "it won't accept my password",
  "the keys are typing numbers instead of letters",
  "my keyboard isn't working",
  "how do I type an accent",
]
near = { "I spilled soda in the keys" = "spilled-on-it", "my wireless keyboard won't pair" = "headphones-wont-connect", "what's the shortcut for this" = "none", "typing is laggy" = "slow" }
shortcuts = ["Alt+N", "Super+V"]
missing = ["keyboard.layout"]
do = [
  { card = "the quick ones", when = "everything is capitals", use = "by hand: press Caps Lock once", back = "by hand: press it again" },
  { card = "the quick ones", when = "Caps Lock does something unexpected", use = "bro change what caps lock does", back = "by hand: choose the old one on the same page" },
  { card = "the layout", when = "the wrong letters come out", use = "keyboard.layout", until = "by hand: find the letters by trying, then have the layout changed", back = "by hand: change it back" },
]

[facts]
"a page called **Caps Lock**" = ["studio/ui/toggles/Caps.qml", "text:\"Caps Lock\""]

[commands]
"bro change what caps lock does" = "toggles caps"
+++
# The keyboard types the wrong thing

## What they're after

Their own words on the screen. If it's a password, they're locked out of something and getting crosser with each try. Ask: **What do you press, and what comes out?** One example usually names the cause.

## Look first

Have them type into something they can see, such as the Pad with Alt+N. A password box hides the evidence.

- **All capitals:** Caps Lock.
- **Numbers in the middle of words:** Num Lock, on a laptop that shares those keys.
- **Z and Y swapped, or punctuation in the wrong places:** the keys are using another language's layout.
- **Some keys dead:** dirt, a spill or a worn keyboard.
- **Nothing at all:** the cable, the battery or the pairing.

## Think

Swapped letters mean the layout, not a broken keyboard. The hardware sends a position, and the layout decides which letter that is. So it can be wrong everywhere at once and still be perfectly healthy.

The tempting answer for a refused password is to reset it. Type it in the Pad first. Half the time it comes out in capitals, and then it was never the password.

BrOS has nothing yet that shows the current layout or switches it. Say so. Sending them hunting through Studio for a page that isn't there is worse than the problem.

## Do

1. **Press Caps Lock once** and try again. If the key does something stranger, `bro change what caps lock does` opens a page called **Caps Lock**, where they can choose.
2. **Press Num Lock once** if numbers appear. On small laptops it's often Fn and another key.
3. **Wrong layout.** `keyboard.layout` would fix this from a card. Until it exists, whoever set up the computer can change it. For today, find the few odd letters by trying, or copy them from somewhere else.
4. **Dead keys.** Turn the computer off, tip the keyboard over and tap it gently. A USB keyboard works the moment it's plugged in and buys time.

For an accent, the simplest way today is to copy the letter from a web page. With Super+V it stays in the clipboard history, ready for next time.

## Say

**Spoken:** Type your name in the Pad. What comes out?

**Written:** Your Z and Y have traded places, which means the computer thinks this is a keyboard from another country. Nothing's broken. I can't switch the layout yet, so whoever set this up will need to. Until then, press Y when you want Z. Annoying, but it works.
