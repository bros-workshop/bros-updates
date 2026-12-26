# Credits and licenses for the speech kit

The kit is a separate download. BrOS updates don't carry it. Speak Easy and Big Bro use the same copy.

- **The full model** is [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) by NVIDIA, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **The small model** is [Parakeet TDT-CTC 110M](https://huggingface.co/nvidia/parakeet-tdt_ctc-110m) by NVIDIA, under the same license.
- The sherpa-onnx project converted both to ONNX and reduced them to 8-bit numbers. We carry the files as they are. The small model's two have new names.
- **Hey Bro’s model** is the [GigaSpeech keyword model](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models) by the k2-fsa project (Apache License 2.0). [SentencePiece](https://github.com/google/sentencepiece) by Google (Apache License 2.0) spells the phrase for it.
- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) runs it (Apache License 2.0). It includes ONNX Runtime by Microsoft (MIT) and a copy of the ALSA library (LGPL 2.1 or later).
- [NumPy](https://numpy.org) (BSD 3-Clause) includes OpenBLAS (BSD 3-Clause) and the GCC runtime libraries (GPL 3 with the runtime exception). SentencePiece brings one of those too.

The license texts for sherpa-onnx and NumPy are in the kit, beside each package.
