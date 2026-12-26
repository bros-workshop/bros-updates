"""A divider is the zero plane. Keep the light, palms and soles on it."""
from math import cos, exp, hypot, pi, sin

from . import dismount, stance
from .motion import board, distance, ease, mix, pose, setlimb, sit

MOUNT = 1.03        # he hops on before the ride's own clock starts
RIDE = MOUNT+dismount.DONE
LEDGE = 400.        # his short ride along the top of a window, at 96 px
NAMES = {"surface", "rail_sit", "balance", "line_hop", "crawl", "longboard", "climb_box", "slide", "stroll", "umbrella", "bounce"}


def ramp(t, start, end):
    return ease((t-start)/(end-start))


def perch(t, head, scale):
    """Turn the knees toward the free end and plant both hands behind."""
    v = sit(min(t, 1.84), head, scale, 0)
    f = ramp(t, .7, 1.52)
    v[4] -= 10*f
    v[16] -= 8*f
    v[8] += .07*f
    v[12] -= 1.5*f
    for j, i in enumerate((24, 44)):
        v[i+4:i+7] = mix(v[i+4:i+7], (8+17*j, 5.5, 13-9*j), f)
        v[i+8:i+11] = mix(v[i+8:i+11], (5+22*j, -15+3*j, 13-9*j), f)
        v[i+3] = mix(v[i+3], -.24+.44*j, f)
        v[i+12] -= 8*f
        v[i+16] -= (9+17.5*j)*f
        v[i+19] = mix(v[i+19], -42+16*j, f)
        v[i+11] = mix(v[i+11], 11-13*j, f)
    swing(v, 0, f, base=True)
    return v


def swing(v, phase, amount=1, *, base=False):
    # One lazy swing per breath, with the other ankle following. The contact runs along the thighs.
    v[9] += .12*sin(2*pi*phase)
    v[4] -= 2.8*sin(2*pi*phase)
    v[10] -= .18*sin(2*pi*phase)
    for j, i in enumerate((24, 44)):
        a = .69*sin(2*pi*phase+j*.84)
        # The first frame of a cached breath already contains the resting swing.
        previous = 0 if base else .69*sin(j*.84)
        v[i+8] += amount*19*(sin(a)-sin(previous))
        v[i+9] += amount*19*(cos(previous)-cos(a))
        v[i+3] += amount*.74*(a-previous)


def balance(t, head, scale, cycles, length):
    t = hesitate(t, .72+.52*1.12*cycles, .20)
    stride = 1.12*cycles
    u = min(1, max(0, (t-.72)/stride))
    phase = u*cycles
    open_arms = ramp(t, .29, .79)-ramp(t, stride+.81, stride+1.38)
    on_line = ramp(t, .49, .73)-ramp(t, stride+.72, stride+1.09)
    v = pose(0, 0, head, scale)
    walk = pose(phase, 1, head, scale)
    for i in (24, 44):
        walk[i+8] *= length/(cycles*82)
    v[1] = on_line
    v[4:64] = mix(v[4:64], walk[4:64], on_line)
    tip = (.27*sin(2*pi*phase)+.65*sin(3*pi*u))*open_arms
    # One real scare. His arms overshoot on the correction a step later.
    tip += -.86*exp(-((u-.52)/.052)**2)+.67*exp(-((u-.60)/.045)**2)
    v[0] = t
    v[8] = .17+.34*(ramp(t, .04, .22)-ramp(t, stride+.87, stride+1.32))
    v[10] = -.29*(ramp(t, .18, .38)-ramp(t, .78, 1.21))-.12*open_arms
    v[9] += .32*tip
    v[4] -= 13*tip
    v[16] -= 9.5*tip
    for i, side in ((24, -1), (44, 1)):
        shoulder = v[16]+side*9
        v[i+12] = mix(v[i+12], shoulder, open_arms)
        v[i+16:i+19] = mix(v[i+16:i+19], (shoulder+side*15, v[17]-5+side*8*tip, side*6), open_arms)
        v[i+19] = mix(v[i+19], shoulder+side*31, open_arms)
        v[i+15] = mix(v[i+15], v[17]-3+side*16*tip, open_arms)
    return v


