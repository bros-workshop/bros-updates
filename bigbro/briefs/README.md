# Briefs

## What makes a brief worth having

Somebody says something loose, and Big Bro answers like a friend who already had a look. The test is whether they say "wait, how did you know that?"

The standard: "Surprising the user with capabilities." So before writing one, answer five questions.

1. **What does he look at, and does the answer change?** Name the reading, and name two results that lead to different advice. If the advice is the same whatever he finds, it's a help page.
2. **Which two facts does he connect?** Each one should be ordinary by itself. "It's after eleven" and "this game is dark" are ordinary. Together they mean the evening tint is dimming the game, and its brightness slider is innocent.
3. **What's the tempting wrong answer, and what does it cost?** The good ones cost an evening: reinstalling the game, returning the headset, rolling back an update that was fine. If the obvious answer is right, nobody needed the brief.
4. **What will they find out this computer can do?** The best ending is a sentence they'll use again, or a thing BrOS was quietly doing for them all along.
5. **Would one of us say it?** Write for people who play games, mod things, care how the desktop looks and sounds, and stay up late. If it only sounds right in an office, start again.

It needs a yes to the first three, and to the fourth or the fifth.

**One exception.** When looking is the mistake, the brief can skip the looking. A spilled drink, a stolen password and a deleted file all get worse while somebody reads a graph. Those earn their place by stopping something expensive.

**What isn't a brief**

- **One switch.** "Turn on Do not disturb" is an ability. So is "which controller is player one?" now that he can read it.
- **A bundle.** Four switches anybody could flip are still four switches, even with a nice name on top. Getting ready for a talk was one of these. Quiet and true colors for one evening are what `scene.hold` is for.
- **A lesson.** How something works goes in the help, unless knowing it changes what to do tonight.
- **A guess.** If nothing in BrOS can tell two causes apart, write down the missing ability. Don't write a brief that picks one and sounds sure.

**A quick check:** cross out the line where he looks. If the rest still reads fine, it wasn't a brief.

## How they work

A brief is the thinking done ahead of time for one kind of request. Somebody says something loose, the finder picks the brief, and Big Bro starts from its reasoning. The window checks plain commands first, then asks the finder about unresolved requests.

A brief never grants permission. It can suggest an ability or a command. The backend still checks every value, shows the card and waits for a yes.

## The file

One Markdown file per brief, named for its ID. The header is TOML between two `+++` lines.

| Field | Holds |
| --- | --- |
| `id`, `kind` | The file's name. `goal`, `troubleshooting`, `knowledge` or `judgment`. |
| `topic` | One plain word no other brief uses. The model answers with it. |
| `checked` | The BrOS version and commit its claims were read against. |
| `say` | At least six ways people say it. The finder reads the first eight. |
| `near` | Things that sound like this and belong to another brief, or to `none`. The model gets these as worked examples, so add one when it picks the wrong brief. |
| `abilities`, `settings`, `shortcuts` | What it uses that exists today. |
| `missing` | Abilities nobody has built. [missing.toml](missing.toml) describes each one once and says how much of it BrOS does today. This is the list of what to build next. |
| `do` | The steps, described below. |
| `[labels]` | Words on the screen that somebody is told to click, and the file that puts them there. |
| `[facts]` | Words in the text, and where they came from: `[file, exact text]`, or `[file, key, value]` for a TOML or JSON file. |
| `[commands]` | The sentence a person types, and the command it has to mean. |

Then a title and five sections, 300 to 600 words together: **What they're after**, with the one question worth asking. **Look first**, cheapest check on top. **Think**, with the tempting wrong answer. **Do**, gentlest first, with the way back. **Say**, one spoken line and a written one.

In the text, put backticks around each `bro` sentence, ability, setting and missing ability. Write another brief as `brief slow`. The check compares the text with the header in both directions.

Figures in the **Say** examples are examples. Big Bro fills in what he read.

## The steps

```toml
do = [
  { card = "tonight", use = "awake.hold", back = "awake.resume" },
]
```

| Part | Holds |
| --- | --- |
| `card` | Steps with the same card are offered together. |
| `when` | Only in this case. Leave it out if the step always applies. |
| `use` | An ability, a missing ability, a `bro` sentence, a shortcut, `click LABEL` or `by hand: what to do`. |
| `until` | What to do while a missing ability is missing. |
| `back` | What puts it back: anything `use` can hold, or `itself` (it ends on its own), `nothing` (it changed nothing) or `never`. |

Whatever changes something has to be a step and has to say how it's put back. The check refuses one that doesn't.

## The finder

`briefs.Finder(briefs.load(), "http://127.0.0.1:PORT").find(text)` returns the brief, or an empty list. This form uses a server started separately for tests. The window starts its own [reader](../thinking.py) on demand. Without a server, or when it doesn't answer, it matches words. `finder.by` says which one answered.

Start the server with room for the list and a folder to keep it in: `--jinja -np 1 -c 12288 --slot-save-path FOLDER`. Call `finder.warm()` off the drawing thread when the server comes up. With fifty briefs the list is about 7,000 of those 12,288 tokens. The first read takes a minute or more, up to three on a busy computer. The list is then saved, one file per model, and the next start takes a few seconds. A changed list is read again and replaces the file. If `finder.warm()` returns `"damaged"`, the saved list was no good: restart the server and call it again. Words answer until then.

Try a plain command first, such as "install Spotify" or "play snake", and come here with what's left. The finder sometimes hands a command to the nearest brief.

## The checks

```sh
tools/testguard run python3 -IB bigbro/test/t_briefs.py
tools/testguard run python3 -IB bigbro/test/t_briefs.py score tune
```

The first fails when a brief names something BrOS doesn't have, when a fact is no longer in its file, or when a missing ability gets built and its briefs haven't heard. The second scores the finder by words on [requests](../test/brief-requests.tsv). Add `http://127.0.0.1:PORT` before the set to score a model, or give a file of `brief<TAB>request` lines in place of the set. The guard hides the graphics card, so a model scored inside it runs slowly.

Tune on `tune`. Score `held` once when a batch is finished, and don't change a brief because of it. `spent` was a held-out set once and has been read since, so it proves less than it did. The author of the briefs wrote all three. Requests from somebody who hasn't read the briefs prove more.

The checks can't read the claims in ordinary prose, such as how long the screen waits on battery. Read those against the code and move `checked` forward when you have.
