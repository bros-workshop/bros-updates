"""Little Bro's shared desktop clips. Local coordinates face right, y up at 96 px.

Shape the skeleton once, then fit contacts after the shoulder adjustment.
The last two vec4s carry head direction, gathering, lean, dimming
and prop channels. Zero means the ordinary, fully lit material.
"""
from math import ceil, dist, exp, pi, sin, sqrt

from . import dismount, edges, evening, hangout, pastimes, rail, stance, turns
from .motion import ease, mix, pose, setlimb

BREATH_FRAMES = 36
BREATH_SECONDS = (4., 3.8, 4.15)
ACTS = ("stretch", "yoga", "push_ups", "magic_trick")
DURATION = {**pastimes.LENGTH, "floor_sit": 1.5, "get_up": 1.9, "notice": 1.1, "turn": .55, **dict.fromkeys(ACTS, 9.)}


def act(name, options):
    """This run of it, written the first time anything asks."""
    if "act" not in options:
        from . import acts, limber, tricks   # nothing of them is loaded until he does one
        perform = {**limber.ACTS, "magic_trick": tricks.magic_trick}[name]
        options["act"] = perform(acts.Run(options))
    return options["act"]


def ramp(t, a, b):
    return ease((t-a)/(b-a))


def pulse(t, at, width):
    return exp(-((t-at)/width)**2)


def air(phase):
    """Draw in for two beats and let go for three."""
    phase %= 1
    return ease(phase/.4) if phase < .4 else ease((1-phase)/.6)


def breathe(v, phase, shift, standing, free):
    """Work up from planted ankles. A grip carries his weight through the elbows."""
    lift = air(phase)
    follow = air(phase-.055)
    wave = sin(2*pi*phase)
    weight = 4.4*wave*min(1, 6*phase, 6*(1-phase)) if shift else 0
    hip = 1.55*lift if standing else 0
    v[12] += weight
    v[13] += hip
    center = v[16]
    v[16] += .85*weight+.75*wave
    v[17] += 5.6*lift
    v[4] += .68*weight+1.3*wave
    v[5] += 5.9*follow
    v[9] += .04*wave-.022*weight
    # The light trails the head. A periodic clock keeps all materials
    # continuous at the loop boundary, including the flame tips and curtains.
    v[0] += .23*wave
    v[7] *= 1+.09*follow
    v[82] += .155*wave-.06*follow
    for i in (24, 44):
        side = 1 if v[i+12] > center else -1
        v[i] += weight
        v[i+1] += hip
        v[i+4] += .52*weight-side*hip
        v[i+5] += .65*hip
        v[i+12] += .85*weight+.75*wave+side*1.45*lift
        v[i+13] += 6.6*lift
        v[i+16] += .8*weight+side*2.3*lift
        v[i+17] += 4.1*follow
        if free:
            v[i+19] += .72*weight+side*2.8*follow
            v[i+15] += 3.5*follow


def idle_pose(name, step):
    """Use the original twelve timing marks, interpolating between them."""
    def hold(a, b, c, d):
        return ramp(step, a, b)-ramp(step, c, d)

    if name == "lookout":
        # Eyes lead the chin up the edge, then check the other end.
        look = hold(0, 1, 3, 5)-hold(4, 5, 8, 10)
        tilt = hold(1, 3, 4, 6)-hold(5, 7, 8, 10)
        return dict(gaze_y=look, head=14*tilt, head_tuck=3*max(0, -tilt),
                    bend=-7*hold(1, 3, 6, 10))
    if name == "stretch":
        # A long squeeze, then let the shoulders drop before the eyes open.
        reach = hold(1, 4, 6, 9)
        return dict(head=12*reach, shoulder_lift=4.5*reach, head_tuck=-1.4*reach,
                    lid=hold(1, 3, 7, 9))
    # Nod off, catch it, then take a quick look around.
    dip = hold(0, 5, 5, 6)
    return dict(head=-17*dip+8*pulse(step, 6, .7), head_tuck=7*dip,
                lid=hold(0, 4, 5, 6), gaze_x=-hold(6, 7, 8, 10), gaze_y=-.7*dip)


