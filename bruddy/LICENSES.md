# Little Bro: third-party material

Nothing third-party is vendored here. The rig, renderer, heads, props and clips are original code and data written for BrOS. The data model borrows standard ideas from 2D skeletal animation: bones with a setup pose, per-channel keyframe timelines, two-bone IK constraints with a weight and a bend direction, and crossfade mixing. Only the ideas are reused; no code or file format is copied.

`reference/` holds the owner's AI-generated mood boards. They are direction only and are never traced or embedded.

## Survey: existing rigs and runtimes (2026-12-02)

| Option | Code license | Why it was not adopted |
|---|---|---|
| Spine runtimes | Spine Runtimes License | Shipping the runtimes requires a paid Spine Editor license; not freely vendorable. |
| Rive | Runtimes MIT | Authoring needs the Rive editor (a GUI; clean exports are on paid plans). The .riv format is binary and not practical for agents to edit as text. |
| DragonBones | Runtimes MIT (C++ runtime last updated around 2018) | Unmaintained, tied to cocos2d-x/Egret factories, and built around image slots. The JSON format is verbose and display-oriented, and its editor is a closed GUI. |
| Lottie (thorvg, rlottie players, MIT) | MIT | A playback format with no skeleton, IK or runtime clip blending. Procedural deck heads and stroke limbs don't fit it. |
| Godot 2D skeletons | MIT | A whole engine, not something a small C layer-shell client can embed. |
| Free stick-figure packs (e.g. CC0 sprite sets on OpenGameArt and itch.io) | CC0 | Sprite sheets or Blender Grease Pencil, not a rig. They can't be recolored per deck or drawn as clean strokes at any scale. |
| CC0 3D mocap (e.g. Quaternius Universal Animation Library) | CC0 | Possible future motion reference (project a 3D walk to 2D). Not used yet. |

## Scarf cloth (round 6)

`rig/outfit.py` `scarf_sim` is original code written for Little Bro. It follows published methods only (no code copied): Thomas Jakobsen, "Advanced Character Physics" (GDC 2001), for Verlet integration with constraint relaxation; and Mueller, Heidelberger, Hennix and Ratcliff, "Position Based Dynamics" (2006), for the constraint formulation.

Survey (2026-12-02): `InteractiveComputerGraphics/PositionBasedDynamics` is MIT, but it is a large C++ framework for rigid bodies, solids and fluids. The small 2D Verlet cloth repositories found (Godot, SDL/C++, Java, Unity) did not show a clear license in what I could verify, and two tails of nine particles need about 70 lines. So I wrote it rather than vendoring anything.
