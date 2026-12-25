"""Trying mouse settings on, for Studio (`mouse.py wear`; the line protocol is in studio/README.md, "Trying on").

Saved settings stay as they are until `keep`. What is worn goes to cursor-fluid over one connection held here, and
cursor-fluid drops it the moment that connection closes (fluid/effects/tryon.h). Leaving the page, closing Studio, a
crash and a kill therefore all end the same way: with the saved look.
"""
from __future__ import annotations

import copy
import json
import os
import select
import socket

NOT_RUNNING = "The mouse effects are not running, so changes here are saved without trying them on."
NOT_PLASMA = "Something else follows the mouse now, so changes here are saved without trying them on."


class Fitting:
    def __init__(self, owner, part=""):
        # `part` is the group a page of its own shows. That page names the settings without it.
        self.part = part
        self.owner, self.plasma, self.store = owner, owner.plasma, owner.effect_store
        self.cat, self.looks = owner.catalog(), owner.plasma.load_looks()
        self.sock = None
        self.fresh()

    # ---- the saved settings, and the outfit on top of them
    def look_now(self):
        look = self.plasma.State()
        return look.look if look.look in self.looks else "classic", dict(look.tweaks)

    def fresh(self):
        """Nothing is worn. Read what is saved."""
        self.deck = self.owner.deck()
        self.saved, self.saved_look = self.owner.load_state(), self.look_now()
        self.st, self.look = copy.deepcopy(self.saved), copy.deepcopy(self.saved_look)
        self.before = self.view(self.saved, self.saved_look)
        self.picked = []

    def view(self, st, look):
        state = self.plasma.State()
        state.look, state.tweaks = look
        out = {k: v for k, v in self.owner.snapshot(self.cat, st, self.deck).items() if "." in k or k in ("effect", "glass")}
        out.update(("fluid." + k, v) for k, v in self.plasma.settings_snapshot(self.looks, state).items() if k[0] != "_")
        return out

    @staticmethod
    def own(key, st, look):
        """A setting as it is stored. None = never set."""
        if key in ("effect", "glass"):
            return st.get(key)
        group, _, name = key.partition(".")
        if group == "fluid":
            return look if name == "look" else look[1].get(name)
        mine = st["params"].get(group) or {}
        return mine if name == "preset" else mine.get(name)

    def differs(self, key):
        return self.own(key, self.st, self.look) != self.own(key, self.saved, self.saved_look)

    def change(self, key, value):
        key = self.owner.setting_key(key)
        back = value is not None and value == self.before.get(key)   # its saved value again: exactly as it was stored
        group, _, name = key.partition(".")
        if group == "fluid":
            if back and name == "look":
                self.look = copy.deepcopy(self.saved_look)
            elif back and name not in self.saved_look[1]:
                self.look = self.plasma.turned(self.looks, *self.look, name, None)
            else:
                self.look = self.plasma.turned(self.looks, *self.look, name, value)
        elif back:
            mine, stored = self.st, self.saved
            if key not in ("effect", "glass"):
                mine, stored = self.st["params"], self.saved["params"]
                if name != "preset":
                    mine, stored, group = mine.setdefault(group, {}), stored.get(group, {}), name
            if group in stored:
                mine[group] = copy.deepcopy(stored[group])
            else:
                mine.pop(group, None)
        elif value is None:
            self.owner.unset(self.cat, self.st, self.deck, key)
        else:
            self.owner.put(self.cat, self.st, self.deck, key, str(value))
        # An empty group is the same as none.
        self.st["params"] = {k: v for k, v in self.st["params"].items() if v or k in self.saved["params"]}
        self.picked = [k for k in self.picked if k != key] + [key]

    def worn(self):
        now = self.view(self.st, self.look)
        self.picked = [k for k in self.picked if self.differs(k)]
        return {k: {"saved": self.before.get(k), "now": now[k]} for k in now
                if now[k] != self.before.get(k) or k in self.picked}

    # ---- the real thing
    def connect(self):
        self.leave()
        if not self.plasma.live_allowed():
            return False
        for door in self.plasma.trial_doors():
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            try:
                sock.settimeout(1)
                sock.connect(str(door))
                self.sock = sock
                return True
            except OSError:
                sock.close()
        return False

    def leave(self):
        if self.sock:
            self.sock.close()
        self.sock = None

    def show(self):
        """cursor-fluid answers once it has read the new settings."""
        parts = self.plasma.render(*self.look, self.looks), self.owner.render(self.cat, self.st, self.deck)
        text = "# trying on\n" + "".join(p for p in parts if p)
        try:
            return (self.sock or self.connect()) and self.sock.send(text.encode()) and self.sock.recv(16) != b""
        except OSError:
            return False

    # ---- what Studio says
    def unseen(self):
        """Plasma's own page has nothing to show while another effect is on."""
        if self.part and self.before["effect"] != "plasma":
            return {"live": False, "why": NOT_PLASMA}

    def hello(self, _):
        self.fresh()
        if self.unseen():
            return self.unseen()
        live = self.connect()
        self.leave()
        return {"live": live, "why": "" if live else NOT_RUNNING}

    def wear(self, values):
        if not self.picked:
            self.fresh()
        if self.unseen():
            return self.unseen()
        wrong = []
        for key, value in values.items():
            try:
                self.change(self.part + key, value)
            except (self.owner.Problem, self.plasma.Problem) as error:
                wrong.append(str(error))
        worn = self.worn()
        if not worn:
            self.leave()
        elif not self.show():
            self.leave()
            self.fresh()
            return {"live": False, "why": NOT_RUNNING}
        n = len(self.part)
        worn = {k[n:]: v for k, v in worn.items() if k.startswith(self.part)}
        return {"live": True, "worn": worn, "picked": [k[n:] for k in self.picked]} | ({"ok": False, "error": wrong[0]} if wrong else {})

    def off(self, _):
        self.leave()
        self.fresh()
        return {"worn": {}, "picked": []}

    def save_look(self, look):
        state = self.plasma.State()
        moved = self.plasma.write(state, self.plasma.render(*look, self.looks))
        self.plasma.mirror(self.looks)
        return moved

    def commit(self, look, change):
        """The look and the mouse settings in one step. Both are saved, or neither is."""
        with self.store.locked(self.plasma):
            was = self.look_now()
            with self.store.writer(self.owner, self.cat) as txn:
                if look is not None:
                    self.save_look(look)
                try:
                    change(txn)
                except Exception:
                    if look is not None:
                        self.save_look(was)
                    raise
            if look is not None:
                self.plasma.apply_live()

    def keep(self, _):
        receipt = {}

        def change(txn):
            if (txn.before, txn.deck, self.saved_look) != (self.saved, self.deck, was):
                raise self.store.Conflict("Something else changed the mouse settings meanwhile.")
            if self.st != txn.before:
                txn.commit(self.st, outfit=True)
                receipt["mouse"] = txn.receipt

        was, look = self.look_now(), self.look if self.look != self.saved_look else None
        self.commit(look, change)
        if look is not None:
            receipt["look"], receipt["kept"] = self.saved_look, self.look
        return self.off(None) | {"receipt": receipt}

    def undo(self, receipt):
        def change(txn):
            if "kept" in receipt and [*was] != receipt["kept"]:
                raise self.store.Conflict("The plasma changed since, so there is nothing to undo.")
            if "mouse" in receipt:
                txn.undo(receipt["mouse"])

        self.leave()
        was = self.look_now()
        self.commit(receipt.get("look"), change)
        return self.off(None)


def main(owner, part="") -> int:
    fit = Fitting(owner, part)

    def say(reply):
        os.write(1, (json.dumps(reply) + "\n").encode())

    def answer(line):
        try:
            (word, what), = json.loads(line).items()
            if word not in ("hello", "wear", "off", "keep", "undo"):
                raise ValueError("Unknown word " + word)
            return {"ok": True} | getattr(fit, word)(what)
        except (ValueError, OSError, owner.Problem, owner.plasma.Problem) as error:
            return {"ok": False, "error": str(error)}

    heard = b""
    while True:
        ready = select.select([0] + ([fit.sock] if fit.sock else []), [], [])[0]
        if fit.sock in ready:
            # cursor-fluid let go: something was saved, the Deck changed, or it stopped.
            try:
                gone = not fit.sock.recv(16)
            except OSError:
                gone = True
            if gone:
                fit.off(None)
                say({"ended": True})
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            return 0
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))
