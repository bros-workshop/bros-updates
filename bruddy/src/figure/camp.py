"""Stationary hobbies. One breath is one phrase, with a common pose between phrases."""
from collections import deque
from math import cos, pi, sin
import secrets

import authored

from . import motion
from .beats import pulse, ramp
from .motion import ease, mix, setlimb


# A hobby can leave him standing or sitting back on his heels.
# Only visits to the original seat use the underlying terrain pose (None).
REST = {"feet": ("feet", "rest", 0), "knees": ("knees", "rest", 0), "sit": None}
# The first and last contact of each little story.
CONTACTS = {
    "read": ("knees", "feet"), "sack": ("feet", "feet"),
    "handheld": ("feet", "feet"), "phone": ("knees", "knees"),
    "snack": ("feet", "feet"), "tune": ("knees", "knees"),
    "hover": ("feet", "feet"), "stretch_out": ("knees", "knees"),
    "ponder": ("knees", "knees"),
}
PLAY = {"read": 12, "handheld": 14, "phone": 11, "snack": 13, "tune": 17}
RARE = {"sack": "miss", "hover": "catch", "ponder": "aha",
        "stretch_out": "cross", "handheld": "win"}


def rest_key(start, end, i):
    """Shift between supports in either direction, reusing planted frames."""
    if start == end or i <= 0:
        return REST[start]
    if i >= 6:
        return REST[end]
    if start == "feet" or end == "sit":
        start, end, i = end, start, 6-i
    return start, end, i


def pickup(name, i):
    # Hold the slow ends of the movement. Save the most samples for contact.
    if name in ("ponder", "stretch_out"):
        i = (1, 1, 3, 3, 5, 5, 7, 7, 9)[i-1]
    elif name in ("read", "tune", "phone") and i in (2, 8):
        i -= 1
    return name, "take", i


