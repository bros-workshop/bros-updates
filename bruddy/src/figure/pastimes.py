"""Little Bro's occasional business on a quiet strip of floor."""
from math import cos, exp, pi, sin
from . import dismount, stance
from .motion import ease, mix, setlimb

LENGTH = {"last_inch": 2.7, "shoe": 5.2, "kickturn": 10.6, "dim": 3.8}


def ramp(t, a, b):
    return ease((t-a)/(b-a))


def bump(t, at, width):
    return exp(-((t-at)/width)**2)


def push(v, t):
    plant = ramp(t, 0, .3)-ramp(t, 1.3, 1.6)
    load = ramp(t, .28, .68)-ramp(t, 1.23, 1.47)
    check = ramp(t, 1.27, 1.56)-ramp(t, 1.72, 1.88)
    dust = ramp(t, 1.64, 1.83)-ramp(t, 2.22, 2.39)
    clap = bump(t, 1.89, .068)+bump(t, 2.14, .068)
    nod = bump(t, 2.49, .096)
    v[4:6] = [.8+4*plant-4*check, 74.4-6*load-4*nod]
    v[8:11] = [.17+.23*plant+.27*check, .16*check-.14*load-.2*nod, -.24*dust]
    v[11] = 1-.53*load
    v[12:14] = [-8*plant, 28.5-6*load]
    v[16:18] = [.8+3.5*plant, 48.5-5*load]
    v[81:83] = [.58*load, .15*load]
    v[76:80] = [(t-1.12)*2, 0, 0, float(1.12 < t < 2.11)]
    for j, i in enumerate((24, 44)):
        slip = bump(t, .7+.13*j, .11)+bump(t, 1.12+.08*j, .09)
        side = 2*j-1
        foot = mix(v[i+8], -20+14*j-8*slip, plant)
        v[i] -= 8*plant
        v[i+1] = v[13]
        v[i+4] = mix(v[i+4], -11+16*j-4*slip, plant)
        v[i+5] -= 4*load
        v[i+8] = foot
        v[i+12] = mix(v[i+12], 5+side*2, plant)
        v[i+13] = v[17]-1.6
        v[i+16] = mix(v[i+16], 15, plant)
        v[i+17] = mix(v[i+17], 35+4*j, plant)
        v[i+19] = mix(v[i+19], 29, plant)
        v[i+15] = mix(v[i+15], 39+10*j, plant)
        v[i+11] = mix(v[i+11], 12, plant+dust)
        v[i+19] = mix(v[i+19], 5+side*(13-9*clap), dust)
        v[i+15] = mix(v[i+15], 30+side*(3-5*clap), dust)


def shoe(v, t):
    down = ramp(t, .5, 1.1)-ramp(t, 4.49, 5.01)
    look = ramp(t, 0, .36)-ramp(t, 4.94, 5.2)
    tap = bump(t, 5.03, .059)
    cross = ramp(t, 1.1, 1.54)-ramp(t, 1.63, 1.96)
    tight = ramp(t, 1.84, 2.24)-ramp(t, 2.29, 2.62)+ramp(t, 3.57, 3.94)-ramp(t, 4, 4.2)
    loop = 2*pi*ramp(t, 2.47, 3.55)
    pat = bump(t, 4.19, .056)+bump(t, 4.39, .056)
    v[4:6] = [.8+12*down, 74.4-20*down-2*look+1.8*tight]
    v[8:11] = [.17+.16*look, -.19*look, -.37*look]
    v[11] -= .4*tight
    v[12:14] = [-5*down, 28.5-15*down]
    v[16:18] = [.8+7*down, 48.5-19*down]
    v[81] = .71*down
    v[76:80] = [(t-3.69)*2, 0, 0, float(3.69 < t < 4.64)]
    for j, side in enumerate((-1, 1)):
        x = 18+side*(5-9*cross+10*tight)+j*5*(cos(loop)-1)
        y = 13+4*tight+4*j*cross+5*j*sin(loop)+j*(6*ramp(t, 4, 4.1)-6*pat)
        setlimb(v, j, (-5+4*side, 13.5, -side*4), (3 if j else -11, 20 if j else 5, -side*6),
                (15 if j else -23, 5, -side*5), 0,
                (7+side*7, 28, side*4), (11+side*12, 17, 12), (x, y, 17-4*j), down)
    v[47] = .43*tap
    v[53] += 3*tap


def dim(v, t):
    squint = ramp(t, 0, .42)-ramp(t, .63, .88)
    lift = ramp(t, .59, 1)-ramp(t, 3.22, 3.64)
    turn = sum(bump(t, at, .076) for at in (1.22, 1.54, 1.9, 3.1))
    nod = bump(t, 3.62, .093)
    v[8:11] = [.17+.26*lift, -.14*lift-.15*nod, -.29*squint-.15*lift-.26*nod]
    v[5] -= 2*squint+3*nod
    v[11] = (1-.62*squint)*(1-bump(t, 2.48, .079))
    v[60:63] = mix(v[60:63], (24, 43, 7), lift)
    v[63] = mix(v[63], 22+4*turn, lift)
    v[59] = mix(v[59], 60+5*turn, lift)
    v[83] = (int(t >= 1.28)+int(t >= 1.6)+int(t >= 1.97)-int(t >= 3.16))/3


