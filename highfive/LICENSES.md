# High Five: third-party material

## The two hand networks

    The hand detection and hand landmark networks are from MediaPipe by Google, licensed under the Apache License,
    Version 2.0. BrOS changed them: weights stored as bytes, and a different file format.

The license text is in [licenses/Apache-2.0.txt](licenses/Apache-2.0.txt).

| Ours, in `models/` | Made from | The name inside that file |
|---|---|---|
| `palm.net`, 1,225,472 bytes | `hand_detector.tflite` in `hand_landmarker.task` | `palmdetector_full_192x192_2021_09_30_v0` |
| `marks.net`, 2,858,448 bytes | `hand_landmarks_detector.tflite` in the same file | `handskeleton_handflag_handedness_full_2021_10_07_v0` |

**Where the license is stated.** Google's model card "Hand Tracking (Lite/Full) with Fairness, Oct 2021" says "LICENSED UNDER Apache
License, Version 2.0".

- Address: `https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Hand%20Tracking%20(Lite_Full)%20with%20Fairness%20Oct%202021.pdf`
- Read on December 24, 2026. SHA-256 `43127ff8a92e22717f0d8c30dab3efef4641a29cbf50b15ae3de001be94ab76b`
- It describes these two networks. The detector takes 192 x 192 x 3 and gives 2016 x 18. The tracker takes 224 x 224 x 3 and gives
  63 screen values, 63 world values, one for a hand being there and one for which hand it is. The files have the same inputs and
  outputs, and both carry "full" and a date from September and October 2021 in their names. The card doesn't print those names.
- It lists gesture recognition and hand control as intended uses. It rules out surveillance, recognizing people and decisions that
  lives depend on. High Five does none of these.

**The source file.** `hand_landmarker.task`, SHA-256 `fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1`, holds the two
files and nothing else. Both name MediaPipe as their author and leave the license field empty. There is no notice file to pass on.

**What we changed.** `tools/pack-model.py` turns 16-bit weights into bytes with a scale per channel, drops steps that only unpack or
reshape, and writes our own file format. Run on the source file it makes these two files again, byte for byte.

## What is not used

- **MediaPipe's library.** Its notice opens with "MediaPipe Tasks APIs send metrics about the performance and utilization of the APIs
  in your app to Google." High Five has none of that code, and its program can open no network connection (`sealed()` in
  `helper/main.cpp`).
- **LiteRT** 2.4.1 (Apache License 2.0). Used once on a developer's PC to check our numbers against. Not shipped, not needed.

## Ideas, with our own code

- How a palm becomes an upright crop, and the crop's proportions, follow MediaPipe's published hand pipeline.
- `Calm` in `engine/gestures.cpp` is the 1 euro filter from the paper by Casiez, Roussel and Vogel (CHI 2012).

## Linked libraries

The C++ library, and libsystemd (LGPL-2.1-or-later) to hear about lock and sleep and to tell systemd it is ready. Both belong to
the system.