def frame(name, phrase, step, origin="sit", leave="sit"):
    """A schedule of existing contact poses, one key per desktop breath tick."""
    start, end = CONTACTS[name]
    ready = name, "take", 9
    if phrase == "take":
        if step <= 7:
            return rest_key(origin, start, step-1)
        if name == "sack" and step > 16:
            # Throw straight from the pickup into the first keep-up.
            return kicks("quick", step-16, 20)
        return pickup(name, min(step-7, 9))
    if phrase == "away":
        if step <= 9:
            return ready
        if step >= 22:
            return rest_key(end, leave, step-25)
        i = step-10
        # Separate puts and pickups only where the hands change jobs.
        if name == "read":
            return name, "set_down", min(8, 1+i*2//3)
        if name == "snack" and i >= 6:
            return name, "brush", (1, 2, 3, 2, 3, 4)[i-6]
        if name == "phone":
            return name, "pocket", min(7, 1+i*3//5)
        rate = 6 if name == "snack" else 12
        return pickup(name, max(1, 8-i*8//rate))
    if step in (1, 36):
        return ready
    if name == "sack":
        return kicks(phrase, step, 36)
    if phrase == "hold":
        n = min(step, 36-step)//8
        return (name, "aside", n) if n else ready
    if phrase in ("play", "slow") and name in PLAY:
        n = PLAY[name]
        i = (step-3)*n//(n+8) if phrase == "slow" else step-4
        return (name, "play", i) if 0 < i < n else ready
    if phrase == RARE.get(name):
        if phrase == "catch":
            if 12 <= step < 21:
                return name, phrase, step-11
            return ready
        else:
            i = min(step-6, 29-step, 6)
            if phrase == "win":
                i = step-8
            return (name, phrase, i) if 0 < i <= 6 else ready
    if name in ("hover", "stretch_out"):
        i = (step-2)//3
        if name == "stretch_out":
            i = min(i, 11-i)
        return (name, "aside", i) if 0 < i < 11 else ready
    # Let him hold a puzzled stare, then look back at his hands.
    i = min(5, (step-3)//2, (29-step)//2)
    if name == "phone" and 13 <= step <= 19:
        i = (5, 6, 7, 5, 6, 5, 5)[step-13]
    return (name, "aside", i) if i > 0 else ready


def kicks(phrase, step, duration):
    ready = "sack", "take", 9
    if phrase in ("hold", "aside"):
        i = min(2 if phrase == "hold" else 4, (step-2)//2, (29-step)//2)
        return ("sack", "aside", i) if i > 0 else ready
    if step <= 1 or step >= duration:
        return ready
    i = step-1
    if phrase == "quick" and i >= 7:
        i += 1
    if phrase == "miss" and 10 <= i < 20:
        return "sack", "miss", i-9
    return ("sack", "play", i) if i <= 19 else ready


def prop(name, x, y, layer="front", **params):
    return dict(prop=name, attach="ground", at=(x, y), layer=layer, params=params)


def grip(v, j, x, y, z=16):
    i = 24+20*j
    v[i+19], v[i+15], v[i+11] = x, y, z
    v[i+16:i+19] = (mix(v[i+12], x, .5)+(2*j-1)*6, min(v[i+13]-9, y-3), z*.55)


def support(name):
    v = motion.pose(0, 0, 0, 1)
    if name == "knees":
        v[4:6] = (1, 56)
        v[12:14], v[16:18] = (0, 10), (1, 31)
        for j, side in enumerate((-1, 1)):
            setlimb(v, j, (side*5, 10, 0), (side*17, 7, 7),
                    (side*7, 5, -6), 0, (1+side*9, 30, 2),
                    (side*19, 22, 7), (side*16, 14, 14))
    v[0] = .65
    return v


def bend(v, dip, lean=0):
    # Both heels stay planted. Let the knees give before the head follows.
    for k in (5, 13, 17, 25, 37, 45, 57):
        v[k] -= dip
    v[4] += lean
    v[16] += lean*.72
    for k in (24, 44):
        v[k+4] += dip*.48
        v[k+5] -= dip*.36
        v[k+12] += lean*.62
        v[k+17] -= dip*.45


def shift(body, start, end, i):
    if end == "rest":
        return dict(body, _camp=(support(start), 1))
    v = support(end)
    w = ease(i/6)
    if start == "knees":
        v[:] = mix(support(start)[:], v[:], w)
    lean = sin(pi*i/6)
    bend(v, 8*lean, 12*lean)
    v[9] -= .23*lean
    if start == "sit":
        # Draw the feet in one after the other, pushing off the back palm.
        v[52] += 12*lean
        v[53] += 5*lean
        v[43] -= 16*lean
        v[39] = mix(4, v[39], w)
    return dict(body, _camp=(v, w if start == "sit" else 1))


def stage(v, props, name, phrase, i):
    """Handle the prop at its actual size. Clip only what passes behind the lip."""
    if phrase == "brush":
        sweep = (0, .45, 1, .32, 0)[i]
        bend(v, 3*sweep, -3*sweep)
        for j, side in enumerate((-1, 1)):
            grip(v, j, side*(17-18*sweep), 24+10*sweep+side*3)
        v[10] = -.3
        return []
    if name == "hover":
        # Press down, arms swept back. The soles leave last and land first.
        push = ramp(i, 4, 9)
        v[:] = mix(support("feet")[:], v[:], push)
        dip = 13*pulse(i, 3.6, 1.52)
        bend(v, dip, .7*dip)
        for j, k in enumerate((24, 44)):
            v[k+9] = 5+13*ramp(i, 5, 9)
            v[k+19] += (2*j-1)*dip
            v[k+15] -= dip*.67
        return []
    if name in ("stretch_out", "ponder"):
        v[:] = mix(support("knees")[:], v[:], ease(i/9))
        v[5] -= 4*sin(pi*i/9)
        if name == "stretch_out":
            v[53] += 7*sin(pi*i/9)
        return props if i >= 7 else []
    putting = phrase in ("set_down", "pocket")
    end = 8 if phrase == "set_down" else 7
    w = 1-ease(i/end) if putting else ease(i/9)
    start = support(CONTACTS[name][int(putting)])
    held = v[67:72], v[84:88]
    v[:] = mix(start[:], v[:], w)
    if name == "tune":
        v[67:72], v[84:88] = held   # the board is whole from the start
    if name == "sack":
        # Scoop the bag off the outside of the shoe, straight into a toss.
        dip = sin(pi*w)
        bend(v, 19*dip, 15*dip)
        x, y = 30-5*dip, -13+52*ramp(i, 3, 9)
        v[67:72] = (2, x, y, 9, w*pi)
        grip(v, 1, x-3, max(4, y-8) if i > 3 else mix(24, 4, i/3))
        v[43] -= 11*dip
        return []
    item = props[-1]
    x, y = item["at"]
    p = item["params"]
    if name == "read":
        stool = props[0]
        stool["at"] = (-5, mix(-6, 26, ramp(w, .04, .8)))
        # Set it beside the stool with one hand, the other on the knee.
        if putting:
            x = mix(-27, x, w)
            y = mix(-12, y, ramp(w, .05, 1))
            p["tilt"] -= 22*(1-w)
            grip(v, 0, x+7-24*w**6, max(7, y-6, 23*(1-w)**5))
            grip(v, 1, 17, 24+17*w**4)
            p.pop("hand")
            bend(v, 19*sin(pi*w)**.7, -15*sin(pi*w))
        else:
            y = mix(-7, y, w)
            bend(v, -4*pulse(i, 7, .9), 6*sin(pi*w))
            for j in (0, 1):
                grip(v, j, x+18*(2*j-1), max(5, y-7))
    elif name == "phone":
        # The phone turns edge first, then sinks behind the hip.
        x = mix(15 if putting else 23, x, w)
        y = mix(-19, y, w)
        p["tilt"] += (30 if putting else -16)*(1-w)
        if putting:
            p["pocket"] = 1-w
        grip(v, 1, x-5, max(12 if putting else 5, y))
    elif name == "handheld":
        bend(v, 18*pulse(i, 3, 1.8)-3.8*pulse(i, 7, .88), 12*pulse(i, 3, 2))
        y = mix(-11, y, ramp(i, 2, 9))
        for j in (0, 1):
            grip(v, j, 18*(2*j-1), max(5, y, 24*(1-i/3)))
    elif name == "snack":
        dip = pulse(i, 3.3, 1.8)
        bend(v, 14*dip, -13*dip)
        x, y = mix(-26, x, w), mix(-32, y, ramp(i, 2, 9))
        grip(v, 0, x-7, max(5, y+10, 24*(1-i/3)))
        v[63] += 12*dip
    elif name == "tune":
        tip = sin(pi*w)
        x, y = x-12*tip, mix(-31, y, ramp(i, 1, 7))+10*tip
        p["tilt"] = -.45*tip
        # It comes up nose first, wheels out, and settles across his knees.
        rise = ramp(i, 1, 8)
        v[69] = mix(-52, v[69], rise)+7*sin(pi*rise)
        v[68] += 9*(1-rise)
        v[76] = 9*(1-ramp(i, 5, 9))
        v[85] += .62*(1-ramp(i, 3, 9))
        v[86] += .42*(1-ramp(i, 4, 9))
        # One hand to a rail, the other to the far truck. Neither reaches below the ledge.
        for j, at in enumerate(((-15, 0, 15.8), (24, 0, 16.3))):
            hx, hy, hz = on_board(v, *at)
            near = ramp(hy, -4, 8)*ramp(i, 1, 4)
            k = 24+20*j
            grip(v, j, mix(v[k+19], hx, near), max(5, mix(v[k+15], hy, near)), mix(v[k+11], hz, near))
    item["at"] = (x, y)
    for pr in props:
        pr["params"]["_lip"] = pr["at"][1]-(14*(1-w) if phrase == "pocket" else 0)
    return props


def sack(v, u, phrase):
    # Throw from the palm, lift on the instep, then take it back in the hand.
    # Two different arcs share their contacts. A quick set skips one hang tick.
    i = round(u*20)
    x, y = 30, 39
    if phrase == "aside":
        # Weigh the bag on the palm and glance toward the thread.
        x, y = 30+4*u, 39+9*u
        v[8:11] = (.32-.66*u, .27*u, -.23+.4*u)
        grip(v, 1, x-3, y-8)
    else:
        missed = phrase == "miss"
        if missed:
            i = 9+i
        a = min(1, max(0, (i-3)/8))
        b = min(1, max(0, (i-11)/9))
        if i <= 3:
            x, y = 30+2*i/3, 39-13*(i/3)**2
        elif i <= 11:
            x, y = 32+11*sin(pi*a), 26+184*a*(1-a)
        else:
            x, y = 32-2*b+7*sin(pi*b), 26+13*b+112*b*(1-b)
        if missed:
            # A toe slips past. Chase the short bounce, catch it on the
            # second hop and glance round to see if anyone noticed.
            x = (48, 52, 55, 53, 50, 47, 45, 41, 36, 32)[i-10]
            y = (46, 26, 9, 16, 17, 12, 10, 15, 25, 35)[i-10]
        scramble = ramp(i, 11, 15)-ramp(i, 16, 20) if missed else 0
        lift = max(0, (y-39)/33)
        step = ramp(i, 0, 3)-ramp(i, 12, 19)
        kick = ramp(i, 0, 3)-ramp(i, 4, 7)+ramp(i, 8, 11)-ramp(i, 12, 15)
        load = pulse(i, 1, .9)+pulse(i, 9, 1)
        spring = pulse(i, 4, .85)+pulse(i, 12, .85)
        bend(v, 5*load+3*spring-2*lift+15*scramble, -7*step+19*scramble)
        v[12] += -4*step+14*scramble
        v[52:54] = (10.4+7*step+6*kick+18*scramble, 5+8*kick)
        v[47] = .19*kick
        v[48:50] = (8+9*step+5*kick+13*scramble, 16+10*kick-2*scramble)
        v[8:11] = (.39-.74*pulse(i, 18, 1.1)*missed, -.14*step+.38*lift,
                   -.23+.62*lift-.13*scramble)
        spread = max(step, scramble)
        grip(v, 0, -18-19*spread+14*scramble, 23+22*spread+7*lift-10*scramble)
        release = ramp(i, 0, 2)-ramp(i, 16, 20)
        grip(v, 1, 27-7*release+23*scramble, 31-11*release-11*scramble)
    v[67:72] = (2, x, y, 9, 3*pi*u)
    return []


def on_board(v, x, y, z):
    """A point on the board in his hands, from its own axes to his. The same turns as workboard in props.glsl."""
    yaw, pitch, roll = v[84:87]
    x, y = x*cos(pitch)-y*sin(pitch), x*sin(pitch)+y*cos(pitch)
    x, z = x*cos(yaw)+z*sin(yaw), z*cos(yaw)-x*sin(yaw)
    y, z = y*cos(roll)-z*sin(roll), y*sin(roll)+z*cos(roll)
    return v[68]+x, v[69]+y, 21+v[76]+z


def tune(v, u, phrase):
    # The board lies wheels up across his lap, its painted side toward us. One
    # hand steadies the rail, the other flicks the top wheel. Then he bends
    # down until his eye is level with the axle and watches it run.
    playing = phrase == "play"
    wind = ramp(u, 0, .12)-ramp(u, .12, .24) if playing else 0
    flick = ramp(u, .14, .27)-ramp(u, .36, .58) if playing else 0
    look = u if phrase == "aside" else ramp(u, .32, .58)-ramp(u, .78, 1)
    v[1] = 0
    v[4:6] = (-3+13*look, 58-.6*look)
    v[8:12] = (.30+.08*look, -.20-.24*look, -.25-.05*look, 1-.40*look)
    v[12:14], v[16:18] = (-2, 7), (-3+6*look, 31-2.5*look)
    v[67:72] = 6, 1, 21.5-.6*look, 0, 0
    v[84:88] = -.10, .055+.09*look, -1.98, 1       # the far end comes up to his eye
    if playing:
        # Under half a mark between two drawings, or it would seem to turn back.
        left = 1-min(1, max(0, (u-.2)/.75))
        v[70] = 7.6*(1-left**1.8)-.35*wind
        v[71] = left**.7*ramp(u, .17, .28)
    wheel = on_board(v, 41, -7, 17)
    for j, side in enumerate((-1, 1)):
        x, y = v[16]+side*9, v[17]-1
        rail = on_board(v, -57, 0, 2)    # round its end
        hand = rail if not j else (wheel[0]-9+13*flick-3*wind, wheel[1]+8+2*wind, wheel[2]+4)
        setlimb(v, j, (side*5-2, 7, 2), (side*25-1, 9.5, 11), (side*12-1, 5, 19), 0,
                (x, y, 3), (mix(x, hand[0], .45)+side*7, mix(y, hand[1], .5)-2+11*j, 11+4*j), hand)
    return [dict(prop("trucks", 20, 5, spin=v[70]), flat=True)]


def phone(v, u, phrase):
    # The wrist sits behind the lower corner. Keep a strip of raised
    # forearm clear of both glass and chin, even under the code rain.
    glance = u if phrase == "aside" else 0
    laugh = max(0, (u-1)*2.5) if phrase == "aside" else 0
    glance = min(1, glance)
    thumb = pulse(u, .27, .08)+pulse(u, .72, .09) if phrase == "play" else 0
    scroll = ramp(u, .25, .46)+ramp(u, .67, .9) if phrase == "play" else 0
    x, y = 11+5*glance, 43-5*glance+3*thumb+3*laugh
    v[1] = 1
    v[4:6] = (-24+4*glance, 40+5*glance-5*laugh)
    v[8:12] = (.46-.53*glance, .43-.33*glance, .21+.12*glance, 1-.91*laugh)
    v[72] = .7*glance+.3*laugh
    v[12:14], v[16:18] = (-4, 7), (-14, 21+3*laugh)
    for j, side in enumerate((-1, 1)):
        setlimb(v, j, (-4+5*side, 7, -side*6), (12+12*j, 22-11*j, -side*6),
                (22+20*j, 5, -side*6), .06, (-14+side*8, 21+3*laugh, -side*5),
                (-32, 14, 8) if not j else (5+6*glance, 24, 13),
                (-38, 5, 13) if not j else (x-5, y-2, 16))
    return [prop("phone", x, y, scale=3.65, tilt=-12+14*glance, thumb=thumb, _scroll=2*scroll)]


def read(v, u, phrase):
    aside = phrase == 'aside'
    track, _ = authored.channels("plank_read", 1.2+3.4*u)
    swing = (track["knee_f"]+90)/26 if not aside else 0
    flick = 0 if aside else ramp(u, .24, .76)
    glance = ramp(u, .07, .42) if aside else 0
    v[1] = 1
    v[4:6] = (3-4*glance, 82+2*glance)
    v[8:12] = (.13+.24*(track["gaze_x"]-.55)+.29*glance-.18*sin(2*pi*u),
               -.11+.22*glance, -.28+.38*glance, .83+.17*glance)
    v[12:14], v[16:18] = (-5, 32), (-2, 54)
    for j, side in enumerate((-1, 1)):
        kick = (1-j)*swing
        setlimb(v, j, (-5+side*5, 32, -side*5), (5+17*j, 32, -side*6),
                (4+18*j+12*kick, 10+5*kick+3*j, -side*7), .2+.47*kick,
                (-2+side*9, 52, -side*4), (0, 0, 0), (0, 0, 0))
        turn = j*(flick-ramp(u, .76, 1)) if not aside else 0
        grip(v, j, 5+side*18-28*turn, 44+10*j*sin(pi*flick))
    return [prop("stool", -5, 26, "back"),
            prop("book", 5, 51, scale=2.9, tilt=-4, flick=flick, hand=(v[63]-5, 51-v[59]))]


def handheld(v, u, phrase):
    # The last obstacle takes his whole body. Once in a while he wins.
    steer = (ramp(u, .02, .25)-ramp(u, .29, .56)
             -ramp(u, .43, .65)+ramp(u, .72, .98)) if phrase == "play" else 0
    jump = sin(pi*ramp(u, .32, .67)) if phrase == "play" else 0
    study = u if phrase == "aside" else 0
    jolt = (-3, -6, 7, 5, -2, 0)[round(u*6)-1] if phrase == "win" else 0
    x, y = 7*steer, 37+4*jump+5*study+1.4*jolt
    bend(v, 4*abs(steer)-jolt, 12*steer)
    v[5] += 3*jump
    v[8:12] = (.08+.26*steer, -.42*steer+.34*study, -.31+.03*jolt, 1-.61*study)
    for j, side in enumerate((-1, 1)):
        grip(v, j, x+18*side, y+side*7*steer)
    press = pulse(u, .31, .08)+pulse(u, .64, .08) if phrase == "play" else 0
    return [prop("handheld", x, y, tilt=-.38*steer, jump=jump, press=press)]


def snack(v, u, phrase):
    stare = phrase == "aside"
    reach = ramp(u, 0, .23)-ramp(u, .71, .98)
    lift = ramp(u, .25, .47)-ramp(u, .54, .74)
    look = ramp(u, .29, .92) if stare else 0
    chew = 0 if stare else pulse(u, .56, .065)+.64*pulse(u, .77, .055)
    v[4:6] = (1+8*look, 75-5*chew)
    v[8:11] = (.1+.38*look, -.12+.32*look, -.26+.44*look)
    v[11] = 1-.92*chew
    v[67], v[84] = 5, .7*chew
    grip(v, 0, -18, 30)
    x, y = (19-17*look, 26+21*look) if stare else (19-27*reach+17*lift, 26+13*reach+17*lift)
    grip(v, 1, x, y)
    props = [prop("popcorn", -9, 20, scale=3.12)]
    if not stare and .24 < u < .56:
        props.append(prop("kernel", x-3, y+3, held=True))
    return props


def stretch_out(v, u, phrase):
    air = sin(pi*u)**2
    cross = u if phrase == "cross" else 0
    v[1] = 1
    v[4:6] = (-28+6*air, 46+7*air)
    v[8:11] = (.19+.17*air, .45+.19*air, .26+.15*air)
    v[12:14], v[16:18] = (-3, 7), (-22+4*air, 21+5*air)
    for j, side in enumerate((-1, 1)):
        setlimb(v, j, (-3+side*5, 7, -side*5), (18+7*j-7*j*cross, 9+7*j+6*j*cross, -side*7),
                (32+17*j-20*cross*j, 7+j*(9*cross+9*sin(pi*cross)), -side*7),
                .57+.34*air*j-.7*j*cross, (-21+side*8+4*air, 20+5*air, -side*5),
                (-41+16*j, 16+2*air, -side*6), (-51+13*j, 4, -side*7))
    return []


def ponder(v, u, phrase):
    track, _ = authored.channels("camp_ponder", 1.05+.75*u)
    tap = pulse(u, .4, .11)
    got_it = ramp(u, .36, .87) if phrase == "aha" else 0
    v[1] = 1
    v[4:6] = (5-10*u, 57+4*u+6*got_it)
    v[8:11] = (.21+.18*u, -.52+.96*u, .02+.37*u+.07*track["gaze_y"])
    v[12:14], v[16:18] = (0, 7), (3, 30+4*got_it)
    for j, side in enumerate((-1, 1)):
        setlimb(v, j, (side*5, 7, -side*4), (side*23, 12+6*j, -side*5),
                (side*7, 5, side*6), 0, (3+side*10, 30+4*got_it, -side*5),
                (-22+51*j, 23+9*j*got_it, 9),
                (-22, 12, 13) if not j else (20-9*u+5*tap+19*got_it, 40+4*u-6*tap+8*got_it, 19))
    return [prop("chin", v[63]-2, v[59]+1, tip=got_it)]


def hover(v, u, phrase):
    # Lean into a slow roll. Hands paddle a quarter-cycle apart. Sometimes
    # he loses altitude, catches himself with a flap and checks the floor.
    track, _ = authored.channels("float_hover", 3.6*u)
    catch = phrase == "catch"
    sag = (2, 9, 18, 21, 14, 5, -2, -2, 0)[round(u*9)-1] if catch else 0
    flap = (0, 5, 15, 24, 18, -6, -12, -7, 0)[round(u*9)-1] if catch else 0
    bob = sin(pi*u)**2
    roll = .33*sin(2*pi*u)
    lag = sin(pi*(u-.09))**2-sin(.09*pi)**2
    v[4:6] = (1-23*roll, 86+4*bob-sag)
    v[8:11] = (.15+roll, -.08+1.3*roll, .27*track["gaze_y"]-.02*sag)
    v[12:14], v[16:18] = (12*roll, 41+5*bob-sag), (1-7*roll, 61+5*bob-sag)
    for j, side in enumerate((-1, 1)):
        paddle = sin(2*pi*u) if j else sin(pi*u)**2
        setlimb(v, j, (12*roll+side*5, 41+5*bob-sag, -side*4),
                (4+24*roll+side*8, 30+5*lag-.67*sag, -side*5),
                (-3+32*roll+side*9, 18+5*lag-.54*sag, -side*5), -.73+.14*lag+roll+.03*sag,
                (1+side*9-7*roll, 60+4*bob+side*9*roll-sag, -side*5),
                (side*(17+6*paddle+flap*.57), 48+6*bob+side*13*roll-sag, -side*5),
                (side*(21+10*paddle+flap*.74), 36+7*bob+side*18*roll-sag+flap, -side*6))
    return []


ROUTINES = {"read": read, "sack": sack, "handheld": handheld, "phone": phone, "snack": snack, "tune": tune}
ACTIVITIES = tuple(ROUTINES)
QUIET_ACTIVITIES = ("read", "phone")
RESTS = {"stretch_out": stretch_out, "hover": hover}
ROUTINES.update(RESTS, ponder=ponder)


def perform(body, key):
    name, phrase, i = key
    if name in REST:
        return shift(body, name, phrase, i)
    staging = phrase in ("take", "set_down", "pocket", "brush")
    if staging:
        u = 0
    elif phrase == "play":
        u = i/(20 if name == "sack" else PLAY[name])
    elif phrase in ("miss", "catch"):
        u = i/(20 if name == "sack" else 9)
    elif phrase in RARE.values():
        u = i/6
    else:
        u = i/{"sack": 4, "hover": 11, "stretch_out": 11}.get(name, 5)
    v = motion.pose(0, 0, 0, 1)
    props = ROUTINES[name](v, u, phrase)
    if staging and (phrase != "take" or i < 9):
        props = stage(v, props, name, phrase, i)
    if name == "hover":
        height = max(0, min(v[33], v[53])-5)
        v[66] = ramp(height, 0, 10)
        if height:
            props.append(prop("hover_shadow", 0, 1, "back", height=height))
    breath = sin(pi*u)**2
    v[5] += 1.8*breath
    v[17] += 1.1*breath
    v[0] = .65+.19*sin(2*pi*u)
    v[11] *= 1-.91*pulse(u, .78, .045)
    return dict(body, _camp=(v, 1), _props=props)


class Routine:
    """Borrow existing breath ticks. No movement or speech waits for a hobby."""

    def __init__(self):
        self.last = self.last_rest = None
        self.bag = []
        self.on_ac = None
        self.cancel()

    def cancel(self):
        self.current = None
        self.origin = self.leave = "sit"
        self.queue = deque([None, None])

    def next_breath(self, on_ac):
        if not self.queue:
            self.plan(on_ac)
        self.current = self.queue.popleft()
        if self.current:
            name, phrase = self.current
            if phrase == "take":
                self.origin = self.leave
            if phrase == "away":
                # Go directly from one activity to the next. Only fold
                # into the old seat when he actually plans to stay there.
                sitting = self.queue and self.queue[0] is None
                self.leave = "sit" if sitting else CONTACTS[name][1]

    def plan(self, on_ac):
        # Draw without replacement, including at the boundary of two bags.
        if not self.bag or self.on_ac != on_ac:
            self.on_ac = on_ac
            self.bag = list(ACTIVITIES if on_ac else QUIET_ACTIVITIES)
            if not authored.is_authored("plank_read"):
                self.bag.remove("read")
                if not on_ac:
                    self.bag.append("tune")
        name = secrets.choice([item for item in self.bag if item != self.last])
        self.bag.remove(name)
        self.last = name
        self.queue.append((name, "take"))
        count = 11+secrets.randbelow(7) if on_ac else 6+secrets.randbelow(4)
        pause = 0
        plays = 0
        special = RARE.get(name) if on_ac and not secrets.randbelow(3) else None
        for turn in range(count):
            if pause:
                phrase = "hold"
                pause -= 1
            else:
                aside = plays == 2 or (plays == 1 and not secrets.randbelow(2))
                phrase = "aside" if aside else "play"
                if special and turn >= count//2:
                    phrase, special = special, None
                elif not aside and secrets.randbelow(2):
                    phrase = "quick" if name == "sack" else "slow"
                plays = 0 if aside else plays+1
                pause = secrets.randbelow(3 if name == "snack" else 2)
                if not on_ac:
                    pause += 2
            self.queue.append((name, phrase))
        self.queue.append((name, "away"))

        choices = [None, "stretch_out"]
        if on_ac and authored.is_authored("float_hover"):
            choices.append("hover")
        if on_ac and authored.is_authored("camp_ponder"):
            choices.append("ponder")
        rest = secrets.choice([item for item in choices if item != self.last_rest])
        self.last_rest = rest
        if rest:
            self.queue.append((rest, "take"))
            count = 2+secrets.randbelow(3)
            # Save the final thought for the usual camp completion cue.
            slots = count-1 if rest == "ponder" else count
            surprise = secrets.randbelow(slots) if on_ac and not secrets.randbelow(4) else None
            for turn in range(count):
                phrase = RARE[rest] if turn == surprise else "aside"
                if rest == "ponder" and turn == count-1 and phrase == "aside":
                    phrase = "look"
                self.queue.append((rest, phrase))
            self.queue.append((rest, "away"))
        if not rest or not on_ac:
            self.queue.extend([None]*((3+secrets.randbelow(4) if not rest else 1)+(0 if on_ac else 8)))

    def tile(self, step):
        if self.current:
            return frame(*self.current, step or 36, self.origin, self.leave)
