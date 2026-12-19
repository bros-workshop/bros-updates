"""Shape both bodies in the moving rig, preserving foot, grip and head contacts."""
from math import hypot


def reshape(v, amount):
    if amount == 0 or v[15] == 0:
        return v
    # The lower half of the range is intentionally milder than the upper half.
    fullness = amount if amount > 0 else amount * .48
    # Skater already tapers at the waist. Keep the center of the torso solid.
    taper = .35 if amount < 0 and v[73] else 1.
    # Ease into a rounder silhouette only above the three-quarter mark.
    roundness = max(0., 2*amount - 1)**2
    v[15] += 4.8 * fullness * taper + 2.7 * roundness
    v[19] *= 1 + .30 * fullness + .09 * roundness
    v[20] *= 1 + .31 * fullness + .19 * roundness
    v[21] *= 1 + .24 * fullness + .19 * roundness

    # Widen along the projected shoulder axis, including in a side view.
    dx, dz = v[56]-v[36], v[58]-v[38]
    width = max(.001, hypot(dx, dz))
    for i, side in ((24, -1), (44, 1)):
        spread = fullness + .32 * roundness
        x = side * spread * dx / width
        z = side * spread * dz / width
        v[i] += 1.9*x
        v[i+2] += 1.9*z
        v[i+4] += .85*x
        v[i+6] += .85*z
        v[i+12] += 2.5*x
        v[i+14] += 2.5*z
        v[i+16] += 5.2*x
        v[i+18] += 5.2*z
    return v
