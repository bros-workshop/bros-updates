"""How he stands on his board.

He rides the way his owner's pointer does: regular puts his left foot in front, goofy his right. It is a secret, so
nothing in the interface mentions it. The front shoe goes on the bare stripe by the front shoulder. The board is one
real object, so the stripe stays by its right rail and he faces us on some rides and away on others.
"""
from math import cos, sin

OVERLOOK, SWING = .27, -.10     # fromAbove() in props.glsl
DECK, AXLE = 13.2, 41.          # deckRide and wheelBase there
FRONT, BACK = 18.5, -17.5       # the middle of each shoe along the deck
SHOE = 3.65                     # from the ankle to the middle of the shoe
RIDES = {"board", "longboard", "kickturn", "kickflip", "deck_sit", "deck_up", "carry", "cruise", "scooter", "bridge", "lean_on", "surf", "evening"}


def goofy(deck):
    """The pointer's own setting, `bro cursor stance`, as the Deck in use carries it."""
    return (deck.get("cursor") or {}).get("stance") == "goofy"


def toward(goofy, facing):
    """1 when his toes point at us, -1 when his back is to us. facing is the way he is drawn: 1 goes right."""
    return 1 if (facing > 0) != bool(goofy) else -1


def on_deck(along, across=0., heading=(1., 0.), pitch=0.):
    """Where a spot on the grip is drawn: the same turns as board() in props.glsl."""
    axis, depth = heading
    x, y = along*cos(pitch)-sin(pitch), along*sin(pitch)+cos(pitch)
    x, z = x*axis-across*depth, x*depth+across*axis
    x, z = x*cos(SWING)+z*sin(SWING), z*cos(SWING)-x*sin(SWING)
    return x, DECK+AXLE*sin(pitch)+y*cos(OVERLOOK)-z*sin(OVERLOOK), y*sin(OVERLOOK)+z*cos(OVERLOOK)


def toes(angle, side, heading=(1., 0.)):
    """The way a shoe points, turned from the nose toward the rail he faces."""
    axis, depth = heading
    a, b = cos(angle), side*sin(angle)
    return a*axis-b*depth, a*depth+b*axis


def planted(along, angle, side, heading=(1., 0.), pitch=0., across=0.):
    """The ankle over a shoe standing on the grip, and which way the shoe points."""
    x, y, z = on_deck(along, across, heading, pitch)
    dx, dz = toes(angle, side, heading)
    return (x-SHOE*dx, y+5.6, z-SHOE*dz), (dx, dz)


def point(v, j, way):
    v[88+2*j:90+2*j] = way


STANDING = -.67, 0., 1., 0.     # how his shoes point when he only stands there
