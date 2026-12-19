"""Offline instrument bank for the synth-only desktop scores."""

from hashlib import sha256

import numpy as np

from tools.scores import BOOK
from tools.voices import RATE, fade, hz, noise, sine


LEADS = dict(jazz="vibes", lofi="piano", arcade="pulse", glass="crystal",
             crt="coil", skate="maple", kalimba="tine", club="sub", console="pad")
QUIET = {"volume-tick", "workspace", "window-open", "window-close"}


def score(lines):
    result = {}
    for line in lines.strip().splitlines():
        name, *gestures = line.split()
        if name in result or not gestures:
            raise ValueError(line)
        notes = []
        for step in gestures:
            start, phrase, length, *velocity = step.split("/")
            inst, _, pitches = phrase.rpartition(":")
            chord = pitches.split("+")
            gain = int(velocity[0]) if velocity else 100
            if len(velocity) > 1 or not (0 < gain <= 100 and int(length) >= 32 and int(start) >= 0):
                raise ValueError(step)
            for pitch in chord:
                notes.append((int(start), int(length), inst, tuple(map(hz, pitch.split(">"))),
                              gain / (100 * np.sqrt(len(chord)))))
        result[name] = notes
    return result


SCORES = {pack: score(lines) for pack, lines in BOOK.items()}


def voice(kind, points, t, rng):
    length = t[-1]
    x = t / length
    # Arrive level at each end of a portamento.
    segment = x * (len(points) - 1)
    frac = segment % 1
    path = np.floor(segment) + frac * frac * (3 - 2 * frac)
    f = np.exp(np.interp(path, np.arange(len(points)), np.log(points)))
    if kind in {"piano", "stop"}:
        f *= 1 + .0028 * sine(1.73 * t) + .0007 * sine(8.1 * t)
        if kind == "stop":
            f *= 1 - .72 * x ** 2.1
    if kind in {"kick", "sub", "bass", "tine", "maple", "axle"}:
        # The initial pitch excursion is larger for the kick and shortest
        # on the thumb piano. Integrate the bend so phase never resets.
        depth = dict(kick=1.84, sub=.16, bass=.029, tine=.013, maple=.053, axle=.081)[kind]
        f *= 1 + depth * np.exp(-t / .012)
    phase = np.cumsum(f) / RATE

    def mode(ratio=1, decay=None, drift=0):
        partial = sine(phase * ratio + drift)
        return partial if decay is None else partial * np.exp(-t / decay)

    def band(center, ceiling):
        return noise(t, rng, center, ceiling)

    def shape(signal, attack, release, decay=None):
        envelope = fade(t, min(attack, .26 * length), min(release, .44 * length))
        if decay is not None:
            envelope *= np.exp(-t / decay)
        return signal * envelope

    if kind == "bass":
        body = mode() + .62*mode(2.002) + .44*mode(3.004, .166) + .29*mode(4.01, .081)
        finger = .22*band(620, 1780) * np.exp(-t / .016)
        return shape(body + finger, .005, .071, .11 + .21*length)
    if kind == "vibes":
        bar = mode() + .172*mode(3.997, .119) + .051*mode(6.81, .039)
        return shape(bar * (.96 + .04*sine(t*4.8)), .007, .126, .14 + .38*length)
    if kind == "brush":
        # Slow lateral brush, no resonant drum hit.
        return shape(1.09*band(1050, 2300) * (.82 + .18*sine(17*t)), .093, .103)
    if kind == "mute":
        flare = np.sin(np.pi*x) ** 2
        return shape(mode() + .44*mode(2) + flare*(.34*mode(3)+.17*mode(5)), .011, .05)
    if kind in {"rim", "key", "relay", "clave"}:
        # Distinct short resonators, one transient family across the desk.
        r, decay, grit = dict(rim=(1.67,.031,.28), key=(2.31,.023,.36),
                              relay=(2.73,.041,.47), clave=(1.51,.049,.12))[kind]
        return shape(mode() + .34*mode(r,.024) + grit*band(920,2340), .0035, .022, decay)
    if kind in {"piano", "stop"}:
        # A little reed on the attack, with a slow beating fundamental below.
        reed = .066 * mode(2.003,.119) + .009 * mode(3.998,.06)
        keys = mode(drift=reed) + .19*mode(1.006) + .12*mode(2.009,.17)
        harmonic = .11*mode(3.013,.169) + .081*mode(4.017,.116)
        release = .217 if kind == "stop" else .139
        return shape(keys + harmonic, .0085, release, .23 + .35*length)
    if kind == "dust":
        return shape(band(850, 2500) * (.42 + .17*mode(.0173)), .18, .23)
    if kind == "pulse":
        # Finite pulse train, softened duty-cycle change and no sharp edges.
        duty = .43 + .045 * sine(3.3*t)
        pulse = sum(np.sin(k*np.pi*duty) * mode(k,.55/k) / k**1.35 for k in range(1,8))
        return shape(pulse, .004, .038, .105 + .32*length)
    if kind == "triangle":
        return shape(mode() - mode(3)/9 + mode(5)/25 - mode(7)/49, .004, .054, .22)
    if kind == "crystal":
        bell = mode() + .24*mode(2.004,.33) + .181*mode(2.747,.146) + .089*mode(4.11,.068)
        reflection = .16*mode(.994, drift=.07) * (1-np.exp(-t/.039))
        air = .09*band(1630, 3060)*np.exp(-t/.061)
        return shape(bell + reflection + air, .007, .143, .16 + .39*length)
    if kind == "frost":
        return shape(.8*mode() + .24*mode(2.74,.058) + .235*band(1530, 3200), .006, .056, .098)
    if kind in {"coil", "halo"}:
        flutter = (.061 if kind == "coil" else .101) * sine(50*t) * np.exp(-t/.27)
        tube = mode(drift=flutter) + .37*mode(2.001) + .21*mode(3,.28)
        halo = .28*band(410, 1180) + .24*mode(.501)
        if kind == "halo":
            return shape(tube*.51 + halo, .039, .151, .28+.29*length)
        return shape(tube + halo*.35, .01, .121, .22+.49*length)
    if kind == "hiss":
        return shape(1.83*band(1190, 2810), .041, .132)
    if kind in {"maple", "axle"}:
        low = kind == "axle"
        body = mode() + .63*mode(1.76,.088) + .34*mode(3.09,.052) + .17*mode(4.18,.036)
        impact = (.84 if low else .54)*band(770, 1970)*np.exp(-t/.024)
        return shape(body + impact, .0038, .047, .066 if low else .052)
    if kind in {"wheel", "rail"}:
        rail = kind == "rail"
        # Fine irregular chatter on a rail, slower periodic seams under a wheel.
        drift = .112*sine(29.3*t) + .06*sine(17.7*t)
        flutter = .5 + .5*mode(.242 if rail else .119, drift=drift)
        grain = .64*band(718, 1800) if rail else band(437, 1210)
        surface = grain * (1.14 + 1.75*flutter**3)
        roll = .42*mode() + .29*mode(1.56) + .21*mode(3.84 if rail else 2.18)
        contact = .42 if rail else .8
        return shape(surface + contact * roll*(.64 + .36*flutter), .023, .121)
    if kind == "tine":
        wobble = .012*mode(.009)
        reed = mode(drift=wobble) + .28*mode(2.018,.081) + .138*mode(4.74,.036)
        gourd = .171*mode(.501,.09) + .149*band(770,1570)*np.exp(-t/.027)
        return shape(reed + gourd, .0045, .093, .105+.29*length)
    if kind == "hat":
        return shape(1.51*band(2430,4300) + .13*mode(5.83,.035), .004, .032, .035)
    if kind == "kick":
        return shape(1.17*mode() + .56*mode(2,.069) + .45*mode(3,.042), .003, .062, .104)
    if kind == "sub":
        # Keep the note present on a small speaker via a brief fifth harmonic.
        bass = mode() + .5*mode(2) + .31*mode(3,.202) + .21*mode(5,.123)
        return shape(bass, .008, .075, .161+.33*length)
    if kind == "chop":
        stab = mode() + .38*mode(2,.097) + .14*mode(3,.069) + .11*mode(1.009)
        return shape(stab, .005, .058, .105+.3*length)
    if kind == "star":
        return shape(mode() + .18*mode(2.01,.113) + .08*mode(4.81,.037),
                     .009, .114, .129+.38*length)
    if kind == "gate":
        return shape(mode() + .27*mode(2) + .17*mode(3.011), .006, .028)
    if kind == "pad":
        bloom = np.sin(.5*np.pi*x)
        choir = mode() + .39*mode(.996, drift=.023*sine(t*2.4)) + .39*mode(1.004)
        shimmer = np.clip(length - .9, 0, 1)*(.14*mode(4.003) + .08*mode(6.009))
        return shape(.68*choir + bloom*(.21*mode(2) + .108*mode(3) + shimmer), .172, .474)
    raise ValueError(kind)