def run(t):
    """Four lengths with a planted pivot between adjacent coasts."""
    return min(3, int(max(0, t-.45)/2.6))


def progress(t):
    leg = run(t)
    u = t-.45-leg*2.6
    f = ramp(u, 0, 1.8)
    return f if leg % 2 == 0 else 1-f


def kickturn(v, t, away=1):
    """There and back on the one line. He and the board come round together, so half the time his back is to us."""
    leg = run(t)
    u = t-.45-leg*2.6
    side = 1 if leg%2 == 0 else -1
    pivot = leg < 3
    yaw = ramp(u, 1.92, 2.38) if pivot else 0
    shoulder = ramp(u, 1.8, 2.26) if pivot else 0
    pitch = .43*(ramp(u, 1.68, 1.94)-ramp(u, 2.34, 2.54)) if pivot else 0
    load = pitch/.43
    push = ramp(u, .05, .32)-ramp(u, .56, .95)
    launch = ramp(t, .15, .6)-ramp(t, 10.1, 10.45)
    hop = ramp(t, .08, .26)-ramp(t, .36, .6)+ramp(t, 9.95, 10.1)-ramp(t, 10.15, 10.4)
    axis, depth = side*cos(pi*yaw), sin(pi*yaw)
    torso = side*cos(pi*shoulder)
    chest = torso, sin(pi*shoulder)
    tail = side*(1-2*ramp(u, 2.09, 2.56)) if pivot else side
    square = 1-.8*push
    hip = 38.5+6*load-5*push
    lean = (5+6*push-11*load)*torso
    v[1] = launch
    v[4:6] = mix(v[4:6], (lean*1.4, hip+42-6*push), launch)
    behind = max(0., -away*torso)       # his back is to us, so he looks further round
    v[8] = mix(.17, (.44+.14*behind)*torso, launch)
    v[9] = -.15*push*side+.12*load*torso
    v[12:14] = mix(v[12:14], (-11*axis*load, hip), launch)
    v[16:18] = mix(v[16:18], (lean, hip+18-5*push), launch)
    v[66:69] = [launch, 3, t*80]
    v[77] = launch
    v[80] = (1-tail)/2*(1-ramp(t, 10.12, 10.5))
    v[84:88] = [axis, depth, pitch, 1]
    gone = 1-(t-.08)/.42 if t < .5 else (t-10.02)/.42
    if gone > 0:
        dismount.show(v, *dismount.spine(v[16], min(1, gone), way=side), cut=dismount.UP, short=1.)
        if gone >= 1:
            v[67] = 0

    def spot(along, across, way=chest):
        return along*way[0]-away*across*way[1], along*way[1]+away*across*way[0]
    for j, sign in enumerate((-1, 1)):
        kick = push*(1-j)
        # Back over the tail to lift the nose. The pushing foot steps down beside the board.
        along = (stance.FRONT if j else stance.BACK)-6*load
        (x, y, z), way = stance.planted(along, (1.26-.7*push if j else 1.42*(1-kick)), away, (axis, depth), pitch)
        beside = 21 if away*axis > 0 else -28       # nearer to us, or on the far side of the board
        gx, gz = spot(-20, abs(beside), (axis, depth))
        x, z = mix(x, gx, kick), mix(z, gz, kick)
        y = mix(y, 4.4 if gz > 0 else 5.4, kick)+36*kick*(1-kick)
        stance.point(v, j, mix(stance.STANDING[2*j:2*j+2], way, launch))
        arm = 11+15*load+9*push
        hx, hz = spot(sign*4.4, mix(-5*sign, -1.5*sign, square)+(2 if beside > 0 else 11)*kick)
        kx, kz = spot(sign*(9+5*load)-8*kick, mix(mix(3, 6, square), abs(beside)-1, kick))
        sx, sz = spot(sign*7.6, -3.4*sign)
        ex, ez = spot(sign*(7+arm*.62), -5*sign)
        px, pz = spot(sign*(7+arm), -6*sign)
        setlimb(v, j, (-11*axis*load+hx, hip, hz), (-5*axis*load+kx, (hip+y)*.5+(4 if j else 5)*load, kz), (x, y, z), pitch*axis,
                (lean+sx, hip+16-5*push, sz), (lean+ex, hip+4+load*7, ez),
                (lean+px, hip-6+load*16+sign*4*push, pz), launch)
        for k, much in ((1, 9), (5, 14), (9, 17), (13, 9), (17, 9), (15, 9)):
            v[24+20*j+k] += much*hop
    for k in (5, 13, 17):
        v[k] += 9*hop