def floor(v, t, up=False, variant=1):
    def e(a, b):
        return ramp(t, a, b)

    if up:
        low = 1 - .38*e(.85, 1.35) - .62*e(1.35, 1.84)
        knees = 1-e(.57, 1.38)
        brace = e(.26, .65)-e(1.12, 1.69)
        lean = -6*(e(.25, .6)-e(.6, .95)) + 8*(e(.6, .95)-e(1.22, 1.87))
        look = e(0, .2)-e(1.48, 1.9)
        bob = -3*pulse(t, 1.4, .19)
        v[76:80] = [(t-1.45)*2, 0, 0, float(t > 1.45)]
    else:
        low = e(.25, .71)
        knees = e(.82, 1.44)
        brace = e(.24, .69)-e(.93, 1.48)
        lean = 5*(e(.23, .49)-e(.53, .87))
        look = e(0, .21)-e(.88, 1.4)
        bob = -3*pulse(t, .71, .059)+2.6*pulse(t, .8, .066)-1.4*pulse(t, .91, .07)
        v[76:80] = [(t-.54)*1.95, 0, 0, float(t > .54)]
    shift = -4*(low-knees) if variant == 0 else 0
    hip = 28.5-22*low
    cx = .8-3.4*low+lean+shift
    v[4:6] = [cx+4.6*low, 74.4-20.4*low+bob-1.6*look]
    v[8:12] = [.17+.11*low+.18*look, .035-.09*low-.14*look,
               -.05*low+(.1 if up else -.28)*look, 1-.58*pulse(t, 1.18 if up else .7, .07)]
    v[12:14] = [-6*low+shift, hip]
    v[16:18] = [cx, hip+20+2.1*low+.34*bob]
    v[1], v[81] = low, .45*low
    for j, s in enumerate((-1, 1)):
        long = variant == 2 and j
        fold = knees*(.1 if long else 1)
        root = (v[12]+s*5, hip, -s*4)
        knee = (mix(s*8, 11+10*j+shift-4*(1-fold), low),
                mix(16, 6+fold*(19+3*j), low), -s*(4+6*low))
        foot = (mix(s*10.4, 17+14*j+6*(1-fold), low),
                5+.12*low+2*sin(pi*knees)*j, -s*6)
        sh = (cx+s*8.3, v[17]-1.6, -s*5)
        el = mix((s*14.3+.8, 35, -s*6), (-6+25*j+shift, 12+3*knees, -s*9), low)
        hand = mix((s*18+.4, 24, -s*7), (10+13*j+shift, 11+fold*10, 17-4*j), low)
        if not j:
            el = mix(el, (-20+shift, 16, 7), brace)
            hand = mix(hand, (-24+shift, 4.7, 9), brace)
        setlimb(v, j, root, knee, foot, .13*low, sh, el, hand)


def watch_light(ctx, t, v, dress):
    """One point of light, over the figure and inside the same tile."""
    from . import conjure
    x, y, strength = dress["light_at"]
    color = conjure.dye(dress["head"], .26)
    radius = 5.8+.55*sin(3*t)
    conjure.glow(ctx, x, y, 2.3*radius, conjure.INK, .86*strength)
    conjure.star(ctx, x, y, radius, color, strength, .19*sin(t))
    # Only the painter can witness a lit frame. Sampling a pose, a blink
    # or a lost renderer cannot earn the line's completion.
    if strength > .75 and v[10] > .2 and v[11] > .65:
        dress["watched"] = x, v[8]


def palm_down(t, j):
    return ramp(t, .06+.24*j, .94+.24*j)-ramp(t, 8.19-.24*j, 9.1-.24*j)