def hop(t, head, scale, flight):
    v = pose(t, 0, head, scale)
    land = .95+flight
    air = sin(pi*min(1, max(0, (t-.95)/flight)))
    dip = ramp(t, .46, .79)-ramp(t, .81, .95)+1.72*(ramp(t, land, land+.12)-ramp(t, land+.21, land+.45))
    wobble = max(0, t-land-.1)
    sway = sin(wobble*8.7)*exp(-1.65*wobble)*(1-ramp(wobble,.65,.94))
    v[66] = min(1, air*5)
    v[8] = .18+.34*(ramp(t, .01, .19)-ramp(t, land+.37, land+.87))
    look = ramp(t, .05, .34)-ramp(t, .69, .93)
    v[10] = -.52*look-.22*air
    v[8] -= .22*look
    v[4] += 20*look
    v[5] -= 8*look
    v[9] -= .42*look
    v[16] += 11*look
    v[9] += -.18*dip+.4*sway
    v[4] += 7*dip-21*sway
    v[16] += 5*dip-15*sway
    for k in (5, 13, 17, 25, 37, 45, 57):
        v[k] -= 11*dip
    # The flame and hands follow the impact by a frame.
    late = t-1/24
    v[82] += .28*(ramp(late, land, land+.12)-ramp(late, land+.21, land+.45))
    catch = ramp(late, land-.11, land+.19)-ramp(late, land+.58, land+.96)
    for i, side in ((24, -1), (44, 1)):
        v[i+12] += 11*look-12*sway
        v[i+4] += 10*dip+8*air
        v[i+5] += (11+5*side)*air-4*dip
        v[i+9] += (9+6*side)*air
        v[i+8] += (9+8*side)*air
        v[i+3] += .65*side*air
        for k, amount in ((16, .6), (19, 1)):
            v[i+k] += amount*(side*(16*air+19*catch)-6*dip)
        v[i+19] -= 11*look
        v[i+15] += 27*air+21*catch+22*side*sway-7*dip
        v[i+17] += 11*air+10*catch+12*side*sway-9*dip
    return v


def hesitate(t, at, delay):
    return t-min(delay, max(0, t-at))


def crawl(t, opt, head, scale):
    """Opposite palm and knee travel as a pair. One mitten tests the lip."""
    v = pose(0, 0, head, scale)
    u = crawl_progress(t, opt)
    load = ramp(t, .37, 1.15)
    peek = ramp(t, opt["run"]+1.43, opt["run"]+2.09)
    v[82] = -.23*(load-ramp(t, opt["run"]+1.55, opt["run"]+2.43))
    tuck = sin(pi*load)
    cycle = u*opt["cycles"]
    bob = 1.9*sin(4*pi*cycle)
    v[0], v[1], v[65] = t, load, load
    v[4:6] = mix(v[4:6], (17+17*peek, 45+bob-16*peek), load)
    v[4] += 6*tuck
    v[8:11] = (.21+.26*ramp(t, .03, .19)-.17*peek, -.27*load-.34*peek,
               -.31*(ramp(t, .15, .37)-ramp(t, .7, 1.29))-.44*peek)
    v[11] = 1-exp(-((t-1.02)/.07)**2)
    v[12:14] = mix(v[12:14], (-18+4*peek, 22-bob+2*peek), load)
    v[16:18] = mix(v[16:18], (12+7*peek, 24+bob-5*peek), load)
    for j, side in enumerate((-1, 1)):
        def reach(p):
            # The stance foot has zero world velocity for over half a cycle.
            phase = p%1
            swing = max(0, (phase-.54)/.46)
            return opt["stride"]*(.27-phase+ease(swing)), sin(pi*swing)**2
        x, lift = reach(cycle+j*.5)
        hx, high = reach(cycle+(1-j)*.5)
        hip = (v[12]+2*side, v[13], side*7)
        knee = (-17+x, 5.2+11*lift, side*8)
        foot = (-35+.85*x, 5+8*lift, side*8)
        sh = (v[16]+3*side, v[17], side*7)
        hand = (28+hx-6*peek, 2.8+12*high, side*9)
        elbow = ((sh[0]+hand[0])/2-5-5*peek, (sh[1]+hand[1])/2+2, side*8)
        setlimb(v, j, hip, knee, foot, -.13*lift, sh, elbow, hand, load)
    return v


