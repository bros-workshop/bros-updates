+++
id = "last-nights-colors"
kind = "troubleshooting"
topic = "colors"
checked = "2026.12.1+fb110388"
say = [
  "the picture I edited last night looks blue",
  "my edits look totally different in the morning",
  "colors look wrong when I send it to people",
  "it looked perfect at 1 a.m. and now it's icy",
  "why does my thumbnail look cold on my phone",
  "everything I make at night comes out wrong",
  "the colors don't match between my laptop and my phone",
]
near = { "my whole screen is orange" = "easier-at-night", "the game is too dark at night" = "game-too-dark", "the printed colors are off" = "printing", "use true colors" = "none" }
abilities = ["screen.status", "screen.time", "screen.restore"]
do = [
  { card = "next time", when = "they edit in the evening", use = "screen.time", back = "screen.restore" },
  { card = "this one", use = "by hand: warm the picture back up in daylight, or start from the original", back = "by hand: undo it in the editor" },
]

[facts]
"a screenshot can't show it" = ["docs/CUSTOMIZE-GAPS.md", "Output color temperature is applied by the display and cannot be captured in a screenshot."]
+++
# Last night's picture looks wrong this morning

## What they're after

To know if they've lost their eye or their screen has. It's the screen. Ask: **What time were you working on it?**

## Look first

1. `screen.status`. Is Afterglow on, and what hours does it keep? If they worked inside those hours, that's it.
2. Which way it's off. Too *blue* this morning means they edited under a warm light. Too orange is some other story.

## Think

Every evening Afterglow makes the screen warmer. Eyes adjust within minutes, so nobody sees it happen. Then they open a picture, think it looks a bit yellow, and cool it down until it's right. It *was* right, on that screen, at that hour. They've now baked the opposite of a sunset into the file.

In the morning the screen is neutral again, and the picture is ice.

So: *I edited it late* and *it's blue today* are one event with a night's sleep in the middle.

Here's the cruel part. If they try to prove it by taking a screenshot, a screenshot can't show it. The warmth is added on the way to the glass, after the picture is made. Their friends never see it, their phone never sees it, and nothing in the file says what happened.

The tempting answer is that the phone is wrong, or that the app exports badly. People go hunting through color profiles for this. The other one is to turn Afterglow off forever, which fixes the pictures and gives them back the bright screen at one in the morning.

## Do

1. **Tonight, before they start.** `screen.time` can hold true colors for as long as they'll be editing. `screen.restore` brings the warmth back early, and otherwise it returns by itself.
2. **Last night's picture.** If the editor kept the steps, undo the color change. If it only kept the result, warm it up a little in daylight. The same amount will suit everything from that session.
3. **Everything before that.** Anything else they finished late has the same problem. It's kinder to mention it now.

## Say

**Spoken:** You edited it under Afterglow, so you cooled it down to match. I'll hold true colors next time.

**Written:** Your screen was warm last night, so you made the picture cooler until it looked right. This morning the screen is neutral and the picture's still cool. Undo that one color change and you'll like it again. Tell me when you sit down to edit, and I'll hold true colors until you're done.