def arrange(pack, event):
    notes = SCORES[pack][event]
    ticks = RATE // 1000
    size = ticks * max(start + duration for start, duration, *_ in notes)
    stereo = pack == "kalimba"
    mix = np.zeros((size, 2) if stereo else size)
    seed = sha256(f"BrOS/{pack}/{event}".encode()).digest()
    rng = np.random.default_rng(int.from_bytes(seed[:8], "big"))
    for index, (start, duration, inst, pitches, gain) in enumerate(notes):
        t = np.arange(duration*ticks) / RATE
        part = gain * voice(inst or LEADS[pack], pitches, t, rng)
        if stereo:
            pan = (.36, .66, .27, .59, .45)[index % 5]
            part = part[:,None] * np.sqrt([1-pan, pan])
        offset = start * ticks
        mix[offset:offset+len(t)] += part
    if pack == "lofi":
        mix = np.tanh(.78*mix)
    return mix


def synth(pack, event, gated_loudness, true_peak):
    # Reuse the factory meter and ceiling convention. Use a second cap on
    # the busiest 50 ms so padding a short tick never drives it louder.
    mix = arrange(pack, event)
    quiet = event in QUIET
    target = -36 if quiet else -24 if event in {"notification", "screenshot"} else -23
    energy = np.sum(np.atleast_2d(mix.T)**2, axis=0)
    n = min(len(energy), RATE//20)
    prefix = np.cumsum(np.pad(energy, (1,0)))
    rms = np.sqrt(np.max(prefix[n:] - prefix[:-n])/n)
    gain = min(10**((target-gated_loudness(mix))/20),
               10**((-29 if quiet else -17)/20)/rms,
               10**(-6.5/20)/true_peak(mix))
    return np.rint(mix*gain*32767).astype("<i2")