def stargaze(v, t, opt):
    """Set his palms down in turn, let his weight settle, then follow the drifting light."""
    floor(v, 1.5, variant=opt.get("variant", 1) if opt.get("sit") else 1)
    lean = ramp(t, .18, 1.36)-ramp(t, 7.8, 9.05)
    lift = air(t/3.6)*lean
    v[16] -= 13.5*lean
    v[17] += -4.6*lean+1.35*lift
    # The heels, hips and knees stay where the floor sit put them.
    for j, i in enumerate((24, 44)):
        plant = palm_down(t, j)
        x = -38+16*j
        v[i+12] -= 13.5*lean
        v[i+13] += -4.6*lean+1.35*lift
        v[i+19] = mix(v[i+19], x, plant)
        v[i+15] = mix(v[i+15], 4.9, plant)+4*sin(pi*plant)
        v[i+11] = mix(v[i+11], 10-19*j, plant)
        elbow = ((v[i+12]+x)*.5-5, (v[i+13]+4.9)*.5+2, 9-18*j)
        v[i+16:i+19] = mix(v[i+16:i+19], elbow, plant)

    u = ramp(t, 1.38, 7.05)
    x, y = 39-88*u, 95+15*sin(pi*u)
    strength = ramp(t, 1.06, 1.87)-ramp(t, 6.88, 7.74)
    v[4] -= (20+5*u)*lean
    v[5] += -5*lean+1.6*lift
    dx, dy = x-v[4], y-v[5]
    distance = sqrt(dx*dx+dy*dy)
    look = ramp(t, .74, 1.65)-ramp(t, 7.73, 8.74)
    v[8] = mix(v[8], .57*dx/distance, look)
    v[9] = mix(v[9], .14*dx/distance, look)
    v[10] = mix(v[10], .43*dy/distance, look)
    v[11] *= 1-pulse(t, .47, .08)-pulse(t, 4.47, .084)-pulse(t, 8.14, .09)
    opt["dress"] = dict(length=0., head=opt.get("tint", "fire"), light_at=(x, y, strength),
                        show=[(watch_light, t, False)] if strength else [])


def window_study(v, t, opt):
    """Bring the hands together behind him, look over the rim, then give it one slow nod."""
    clasp = ramp(t, .08, .78)-ramp(t, 3.08, 3.71)
    lean = ramp(t, .46, 1.34)-ramp(t, 2.94, 3.6)
    tilt = ramp(t, 1.25, 1.7)-ramp(t, 1.88, 2.24)
    nod = ramp(t, 2.2, 2.56)-ramp(t, 2.62, 3.05)
    feet = ((-10.4, 5., 4.), 0.), ((10.4, 5., -4.), 0.)
    hands = []
    for i, side in ((24, 1), (44, -1)):
        hand = mix((v[i+19], v[i+15], v[i+11]), (-16, 28+4*lean, 3*side), clasp)
        hand[2] += 12*side*sin(pi*clasp)   # pass outside his hips
        hands.append(hand)
    chest = (.8+11*lean, 48.5-6*lean)
    head = (.8+25*lean+3*nod, 74.4-11*lean+2*tilt-7*nod)
    gaze = (.17+.32*clasp, .035-.26*lean+.21*tilt-.24*nod, .01-.42*lean)
    rest = v[:]
    dismount.stood(v, 0, -3*lean, 28.5-2*lean, chest, head, feet, hands, gaze,
                   ((-.67, 0.), (1., 0.)), turn=1-.75*clasp)
    v[4:64] = mix(rest[4:64], v[4:64], ramp(t, 0, .32)-ramp(t, 3.38, 3.78))
    v[11] *= 1-pulse(t, 2.54, .1)
    blend_from(v, opt, ramp(t, 0, .32))
    opt["studying"] = lean > .9 and nod < .1 and t < 2.2
    opt["nodding"] = nod > .75


def notice(v, t, side, size):
    small = size == "small"
    release = ramp(t, .36, .5) if small else ramp(t, .91, 1.1)
    eyes = ramp(t, .08, .2)-release
    v[8] = mix(v[8], .52*side, eyes)
    v[10] = mix(v[10], .21, eyes)
    if small:
        return
    follow = ramp(t, .2, .4)-release
    v[4] += 4.4*side*follow
    v[9] += .115*side*follow
    if size == "big":
        v[5] += 3*follow
        v[11] += .38*(ramp(t, .14, .22)-ramp(t, .35, .45))
        for i in (17, 37, 57):
            v[i] += 2*follow
    v[76:80] = [(t-.08)*1.86, 0, 0, 1]
    v[82] += side*.105*follow


def turn(v, t):
    head = ramp(t, .08, .3)
    chest = ramp(t, .18, .4)
    pivot = ramp(t, .25, .48)
    lift = sin(pi*ramp(t, .32, .55))
    v[8] = .17-.72*ramp(t, 0, .1)+.38*ramp(t, .27, .55)
    v[4] = .8-1.6*head-4*sin(pi*head)
    v[5] -= 2.5*sin(pi*pivot)
    v[9] *= 1-2*head
    v[12] = -3*sin(pi*pivot)
    v[16] = .8-1.6*chest-3*sin(pi*chest)
    for i, side in ((24, -1), (44, 1)):
        v[i] += v[12]
        v[i+4] -= 5*sin(pi*pivot)
        v[i+8] -= 3*sin(pi*pivot)
        if side == 1:
            v[i+9] += 7*lift
            v[i+5] += 4*lift
            v[i+3] = -.32*lift
        for k in (12, 16):
            v[i+k] += v[16]-.8+side*2*sin(pi*chest)
            v[i+k+2] *= 1-2*chest
        v[i+19] -= 4*sin(pi*chest)
        v[i+11] *= 1-2*chest
    v[80] = ramp(t, .18, .48)+.07*sin(pi*ramp(t, .46, .55))