def crawl_progress(t, opt):
    # A false start on the first reach, then keep going to the far corner.
    return min(1, max(0, (hesitate(t, 1.41, .17)-1.18)/opt["run"]))


def ride(t, opt, head, scale):
    # Plant the push foot in the same coordinates as the turning wheels.
    clock = t-MOUNT
    path = dismount.Path(opt["length"], opt.get("girth", 10.7), opt.get("walk"), opt.get("still", False))
    side = opt.get("side", 1)
    if clock > dismount.BRAKE+.22:
        v = pose(clock, 1, head, scale)     # nothing of the ride is left in the picture
        dismount.off(v, clock, path, side, opt.get("girth", 10.7), opt.get("calm", False))
        return v
    v = board(max(0., clock), head, scale, 0, side)
    run = path.board(max(0., clock))
    v[68] = run
    lean = sin(2*pi*min(1, max(0, (clock-2.75)/2.1)))
    v[4] += 10*lean
    v[9] += -.25*lean
    v[12] -= 5*lean
    v[16] += 7*lean
    v[82] -= .22*v[77]
    v[7] += .27*v[77]
    for i in (24, 44):
        v[i] -= 5*lean
        v[i+12] += 7*lean
        v[i+16] += 8*lean
        v[i+19] += 10*lean
        v[i+15] += (1 if i==24 else -1)*14*lean
    push = ramp(clock, .43, .65)-ramp(clock, 1.31, 1.63)
    push2 = ramp(clock, 1.9, 2.08)-ramp(clock, 2.46, 2.81)

    def adjust(at):
        return path.board(at)-distance(at)
    v[32] -= adjust(min(clock, 1.31))*push+(adjust(min(clock, 2.46))-adjust(2.08))*push2
    if clock > dismount.BRAKE-.12:
        dismount.off(v, clock, path, side, opt.get("girth", 10.7), opt.get("calm", False))
        return v
    # He hops, and it comes down his back and out under both feet.
    load = ramp(t, .34, .98)
    away = 1-min(1, max(0, (t-.36)/.5))
    dismount.show(v, *dismount.spine(.8, away), cut=dismount.UP if away else 0, short=float(away > 0))
    if load < 1:
        neutral = pose(0, 0, head, scale)
        crouch = ramp(t, .16, .34)-ramp(t, .34, .48)
        hop = ramp(t, .34, .54)-ramp(t, .72, .98)
        neutral[8] += .32*ramp(t, .04, .2)
        neutral[10] -= .24*ramp(t, .12, .31)
        v[4:64] = mix(neutral[4:64], v[4:64], load)
        v[88:92] = mix(stance.STANDING, v[88:92], load) if load else [0]*4
        for k in (5, 13, 17, 37, 57, 41, 61, 39, 59):
            v[k] += 13*hop-4*crouch
        for k in (29, 49):
            v[k] += 17*hop-2*crouch
        for k in (33, 53):
            v[k] += 21*hop
        v[1] = v[66] = load
        if away == 1:
            v[67] = 0
    return v


def wall_clock(t, opt):
    # Keep the hands and the body on the same clock, even during the slip.
    if opt["down"]:
        pull = 1-ramp(t, .61, 1.88)
        slip = max(0, t-1.88)
        u = min(1, hesitate(slip, .48, .19)/opt["run"])
        return 1-u**1.54, pull
    u = max(0, min(1, (hesitate(t, .93+opt["run"]*.6, .23)-.93)/opt["run"]))
    u -= .88*sin(4*pi*u*opt["cycles"])/(4*pi*opt["cycles"])
    return u, ramp(t, 1.16+opt["run"], 2.64+opt["run"])


def hang_drop(name,t,opt,height):
    if name not in ("climb_box","slide"):
        return 0
    _, over = wall_clock(t,opt)
    return round(height*.21*sin(pi*over))


