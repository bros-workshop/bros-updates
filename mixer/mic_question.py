"""One small card about a microphone: what is in the headphone jack, or whether to use a Bluetooth headset's.

mics.lua leaves a file when it can't know; the file starts this through bros-mic-question.path. It asks, passes the
answer on and ends."""
import os
from pathlib import Path
import subprocess
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import mixer

SECONDS = 25
JACK = ("Do your headphones have a mic?", "The headphone jack can’t tell. I’ll remember your answer.",
        dict(headset="They have a mic", headphones="No mic"))
BLUETOOTH = ("Use the mic on {label}?", "Music will sound like a phone call while an app is listening.",
             dict(use="Use that mic", keep="No thanks"))


def question():
    """What to ask about, taken so that it is asked once."""
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = base / "wireplumber/bros-mic-question"
    try:
        lines = path.read_text().splitlines()
        path.unlink()
    except FileNotFoundError:
        return {}
    return dict(line.split("=", 1) for line in lines if "=" in line)


def show(title, body, choices):
    """The button pressed, or nothing. Device names are untrusted, so they are never markup."""
    body = body.replace("<", "‹").replace(">", "›")
    try:
        subprocess.run(["gdbus", "wait", "--session", "--timeout", "60", "org.freedesktop.Notifications"], check=True, timeout=70)
        done = subprocess.run(["notify-send", "--app-name=Microphone", "--icon=audio-headset", "--transient",
                               "--hint=boolean:suppress-sound:true", f"--expire-time={SECONDS * 1000}",
                               *(f"--action={key}={text}" for key, text in choices.items()), "--", title, body],
                              stdout=subprocess.PIPE, text=True, timeout=SECONDS + 5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip()


def ask(about, show=show):
    st = mixer.read_state()
    jack = next((j for j in mixer.microphones(st["_graph"]).get("jacks", []) if j["card"] == about.get("jack") and j["ask"]), None)
    if jack:
        answer = show(*JACK)
        if answer in JACK[2]:
            mixer.tell_microphones(card=jack["card"], answer=answer)
    mic = next((d for d in st["devices"] if d["kind"] == "input" and d["name"] == about.get("bluetooth")), None)
    now = st["default"]["input"]["effective"]
    if mic and now and now != mic["name"]:
        title, body, choices = BLUETOOTH
        if show(title.format(label=mic["label"]), body, choices) == "use":
            mixer.tell_microphones(use=mic["name"])


if __name__ == "__main__":
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise SystemExit
    if about := question():
        try:
            ask(about)
        except mixer.MixerError as err:
            mixer.log_line("microphone question: " + err.message)