def sample(name, t, options, head, scale):
    v = pose(0, 0, head, scale)
    v[0] = t
    if name == "shelf_hop":
        # The same jump works in both directions. Keep his palms on the
        # edge until push-off, and fold his knees as he settles back onto it.
        from .motion import evaluate
        v = rail.hop(.95+t, head, scale, options["flight"])
        seat = evaluate(1.84, "sit", head, scale)
        v[4:67] = mix(v[4:67], seat[4:67], options["seated"])
    elif name in hangout.NAMES:
        hangout.sample(v, name, t, options)
    elif name == "evening":
        evening.sample(v, t)
    elif name in rail.NAMES:
        v = rail.sample(name, t, options, head, scale)
    elif name in edges.NAMES or (name == "duck" and "reveal" in options):
        edges.apply(v, name, options if name != "hole_seat" else dict(options, time=t))
    elif name in ("floor_sit", "get_up"):
        floor(v, t, name == "get_up", options.get("variant", 1))
    elif name == "look_up":
        stargaze(v, t, options)
    elif name == "window_study":
        window_study(v, t, options)
    elif name == "turn":
        turn(v, t)
        if "age" in options:
            blend_from(v, options, ramp(options["age"], 0, .11))
    elif name == "notice":
        if options.get("held"):
            v[:] = options["held"]
        notice(v, t, options.get("side", 1), options.get("size", "big"))
    elif name in ("scoot", "sidestep", "duck", "peek", "rise"):
        room(v, name, t, options)
    elif name == "tuck":
        tuck(v, t, options)
    elif name == "plunge":
        plunge(v, t, options)
    elif name == "stride":
        v = pose(t, 1, head, scale)
    elif name == "last_inch":
        pastimes.push(v, t)
    elif name == "shoe":
        pastimes.shoe(v, t)
    elif name == "kickturn":
        pastimes.kickturn(v, t, options.get("side", 1))
    elif name == "dim":
        pastimes.dim(v, t)
    elif name in turns.NAMES:
        turns.apply(v, name, t, options.get("side", 1))
        blend_from(v, options, ramp(options.get("age", 1), 0, .11))
    elif name in ACTS:
        v[:], options["dress"] = act(name, options).pose(t)
        v[2:4] = head, scale
    elif name == "settle":
        if options.get("sit"):
            floor(v, 1.5, variant=options["variant"])
        # With the board out he waits for it to go before he comes down.
        blend_from(v, options, ramp(t, .16, .5) if dismount.out(options.get("held")) else ramp(t, 0, .36))
    if name not in stance.RIDES:
        dismount.whisk(v, options.get("held"), t/(options["fold"]*.7 if name == "tuck" else dismount.WHISK),
                       options.get("girth", 10.7), name == "tuck")
    if options.get("grown"):
        blend_from(v, dict(held=options["grown"]), ramp(options["blend"], 0, 1))
    if name != "dim":
        v[83] = max(v[83], options.get("dim", 0))
    return v



DURATION.update(look_up=9.4, window_study=3.8, scoot=.4, sidestep=.3, duck=.64, peek=1.85, rise=.64, tuck=1.05,
                plunge=.65, settle=.36)
TRAVEL = {"tuck", "plunge", "scoot", "sidestep"}


def blend_from(v, options, f):
    held = options.get("held")
    if held and f < 1:
        v[4:64] = mix(held[4:64], v[4:64], f)
        v[80:83] = mix(held[80:83], v[80:83], f)
        if any(held[88:92]):
            v[88:92] = mix(held[88:92], v[88:92] if any(v[88:92]) else stance.STANDING, f)


def shift_body(v, dy):
    for i in (5, 13, 17, 25, 29, 33, 37, 39, 41, 45, 49, 53, 57, 59, 61):
        v[i] += dy