def lip_pose(u, down, head, scale):
    """Hold the corner fixed while the body rolls around its two palms."""
    v = pose(0, 0, head, scale)
    x = 32-64*u
    y = 48*(1-u)
    elbow = ramp(u, .04, .32)
    hook = ramp(u, .29, .56)
    roll = ramp(u, .51, .78)
    stand = ramp(u, .74, 1)
    pelvis = -11+4*hook+30*roll
    hip = -31+12*elbow+19*hook+12*roll
    chest = -10+16*elbow+15*hook+4*roll
    forward = -11+13*elbow+14*hook+10*roll
    if down:
        # Turn onto the belly from a brief seat on the edge.
        sitting = ramp(u,.55,.74)-stand
        hip -= 6*sitting
        forward -= 14*sitting
        chest += 5*sitting
    v[1] = 1
    v[66] = 1-roll
    v[12:14] = (x+pelvis, y+hip)
    v[16:18] = (x+forward, y+chest)
    v[4:6] = (x+forward+4, y+chest+24)
    v[8:11] = (.35, -.26*hook, -.3*hook if not down else -.43)
    for j, side in enumerate((-1, 1)):
        press = ramp(u, .03+j*.14, .24+j*.14)
        knee = hook if j else roll
        foot = ramp(u,.56+.10*(1-j),.75+.13*(1-j))
        palm = (x+7+13*j, y+2.8, side*7)
        arm = (x+forward+side*5, y+chest, side*6)
        el = (x+mix(-12,4+j*8,press), y+mix(-9,4,press)+6*hook, side*7)
        joint = (x+pelvis, y+hip, side*6)
        kn = (x+mix(-9,9+14*roll,knee), y+mix(-32+10*elbow,5,knee)+6*sin(pi*knee), side*6)
        toe = (x+mix(-15,29+10*side,foot), y+mix(-43+16*elbow,5,foot)+8*sin(pi*foot), side*6)
        setlimb(v,j,joint,kn,toe,-.35*(1-foot),arm,el,palm)
    neutral = pose(0,0,head,scale)
    v[1:] = mix(v[1:],neutral[1:],stand)
    return v


def wall(t, opt, head, scale):
    v = pose(0, 0, head, scale)
    v[0] = t
    u, over = wall_clock(t, opt)
    down = opt["down"]
    look = ramp(t, .05, .39)-ramp(t, .61, 1.03)
    if down:
        v[4] -= 13*look
        v[9] += .4*look
        v[8] -= .58*look
        v[10] -= .45*look
    else:
        v[10] += .38*look
        v[9] += .19*look
    land = t-2.07-opt["run"]
    weight = (ramp(t, .61, .91)-ramp(land, 0, .57)) if down else ramp(t, .37, .93)
    if weight <= 0:
        return v
    phase = u*opt["cycles"]
    slip = exp(-((t-1.04-opt["run"]*.6)/.12)**2) if not down else exp(-((t-2.47)/.13)**2)
    swing = sin(2*pi*phase) if not down else sin(pi*u)
    w = pose(0, 0, head, scale)
    w[1] = w[66] = 1
    w[12:14] = (-4-7*slip, 25-4*slip)
    w[16:18] = (2+4*swing, 43-4*slip-3*cos(4*pi*phase))
    w[4:6] = (-3+3*swing, 70-6*slip-4*cos(4*pi*phase))
    w[8:11] = (.43, -.11*swing, -.34 if down else .31)
    for j, side in enumerate((-1, 1)):
        p = (phase+.5*j)%1
        step = ramp(p, .58, 1)
        lift = sin(pi*step)
        dy = opt["stride"]*(.29-p+step)
        grip = (28-12*lift, 43+dy, 7*side)
        toe = (20-12*lift, 17+dy, -7*side)
        if down:
            grip = (29, 48+side*14-8*slip, 7*side)
            toe = (20 if j else -3-11*swing, 15+8*side, -7*side)
        setlimb(w, j, (-4, 25, -6*side), (12-7*lift, 26+side*6, -7*side), toe, -.42,
                (w[16]+3*side, 43, 7*side), (11-7*lift, grip[1]-12, 9*side), grip)
    hang = ramp(u, .89, 1)
    if hang:
        lip = lip_pose(over,down,head,scale)
        w[1:] = mix(w[1:], lip[1:], hang)
    if down and land > -.21:
        landing = hop(.95+.5+max(0, land), head, scale, .5)
        w[1:] = mix(w[1:], landing[1:], ramp(land, -.21, 0))
    v[1:] = mix(v[1:], w[1:], weight)
    return v


