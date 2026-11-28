"""Factory scores. Beats are in seconds, with absolute onsets and written tails.

Each line is a complete cue: length | onset/lifetime/notes | design intent.
A plus joins simultaneous notes, a greater-than sign marks a slide, and an
optional fourth field sets velocity. Named percussion hits have no MIDI pitch.
"""

SCORES = {
    "glass": """
lock .32 | 0/.32/A5+E6 | Close two glass panels together
unlock .52 | 0/.30/D5 .12/.40/A5+D6 | Lift the latch into an open fifth
login 1.22 | 0/.44/D4+A4 .23/.50/E5 .43/.55/F#5 .61/.61/A4+D5+A5 | Settle a hanging fourth into daylight
welcome 4.32 | 0/2.1/D4+A4 .47/1.2/E5 .89/1.5/B5 .95/.92/A5 1.48/1.05/F#5 2.22/2.10/G4+D5 2.58/1.74/A5+D6 2.96/1.36/F#5 | Let a high pair answer a floating chord
logout .91 | 0/.51/A5+E6 .33/.58/D5+A5 | Draw the two panels down together
power-menu .33 | 0/.33/E4+B5 | Reveal a low facet and its reflection
shutdown .92 | 0/.52/B5+F#6 .23/.47/F#5 .43/.49/B4 | Dim three facets into the root
reboot .85 | 0/.33/E5 .24/.30/C#5 .45/.40/A4+A5 | Dip and return as an octave
sleep .64 | 0/.43/F#5+C#6 .27/.37/E5 | Let the high edge sink away
deck .53 | 0/.27/G5+D6 .16/.37/A5+E6 | Replace one open fifth with another
kickflip .40 | 0/.24/C#6 .10/.30/E6>A5 | Arc around the pivot
window-open .105 | 0/.105/B5>F#6 | Flick a high facet open
window-close .128 | 0/.128/E5>A4 | Fold a lower facet away
notification .38 | 0/.21/A5 .13/.25/B5+F#6 | Catch the ear with a high answer
volume-tick .067 | 0/.067/D6 | Mark a level step with one pinprick
screenshot .30 | 0/.09/click .045/.255/G6 | Open a shutter and leave a glint
charger-in .42 | 0/.16/E4 .09/.33/B4+F#5 | Let the grounded tone light a fifth
charger-out .31 | 0/.31/F#5>D5+A4 | Release the bright upper edge
low-battery .58 | 0/.22/F#4+G4 .30/.28/F#4 | Rub briefly before the reminder fades
send-level .37 | 0/.37/D4+A4+E5 | Set a new level with a three-note stack
usb-in .27 | 0/.14/F#5 .067/.203/D6 | Snap the plug into a bright slot
usb-out .35 | 0/.18/D6 .19/.16/F#5 | Pull the plug back out in two beats
denied .27 | 0/.22/C#5+D5 .19/.08/click | Meet the latch with a small dissonance
workspace .119 | 0/.055/F#5 .041/.078/C#6 | Light the next tile with two quiet facets
update-available .68 | 0/.31/E5 .17/.36/G5 .36/.32/D6+E6 | Signal a new item with an open-ended ascent
""",
    "crt": """
lock .26 | 0/.10/relay .018/.24/F#3>C2 | Collapse the raster to a dot
unlock .56 | 0/.22/E2>B2 .20/.36/degauss | Charge the tube then open the raster
login 1.10 | 0/.52/relay .10/.67/A2>E3 .54/.56/B3+E4 | Bring the coils and line oscillator online
welcome 4.40 | 0/.5/relay .21/1.8/E2>B2 .93/1.41/degauss 1.53/2.11/A3+E4 2.40/1.9/B3+D#4+G#4 | Warm up to a suspended tube hum
logout .73 | 0/.71/E3>A1 .38/.14/relay | Drop the carrier and trip the relay
power-menu .25 | 0/.25/degauss | Open with a low coil pulse
shutdown 1.08 | 0/.84/G2>C2 .33/.66/static .94/.14/relay | Let the tube discharge and cut the relay
reboot .92 | 0/.12/relay .29/.54/C2>G3 .79/.13/relay | Toggle off then charge the coil again
sleep .49 | 0/.49/A2>F#2 | Settle into standby hum
deck .55 | 0/.20/static .14/.41/B3+F#4 | Tune past noise into a clear channel
kickflip .51 | 0/.51/G2>D4>G2 | Bend the deflection coil out and back
window-open .12 | 0/.12/E3>A3 | Wake one line in the raster
window-close .14 | 0/.14/static | Blank a line in the raster
notification .42 | 0/.13/relay .14/.28/E4+Bb4 | Deliver a relay tap and a signal pair
volume-tick .060 | 0/.060/relay | Nudge one relay contact
screenshot .23 | 0/.08/static .04/.19/C4 | Freeze the scan with a held line
charger-in .57 | 0/.57/C2>C3 | Let current fill the coil
charger-out .39 | 0/.13/degauss .11/.28/static | Let the field sputter out
low-battery .71 | 0/.31/B2+C3 .39/.32/B2+C3 | Repeat a brownout beat
send-level .33 | 0/.11/A2 .10/.23/E3 | Shift the oscillator by a fifth
usb-in .28 | 0/.10/relay .045/.235/B3>D4 | Connect and acquire a signal
usb-out .33 | 0/.20/D4 .19/.14/relay | Cut the signal and release the contact
denied .36 | 0/.36/G#2+D3 | Block the attempt with a buzzing tritone
workspace .11 | 0/.11/B3 | Switch a line quietly
update-available .60 | 0/.17/E3 .24/.12/relay .33/.27/A3+C#4 | Signal a new channel with a carrier and a double tap
""",
    "skate": """
lock .22 | 0/.16/wood .042/.178/rail | Stop the deck against a curb
unlock .44 | 0/.44/wheel .10/.17/wood .30/.14/wood | Push off with two spaced taps
login .95 | 0/.35/wheel .18/.21/wood .31/.54/rail .74/.21/landing | Approach, ride a rail and land
welcome 4.12 | 0/1.48/wheel .68/.27/wood .94/1.18/rail 2.02/.43/landing 2.33/1.79/wheel 2.66/.30/D3+A3 3.02/.56/G3+D4 | Roll through a line with a pitched landing
logout .86 | 0/.19/landing .12/.74/wheel | Roll out after a single landing
power-menu .21 | 0/.21/landing | Plant both trucks
shutdown .89 | 0/.69/wheel .59/.30/rail | Drag to a stop
reboot .76 | 0/.18/wood .19/.16/landing .37/.39/wheel | Reset the deck and push away
sleep .39 | 0/.39/wheel | Coast into silence
deck .49 | 0/.18/wood .11/.18/wood .25/.24/A3+D4 | Tap a deck twice and hear it ring
kickflip .62 | 0/.14/wood .13/.31/rail .43/.19/landing | Pop, flick and catch
window-open .093 | 0/.093/wood | Pop the tail
window-close .130 | 0/.13/landing | Catch the nose
notification .34 | 0/.24/E4 .17/.17/E4 | Tap the same short tube twice
volume-tick .058 | 0/.058/click | Tick the bearing
screenshot .25 | 0/.09/click .074/.176/wood | Snap and catch the shutter
charger-in .33 | 0/.13/A2 .09/.24/E3>A3 | Load the board with a rising bend
charger-out .30 | 0/.30/A3>E2 | Relax the board in one bend
low-battery .63 | 0/.13/landing .24/.11/wood .46/.17/landing | Knock a slow uneven warning
send-level .40 | 0/.13/click .13/.27/rail | Change surface from hard to rough
usb-in .25 | 0/.11/click .065/.185/D4 | Snap in with a resonant tap
usb-out .28 | 0/.17/D4 .13/.15/wheel | Slide away from the tap
denied .28 | 0/.28/rail .16/.12/landing | Hit the rail and come up short
workspace .114 | 0/.114/wheel | Roll to the next tile
update-available .57 | 0/.18/G3 .16/.18/D4 .32/.25/E4 | Knock three ascending resonances
""",
    "lofi": """
lock .51 | 0/.51/D3+F4+A4+C5 | Mute a Dm7 as the tape stops
unlock .61 | 0/.22/A4 .17/.44/F3+A4+D5+G5 | Find a warm F6/9 on the swung answer
login 1.76 | 0/.93/G3+F4+Bb4+D5 .68/1.08/F3+E4+A4+C5+G5 | Resolve Gm7 to Fmaj9 behind the beat
welcome 4.46 | 0/1.35/D3+F4+A4+C5+E5 .69/.58/A5 1.20/1.37/G3+F4+Bb4+D5 2.01/.57/Bb5 2.42/.95/C3+E4+Bb4+D5+A5 3.16/1.30/F3+E4+A4+C5+G5 | Drift through Dm9 and a swung ii–V–I
logout 1.12 | 0/.67/F3+E4+A4+C5 .41/.71/D3+F4+A4+C5 | Leave for the relative minor
power-menu .46 | 0/.46/C3+E4+Bb4 | Keep the menu suspended on C7
shutdown 1.88 | 0/1.88/F3+A4+C5+E5 .32/1.56/D5 | Let the last Rhodes voicing slow to a halt
reboot 1.19 | 0/.39/F3+Ab4+C5 .57/.62/F3+A4+C5 | Restart the same chord in major
sleep .83 | 0/.83/Bb3+F4+A4+D5 | Settle onto Bbmaj7
deck .68 | 0/.32/C5+E5 .23/.45/D5+G5+A5 | Slip into a new voicing on the offbeat
kickflip .47 | 0/.18/G4 .12/.18/C5 .23/.24/D5 | Tip three quick swung notes upward
window-open .105 | 0/.105/A5 | Brush a high tine
window-close .133 | 0/.133/F4 | Dampen a low tine
notification .55 | 0/.29/E5 .18/.37/G5+C6 | Answer with a soft upper fourth
volume-tick .073 | 0/.073/C6 | Mark the knob with one high tine
screenshot .32 | 0/.09/click .06/.26/E5+A5 | Close the shutter into a soft fourth
charger-in .56 | 0/.29/F4 .21/.35/A4+C5+G5 | Add color over a rising bass note
charger-out .43 | 0/.43/C5+E5>Bb4 | Let the chord sag
low-battery .71 | 0/.28/E4+F4 .37/.34/F4 | Repeat a close-voiced reminder
send-level .45 | 0/.45/D4+A4+E5 | Settle on a wide ninth
usb-in .31 | 0/.15/G4 .10/.21/E5 | Find the high tine on the offbeat
usb-out .37 | 0/.17/Bb5 .18/.19/G4 | Let a high note fall away
denied .38 | 0/.38/C#4+F4+G4 | Play a muted altered voicing
workspace .107 | 0/.107/G5 | Glide by one quiet tine
update-available .72 | 0/.35/A4+D5 .22/.50/G4+C5+E5 | Glance at the next change
""",
    "jazz": """
lock .34 | 0/.24/E2 .16/.18/rim | Walk into a closed rim hit
unlock .58 | 0/.32/B2 .12/.46/E4+A4+D5 | Open on a dry quartal answer
login 1.55 | 0/.43/D2+F4+C5 .39/.29/brush .53/.44/G2+B4+F5 .92/.63/C3+E4+B4+D5 | Play a compact ii–V–I
welcome 4.25 | 0/.63/D2+F4+C5 .38/.40/F2 .65/.47/brush .83/.6/A2 .99/.57/G2+B4+F5 1.45/.46/Ab2 1.78/.44/G2 2.06/.75/C3+E4+B4+D5 2.56/.50/B2 2.98/1.27/C3+G4+B4+E5 | Walk the turnaround and answer with vibes
logout 1.03 | 0/.24/G2 .22/.26/Gb2 .48/.55/F2+A4+E5 | Take a chromatic exit to Fmaj7
power-menu .27 | 0/.27/A2+rim | Set down a bass and rim accent
shutdown .99 | 0/.28/C3 .24/.27/B2 .50/.49/C2+brush | Finish with a low turnaround
reboot .80 | 0/.22/G2 .19/.23/B2 .41/.39/C3+E5 | Walk back up into the tonic
sleep .65 | 0/.65/brush .21/.44/E4+B4 | Set down a brush and a soft fifth
deck .59 | 0/.24/E2 .21/.38/Bb4+D5+G5 | Change key with a dry upper inversion
kickflip .47 | 0/.15/rim .11/.20/A2 .27/.20/Eb3 | Land a syncopated blue note
window-open .091 | 0/.091/rim | Tap the high side of the rim
window-close .13 | 0/.13/brush | Sweep the brush inward
notification .39 | 0/.19/B4 .15/.24/E5 | Answer a single vibe strike
volume-tick .056 | 0/.056/click | Mark a step with the stick
screenshot .23 | 0/.09/rim .055/.175/G5 | Hit the shutter on the upbeat
charger-in .43 | 0/.16/D2 .11/.32/D2>A2 | Slide the second pluck up
charger-out .48 | 0/.18/G2 .15/.33/G2>C2 | Slide the second pluck down
low-battery .63 | 0/.27/Eb3 .34/.29/E3 | Repeat a low chromatic prompt
send-level .37 | 0/.37/C3+G4+Bb4 | Set the mood with C7
usb-in .29 | 0/.14/rim .075/.215/D5 | Pair a rim strike with a high vibe
usb-out .32 | 0/.17/G5 .15/.17/brush | Dampen the top note on a brush
denied .45 | 0/.45/wah | Answer with a muted trumpet wah
workspace .118 | 0/.118/F3 | Walk one quiet step
update-available .70 | 0/.21/A2 .19/.24/Bb2 .39/.31/B2+D5+F5 | Walk toward an unresolved B half-diminished cue
""",
}

