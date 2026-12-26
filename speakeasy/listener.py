"""The speech model on its own, in the kit's Python. Sound comes in on stdin, words go out on stdout, a line each.
   in:   S start | A + 4-byte length + sound | E the key is up | X never mind"""
import json
from pathlib import Path
import sys
from threading import Condition, Thread

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "bigbro")]
from take import Take  # noqa: E402
import spoken  # noqa: E402


def serve(source, emit, load):
    changed = Condition()
    take = ended = None
    gone = False
    decode = None

    def read():
        nonlocal take, ended, gone
        while kind := source.read(1):
            data = source.read(int.from_bytes(source.read(4), "little")) if kind == b"A" else b""
            with changed:
                if kind == b"S":
                    take, ended = Take(lambda sound: decode(sound), spoken.join), False
                elif kind == b"A" and take:
                    take.add(data)
                elif kind == b"E":
                    ended = True
                elif kind == b"X":
                    take = None
                changed.notify()
        with changed:
            gone = True
            changed.notify()

    # Read while the model loads, so the first words are waiting for it.
    Thread(target=read, daemon=True).start()
    decode = load()
    emit(dict(ready=True))
    while True:
        with changed:
            changed.wait_for(lambda: gone or take and (ended or take.due()))
            if gone:
                return
            mine, final = take, ended
        text = mine.finish() if final else mine.look()
        with changed:
            if take is not mine:
                continue            # thrown away meanwhile
            if final:
                take = None
        emit(dict(final=final, text=text))


def load():
    import os
    import parakeet
    return parakeet.recognize(max(2, min(4, (os.cpu_count() or 4) // 2)))


if __name__ == "__main__":
    serve(sys.stdin.buffer, lambda event: print(json.dumps(event), flush=True), load)