def umbrella(t, opt, head, scale):
    v = pose(t, 0, head, scale)
    run = opt["flight"]
    land = 1.12+run
    glance = ramp(t,.09,.43)-ramp(t,.67,1.12)
    lift = ramp(t,.56,1.19)-ramp(t,land+.29,land+1.01)
    open_up = ramp(t,.76,1.3)-ramp(t,land+.28,land+.87)
    u = min(1,max(0,(t-1.12)/run))
    sway = sin(2*pi*u)*sin(pi*u)
    catch = exp(-((t-1.38)/.13)**2)
    v[4] += 13*glance-5*lift+7*sway
    v[5] -= 10*lift+6*glance
    v[8:11] = (.32,-.36*glance+.19*sway,-.44*glance-.17*lift+.47*catch)
    v[66] = min(1,8*sin(pi*u))
    v[67:70] = (4,open_up,sway)
    v[81] = .35*lift
    for j,i in enumerate((24,44)):
        side = 1-2*j
        v[i+8] += (12*side-10*sway)*sin(pi*u)
        v[i+9] += (6+4*side)*sin(pi*u)
        v[i+4] += (10+5*side)*lift
        v[i+3] += side*.5*sin(pi*u)
        v[i+13] -= 7*lift
        v[i+16] = mix(v[i+16], 19 if j else -21, lift)
        v[i+17] = mix(v[i+17], 33 if j else 38, lift)
        v[i+19] = mix(v[i+19], 24 if j else -30, lift)
        v[i+15] = mix(v[i+15], 48 if j else 35+7*sway, lift)
    v[17]-=7*lift
    squash = ramp(t,land,land+.13)-ramp(t,land+.17,land+.52)
    for k in (5,13,17,25,37,45,57):
        v[k]-=10*squash
    for k in (28,48):
        v[k]+=10*squash
    return v


def bounce(t, opt, head, scale):
    v = pose(0,0,head,scale)
    v[0] = t
    run = opt["flight"]
    u = min(1,max(0,(t-.86)/run))
    fold = ramp(t,.21,.85)-ramp(t,.86+run,1.6+run)
    v[8] += .31*(ramp(t,.05,.21)-ramp(t,1.37+run,1.78+run))
    v[10] -= .32*sin(pi*fold)
    v[9] -= 6*pi*u
    v[4] += 7*sin(pi*fold)
    v[13] -= 14*sin(pi*fold)
    for i in (24,44):
        v[i+4] += 14*sin(pi*fold)
        v[i+1] -= 14*sin(pi*fold)
    v[5] = mix(v[5],v[6],fold)
    # Keep the flame readable on a dark app. Squash at each impact.
    v[81] = .20*fold
    v[7] += .36*fold
    v[66] = fold
    v[84] = max(exp(-((u-hit)/.019)**2) for hit in (.34,.6,.79,.92,1))*fold
    v[67] = 5
    v[5] -= v[6]*.22*v[84]
    for i in (24,44):
        for k,j in ((0,1),(4,5),(8,9),(12,13),(16,17),(19,15)):
            v[i+k] *= 1-fold
            v[i+j] = mix(v[i+j],v[5]-5,fold)
    for i in (13,17):
        v[i]=mix(v[i],v[5],fold)
    if fold>.92:
        v[15]=0
    return v


def surface(u, head, scale):
    # Come just far enough to see over the line, then vault with planted palms.
    v = pose(0,0,head,scale)
    v[0]=u
    peek = ramp(u,.04,.39)
    roll = ramp(u,.48,1)
    bend = sin(pi*roll)
    v[5] = mix(-30+43*peek,v[5],roll)
    v[4] += 10*bend
    v[8] += .35*(peek-roll)
    v[10] -= .28*bend
    v[81] = .7*(1-roll)
    v[9] += .13*(peek-roll)-.35*bend
    for i in (13,17,25,37,45,57):
        v[i] -= (1-roll)*(105-45*peek)
    for j,i in enumerate((24,44)):
        lift = ramp(u,.5+.1*j,.81+.16*j)
        v[i+4] += 14*bend
        v[i+5] -= (1-lift)*58
        v[i+9] += 9*sin(pi*lift)-55*(1-lift)
        v[i+19] = mix(-21+42*j,v[i+19],roll)
        v[i+15] = mix(-9+12*ramp(u,.01,.13),v[i+15],ramp(u,.76,.99))
        v[i+17] -= (1-roll)*(61-27*peek)
    return v


