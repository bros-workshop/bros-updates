"""New parts for the live sweep. Picture cues use zero-based beats inside a Bar."""
from dataclasses import replace

import numpy as np

import score_dsp as d
import score_mixes as band
import score_tune as tune
from score_voices import epiano, voice


@voice()
def petal(pitch, dur):
    """Two little tines. A water drop curls up to meet the sustained one."""
    n = d.n_of(dur)
    t = np.arange(n) / d.SR
    f = d.hz(pitch)
    ph = 2 * np.pi * f * t
    chime = np.sin(ph + 1.8 * np.exp(-t / .046) * np.sin(3.005 * ph))
    pink = .32 * np.sin(2.004 * ph + .4 * np.sin(31 * t))
    drop = d.sine(f * (1 - .28 * np.exp(-t / .015)), n)
    return d.declick((chime + pink + .7 * drop) * d.perc(n, dur / 4, .001), 1)


@voice()
def frost(pitch, dur):
    n = d.n_of(dur)
    snow = d.rng("fog").standard_normal((n, 2))
    body = d.filt(snow, lo=62, hi=680)
    air = d.filt(snow, lo=780, hi=9300)
    return (body + air * .16) * d.adsr(n - d.n_of(.9), .15, 2.4, .46, .9)[:, None]


def spray(m, t, notes, gap=.068, voice="petal", level=.23):
    for i, note in enumerate(notes):
        m.play(voice, t + i * gap, level * .92 ** i, pitch=note, dur=.52,
               pan=.5 + (-1) ** i * (.12 + .25 * i / len(notes)), send=.36, echo=.18, role="fx")


def burn(m, t, seed):
    m.play("crackle", t, .45, dur=.72, density=65, seed=seed, role="fx")
    m.play("heat_air", t, .35, dur=.57, seed=seed, role="fx")
    m.play("tom", t, .56, f=112, long=.4, role="fx")


def typing(m, t, count):
    for i in range(count):
        m.play("tick", t + i / 16, .26 if i % 4 else .41, f=1800 + 330 * (i * 7 % 9),
               pan=.35 + .3 * i / count, role="fx")
    m.play("rim", t + count / 16, .46, role="fx")


def swipe(m, t, seed):
    m.play("air_sweep", t, .42, dur=.78, seed=seed, role="fx")
    m.play("reverse_swell", t, .29, dur=.96, role="fx")


def garden(m, b):
    """Gamer Girl. Let the bass talk between the chords. The petals skip over its answers."""
    if b.part in ("ldrop", "lions"):
        band.lions(m, b)
    else:
        band.golden_era(m, b)
    _, melody, bass = band.lines(b)
    for p, length, note in melody:
        m.play("petal", band.at(b, p), .36, pitch=note + 12, dur=.58, pan=.45, send=.38, role="hook")
    # A rippling answer sinks further into the pond each time it comes back.
    for i, (p, _, note) in enumerate(bass):
        m.play("petal", band.at(b, 1.5 + p), .16, pitch=note + 36 - 12 * (i >= 3), dur=.4,
               pan=.12 + .19 * i, send=.44, echo=.3, role="chord")
    if b.k == 0 or b.climb >= 0:
        spray(m, b.t, [93, 88, 84, 81, 76], gap=.083, level=.28)
    elif b.k == 1:
        spray(m, band.at(b, 9), [72, 77, 81, 84, 88, 89], gap=.106)
    elif b.k == 2:
        m.play("shatter", b.t, .52, dur=1.05, seed=b.seed, role="fx")
        spray(m, b.t, [72, 76, 79, 83, 84, 88, 91], level=.33)
    elif b.k == 3:
        m.play("whistle", band.at(b, 8), .21, pitch=86, dur=.69, bend=-2, send=.3, role="hook")