def room(v, name, t, opt):
    if name in ("scoot", "sidestep"):
        seated = name == "scoot"
        if seated:
            floor(v, 1.5, variant=opt["variant"])
        phase = t/DURATION[name]
        f = phase % 1
        press = sin(pi*f)**2
        shift_body(v, (5 if seated else 2)*press)
        v[8] = -.48*opt["direction"]
        for j, i in enumerate((24, 44)):
            if seated:
                v[i+9] = 5+3*ramp(f, .5, .7)*(1-ramp(f, .7, 1))
                v[i+8] += opt["stride"]*(ramp(f, .54, .98)-ramp(f, .14, .8))
                v[i+19] = mix(v[i+19], -21+31*j, press)
                v[i+15] = mix(v[i+15], 5, press)
            else:
                step = ramp(f, .45*j, .55+.45*j)
                v[i+8] += opt["stride"]*(step-ramp(f, .14, .8))
                v[i+9] = 5+6*sin(pi*step)
        blend_from(v, opt, ramp(t, 0, .14))
        return
    u = .64-t if name == "rise" else .64 if name == "peek" else t
    if name == "duck":
        blend_from(v, opt, ramp(u, 0, .55))
    stairs = sum(ramp(u, .16*i, .16*i+.098) for i in range(4))/4
    shift_body(v, (8-v[5])*stairs)
    v[81], v[66] = stairs, stairs
    v[8] = .32*(1-stairs)
    if name == "peek":
        v[8] = -.44*ramp(t, 1, 1.16)+.88*ramp(t, 1.51, 1.72)
    v[10] = .18*stairs
    for i, sign in ((24, -1), (44, 1)):
        v[i+19] = mix(v[i+19], sign*29, stairs)
        v[i+15] = max(v[i+15], 3*stairs)
        v[i+16] = mix(v[i+16], sign*24, stairs)
        v[i+9] += 6*max(0, sign*sin(pi*u/.16))
    v[65] = stairs


def tuck(v, t, opt):
    # The visible phases meet the bead at the foot line. A mid-air camp
    # hands off at zero radius instead of drawing a line through the app.
    out = t < opt["fold"]
    u = t/opt["fold"] if out else (opt["duration"]-t)/.5
    if out and opt.get("held"):
        v[:] = opt["held"]
        v[67] = 0
    v[8] = mix(v[8], .41*opt["direction"], ramp(u, 0, .22))
    gather = ramp(u, .19, .72)
    v[81] += (1-v[81])*gather
    v[66] = gather
    for i in (24, 44):
        for k, y, lag in ((0, 1, .07), (4, 5, .04), (8, 9, .13), (12, 13, 0),
                          (16, 17, .02), (19, 15, .06)):
            w = ramp(u, .16+lag, .61+lag)
            v[i+k] *= 1-w
            v[i+y] = mix(v[i+y], v[5]-8, w)
    for i in (12, 16):
        v[i] *= 1-gather
        v[i+1] = mix(v[i+1], v[5], gather)
    if u >= .72:
        v[15] = 0
    shrink = ramp(u, .72, 1)
    v[4] *= 1-shrink
    v[5] = mix(v[5], 4, shrink)
    v[6] = mix(v[6], 3, shrink)
    if not out:
        v[7] += .33*pulse(u, .24, .12)


def gravity(t, speed=0):
    free = min(t, (520-speed)/400)
    return speed*free+200*free*free+520*(t-free)


def fall_time(distance, speed=0):
    free = (520-speed)/400
    return min(free, (sqrt(speed**2+800*distance)-speed)/400)+max(0, distance-gravity(free, speed))/520