def sample(name, t, opt, head, scale):
    if name=="surface":
        return surface(t,head,scale)
    if name == "umbrella":
        return umbrella(t,opt,head,scale)
    if name == "bounce":
        return bounce(t,opt,head,scale)
    if name in ("climb_box", "slide"):
        return wall(t, opt, head, scale)
    if name == "crawl":
        return crawl(t, opt, head, scale)
    if name == "longboard":
        return ride(t, opt, head, scale)
    if name == "rail_sit":
        return perch(t, head, scale)
    if name in ("balance", "stroll"):
        v = balance(t, head, scale, opt["cycles"], opt["length"])
        if name == "stroll":
            stride = 1.12*opt["cycles"]
            clock = hesitate(t,.72+.52*stride,.20)
            walk = pose((clock-.72)/1.12,1,head,scale)
            amount = ramp(clock,.42,.72)-ramp(clock,.72+stride,1.08+stride)
            for i in (24,44):
                v[i+11:i+20] = mix(v[i+11:i+20],walk[i+11:i+20],amount)
        return v
    return hop(t, head, scale, opt["flight"])


def plan(name, start, end, height):
    length = hypot(end[0]-start[0], end[1]-start[1])*96/height
    if name in ("balance", "stroll"):
        cycles = max(1, round(length/77))
        return 1.12*cycles+1.59, dict(cycles=cycles, length=length)
    if name == "crawl":
        cycles = max(1, round(length/51))
        return cycles*.87+2.97, dict(run=cycles*.87, cycles=cycles, stride=length/cycles)
    if name == "longboard":
        return RIDE, dict(length=length)
    if name in ("climb_box", "slide"):
        rise = max(1, abs(end[1]-start[1])*96/height-48)
        cycles = max(1, round(rise/65))
        down = name == "slide"
        run = max(.58, rise/153) if down else cycles*1.1
        return run+(2.82 if down else 2.74), dict(run=run, cycles=cycles, stride=rise/cycles, down=down)
    if name == "umbrella":
        flight = max(2, length/67)
        return flight+2.32, dict(flight=flight)
    if name == "bounce":
        flight = max(1.7,length/109)
        return flight+1.78, dict(flight=flight)
    flight = min(.88, .39+length/600)
    return .95+flight+1.07, dict(flight=flight)


def position(name, t, opt, start, end, height):
    if name in ("balance", "stroll"):
        t = hesitate(t, .72+.52*1.12*opt["cycles"], .20)
        u = min(1, max(0, (t-.72)/(1.12*opt["cycles"])))
        return tuple(mix(start, end, u))
    if name == "crawl":
        return tuple(mix(start, end, crawl_progress(t, opt)))
    if name == "longboard":
        u = dismount.Path(opt["length"]).middle(max(0, t-MOUNT))/opt["length"]
        x,y = mix(start,end,u)
        if "gap" in opt:
            arc = min(1,abs(u-opt["gap"])*opt["length"]/86)
            y -= .53*height*(1-arc**2)
        return x,y
    if name in ("climb_box", "slide"):
        u, over = wall_clock(t, opt)
        bottom, top = (end, start) if opt["down"] else (start, end)
        return mix(bottom[0], top[0], over), mix(bottom[1], top[1]+height*.5, u)-height*.5*over
    if name == "umbrella":
        u = min(1,max(0,(t-1.12)/opt["flight"]))
        x,y = mix(start,end,u)
        return x+height*.27*sin(2*pi*u),y
    if name == "bounce":
        u = min(1,max(0,(t-.86)/opt["flight"]))
        x,y = mix(start,end,1-(1-u)**1.6)
        for a,b,h in ((0,.34,.86),(.34,.6,.52),(.6,.79,.29),(.79,.92,.13),(.92,1,.05)):
            if u<=b:
                f=(u-a)/(b-a)
                return x,y-4*height*h*f*(1-f)
    u = min(1, max(0, (t-.95)/opt["flight"]))
    x, y = mix(start, end, u)
    # A falling jump still needs a real takeoff before gravity wins.
    arc = height*2.12+abs(end[1]-start[1])
    return x, y-arc*u*(1-u)
