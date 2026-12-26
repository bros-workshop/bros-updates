"""One local wake phrase detector. The only output from the model process is a hit."""
import hashlib
from pathlib import Path
import sys
import tempfile

MODEL = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
BASE = Path.home() / ".local/share/bros-models/speech" / MODEL
KIT = Path.home() / ".local/share/parakeet/venv/share/hey-bro"      # the speech kit brings the same files


# Unmodified files in the k2-fsa kws-models archive. See README for provenance.
DIGESTS = {
    "tokens": "fd2ded4050a55d2b1578870ba8697d02371980217806b7558bd0a5cc60f3ba53",
    "bpe": "c8a2a0129c4ab8e463164c142f82d25649661b122c8cd0b7aab5c9e80b90ad24",
    "encoder": "1e721676515bcd42a186979733981213c66c80db680e1cc582dfedf3be76e678",
    "decoder": "e40ff43297abe815e8898494c17e71bba2152d9d40fa3eb803f75d0f7533329a",
    "joiner": "eae9da0c7e1e6c6a3f4cc42d167899c388f6c6701b94cb96320e4f55df79624c",
}


def files(base=None):
    base = base or (KIT if KIT.is_dir() else BASE)
    paths = {"tokens": base / "tokens.txt", "bpe": base / "bpe.model"}
    for part in ("encoder", "decoder", "joiner"):
        paths[part] = base / (part + "-epoch-12-avg-2-chunk-16-left-64.int8.onnx")
    for name, path in paths.items():
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != DIGESTS[name]:
                raise ValueError("Unexpected keyword model")
    return paths


def model():
    import numpy as np
    import sherpa_onnx
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from jean import CACHE
    import voice_setting
    import wake_phrase
    # The speech kit has SentencePiece. An older one borrows it from his voice. No text or audio on disk.
    sys.path.append(str(CACHE))
    import sentencepiece
    paths = files()
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(paths.pop("bpe")))
    known = {line.split()[0] for line in paths["tokens"].read_text().splitlines() if line.strip()}
    try:
        line = wake_phrase.keyword(voice_setting.phrase(), tokenizer, known)
    except wake_phrase.Refused:
        line = wake_phrase.keyword(wake_phrase.DEFAULT, tokenizer, known)
    with tempfile.TemporaryFile() as keywords:
        keywords.write((line + "\n").encode())
        keywords.seek(0)
        engine = sherpa_onnx.KeywordSpotter(
            **{k: str(p) for k, p in paths.items()}, num_threads=1,
            keywords_score=wake_phrase.SCORE, keywords_threshold=wake_phrase.THRESHOLD,
            keywords_file=f"/proc/self/fd/{keywords.fileno()}")
    stream = engine.create_stream()

    def detect(block):
        samples = np.frombuffer(block, dtype="<i2").astype(np.float32) / 32768
        stream.accept_waveform(16000, samples)
        while engine.is_ready(stream):
            engine.decode_stream(stream)
            if engine.get_result(stream) == "WAKE":
                return True
        return False
    return detect


def listen(source, detect):
    # Consume 80 ms at a time. No replay buffer. Discard all decoder state on exit.
    while len(block := source.read(2560)) == 2560:
        if detect(block):
            return True
    return False


def safe_source(objects, own_pid=None, *, released=False):
    """Require positive evidence of an unmuted default and a clear graph."""
    default = None
    sources = {}
    clients = {item["id"]: item["info"]["props"].get("application.process.id")
               for item in objects if item.get("type", "").endswith(":Client")}
    for item in objects:
        if item.get("type", "").endswith(":Metadata") and item.get("props", {}).get("metadata.name") == "default":
            for entry in item.get("metadata", []):
                if entry.get("subject") == 0 and entry.get("key") == "default.audio.source":
                    default = entry["value"]["name"]
        if not item.get("type", "").endswith(":Node"):
            continue
        info = item["info"]
        props = info["props"]
        kind = props.get("media.class", "")
        if not released and props.get("application.name") in ("BigBroVoice", "BigBroInbox"):
            return None
        if str(props.get("media.role", "")).lower() in ("communication", "phone", "game"):
            return None
        if kind.startswith("Stream/Input/"):
            # Native pw-record publishes its PID on the client, not the stream.
            pid = clients.get(props.get("client.id"), props.get("application.process.id"))
            if not own_pid or str(pid) != str(own_pid):
                return None
        if kind == "Audio/Source":
            params = info.get("params", {}).get("Props", [])
            if any(p.get("mute") is False and not p.get("softMute") for p in params):
                sources[props["node.name"]] = int(props["object.serial"])
    return sources.get(default)


if __name__ == "__main__":
    detector = model()
    print("ready", flush=True)
    if listen(sys.stdin.buffer, detector):
        print("hit", flush=True)
