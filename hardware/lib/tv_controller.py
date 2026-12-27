"""Fit a whole output. Displays owns the pipe and Halfpipe owns the rollback."""
import json
import math
from pathlib import Path
import secrets
import sys
import time

if not __package__:
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "send/lib")]
from hardware.lib import displays
from hardware.lib.display_layout import CHANGED, Layout, Refused
from hardware.lib.tv_profiles import TVProfiles, check_fit, observe


EDIT_SECONDS = 180


def box_args(box):
    # Only validated logical integers, never picker strings or labels.
    if box is None:
        return "nil"
    return "{x=%d,y=%d,width=%d,height=%d}" % tuple(box[k] for k in ("x", "y", "width", "height"))


class Controller:
    def __init__(self, request, folder, port, layout=None):
        self.request, self.port = request, port
        self.profiles = TVProfiles(folder)
        self.ticket = ""
        self.deadline = 0
        self.kept = False
        self.opening = True
        self.edit_token = ""
        self.idle = secrets.token_hex(16)
        rows = json.loads(request("j/monitors all"))
        self.selected = observe(rows, port)
        if not self.selected:
            raise Refused("Fit needs an awake, independent TV and a desktop that supports TV fitting.")
        desc = self.selected.descriptor
        if layout is not None and desc["token"] != layout:
            raise Refused(CHANGED)
        screen = next(s for s in Layout(rows).screens if s["port"] == port)
        self.target = dict(desc, label=screen["label"], number=screen["number"])

    def read(self):
        return observe(json.loads(self.request("j/monitors all")), self.port)

    def call(self, op, extra=""):
        return self.request(f'/repl HyprBroTV("{op}","{self.ticket}"{extra})').strip()

    def undo(self):
        if self.ticket:
            try:
                self.call("undo")
            except OSError:
                pass  # Halfpipe still holds the timer.
            finally:
                self.ticket = self.edit_token = ""
                self.deadline = 0
                self.idle = secrets.token_hex(16)

    def verify(self):
        now = self.read()
        if (not self.selected.same_target(now) or now.active != self.box
                or time.monotonic() >= self.deadline):
            raise Refused("The preview ended or the TV changed. Check the screen and try again.")
        return now

    def begin(self, box, *, adjust=False):
        # Promotion keeps the same Lua owner so even a lost reply can undo.
        # The picker gets a separate edit token that cannot confirm a trial.
        promoting = bool(self.edit_token)
        if self.kept or (self.ticket and not promoting):
            raise Refused(CHANGED)
        if adjust and (self.selected.active is None or promoting or box is not None):
            raise Refused(CHANGED)
        if box is not None:
            if self.selected.active is not None and not promoting:
                raise Refused("Choose Adjust before changing the edges.")
            check_fit(box, self.target)
        elif promoting:
            raise Refused("Choose the visible edges first.")
        try:
            if promoting:
                self.verify()
            self.box = box
            self.ticket = self.ticket or secrets.token_hex(16)
            self.edit_token = secrets.token_hex(16) if adjust else ""
            self.deadline = time.monotonic() + (EDIT_SECONDS if adjust else displays.SECONDS)
            action = "promote" if promoting else "adjust" if adjust else "try"
            extra = (f',"{self.port}","{self.selected.generation}",'
                     f'{box_args(box)},{box_args(self.selected.active)}')
            result = self.call(action, extra)
            if result == "busy":
                raise Refused("Keep or undo the other display preview first.")
            if result != "ok":
                raise Refused(CHANGED)
            self.verify()
        except BaseException:
            self.undo()
            raise

    def commit(self, allowed=None):
        if not self.ticket or self.edit_token:
            raise Refused(CHANGED)
        try:
            now = self.verify()
            if allowed and not allowed():
                raise Refused(CHANGED)
            if self.call("keep") != "ok":
                raise Refused(CHANGED)
            self.ticket = ""
            self.deadline = 0
            self.kept = True
            return now
        finally:
            self.undo()

    def keep(self):
        # No write until the compositor confirms this exact live trial.
        now = self.commit()
        try:
            if self.box is None:
                if self.profiles.reset(now, self.read()):
                    return "Reset this TV for the current mode."
            elif self.profiles.keep(self.selected, now, dict(now.descriptor, rect=self.box), confirmed=True):
                return ("Confirm this fit each time you reconnect this TV." if self.weak
                        else "Saved for this TV.")
        except displays.ERRORS:
            pass
        return "The change is live, but the saved fit couldn’t be updated. Check your free space."

    @property
    def weak(self):
        return self.target["key"].startswith("v1:port:")

    def state(self, notice=""):
        if self.ticket:
            try:
                now = self.verify()
            except Refused as exc:
                self.undo()
                notice = str(exc)
        if not self.ticket:
            now = self.read()
            if not self.selected.same_target(now) or not self.kept and now != self.selected:
                raise Refused(CHANGED)
        offer = self.profiles.offer(now)
        # Only the opening grid needs a suggestion. Reconnect never opens a grid.
        start = None
        if self.opening and not offer and not self.ticket and not self.kept:
            start = self.profiles.starting_edges(now)
        self.opening = False
        remaining = max(0, math.ceil(self.deadline - time.monotonic()))
        editing = bool(self.edit_token)
        return dict(target=self.target, token=self.edit_token or self.ticket or self.idle, active=now.active,
                    startingEdges=start, editing=editing, edges=self.selected.active if editing else None,
                    editSeconds=remaining if editing else 0,
                    offer=offer.rect if offer else None, weak=self.weak, notice=notice, kept=self.kept,
                    reset=bool(self.ticket and not editing and self.box is None),
                    seconds=0 if editing else remaining)

    def handle(self, msg):
        op = msg.get("op")
        if op == "read":
            return ""
        if self.kept or msg.get("token") != (self.edit_token or self.ticket or self.idle):
            raise Refused(CHANGED)
        if self.ticket:
            if self.edit_token and op == "try":
                self.begin(msg.get("rect"))
                return ""
            if op == "keep":
                return self.keep()
            if op == "undo":
                self.undo()
                return "Preview canceled."
            raise Refused("Keep or undo this preview first.")
        if op not in ("try", "reset", "adjust") or self.read() != self.selected:
            raise Refused(CHANGED)
        if op == "try" and msg.get("rect") is None:
            raise Refused("Choose the visible edges first.")
        self.begin(msg["rect"] if op == "try" else None, adjust=op == "adjust")
        return ""


def reconnect(request, folder, current):
    """Run after layout recall. Never rewrite a profile with a rescaled box."""
    try:
        rows = json.loads(request("j/monitors all"))
        view = Layout(rows)
    except displays.ERRORS:
        return
    profiles = TVProfiles(folder)
    for screen in view.screens:
        if screen["internal"] or not current():
            continue
        editor = None
        try:
            port = screen["port"]
            before = observe(rows, port)
            if not before or before.active is not None:
                continue
            offer = profiles.offer(before)
            if not offer or offer.requires_confirmation:
                continue
            editor = Controller(request, folder, port, view.token)
            restore = profiles.restore(offer, editor.selected)
            if restore and current():
                editor.begin(restore["rect"])
                editor.commit(lambda: current() and profiles.restore(offer, before))
        except displays.ERRORS:
            pass
        finally:
            if editor:
                editor.undo()


if __name__ == "__main__":
    def create(request, folder, _pid):
        if len(sys.argv) not in (2, 3):
            raise Refused("Choose a TV in Displays.")
        return Controller(request, folder, *sys.argv[1:])

    displays.main(create)
