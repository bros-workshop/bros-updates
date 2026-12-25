# Wake phrase limits

Big Bro's wake phrase is spotted by the local open-vocabulary keyword model (k2-fsa's English GigaSpeech Zipformer, 3.3M). Any phrase can be turned into its tokens, but not every phrase is spotted well. `wake_phrase.py` refuses the ones that are spotted badly and explains why. These limits come from one measurement, made on December 19, 2026.

## How it was measured

No microphone was used. Big Bro's own offline voice kit (Pocket TTS) spoke everything, in two voices, his own and Michael, at three sampling temperatures.

- **Everyday speech:** 536 sentences that are not wake phrases. They are Big Bro journey requests, Big Bro's waiting lines, Bruddy's walkthrough, and 60 lines of small talk written to carry greetings and near misses ("hey brother", "hey, broke my phone", "thanks bro", "my computer froze"). That is 18 minutes of speech.
- **Wake phrases:** each candidate alone and leading a request ("Hey Computer, what's filling my disk?"), 16 renditions per phrase. Renditions where a speech recognizer could not hear the phrase were dropped, since they measure the voice, not the spotter.
- Every clip was played at 0.9×, 1.0× and 1.12× speed and once more with background noise at 15 dB SNR, for 64 trials per phrase and 71 minutes of everyday speech.
- The spotter ran exactly as shipped (one thread, keyword score 0.5, threshold 0.2). A false wake is a fire on a sentence that does not contain the phrase.

## Results

| Phrase | Words | Tokens | Hit rate | False wakes per hour |
|---|---|---|---|---|
| Okay | 1 | 1 | 73% | 0 |
| Hey | 1 | 2 | 83% | 0 |
| Bro | 1 | 2 | 86% | 18 |
| Jarvis | 1 | 4 | 86% | 0 |
| Computer | 1 | 3 | 100% | 0 |
| Hey Bro (default) | 2 | 4 | 95% | 10 |
| Big Bro | 2 | 4 | 80% | 1.7 |
| Hey Max | 2 | 4 | 95% | 0 |
| Hey Computer | 2 | 5 | 98% | 0 |
| Okay Computer | 2 | 4 | 100% | 0 |
| Thank you | 2 | 2 | 97% | 0.8 |
| Hey you | 2 | 3 | 93% | 0.8 |
| Hey Jarvis | 2 | 6 | 89% | 0 |
| Wake up Big Bro | 4 | 7 | 86% | 0 |
| Hey there Big Bro | 4 | 7 | 84% | 0 |
| Hey Big Bro are you there | 6 | 9 | 75% | 0 |
| Excuse me Big Bro I have a question | 8 | 13 | 82% | 0 |
| Good morning Big Bro how are you doing today | 9 | 16 | 75% | 0 |

The false wakes for "Hey Bro" and "Bro" came from the planted near misses: "hey brother", "hey, broke", "hey Brody", "hey bruh", and "BrOS" inside requests. Real rooms have fewer of those, so the hourly figures overstate everyday rates. They are useful for comparing phrases.

## The limits

- **At least two syllables.** One short word sits close to many others. "Bro" woke on "BrOS", "brother" and "broke" 18 times an hour, almost twice the default's rate, and single-token words were missed more often ("Okay" 73%, "Hey" 83%). Two-syllable single words like "Jarvis" or "Computer" are allowed.
- **Not only everyday words.** A phrase made only of words people say all the time ("Thank you", "Hey you", "Excuse me", "Hello there") is heard wherever someone says it: the spotter caught those 93 to 97% of the time, so every "thank you" in the room would wake Big Bro. They also caught near misses ("hey, are you coming", "same keys"). Adding one uncommon word fixes this, so the refusal suggests "Hey Max".
- **At most five words, eight syllables and 40 characters.** Hit rates fall as phrases grow: about 95% for two words, about 85% for four, and 75 to 82% for six to nine. Longer phrases also give the person more to stumble over.
- **English letters, no digits.** The model only has English word pieces. Digits are spoken many ways, so the refusal asks for words ("Hey Agent Nine"). Accents are folded ("Héy" becomes "Hey"). Hyphens and dashes become spaces.

## Score and threshold

Scaling the keyword score and threshold with phrase length was tried on six phrases, with the plain and noisy copies of each clip (32 trials per phrase, 36 minutes of everyday speech).

| Phrase | Tokens | 0.5 / 0.2 (shipped) | 0.5 / 0.3 | 1.0 / 0.2 | 1.0 / 0.12 | 1.5 / 0.12 |
|---|---|---|---|---|---|---|
| Bro | 2 | 26 hits, 17/h false | 26, 17/h | 23, 31/h | 26, 33/h | 19, 33/h |
| Hey Bro | 4 | 30, 12/h | 30, 12/h | 30, 13/h | 30, 13/h | 30, 13/h |
| Hey Computer | 5 | 30 of 30, 0 | 30, 0 | 30, 0 | 30, 0 | 30, 0 |
| Wake up Big Bro | 7 | 29, 0 | 29, 0 | 29, 0 | 29, 0 | 29, 0 |
| Hey Big Bro are you there | 9 | 23, 0 | 23, 0 | 23, 0 | 23, 0 | 24, 0 |
| Good morning Big Bro how are you doing today | 16 | 26, 0 | 26, 0 | 25, 0 | 25, 0 | 26, 0 |

A stricter threshold changed nothing, and a bigger boost only added false wakes to short phrases. Long phrases were not rescued by any setting: their misses come from the phrase itself, not the tuning. So every phrase keeps the shipped 0.5 and 0.2, and the length cap does the work.

## Gaps

Two synthetic voices are not a room of people. Accents, children, distance and real background talk were not measured. Hit rates for phrases the spotter hears less well (Yo Big Bro scored 50%) show that some allowed phrases will work worse than the default; the toggle's Super+B fallback stays.