def plunge(v, t, opt):
    hang, impact = opt["hang"], opt["impact"]
    flight = ramp(t, hang, min(impact, hang+.24))
    age = t-impact
    recover = ramp(age, .12 if opt["small"] else .44, opt["duration"]-impact)
    float_up = flight*(1-ramp(age, -.11, .03))
    squash = ramp(age, -.03, .105)-recover
    heap = opt["heap"]
    v[66] = 1-ramp(age, -.06, .02)
    v[82] = -1.2*float_up if v[2] in (0, 3) else 0
    v[84] = float_up-.48*squash
    v[81] = .43*float_up+.58*squash
    v[76:80] = [4.35+age, 0, 0, float(-.1 < age < .65)]
    v[5] -= 4*float_up+17*squash
    v[13] -= 14*squash
    v[17] -= 14*squash
    v[4] += 6*squash
    v[10] = -.22*float_up
    for i, side in ((24, -1), (44, 1)):
        v[i+1] = v[13]
        v[i+4] += side*(6*squash+5*float_up)
        v[i+5] += -4*squash+3*float_up
        v[i+8] += side*(5*float_up+3*squash)
        v[i+9] += (5+3*side)*float_up
        v[i+13] = v[17]-2
        v[i+16] += 11*side*float_up
        v[i+17] += 3*float_up-14*squash
        v[i+19] += 12*side*float_up
        v[i+15] += 21*float_up-(19 if side == 1 and not opt["small"] else 10)*squash
    if heap:
        flat = ramp(age, 0, .15)-ramp(age, 1.32, 1.91)
        v[4:6] = mix(v[4:6], (22, 22), flat)
        v[12:14] = mix(v[12:14], (-18, 7), flat)
        v[16:18] = mix(v[16:18], (0, 9), flat)
        v[11] = mix(v[11], .31, flat)
        v[72] = -float(.03 <= age < .34)
        for j, i in enumerate((24, 44)):
            setlimb(v, j, (-18, 7, j*6), (-29, 6, j*6), (-36, 5+9*j, j*6),
                    0, (-3, 10, 5-j*9), (1-12*j, 6+9*j, 9), (10-27*j, 5+11*j, 12), flat)
    blend_from(v, opt, flight)
    v[66] = 1-ramp(age, -.06, .02)
    if t < hang:
        # Look down and back up within the pause, however long it is.
        k = hang/.65
        v[10] -= .35*(ramp(t, .15*k, .29*k)-ramp(t, .42*k, .53*k))
        v[8] *= 1-ramp(t, .39*k, .55*k)


def plan(name, start, end, height, opt):
    """Arrange contacts in logical pixels. Time is independent of frame rate."""
    dx, dy = end[0]-start[0], end[1]-start[1]
    scale = height/96
    duration = DURATION[name]
    if name == "last_inch" and "wall" in opt:
        pixels = abs(opt["destination"]-start[0])/scale
        opt["walk"] = max(.36, pixels/82)
        opt["steps"] = pixels/82
        duration += .7+1.1+2*opt["walk"]
    if name in ACTS:
        duration = act(name, opt).length
    if name == "notice" and opt.get("size") == "small":
        duration = .5
    if name == "settle" and dismount.out(opt.get("held")):
        duration = dismount.WHISK+.02
    if name in ("scoot", "sidestep"):
        count = max(1, ceil(abs(dx)/scale/(12 if name == "scoot" else 30)))
        opt["stride"] = dx*opt["facing"]/scale/count
        duration *= count
    if name == "tuck":
        opt["fold"] = (0 if "bead" in opt else .55 if not opt.get("quick") else
                       .34 if dismount.out(opt.get("held")) else .14)
        start = opt.get("bead", start)
        rim = opt.get("rim", max(start[1], end[1]))
        via = opt.get("via", ((start[0], rim), (end[0], rim)))
        path = (start, *via, end)
        opt["path"] = [(a, b, dist(a, b)) for a, b in zip(path, path[1:]) if a != b]
        opt["distance"] = sum(length for a, b, length in opt["path"])
        crossing = .24 if opt.get("covered") else min(1.4, max(.4, opt["distance"]/840))
        duration = opt["fold"]+crossing+.5
    if name == "plunge":
        speed = opt["speed"] = min(520, max(0, opt.get("speed", 0)/scale))
        lost = opt.get("lost_support", False)
        # A vanishing support gets the Bible's coyote time: one beat in midair
        # with a look down, then a quick drop and a spring, even on a tall
        # display. Keep the leisurely terminal velocity for voluntary trips.
        hang = opt["hang"] = 0 if speed else .5 if lost else .65
        flight = fall_time(max(0, dy)/scale, speed)
        if lost:
            flight = min(.84, max(.3, sqrt(max(0, dy)/1400)))
        impact = opt["impact"] = hang+flight
        opt["small"] = lost or dy < 120*scale
        opt["heap"] = not lost and dy >= 280*scale and opt["variant"] % 4 == 0
        duration = impact+(2.36 if opt["heap"] else .35 if opt["small"] else .8)
    opt["duration"] = duration
    return duration


