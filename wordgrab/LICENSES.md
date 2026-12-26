# Word Grab: third-party material

## The reading network

`models/letters.net`, 393,839 bytes, is the network inside Tesseract's fast English language file, licensed under the Apache License,
Version 2.0. BrOS changed it: `tools/pack-letters.py` keeps the network and its alphabet, drops the word lists and the old
recognizer, and writes our own file format. The license text is in [licenses/Apache-2.0.txt](licenses/Apache-2.0.txt).

| | |
|---|---|
| Made from | `eng.traineddata`, 4,113,088 bytes, from github.com/tesseract-ocr/tessdata_fast, last changed in commit `923915d4ced2a7235221788285785a29c4a42d4a` of 2017-09-14, downloaded 2026-12-25 |
| Its SHA-256 | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |
| Its version string | `4.00.00alpha:eng:synth20170629` |
| Layers | `1,36,0,1 Ct3,3,16 Mp3,3 Lfys48 Lfx96 Lrx96 Lfx192 O1c1` |
| Our file's SHA-256 | `2288e7f2e7df149b71fc467314945be9222842b302e5690ac06e1f0deb4a679d` |

It knows every character on an English keyboard except `^` and the backtick.

## Linked libraries

- **ZXing-C++** 3.2.0, Apache License 2.0, for QR codes and barcodes. It is in the release already, for LibreOffice.
  `prebuilt/wordgrab` is `engine/` built against its headers.
- The C++ library.

## Ideas, with our own code

- The arithmetic of the layers follows Tesseract's, so that its network gives the same answers. None of its code is here, and
  neither Tesseract nor Leptonica is linked or needed.