def studio(m, b):
    t, k = b.t, b.k
    if k < 2:
        # An unlit workbench. Only the hop gets through the wall.
        for p, length, note in tune.bass_line(k):
            m.play("fat_bass", band.at(b, p), .66, pitch=note, dur=length * b.s16,
                   lp=245 + 200 * k, bite=.12, role="riff")
        m.play("pad", t, .22, notes=(57, 64, 71, 72), dur=1.3, cutoff=550, r=.44, role="chord")
        if not k:
            m.play("shatter", t, .28, dur=1.1, seed=b.seed, role="fx")
        else:
            spray(m, t, [69, 72, 76, 81], voice="glass")
            spray(m, t + 1, [64, 69, 76], gap=.119, voice="pluck", level=.32)
        return
    if k == 12:  # Undo winds the actual four gestures backward after the room is printed.
        return
    if k == 13:
        burn(m, t, b.seed)
        m.play("chug", t, .21, pitch=40, dur=.68, muted=False, send=.32, role="riff")
        m.play("rev_hit", t + .84, .21, dur=1.16, role="fx")
        return
    if k == 14:
        # Start with one point, no hats or other notes under it. Open into an E sus chord.
        m.play("glass", t, .47, pitch=88, dur=1.7, send=.44, role="fx")
        m.play("shimmer", t + .38, .52, dur=1.42, notes=(83, 88, 93), send=.65, role="chord")
        for i, n in enumerate((64, 71, 76, 81, 76, 83, 88, 83, 88, 93, 95, 100)):
            m.play("glass", t + .5 + i * .125, .28, pitch=n, dur=.83, pan=.5 + (-1) ** i * i / 23,
                   echo=.24, send=.56, role="chord")
        return
    if k == 15:
        # B under Cmaj7, Dm6/B and E7/B. Only the last two stabs of the answer escape.
        m.play("reese", t, .54, pitch=47, dur=1.5, cutoff=970, seed=b.seed, role="bass")
        for p in (0, 3, 4, 6, 8, 9, 10, 11):
            ch = [(60, 64, 67, 71), (62, 65, 69, 71), (64, 68, 71, 74)][p // 4]
            m.play("pluck", band.at(b, p), .44, pitch=59, dur=.12, role="bass")
            m.play("stab", band.at(b, p), .29 + .017 * p, notes=ch, dur=.24 if p < 4 else .1,
                   cutoff=1600 + 370 * p, role="chord")
        band.hook_line(m, b, tune.bar_notes(3)[1][-2:], .23, send=.72, echo=.27)
        band.roll(m, replace(b, u=.5), .39)
        burn(m, t + .5, b.seed)
        band.stop_events(b)
        return

    # At the bench, add one moving part at a time. Save the full lead for the pond.
    end = 8 if k == 9 else 16
    for p in range(0, end, 4 if k >= 4 else 8):
        m.play("kick", band.at(b, p), .74, duck=True, low=50, long=.23, role="drums")
    for p, ln, mm in tune.bass_line(b.c):
        if p < end:
            m.play("fat_bass", band.at(b, p), .83, pitch=mm, dur=ln * b.s16 * .9,
                   bus="pump", lp=min(4500, k * 480), role="riff")
    if k == 2:
        m.play("shatter", t, .44, dur=.77, seed=b.seed, role="fx")
        spray(m, t, [60, 67, 72, 76, 84], voice="pluck", level=.38)
    if k == 3:
        swipe(m, t + 1, b.seed)
    if k >= 3:
        for p in range(2, end, 4):
            m.play("hat", band.at(b, p), .22, pan=.61, long=.084, role="drums")
    if k >= 4:
        for p in range(8 if k == 4 else 0, end, 4):
            m.play("rim", band.at(b, p), .41, pan=.22 if p % 8 else .78, send=.1, role="drums")
            m.play("tick", band.at(b, p + 1.5), .18, f=2620, role="drums")
    if k >= 5:
        for p, _, note in tune.bar_notes(b.c)[1][:3]:
            if k != 5 or p == 6:
                m.play("pluck", band.at(b, p), .24, pitch=note, dur=.17, send=.2, role="hook")
    if k in (4, 5, 10):
        m.play("tick", t + 1, .6, f=2400, role="fx")
        spray(m, t + 1, {4: [69, 76], 5: [77, 81, 84, 88], 10: [72, 79, 84]}[k],
              gap=.084, voice="glass" if k == 5 else "pluck", level=.39)
    if k in (6, 9):
        spray(m, t + (k == 6), [84, 88, 91, 88, 84], level=.35)
    if k in (7, 8):
        m.play("chug", t, .32, pitch=band.root(b), dur=.45, muted=False, role="fx")
        m.play("chug", t + .37, .26, pitch=band.root(b), dur=.12, role="fx")
        spray(m, t + 1, [88, 83, 76], gap=.124, voice="glass", level=.34)
        m.play("wind", t + 1, .13, dur=.92, seed=k, role="fx")
    if k == 9:
        for n in (60, 64, 67, 71):
            m.play("epiano", t + 1, .19, pitch=n, dur=.54, bark=.4, role="chord")
    if k >= 10:
        band.prism_arp(m, b, .12)
        for p in (4, 12):
            m.play("clap", band.at(b, p), .55, role="drums")
    if k == 11:
        swipe(m, t, b.seed)
        m.play("tom", t + 1, .65, f=192, long=.2, role="fx")
        m.play("petal", t + 1, .52, pitch=79, dur=.34, role="fx")


@voice()
def alley_rain(pitch, dur):
    """Street wash in the distance, separate drops hitting the two awnings."""
    n = d.n_of(dur)
    r = d.rng("awnings", n)
    noise = r.standard_normal((n, 2))
    rain = d.filt(noise, lo=430, hi=8500) * .19 + d.filt(noise, lo=85, hi=520) * .32
    length = d.n_of(.046)
    for _ in range(int(dur * 122)):
        at = r.integers(0, n - length)
        drip = r.standard_normal(length) + .25 * d.sine(r.uniform(730, 3400), length)
        drip *= d.perc(length, r.uniform(.002, .009), .0003)
        rain[at:at+length] += d.stereo(drip, r.random()) * r.uniform(.04, .57)
    return d.declick(rain, 6)


def nightmarket(m, b):
    """Vaporwave stays on one half-time beat. Chords move under the walk."""
    t, beat, k = b.t, b.beat, b.k
    if not k:
        m.play("alley_rain", t, .32, dur=b.bar * b.n, role="fx")
    if b.part == "hold":
        for p, note in ((.25, 76), (3.25, 72), (6.25, 79), (10.25, 76)):
            m.play("epiano", band.at(b, p), .25, pitch=note+b.tr, dur=.24, bark=.25,
                   send=.52, echo=.29, role="hook")
        return

    # Cmaj9, G6/9, Am9, Fmaj9. The bass supplies the missing roots.
    keys = ((55, 59, 62, 64), (52, 57, 59, 62), (52, 55, 59, 60), (52, 55, 57, 60))[k]
    late = .063 * beat
    for i, note in enumerate(keys):
        m.play("epiano", t + late + i * .006, .115, pitch=note+b.tr, dur=beat*2.82,
               pan=.29 + .14*i, bark=.22, bus="pump", send=.42, role="chord")
    _, melody, bass = band.lines(b)
    for p, length, note in melody:
        pos = band.at(b, p) + late
        m.play("epiano", pos, .36, pitch=note, dur=b.s16*length*1.1, bark=.53, send=.36, echo=.18, role="hook")
        if p in (3, 8, 10, 12):
            m.play("vox_chop", pos + .018, .24, pitch=note+12, dur=.135,
                   pan=.3 if p == 3 else .71, send=.45, echo=.25, role="answer")
    octave = -12 if band.root(b) - b.tr >= 40 else 0
    for p, length, note in bass:
        m.play("slap", band.at(b, p) + late, .27, pitch=note+octave,
               dur=b.s16*length, bus="pump", role="bass")
    m.play("kick", t, .69, low=44, long=.41, punch=.66, duck=True, role="drums")
    m.play("gated_snare", t + 2*beat + .058, .27, gate=.18, send=.38, role="drums")
    for p in (2, 6, 10, 14):
        m.play("shaker", band.at(b, p) + .014, .105, pan=.61, role="drums")
    if k == 0:
        m.play("shatter", t, .4, dur=.52, seed="lock", role="fx")
    if k == 2:
        # The approaching sign peaks where it crosses the frame, then recedes.
        m.play("reverse_swell", t - beat, .29, dur=beat, role="fx")
        m.play("wide_stack", t, .23, dur=beat*1.5, notes=tuple(n+12+b.tr for n in keys),
               cutoff=5200, send=.5, role="chord")


def lock_hits(x):
    """Lay the clock and slider over the slowed tape, on the picture clock."""
    beat = d.n_of(d.BEAT)
    for i, f, gain in ((2, 2650, .63), (12, 1560, .36), (14, 4200, .34)):
        click = d.tick(f)
        x[i*beat:i*beat+len(click)] += click[:, None] * gain
    # Start an actual tape of the F chord under the knob. Reach normal speed
    # at 4.3, then uncover the last bright key on 4.4 as the picture opens.
    n = 2 * beat
    tape = sum(epiano(note, 1.2, bark=.3) for note in (72, 76, 81, 88))
    u = np.linspace(0, 1, n)
    rising = d.varispeed(tape, .12 + .88 * u ** .76)
    x[12*beat:14*beat] += d.declick(rising * u ** 1.3, 3)[:, None] * .29
    x[15*beat:16*beat] += d.declick(epiano(77, .5, bark=.24)[:beat], 4)[:, None] * .24


def hold(m, b):
    """Fragments in the gaps of the hop. No chorus, snare roll or new harmonic destination."""
    name = b.sec[2:]
    sound, note, taps = {
        "studio": ("pluck", 71, (0, 3, 6, 10)),
        "gamergirl": ("petal", 76, (0, 3, 6, 9.5, 11)),
        "hellfire": ("chug", 40, (0, 2, 4, 7, 8)),
        "hackerman": ("chip_tri", 79, (0, 2, 4.5, 6, 10, 11)),
        "hyperborea": ("glass", 83, (0, 6, 10)),
        "vaporwave": ("epiano", 72 + b.tr, (.25, 3.25, 6.25, 10.25)),
        "zalgo": ("crushed_bell", 72, (0, 3, 6, 6.5, 7, 11)),
    }[name]
    for i, p in enumerate(taps):
        m.play(sound, band.at(b, p), .3 if not i else .17, pitch=note + (7 if i == 2 else 0),
               dur=.18 if name != "hyperborea" else 1.6, send=.52, echo=.22, role="riff")
    for p in (2, 6, 10, 14):
        m.play("shaker", band.at(b, p), .08 if p < 14 else .035, role="drums")


def arrange(mix, m, b):
    if b.sec in ("nightmarket", "H-nightmarket"):
        return nightmarket(m, b)
    if b.sec.startswith("H-"):
        return hold(m, b)
    if b.sec == "studio":
        return studio(m, b)
    if mix == "gamergirl":
        garden(m, b)
        if b.climb >= 0:
            band.roulette_climb(m, b)
    elif b.part == "chord":
        m.play("chug", b.t, .65, pitch=band.root(b), dur=1.94, muted=False, send=.51, role="chord")
    else:
        band.play_bar(mix, m, b)
    t, k = b.t, b.k
    if b.climb >= 0:
        m.play("shatter", t, .29, dur=.54, seed=mix, role="fx")
        return
    if mix in ("gamergirl", "hellfire", "hackerman", "vaporwave") and k == b.n - 1:
        burn(m, t, b.seed)
    if mix in ("hellfire", "hackerman") and k == 1:
        m.play("impact", t, .63, size=.84, role="fx")
        m.play("shatter", t, .38, dur=.58, seed=b.seed, role="fx")
    if mix == "hackerman":
        if k == 1:
            typing(m, t, 24)
        if k == 2:
            spray(m, t, [72, 76, 79, 84], gap=.056, voice="chip_tri", level=.31)
        if k == 4:
            m.play("shatter", t, .55, dur=.82, seed=b.seed, role="fx")
            for i in range(12):
                m.play("chip_arp", t + i * .052, .23, pitch=91 - 2 * i, pan=(i * 7 % 11) / 11, role="fx")
    if mix == "hyperborea":
        if k == 0:
            # A bank of fog below the glass. No attack transient in the valley.
            m.play("frost", t, .25, dur=4.65, role="fx")
            m.play("pad", t, .21, dur=1.86, notes=(48, 55, 64, 71), a=.18, r=1.14,
                   cutoff=2800, spread=.022, role="chord")
            m.play("shimmer", t, .66, dur=2.2, notes=(76, 79, 83), send=.7, role="chord")
        if k == 1:
            spray(m, t, [74, 79, 83, 86, 91], gap=.1, level=.22)
        if k == 3:
            m.play("shatter", t, .79, dur=1.3, seed=b.seed, role="fx")
            m.play("crash", t, .32, long=1.3, send=.52, role="fx")
        if k >= 4:
            swipe(m, t, b.seed)
        if k == 5:
            m.play("glass", t + 1, .35, pitch=88, dur=.48, role="fx")
    if mix == "vaporwave":
        if k == 0:
            for p, _, n in band.lines(b)[1]:
                m.play("vox_chop", band.at(b, p) + .024, .46, pitch=n+12, dur=.14,
                       pan=.65, echo=.23, role="answer")
            band.drop_hit(m, replace(b, part="drop"))
            band.wide(m, b, .41)
        if k == 1:
            spray(m, t, [70, 74, 77, 82, 86], gap=.103, voice="bell")
    if mix == "zalgo":
        # Glitch edits follow picture order even though the chords start on the response.
        for event in b.events:
            if event["fx"] == "glitch":
                event["plan"] = band.GLITCH[k]
        if k == 0:
            band.wide(m, b, .54)
            m.play("wash", t, .68, dur=2.37, seed="split", role="fx")
        if k in (1, 3):
            m.play("debris", t, .55, seed=b.seed, role="fx")
            m.play("shatter", t, .51, dur=.4, seed=b.seed, role="fx")
    if mix == "business" and k == 0:
        m.play("rim", t + b.beat, .26, role="drums")
    if b.sec == "outro":
        if k == 1:
            spray(m, t, [77, 84, 88], voice="glass", level=.33)
        if k == 2:
            typing(m, t, 14)
