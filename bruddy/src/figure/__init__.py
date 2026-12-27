"""Lazy, worker-local OpenGL backend. A failed context stays on Cairo until restart."""
import atexit
from contextlib import suppress
from functools import lru_cache
import ctypes as C
from math import atan2, radians
import os
from pathlib import Path
import sys
import threading
import time

import cairo
from . import beats, dismount, magic, stance
from .costume import WORN, Cloth, Scene, gathered
from .build import reshape
from .heads import MATERIALS
from .motion import apply_build, evaluate, mix, pose as pose_at, setlimb
from .source import shader


def mapped(pose, bones, t, head, scale):
    """Extrude the solved, projected rig. Keep hand anchors exact for Cairo props."""
    v = evaluate(t, "stand", head, scale)
    v[4:6] = bones.head
    v[6] = bones.head_r * .956
    v[8] = max(-.54, min(.54, .15 + .21*bones.turn + .29*pose.get("gaze_x", 0)))
    v[9] = radians(bones.head_rot)
    v[10] = .21*pose.get("gaze_y", 0)
    v[12:15] = [*bones.pelvis, 0]
    v[16:19] = [*bones.chest, 0]
    for j, side in enumerate(("f", "n")):
        sign = 2*j-1
        def joint(key, z, dx=0, dy=0):
            x, y = getattr(bones, key + "_" + side)
            return x+sign*dx, y+dy, -sign*z
        a = joint("ankle", 4, 0, 1.6)
        toe = joint("toe", 4)
        angle = atan2(toe[1]+1.6-a[1], abs(toe[0]-a[0]))
        setlimb(v, j, joint("hip", 3, 1), joint("knee", 4, 1), a, angle,
                joint("shoulder", 5, 3), joint("elbow", 6, 2), joint("hand", 7))
    return v


def packet(pose, bones, sample, head, scale, body, build=50):
    if "_camp" in pose:
        # Blend the two fitted silhouettes so that the mittens begin on the
        # floor and end on the prop, whatever the shoulder and waist settings.
        target, weight = pose["_camp"]
        v = type(target)(*target)
        v[2:4] = head, scale
        joints = v[:]
        apply_build(v, body)
        reshape(v, (build-50)/50)
        if weight < 1:
            seat = pose.copy()
            del seat["_camp"]
            start = packet(seat, bones, sample, head, scale, body, build)
            v[:67] = mix(start[:67], v[:67], weight)
            joints = mix(seat["_joints"], joints, weight)
        joints[67:72] = [0]*5  # a following notice borrows only the body
        pose["_joints"] = joints
        return v
    name, t, _ = sample
    if "_beat" in pose:
        v = beats.sample(*pose["_beat"], head, scale)
    elif name == "board":
        v = beats.sample("longboard", t, dict(length=beats.rail.LEDGE, side=pose.get("_side", 1),
                                              girth=pose.get("_girth", 10.7)), head, scale)
    elif name in ("idle", "walk", "sit", "sack"):
        v = evaluate(t, name, head, scale)
    else:
        v = mapped(pose, bones, t, head, scale)
    if "_whisk" in pose:
        held, u = pose["_whisk"]
        v[4:64] = mix(held[4:64], v[4:64], beats.ramp(u, .3, 1))
        dismount.whisk(v, held, u, pose.get("_girth", 10.7))
    v[2] = head  # A held pose can come from a different Deck.
    if pose.get("eyes") in ("closed", "sleep"):
        v[11] = 0
    else:
        v[11] *= 1 - pose.get("lid", 0)
    if name == "sit":
        v[10] += .22*pose.get("gaze_y", 0)
        v[8] += .24*pose.get("gaze_x", 0)
    breath = pose.get("_breath")
    if breath:
        free = "_beat" not in pose and name != "sit" and pose.get("_stance") != "camp_ground"
        beats.breathe(v, *breath, standing=name == "idle", free=free)
        if pose.get("_beat", (None,))[0] == "rail_sit":
            beats.rail.swing(v, breath[0])
        elif pose.get("_beat", (None,))[0] == "deck_sit":
            beats.hangout.swing(v, breath[0])
    if gesture := pose.get("_idle"):
        lean = gesture.get("bend", 0)
        reach = gesture.get("shoulder_lift", 0)
        v[4] += lean
        v[5] -= gesture["head_tuck"]
        # Look from the pointer to the new target, then back. Adding both
        # directions can drive an eye past the edge of the ball.
        for axis, channel in ((8, "gaze_x"), (10, "gaze_y")):
            gaze = gesture.get(channel, 0)
            v[axis] = mix(v[axis], .36 if gaze > 0 else -.36, abs(gaze))
        v[9] += radians(gesture["head"])
        v[11] *= 1-gesture.get("lid", 0)
        v[16] += .52*lean
        v[17] += .5*reach
        for shoulder in (36, 56):
            v[shoulder] += .52*lean
            v[shoulder+1] += reach
            v[shoulder+5] += .7*reach
            # In a free sit or stand, open the arms clear of the head. Keep
            # both hands planted on the bezel, floor and perched seats.
            if reach and "_beat" not in pose and name != "sit":
                side = 1 if v[shoulder] > v[16] else -1
                amount = reach/4.5
                v[shoulder+4] = mix(v[shoulder+4], v[16]+side*23, amount)
                v[shoulder+5] = mix(v[shoulder+5], v[17]+1, amount)
                v[shoulder+7] = mix(v[shoulder+7], v[16]+side*34, amount)
                v[shoulder+3] = mix(v[shoulder+3], v[17]+11, amount)
    pose["_joints"] = v[:]
    v = apply_build(v, body)
    reshape(v, (build-50)/50)
    if "_beat" in pose:
        beats.fit_contacts(v, *pose["_beat"])
    elif pose.get("_stance"):
        beats.uncrowd(v, pose["_stance"], bones)
    if breath:
        # Add belly volume after fitting the seat, which uses the build's waist.
        v[15] += 1.45*beats.air(breath[0])
    return v


