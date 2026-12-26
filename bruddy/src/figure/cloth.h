// The parts of a costume that hang free. Points on short strands fall, drag
// through still air and rest on his body. Written for Little Bro after Jakobsen,
// "Advanced Character Physics" (2001). Units are the rig's, y up. No allocation.
#include <math.h>

enum { CLOTH_POINTS = 15 };
struct cloth_scene {
    float anchor[3][3];         // one per strand
    float hip[3], chest[3];     // the torso's ends
    float hip_radius, chest_radius;
    float ball[3];              // the head
    float ball_radius, floor;
};

static void cloth_push(float *p, const float *center, float radius) {
    float d[3] = {p[0] - center[0], p[1] - center[1], p[2] - center[2]};
    float length = sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
    if (length < radius && length > 1e-4f)
        for (int i = 0; i < 3; i++)
            p[i] = center[i] + d[i] * radius / length;
}

// points and before are 15 xyz triples in the world. Both scenes are the same
// moment apart as seconds. damping near 0 settles, near 1 swings. air is how much
// the cloth catches: a light scarf streams, a drawstring barely lifts. It ripples
// along its length at speed, on the caller's clock.
void figure_cloth(float (*points)[3], float (*before)[3], const int *counts, const float *segments,
                  const struct cloth_scene *from, const struct cloth_scene *to, float seconds, int steps,
                  float damping, float wind, float air, float clock) {
    const float *a = (const float *)from, *b = (const float *)to;
    float dt = seconds / steps, drag = expf(-air * dt);
    for (int step = 1; step <= steps; step++) {
        struct cloth_scene s;
        float at = (float)step / steps;
        for (unsigned i = 0; i < sizeof s / sizeof(float); i++)
            ((float *)&s)[i] = a[i] + (b[i] - a[i]) * at;
        float rush = fminf(160, fabsf(b[0] - a[0]) / seconds);
        for (int strand = 0, first = 0; strand < 3 && counts[strand]; first += counts[strand++]) {
            int n = counts[strand];
            for (int i = 1; i < n; i++) {
                float *p = points[first + i], *old = before[first + i];
                for (int k = 0; k < 3; k++) {
                    float now = p[k];
                    p[k] += (now - old[k]) * damping * drag;
                    old[k] = now;
                }
                p[0] += wind * i / n * dt * dt;
                p[1] += (rush * air * .55f * sinf(13 * (clock + at * seconds) - 1.25f * i + strand) - 620.f) * dt * dt;
            }
            for (int pass = 0; pass < 4; pass++) {
                for (int k = 0; k < 3; k++)
                    points[first][k] = before[first][k] = s.anchor[strand][k];
                // Each neighbor keeps its distance, every second one resists a sharp fold.
                for (int span = 1; span <= 2; span++)
                    for (int i = 0; i + span < n; i++) {
                        float *p = points[first + i], *q = points[first + i + span], d[3], length = 0;
                        for (int k = 0; k < 3; k++) {
                            d[k] = q[k] - p[k];
                            length += d[k] * d[k];
                        }
                        length = sqrtf(length) + 1e-5f;
                        float want = segments[strand] * (span == 1 ? 1 : 1.80f);
                        if (span == 2 && length > want)
                            continue;
                        float move = (length - want) / length * (span == 1 ? 1 : .35f);
                        float share = i ? .5f : 0;
                        for (int k = 0; k < 3; k++) {
                            p[k] += d[k] * move * share;
                            q[k] -= d[k] * move * (1 - share);
                        }
                    }
                for (int i = 1; i < n; i++) {
                    float *p = points[first + i], axis[3], center[3], along = 0, size = 1e-5f;
                    for (int k = 0; k < 3; k++) {
                        axis[k] = s.chest[k] - s.hip[k];
                        along += (p[k] - s.hip[k]) * axis[k];
                        size += axis[k] * axis[k];
                    }
                    along = fminf(1, fmaxf(0, along / size));
                    for (int k = 0; k < 3; k++)
                        center[k] = s.hip[k] + axis[k] * along;
                    cloth_push(p, center, s.hip_radius + (s.chest_radius - s.hip_radius) * along);
                    cloth_push(p, s.ball, s.ball_radius);
                    p[1] = fmaxf(p[1], s.floor);
                }
            }
        }
    }
}
