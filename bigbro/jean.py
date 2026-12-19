"""Stream local Jean speech. Keep text off the command line and use only the offline kit."""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile

DATA = Path.home() / ".local/share/bros-models"
CACHE = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "hyprbro/pocket-4.0.1-py314"


def checked(path, digest):
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != digest:
            raise ValueError("Unknown Pocket TTS runtime")
    return path


def unpack(wheel, target):
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if not name.startswith(("torch/include/", "torch/test/")) and "/tests/" not in name:
                archive.extract(name, target)


def prepare():
    # The optional offline kit includes a broken tokenizers 1.0 wheel and its replacement.
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with CACHE.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not CACHE.exists():
                install()
    sys.path.insert(0, str(CACHE))


def install():
    runtime = DATA / "runtime"
    wheels = checked(runtime / "pocket-tts-wheels.tar",
                     "4b13baeaa96412381530f7b6eecb8db9135dcceab50ae2ec690fef500fe58d1d")
    tokenizer = checked(next(runtime.glob("tokenizers-0.23.3-*.whl")),
                        "376851d22bcf9d650a5c3090bb83e6cf9e895fbf0595369fa4cd43c1f69b5f87")
    # The timer and dashboard share a lock. Reclaim interrupted work.
    target = CACHE.with_name(CACHE.name + ".preparing")
    if target.exists():
        shutil.rmtree(target)
    try:
        with tarfile.open(wheels) as kit:
            for item in kit:
                if item.name.endswith(".whl") and not item.name.startswith("wheels/tokenizers-"):
                    unpack(io.BytesIO(kit.extractfile(item).read()), target)
        unpack(tokenizer, target)
        target.rename(CACHE)
    finally:
        if target.exists():
            shutil.rmtree(target)


def runtime():
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", OMP_NUM_THREADS="2")
    prepare()
    from pocket_tts import TTSModel
    return TTSModel


def prime():
    # Only the disposable AC preparation process writes bytecode. Import the
    # exact inference dependencies without constructing a model or a player.
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = False
        runtime()
    finally:
        sys.dont_write_bytecode = previous
    (CACHE / ".imports-ready").touch()


def prepare_idle():
    if (CACHE / ".imports-ready").exists() or not (DATA / "runtime/pocket-tts-wheels.tar").is_file():
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lingo/lib"))
    from thinking import enough_memory, idle_on_power
    if idle_on_power() and enough_memory() and shutil.disk_usage(Path.home()).free > 2 * 1024**3:
        prime()


def load():
    TTSModel = runtime()
    base = DATA / "speech/pocket-tts-100m/languages/english"
    config = (CACHE / "pocket_tts/config/english.yaml").read_text()
    for name, file in (("weights_path", "model.safetensors"), ("weights_path_without_voice_cloning", "model.safetensors"),
                       ("tokenizer_path", "tokenizer.json")):
        config = re.sub(rf"(?m)^( *){name}: .*", lambda m: m[1] + name + ": " + json.dumps(str(base / file)), config)
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml") as out:
        out.write(config)
        out.flush()
        model = TTSModel.load_model(config=out.name)
    return model, model.get_state_for_audio_prompt(str(base / "embeddings/jean.safetensors"))


class InboxAudio:
    """One announcement at 24 kHz, with no lookahead or gain riding."""

    def __init__(self):
        import numpy as np
        # +4 dB overall. Subtract a delayed pair from the current pair
        # for another ~1.6 dB near 3 kHz, tapering off above consonants.
        self.taps = np.array([1.68, .10, 0, -.10, -.10], dtype=np.float32)
        self.history = np.zeros(len(self.taps) - 1, dtype=np.float32)

    def process(self, samples):
        import numpy as np
        if not samples.size:
            return samples
        joined = np.concatenate((self.history, samples))
        self.history = joined[-len(self.history):].copy()
        boosted = np.convolve(joined, self.taps, mode="valid")
        # Bend only the tallest peaks smoothly toward .84 (-1.5 dBFS).
        peaks = np.abs(boosted) > .60
        high = boosted[peaks]
        limited = .60 + .24 * np.tanh((np.abs(high) - .60) / .24)
        boosted[peaks] = np.copysign(limited, high)
        return boosted


def serve():
    # One inference at a time. The control thread can cut playback even during a
    # blocking write, and cancel queued answers before a cold load finishes.
    incoming = sys.argv[1:] == ["--incoming"]
    name = "BigBroInbox" if incoming else "BigBroVoice"
    jobs = queue.Queue()
    lock = threading.Lock()
    player = None

    def work():
        nonlocal player
        model, state = load()
        print("ready", flush=True)
        while job := jobs.get():
            turn, text, stop = job
            with lock:
                if stop.is_set():
                    continue
                player = subprocess.Popen(["pw-play", f"--properties={{ application.name = {name} }}",
                                           "--raw", "--rate=24000", "--channels=1",
                                           "--format=s16", "-"], stdin=subprocess.PIPE, bufsize=0)
            with player:
                audio = InboxAudio() if incoming else None
                try:
                    for chunk in model.generate_audio_stream(state, text, stop=stop):
                        if not stop.is_set():
                            samples = chunk.detach().numpy()
                            if audio:
                                samples = audio.process(samples)
                            pcm = (samples.clip(-1, 1) * 32767).astype("<i2").tobytes()
                            player.stdin.write(pcm)
                except BrokenPipeError:
                    if not stop.is_set():
                        raise
            with lock:
                if not stop.is_set():
                    if player.returncode:
                        raise OSError("Playback failed")
                    print(turn, flush=True)
                player = None

    def failed(_):
        os._exit(1)

    threading.excepthook = failed
    worker = threading.Thread(target=work)
    worker.start()
    stop = threading.Event()
    for line in sys.stdin:
        request = json.loads(line)
        with lock:
            stop.set()
            if player:
                player.kill()
            if request:
                stop = threading.Event()
                jobs.put((*request, stop))
    jobs.put(None)
    worker.join()


if __name__ == "__main__":
    if sys.argv[1:] == ["--prepare"]:
        prepare_idle()
    else:
        serve()
