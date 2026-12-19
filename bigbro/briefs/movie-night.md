+++
id = "movie-night"
kind = "goal"
topic = "movie"
checked = "2026.12.1+addc862a"
say = [
  "we're watching a movie tonight",
  "put the movie on the TV",
  "make it good for watching a film",
  "movie night",
  "why is everyone orange in this movie",
  "set it up like a cinema",
  "I want to watch something on the big screen",
]
near = { "play a video" = "none", "recommend a movie" = "none", "the movie has no sound" = "no-sound", "the TV isn't showing anything" = "screen-not-found", "the game is too dark to see" = "game-too-dark", "I want to make a movie" = "none" }
abilities = ["screen.status", "playback.list", "routine.start", "routine.restore", "screen.backlight", "screen.backlight.restore", "screen.time", "screen.restore", "notices.quiet", "notices.resume", "awake.hold", "awake.resume", "sound.set", "sound.restore", "playback.move", "playback.restore", "media.pause", "media.resume"]
shortcuts = ["Super+Shift+Right", "Super+F", "Super+Shift+Left"]
do = [
  { card = "Movie Night", use = "routine.start", back = "routine.restore" },
  { card = "Movie Night", use = "awake.hold", back = "awake.resume" },
  { card = "Movie Night", when = "the panel is bright", use = "screen.backlight", back = "screen.backlight.restore" },
  { card = "Movie Night", when = "Afterglow is on or due during the film", use = "screen.time", back = "screen.restore" },
  { card = "Movie Night", use = "notices.quiet", back = "notices.resume" },
  { card = "Movie Night", when = "the film is loud", use = "sound.set", back = "sound.restore" },
  { card = "Movie Night", when = "they picked another output", use = "playback.move", back = "playback.restore" },
  { card = "the music", when = "they choose to pause it", use = "media.pause", back = "media.resume" },
  { card = "the TV", when = "there's a TV", use = "Super+Shift+Right", back = "Super+Shift+Left" },
  { card = "the TV", use = "Super+F", back = "Super+F" },
]

[commands]
"bro how much battery is left" = "battery"
+++
# Movie night

## What they're after

To press play once and leave the computer alone, even during a long pause for popcorn. One question at most. If the player tells us how much is left, use that time with a few minutes to spare. Ask where the sound belongs if there are two good places for it. Otherwise, ask for the running time only if we still need it.

## Look first

1. `screen.status` tells us whether Afterglow is on now or due before the credits.
2. Compare `bro how much battery is left` with the running time at the present pace. A shortfall is a reason to fetch the charger now.
3. Use `playback.list` to find the film and its output. A browser might be playing music. If the film is unclear, use the one question to identify it.

## Think

Afterglow warms the screen in the evening. A film that starts at eight in true colors can end with the whole cast sunburned. It happens slowly enough that people blame the film or the TV.

When the picture moves to a TV the sound often stays behind. Check during the studio logos, while nobody minds. Leave calls, alerts, muted apps and the microphone alone. Offer to pause the music if it is still playing. Let the person decide.

## Do

1. **Movie Night.** `routine.start` gives the following changes one end time and checks them separately. `routine.restore` returns just the ones still in effect. Name a failed step and keep the successes.
2. **Screen.** `awake.hold` covers pauses. `awake.resume` ends the hold. Dim a bright panel with `screen.backlight` and restore its exact step with `screen.backlight.restore`. Hold true colors with `screen.time` and return to the schedule with `screen.restore`.
3. **Quiet.** `notices.quiet` lets priority alerts through. `notices.resume` ends it early.
4. **Sound.** Lower only the film with `sound.set` and return it with `sound.restore`. Route it with `playback.move` and return it with `playback.restore`. Offer `media.pause` for background music. Only use `media.resume` on request, for the same paused track.
5. **On the TV.** Super+Shift+Right carries the window over and Super+F fills the screen. Super+F again and Super+Shift+Left undo both.

## Say

**Spoken:** I'll keep the screen on in true colors. I'll quiet notices and check the sound.

**Written:** The battery has an hour and fifty minutes left. The movie runs for two and a half hours, so plug in now. I’ll keep the colors true through the credits.