@lru_cache
def waist(body, build):
    return reshape(apply_build(pose_at(0, 0, 0, 1), body), (build-50)/50)[15]


def head_top(v, scale):
    """Distance from the support to the glass and its outer rim in bro.frag."""
    line = .049+.016*v[74] if v[2] == 2 else .023
    line *= 1+.5*(v[7]*(1-v[83])-1)
    return (v[5]+v[6]*(1+line))*scale


_early = None


def _open(hat=False):
    lib = Path(os.getenv("HYPRBRO_LIB", Path.home() / ".local/lib/hyprbro"))
    gl = C.CDLL(str(lib / "bruddy/figure.so"))
    gl.figure_open.argtypes = [C.c_char_p]
    gl.figure_open.restype = C.c_void_p
    gl.figure_draw.argtypes = [C.c_void_p, C.POINTER(C.c_float), C.POINTER(C.c_float), C.POINTER(C.c_float),
                               C.c_int, C.c_int, C.c_void_p, C.POINTER(C.c_uint64)]
    gl.figure_save_tile.argtypes = [C.c_char_p, C.c_void_p, C.c_int, C.c_int]
    gl.figure_board.argtypes = [C.c_void_p, C.c_void_p, C.c_int, C.c_int]
    gl.figure_close.argtypes = [C.c_void_p]
    gl.figure_close.restype = None
    gl.figure_cloth.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.POINTER(Scene), C.POINTER(Scene),
                                C.c_float, C.c_int, C.c_float, C.c_float, C.c_float, C.c_float]
    gl.figure_cloth.restype = None
    return gl, gl.figure_open(shader(hat))


def open_early(hat=False):
    """Open the driver beside the rest of the start. The first renderer to draw takes it."""
    global _early
    opened = []

    def work():
        with suppress(OSError):  # the renderer reports it when it tries again
            opened.extend(_open(hat))
            opened.append(time.monotonic())

    thread = threading.Thread(target=work)
    _early = thread, opened, hat, time.monotonic()
    thread.start()


