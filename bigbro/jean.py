"""Stream Big Bro's local speech. Keep text off the command line and use only the offline kit."""
import contextlib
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
import types
import zipfile

DATA = Path.home() / ".local/share/bros-models"
CACHE = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache")) / "hyprbro/pocket-4.0.1-py314"


def checked(path, digest):
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != digest:
            raise ValueError("Unknown Pocket TTS runtime")
    return path


# Speech never opens these. A kit unpacked by an older release drops the first group once, and
# keeps the second because that release, after a rollback, would still import it.
NEVER = ("hf_xet/", "networkx/", "pygments/", "setuptools/", "torch/bin/", "torch/include/", "torch/test/")
SKIPPED = ("huggingface_hub/", "mpmath/", "scipy/", "scipy.libs/", "sympy/", "sympy-1.14.0.data/")
NEEDED = "torch/bin/torch_shm_manager"  # Torch refuses to start without it.


def unpack(wheel, target):
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name == NEEDED or not name.startswith(NEVER + SKIPPED) and "/tests/" not in name:
                archive.extract(name, target)


def trim():
    for name in NEVER:
        for path in (CACHE / name).glob("*"):
            if path.is_dir():
                shutil.rmtree(path)
            elif path != CACHE / NEEDED:
                path.unlink()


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
    skip_unused()
    from pocket_tts import TTSModel
    return TTSModel


def skip_unused():
    """Leave out what the kit imports and speech never calls. It is over half the wait for the first word.

    SciPy resamples voice recordings and writes WAV files, and the web clients download
    models. His voice and model are already on disk and his speech goes straight to the
    player. Torch's meta kernels plan shapes without data, for its compiler. The compiler
    decorator loads all of Dynamo to do nothing.
    """
    def missing(*_, **__):
        raise RuntimeError("Big Bro's voice doesn't use this")

    for name, calls in (("scipy", ()), ("scipy.signal", ("resample_poly",)), ("scipy.io", ()),
                        ("scipy.io.wavfile", ("read", "write")), ("requests", ("get",)),
                        ("huggingface_hub", ("hf_hub_download",)), ("torch._meta_registrations", ())):
        module = sys.modules[name] = types.ModuleType(name)
        module.__path__ = []
        for call in calls:
            setattr(module, call, missing)
        parent, _, child = name.rpartition(".")
        if parent in sys.modules:
            setattr(sys.modules[parent], child, module)
    import torch
    torch.compiler.disable = lambda fn=None, **_: fn if fn else lambda inner: inner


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
    trim()
    if (CACHE / ".imports-ready").exists() or not (DATA / "runtime/pocket-tts-wheels.tar").is_file():
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lingo/lib"))
    from thinking import enough_memory, idle_on_power
    if idle_on_power() and enough_memory() and shutil.disk_usage(Path.home()).free > 2 * 1024**3:
        prime()


@contextlib.contextmanager
def unfilled():
    """Skip the random numbers Torch fills each new layer with. The saved weights replace every one."""
    from torch.nn import init
    fills = {name: getattr(init, name) for name in ("kaiming_uniform_", "uniform_", "normal_")}
    try:
        for name in fills:
            setattr(init, name, lambda tensor, *_, **__: tensor)
        yield
    finally:
        for name, fill in fills.items():
            setattr(init, name, fill)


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
        with unfilled():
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
                player = subprocess.Popen(["pw-play", f"--properties={{ application.id = bros.bigbro application.name = {name} }}",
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