SCORES.update({
    "kalimba": """
lock .34 | 0/.20/A5 .096/.244/D5 | Close the latch in two descending steps
unlock .45 | 0/.22/D5 .072/.24/G5 .17/.28/C6 | Open a rising pentatonic fan
login 1.21 | 0/.42/C4 .13/.47/D5 .31/.48/G5 .56/.65/A4+C6 | Welcome with a rising fan above a low C
welcome 4.14 | 0/.8/C4+G4 .37/.94/D5 .71/.94/E5 1.03/1.04/G5 1.69/.88/A5 2.27/.96/C6 2.36/1.18/G4+E5 2.85/1.29/C5+G5+C6 | Let a pentatonic stair reach a bright chord
logout .95 | 0/.36/A5 .23/.40/G5 .46/.49/E5+C5 | Walk down and leave a low open third
power-menu .33 | 0/.33/G4+D5 | Reveal an open fifth
shutdown .98 | 0/.31/C6 .15/.34/A5 .33/.39/E5 .58/.40/C4 | Step down to a single low root
reboot .83 | 0/.28/G5 .18/.31/D5 .41/.42/C6 | Fall and spring up to a high C
sleep .64 | 0/.42/E5 .27/.37/C4+G4 | Lower the lid into a fifth
deck .55 | 0/.28/D5+G5 .19/.36/E5+A5 | Change voicing with paired upward tines
kickflip .43 | 0/.18/G4 .09/.24/A5 .22/.21/G4 | Jump an octave and catch the low tine
window-open .110 | 0/.069/G5 .048/.062/A5 | Raise the upper tine
window-close .123 | 0/.065/E5 .051/.072/C5 | Lower the middle tine
notification .38 | 0/.21/G6 .12/.26/G6 | Strike the same high bell twice
volume-tick .064 | 0/.064/D6 | Tap one high tine
screenshot .24 | 0/.09/click .046/.194/E6 | Catch a frame in a small bell
charger-in .48 | 0/.23/C4 .075/.24/E5 .16/.32/A5 | Bring the current up from the root
charger-out .46 | 0/.29/A5 .17/.29/G4 | Release an octave into the lower fifth
low-battery .63 | 0/.21/D4 .20/.22/D4 .39/.24/D4 | Repeat the low tine three times
send-level .39 | 0/.39/A4+C5+E5 | Settle onto an A minor triad
usb-in .29 | 0/.13/A4 .096/.194/D6 | Snap upward to a high tine
usb-out .31 | 0/.14/D6 .12/.19/C5 | Pull away in a steep fall
denied .41 | 0/.14/E4 .095/.15/E4 .22/.19/C4 | Repeat a low warning and fall away
workspace .126 | 0/.126/G5+D6 | Light one quiet, open fifth
update-available .64 | 0/.20/C5 .20/.22/C5 .38/.26/E5+G5 | Repeat the root and open a higher pair
""",
    "club": """
lock .24 | 0/.24/E2>B1 .065/.065/clave | Cut a sub drop against a dry clave
unlock .51 | 0/.30/D2 .21/.30/A2+E3 | Let a fifth answer the opening kick
login 1.45 | 0/.33/F1 .22/.68/C2+G2 .62/.41/Eb2 .77/.68/F1+Ab2+C3 | Bring in a low syncopated groove
welcome 4.24 | 0/.42/G1 .43/1.14/D2+A2 .92/.19/clave 1.42/.44/F1 .64/1.54/G2+Bb2 2.07/.44/F1 2.34/1.65/G1+D2+Bb2 3.17/1.07/A2 | Open the filter over a spaced kick pattern
logout .97 | 0/.21/Bb2 .28/.26/F2 .46/.51/G1 | Leave the floor on a single sub pulse
power-menu .28 | 0/.28/C2+clave | Bring the menu in on a kick and clave
shutdown 1.43 | 0/.54/G2>D2 .36/1.07/G1>F1 | Roll the bass away in two slopes
reboot 1.01 | 0/.24/F1 .42/.19/F1 .57/.44/C2+G2 | Leave a gap and reset the downbeat
sleep .61 | 0/.61/A1>F1 | Close the filter on a descending sub
deck .58 | 0/.22/G2+Bb2 .15/.43/F2+C3 | Replace the stab on the offbeat
kickflip .39 | 0/.10/clave .11/.28/F2>C3>F2 | Throw the bass up and catch it
window-open .087 | 0/.087/clave | Flick the clave
window-close .109 | 0/.109/A2>F2 | Drop one dark stab
notification .33 | 0/.33/Eb3+Bb3 | Let a midrange fifth cut through
volume-tick .054 | 0/.054/rim | Mark the step with a dry rim
screenshot .21 | 0/.09/click .057/.153/C3 | Put a small bass accent under the shutter
charger-in .43 | 0/.43/G1>G2+D3 | Power up an octave sweep
charger-out .42 | 0/.21/D3 .17/.25/A1 | Cut from the midrange straight to sub
low-battery .64 | 0/.26/E2 .32/.32/E2>B1 | Repeat the warning on two spaced kicks
send-level .31 | 0/.15/clave .115/.195/Bb2+F3 | Put a new setting on the upbeat
usb-in .23 | 0/.10/F2 .068/.162/C3 | Click upward to the fifth
usb-out .30 | 0/.13/rim .09/.21/C3>G2 | Retreat from the rim accent
denied .36 | 0/.36/F#2+C3 | Hit a short dark tritone
workspace .117 | 0/.117/D3 | Move one quiet bass step
update-available .66 | 0/.16/clave .18/.20/G2 .39/.27/C3+Eb3 | Mark an arriving change in three offbeats
""",
    "console": """
lock .59 | 0/.59/B4+F#5>B4 | Close to one still point
unlock .83 | 0/.83/D4+A4 .24/.59/E5+B5 | Open one layer above a held fifth
login 1.95 | 0/1.45/C3+G3+D4 .37/.77/F#5 .80/1.15/B3+E4+A4 .99/.96/E6 | Let an upper bell reveal the second harmony
welcome 4.75 | 0/3.00/D3+A3+E4  .10/1.70/A4/.4 .61/2.29/F#4 .92/1.35/B5 1.73/1.50/E6 2.19/2.56/G3+D4+G4 2.64/2.11/A4+B4 3.08/1.67/D5+F#5 3.35/1.40/A5 | Open from Dadd9 into a spacious Gmaj13 voicing
logout 1.42 | 0/.81/G4+D5 .49/.93/E3+B3 | Fade the lit surface into the lower fifth
power-menu .46 | 0/.46/B3+E4+B4 | Inhale in a suspended E voicing
shutdown 1.68 | 0/1.68/G3+D4>G3 .22/1.08/B4>E4 | Let the upper pad close around the root
reboot 1.47 | 0/.48/F#4>C#4 .56/.91/F#3+C#4+G#4 | Let the edge blink then return as a wider pad
sleep .94 | 0/.94/B3+F#4 .19/.60/C#5>B4 | Let a bell slip into the pedal tone
deck .73 | 0/.43/A4+E5 .18/.55/B4+F#5 | Move the surface up one harmonic step
kickflip .54 | 0/.54/B4>F#5>B4 .14/.32/B5 | Orbit the held center
window-open .126 | 0/.126/E5>G#5 | Draw a short opening arc
window-close .139 | 0/.139/F#5>C#5 | Fold a shorter arc downward
notification .52 | 0/.26/D6 .11/.41/A5+E6 | Let the far bell answer
volume-tick .074 | 0/.074/B5 | Put one pin of light on the volume step
screenshot .30 | 0/.075/click .036/.264/A6 | Freeze the image with a bright reflection
charger-in .63 | 0/.63/B3>F#4+E5 | Bring a low carrier into focus
charger-out .58 | 0/.58/F#5>B4+E4 | Let the carrier fall into standby
low-battery .77 | 0/.32/C#5+B4 .39/.38/B4+C#5 | Repeat a warning pair from the far side
send-level .45 | 0/.45/A3+E4+B4 | Hold a new mode in an open fifth and ninth
usb-in .30 | 0/.14/E5 .08/.22/C#6 | Catch the peripheral with a high bell
usb-out .33 | 0/.18/B5 .14/.19/E4 | Move away into a lower register
denied .46 | 0/.46/F4+B4 | Close the interface with a small tritone
workspace .129 | 0/.129/A4+E5 | Wake the adjacent pane
update-available .80 | 0/.38/A5 .27/.53/E4+B4+F#5 | Signal a new item above an open pad
""",
})