def along(path, distance, end):
    for a, b, length in path:
        if distance < length:
            return tuple(mix(a, b, max(0, distance)/length))
        distance -= length
    return end


def place(name, t, opt, start, end, height, bounds, body):
    direction = opt["facing"]
    duration = opt["duration"]
    if name == "last_inch" and "wall" in opt:
        return inch(t, opt, start, body)
    if name == "kickturn":
        return (start[0]+direction*opt["length"]*pastimes.progress(t), start[1]), direction
    if name == "tuck":
        if opt.get("held") and opt["held"][67] > 1 and t < opt["fold"]:
            body["_sparks"] = (t/opt["fold"], opt["held"][4:6])
        a, b = opt["fold"], duration-.5
        if t >= b:
            return end, opt["target"]
        if t >= a:
            distance = opt["distance"]*ramp(t, a, b)
            trail = [along(opt["path"], distance-i, end) for i in range(0, 16, 2)]
            x, y = trail[0]
            ox, oy, w, h = bounds
            # Keep the light inside its tile even on a vertical run, using
            # local offsets rather than moving a tile partly off the monitor.
            px = min(max(x, ox+height*.75), ox+w-height*.75)
            py = min(max(y+18, oy+round(1.42*height)-3), oy+h-3)
            # The center of a disc on the very edge loses half its light.
            # Inset each point of the trail by its radius and a pixel of air.
            margin = ceil(3*height/96)+1
            body["_bead"] = [
                (min(max(xx, ox+margin), ox+w-margin)-px,
                 min(max(yy-3, oy+margin+1), py+2-margin)-py)
                for xx, yy in trail]
            return (px, py), direction
    if name == "plunge":
        flight = max(0, min(t, opt["impact"])-opt["hang"])
        progress = flight/max(.001, opt["impact"]-opt["hang"])
        if opt.get("lost_support"):
            return (mix(start[0], end[0], progress), mix(start[1], end[1], progress**2)), direction
        return (mix(start[0], end[0], progress),
                min(end[1], start[1]+gravity(flight, opt["speed"])*height/96)), direction
    if name in ("scoot", "sidestep"):
        phase = t/DURATION[name]
        progress = (int(phase)+ramp(phase % 1, .14, .8))*DURATION[name]/duration
        return tuple(mix(start, end, progress)), direction
    return start, direction