class Renderer:
    def __init__(self, timing=False):
        self.handle = None
        self.hat = False
        self.opened = None
        self.board = 0       # how finely its painted sides are drawn, once he has had it out
        self.failed = False
        self.dimming = 0
        self.moving = None   # for the next frame alone, while he travels: (x, y, now, seconds left)
        self.cloth = {}
        self.timer = C.c_uint64() if timing else None

    def open(self):
        global _early
        early, _early = _early, None
        if early:
            thread, opened, hat, began = early
            thread.join()
            if opened:
                self.gl, self.handle, end = opened
                self.opened = began, end
                if self.hat != hat:  # Deck or setting changed during startup
                    self.close()
        if not self.handle:
            began = time.monotonic()
            self.gl, self.handle = _open(self.hat)
            self.opened = began, time.monotonic()
        if not self.handle:
            raise RuntimeError("could not start offscreen GL")
        atexit.register(self.close)

    def save_tile(self, image, path):
        w, h = image.get_width(), image.get_height()
        if self.handle and image.get_format() == cairo.FORMAT_ARGB32 and image.get_stride() == 4*w:
            image.flush()
            buf = C.c_char.from_buffer(image.get_data())
            if self.gl.figure_save_tile(os.fsencode(path), C.byref(buf), w, h):
                return
        image.write_to_png(str(path))

    def close(self):
        if self.handle:
            self.gl.figure_close(self.handle)
            self.handle = None
            self.board = 0

    def paint_board(self, scale):
        """Its two painted sides, the first time he takes it out, and finer if he is drawn bigger later."""
        from . import board_art
        wide = 512 if scale <= 3.2 else 1024
        if self.board < wide:
            art = board_art.picture(wide)
            buf = C.c_char.from_buffer(art.get_data())
            if self.gl.figure_board(self.handle, C.byref(buf), wide, art.get_height()):
                self.board = wide

    def frame(self, ctx, pose, bones, sample, look, facing, ox, oy, scale, density, backdrop, *, shelf=False):
        if self.failed:
            return None
        try:
            costume = look[5] if len(look) > 5 else None
            hat = costume == "tophat" or bool(len(look) > 6 and look[6])
            if costume == "tophat":
                costume = None
            if self.hat != hat:
                self.close()
                self.hat = not self.hat
            if not self.handle:
                self.open()
            body, head, more = look[:3]
            moving, self.moving = self.moving, None
            asked = pose
            start = ox, oy
            beat = pose.get("_beat", sample)
            if beat[0] in stance.RIDES or "_whisk" in pose or "_beat" in pose and dismount.out(beat[2].get("held")):
                side = stance.toward(len(look) > 7 and look[7], facing*pose.get("facing", 1))
                # How far his board has to stay out from him, in this body and these clothes.
                girth = waist(body.title(), look[3] if len(look) > 3 else 50)
                girth += 3*(costume == "hoodie")+3*(body == "skater")
                pose = {**pose, "_side": side, "_girth": girth}
                if "_beat" in pose:
                    pose["_beat"] = *beat[:2], {**beat[2], "side": side, "girth": girth,
                                                   "calm": len(look) > 4 and look[4]}
            v = packet(pose, bones, sample, MATERIALS[head].style,
                       scale*density, body.title(), look[3] if len(look) > 3 else 50)
            asked["_joints"] = pose["_joints"]      # whatever breaks in starts from here, the board included
            if pose.get("_beat", (None,))[0] != "dim":
                v[83] = max(v[83], self.dimming)
            v[74] = float(backdrop is not None and backdrop > .54)
            if v[67] in (1, 3, 6):
                self.paint_board(scale*density)
            if pose.get("facing", 1) < 0:
                ox += 2*facing*bones.pelvis[0]*scale
                facing *= -1
            oy -= sample[2]
            breath, folded = pose.get("_breath"), 0.
            if shelf:
                # Only effects may spill above the screen. Measure after
                # gesture, breath and build adjustments, including in flight.
                top = head_top(v, scale)+2.4*scale*hat     # folded, the hat rests just above the glass
                if breath:
                    # Seat him low enough for the whole breath. Pinning each
                    # frame's head to the bezel slid his seat 4 px per breath.
                    for k in range(12):
                        step = packet({**pose, "_breath": (k/12, *breath[1:])}, bones, sample,
                                      MATERIALS[head].style, scale*density, body.title(),
                                      look[3] if len(look) > 3 else 50)
                        step[74], step[83] = v[74], v[83]
                        top = max(top, head_top(step, scale)+2.4*scale*hat)
                oy = max(oy, top+1)
                # It opens as he hops down to where there is room for it.
                folded = max(0., min(1., 1-((oy-head_top(v, scale))/scale-4)/20))
            sleep = 1. if pose.get("eyes") == "sleep" else min(1., pose.get("fx_sleep", 0.) / .6)
            reduced = len(look) > 4 and look[4]
            if reduced or sleep >= .5:
                # Hold the reflected light as well as the code and glitch clocks.
                v[7], v[79] = 1. - .65*sleep, 0.
            view = (C.c_float*6)(ox*density, oy*density, facing, more and body == "skater",
                                 sleep, reduced)
            act = pose.get("_magic") or (pose["_beat"][2].get("dress") if "_beat" in pose else None)
            busy = act is None and bool(pose.get("_props") or "_camp" in pose)
            size = ctx.get_target().get_width(), ctx.get_target().get_height()

            def draw(v, act, cloth, view=view):
                wear = (C.c_float*96)(0, breath[0]*4 if breath else v[0])
                if hat and v[15] > 0:
                    wear[3] = 1
                    wear[64:84] = magic.dress(v, act, gathered(v), folded=folded, busy=busy)
                if costume and v[15] > 0:
                    wear[0], wear[2] = WORN[costume].number, gathered(v)
                    self.cloth[cloth] = self.cloth.get(cloth) or Cloth(self.gl.figure_cloth)
                    world = None
                    if moving and not reduced:
                        x, y, now, left = moving
                        unit = 1/scale
                        world = x*unit+(ox-start[0])*unit, -y*unit-(oy-start[1])*unit, now, left
                    points = self.cloth[cloth].points(v, costume, facing, world,
                                                      breath[0] if breath and not reduced else None)
                    for i, point in enumerate(points):
                        wear[4+4*i:7+4*i] = point
                image = cairo.ImageSurface(cairo.FORMAT_ARGB32, *size)
                buf = C.c_char.from_buffer(image.get_data())
                if not self.gl.figure_draw(self.handle, v, view, wear, *size, C.byref(buf), self.timer):
                    raise RuntimeError("frame readback failed")
                image.mark_dirty()
                return image

            image = draw(v, act, 0)
            if act and act.get("second"):
                # The other one, in the same clothes. He starts out behind him, and he's a mirror image: his fire
                # trails the other way, so it never covers a face.
                from .acts import mirrored
                other, dress, front = act["second"]
                spare = {"_camp": (type(v)(*mirrored(list(other))), 1.)}
                other = packet(spare, bones, sample, MATERIALS[head].style, scale*density, body.title(),
                               look[3] if len(look) > 3 else 50)
                other[74], other[83] = v[74], v[83]
                under = cairo.Context(image)
                under.set_operator(cairo.OPERATOR_OVER if front else cairo.OPERATOR_DEST_OVER)
                there = (C.c_float*6)(*view)
                there[2] *= -1
                under.set_source_surface(draw(other, dress, 1, there))
                under.paint()
            if act and act.get("show"):
                from . import conjure
                conjure.paint(image, act["show"], v, act, ox*density, oy*density, facing, scale*density)
            image.set_device_scale(density, density)
            return image
        except (OSError, AttributeError, RuntimeError) as exc:
            self.failed = True
            self.close()
            print(f"Using the original desktop drawing ({exc}). Check graphics support and restart the worker to retry.",
                  file=sys.stderr)
            return None