def fit_contacts(v, name, t, opt):
    """Resolve surface contacts after applying the selected body dimensions."""
    waist, thigh, palm, shoe = v[15], v[20], v[21], v[22]
    if name == "crawl":
        for i in (24, 44):
            v[i+5] += (thigh*.89-5.2)*v[65]
            v[i+15] += (palm*.57-2.8)*v[65]
    if name == "rail_sit":
        load = ramp(t, 1.05, 1.5)
        for i in (24, 44):
            v[i+15] = mix(v[i+15], palm*.57, load)
            v[i+1] = mix(v[i+1], thigh, load)
            v[i+5] = mix(v[i+5], thigh*.89, load)
    if name in ("floor_sit", "get_up", "scoot", "look_up"):
        low = v[1]
        fold = 1-ramp(t, .57, 1.38) if name == "get_up" else ramp(t, .82, 1.44) if name == "floor_sit" else 1
        clearance = waist+thigh-16.05
        for i in (24, 44):
            v[i+4] += clearance*fold
            v[i+8] += (clearance+9*(shoe-1))*low
            reach = fold
            if name == "look_up":
                reach -= palm_down(t, (i-24)//20)
                v[i+15] += (palm-4.9)*(1-reach)
            v[i+19] += clearance*reach
            v[i+15] += (palm+thigh-10.25)*reach
        if v[39] < 7:
            v[39] = max(v[39], palm)
    if name == "dim":
        turn = ramp(t, .59, 1)-ramp(t, 3.22, 3.64)
        v[63] += (v[6]+palm-26.5)*turn
    if name == "last_inch":
        plant = ramp(t, 0, .3)-ramp(t, 1.3, 1.6)
        for i in (24, 44):
            v[i+19] += (1-palm)*plant
            v[i+8] += (1-shoe)*9*plant
    if name == "shoe":
        down = ramp(t, .5, 1.1)-ramp(t, 4.49, 5.01)
        v[29] = max(thigh, v[29])
        for i in (24, 44):
            v[i+15] += (palm-4.9)*down
            v[i+19] += (shoe-1)*4*down
    if name in ("edge_hands", "edge_pull_up", "edge_climb_down"):
        u = opt.get("reveal", 1)
        if name == "edge_climb_down":
            u = 1-u
        grip = ramp(u, .05, .74) if name == "edge_hands" else 1-ramp(u, .56, .94)
        for i in (24, 44):
            v[i+15] += .35*(palm-4.9)*grip


def uncrowd(v, name, bones):
    """Separate the old IK silhouettes after the body dimensions are known."""
    foot, thigh, palm = v[22]*9, v[20], v[21]
    hip = v[12]
    if name == "camp_ground":
        # A low side view leaves daylight between the raised knee, chin and
        # bracing arm. The near heel tucks back, the other leg stretches out.
        v[1] = v[65] = 1
        v[13] = 5.7
        v[19] *= .90
        roundness = max(0., (v[15]-13.11)/5.09)
        for j, i in enumerate((24, 44)):
            v[i+1] = thigh
            v[i+4:i+6] = (18+4*j+thigh-5+3*roundness, 30-16*j-3*roundness)
            v[i+8:i+10] = (23+19*j, 5)
            v[i+3] = 0
            if v[i+15] < 17:
                v[i+19] = -34+15*j
                v[i+15] = .57*palm
                v[i+16] = mix(v[i+12], v[i+19], .52)-1.6
                v[i+17] = mix(v[i+13], v[i+15], .52)
        return
    gap = max(0, 2*foot+2-(v[52]-v[32]))/2
    for i, side in ((24, -1), (44, 1)):
        v[i+8] += gap*side
        v[i+4] += side*max(0, thigh+2-(v[i+4]-hip)*side)
        if name in ("camp_sit", "camp_idle", "umbrella_open", "umbrella_stow"):
            v[i+4] += side*3
            v[i+5] = max(v[i+5], v[13]-4)
            v[i+9] += 2 if side == -1 else 0
        if name == "doze":
            v[66] = 1
            v[i+4] = hip+13+side*(thigh+1)
            v[i+5] = v[13]+6+side*3
            v[i+8] = hip+9+side*(foot+2)
            v[i+9] = v[13]-11+side*3
            v[i+19] = v[i+4]
            v[i+15] = v[i+5]+thigh
            v[i+11] = 13
            v[i+16] = hip+side*(v[15]+4)
            v[i+17] = v[13]+5
            v[81] = .54
        if name == "jump":
            v[66] = 1
            v[i+9] = max(5, v[i+9]) + (5 if side < 0 else 0)
        if name in ("reach_ledge", "jump"):
            if abs(v[i+15]-v[5]) < v[6]+palm:
                v[i+19] = v[4]+side*max(v[6]+palm+2, side*(v[i+19]-v[4]))
                v[i+16] = mix(v[i+16], v[i+19], .42)
    if name.startswith("umbrella"):
        # The shaft follows the very same grip in the Cairo prop pass.
        v[63], v[59] = max(v[63], v[4]+v[6]+palm+4), min(v[59], 43)
        bones.hand_n = (v[63], v[59])


def inch(t, opt, start, body):
    """Look, approach the far lip, push it twice and retrace the same steps."""
    face, side, walk = opt["facing"], opt["side"], opt["walk"]
    goal = opt["destination"], start[1]
    if t < .7:
        body["_beat"] = ("notice", t, dict(opt, side=side*face, size="normal", held=None))
        return start, face
    t -= .7
    if face != side:
        if t < .55:
            body["_beat"] = ("turn", t, opt)
            return start, face
        t -= .55
    if t < walk:
        body["_beat"] = ("stride", opt["steps"]*t/walk, opt)
        return tuple(mix(start, goal, t/walk)), side
    t -= walk
    if t < 2.7:
        body["_beat"] = ("last_inch", t, opt)
        return goal, side
    t -= 2.7
    if t < .55:
        body["_beat"] = ("turn", t, opt)
        return goal, side
    t -= .55
    if t < walk:
        body["_beat"] = ("stride", opt["steps"]*t/walk, opt)
        return tuple(mix(goal, start, t/walk)), -side
    body["_beat"] = ("turn", t-walk, opt)
    return start, -side
