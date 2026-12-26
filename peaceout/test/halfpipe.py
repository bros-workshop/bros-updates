"""A stand-in for Halfpipe's two sockets, with just enough of a desktop to put windows on. Used by t_reopen.py."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import re
import socket
import threading
import time

import desk as splits

FIELD = r'"((?:[^"\\]|\\.)*)"'


class Halfpipe:
    """monitors: {port: workspace in view}. apps: {program: (class, [titles])}: what opens when it is started."""

    def __init__(self, folder, monitors, apps=None, tells=True):
        self.folder, self.apps, self.tells = folder, apps or {}, tells
        self.lock, self.next, self.listeners = threading.RLock(), 0x10, []
        self.windows, self.trees, self.rules, self.log, self.where = {}, {}, {}, [], {}
        self.view, self.focused, self.active, self.typed = {}, next(iter(monitors)), "", None
        for port, name in monitors.items():
            self.view[port], self.where[name] = name, port
        self.serve = [self.listen(".socket.sock", self.answer), self.listen(".socket2.sock", self.listeners.append)]

    def listen(self, name, use):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(self.folder/name))
        server.listen(16)

        def loop():
            while True:
                try:
                    use(server.accept()[0])
                except OSError:
                    return
        threading.Thread(target=loop, daemon=True).start()
        return server

    def close(self):
        for sock in (*self.serve, *self.listeners):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def event(self, name, data=""):
        for sock in list(self.listeners):
            try:
                sock.sendall(f"{name}>>{data}\n".encode())
            except OSError:
                self.listeners.remove(sock)

    # ---------------------------------------------------------------------------------- windows
    def open(self, name, title, desk=None, pid=1, **more):
        with self.lock:
            address = f"0x{self.next:x}"
            self.next += 1
            rule = next((r for r in self.rules.values() if r["on"] and re.fullmatch(r["class"], name)), None)
            if rule:
                rule["on"] = False  # the next one of its kind takes over
            desk = rule["desk"] if rule else desk or self.view[self.focused]
            self.where.setdefault(desk, rule and rule["monitor"] or self.focused)
            self.windows[address] = dict(address=address, **{"class": name}, initialClass=name, title=title, pid=pid, desk=desk,
                                         floating=bool(rule and rule["float"]), stableId=f"{self.next:x}", fullscreen=0,
                                         pinned=False, at=[0, 0], size=[800, 600]) | more
            if not self.windows[address]["floating"]:
                self.trees.setdefault(desk, []).append(address)
                if rule and f"_{rule['place']}" in re.findall(r"_\d+", self.trees.get("=" + desk, "")):
                    self.trees["=" + desk] = re.sub(rf"_{rule['place']}\b", address, self.trees["=" + desk])
        self.event("openwindow", f"{address[2:]},{desk},{name},{title}")
        return address

    def start(self, name, titles, pid):
        time.sleep(.02)
        for title in titles:
            self.open(name, title, pid=pid)

    def shut(self, address):
        with self.lock:
            desk = self.windows.pop(address)["desk"]
            if address in self.trees.get(desk, []):
                self.trees[desk].remove(address)
        self.event("closewindow", address[2:])

    def title(self, address, title):
        self.windows[address]["title"] = title
        self.event("windowtitle", address[2:])
        self.event("windowtitlev2", f"{address[2:]},{title}")

    def split(self, desk):
        """The live split as Halfpipe tells it. A new window halves the last one."""
        kept = self.trees.get("=" + desk)
        if kept and "_" in kept:  # a place kept free isn't a window yet
            tree = splits.rename(splits.read(kept.replace("_", "x")), {a: a for a in self.trees.get(desk, [])})
            kept = tree and splits.write(tree)
        if kept and set(re.findall("0x[0-9a-f]+", kept)) == set(self.trees.get(desk, [])):
            return kept
        text = ""
        for address in reversed(self.trees.get(desk, [])):
            text = f"h1.0000({address},{text})" if text else address
        return text

    # ---------------------------------------------------------------------------------- requests
    def workspace(self, name):
        plain = name.removeprefix("name:")
        return {"address": plain, "name": plain, **({"id": int(name)} if name.isdigit() else {})}

    def answer(self, sock):
        with sock:
            text = sock.recv(65536).decode()
            with self.lock:
                reply = self.reply(text)
            sock.sendall(reply.encode())

    def reply(self, text):
        if text == "j/monitors":
            return json.dumps([dict(id=i, name=port, make="Bench", model=port, serial=f"S{port}77", x=1000*i, y=0, width=1000,
                                    height=800, scale=1, focused=port == self.focused, activeWorkspace=self.workspace(name))
                               for i, (port, name) in enumerate(self.view.items())])
        if text == "j/workspaces":
            return json.dumps([{**self.workspace(name), "monitor": port, **({"tiles": self.split(name)} if self.tells else {})}
                               for name, port in self.where.items()])
        if text == "j/clients":
            ports = list(self.view)
            return json.dumps([{"hidden": False, **{k: v for k, v in w.items() if k != "desk"}, "mapped": True, "grouped": [],
                                "workspace": self.workspace(w["desk"]), "monitor": ports.index(self.where[w["desk"]]),
                                "focusHistoryID": 0 if a == self.active else 3} for a, w in self.windows.items()])
        if text == "j/activewindow":
            return json.dumps({"address": self.active} if self.active else {})
        self.log.append(text)
        return self.evaluate(text) if text.startswith("/eval ") else self.dispatch(text.removeprefix("/dispatch hl.dsp."))

    def evaluate(self, text):
        value = lambda key: (found := re.search(key + r" = " + FIELD, text)) and json.loads(f'"{found[1]}"')
        if off := re.search(r"then b\.turn\(b\.q\[" + FIELD, text):
            for rule in self.rules.values():
                rule["on"] = rule["on"] and rule["app"] != off[1]
        for text in re.findall(r"^q\[#q\+1\] = .*", whole := text, re.M):
            text = text.partition("hl.window_rule(")[2]
            place = re.fullmatch(r"\+place:(\d+)", value("tag") or "")
            self.rules[value("name")] = dict(on=True, app=off[1], desk=value("workspace").removesuffix(" silent"), monitor=value("monitor"),
                                             float="float = true" in text, place=place and place[1], way=value("animation"),
                                             **{"class": value("match = { class")})
        text = whole
        if "error('typed')" in text and self.typed and f'"{self.typed}"' in text:
            return "typed"
        if "_G.BrosBack = nil" in text:
            for rule in self.rules.values():
                rule["on"] = False
        if "exec_cmd" in text:
            command = json.loads(f'"{re.findall(FIELD, text)[-1]}"')
            for program, (name, titles) in self.apps.items():
                if program in command:
                    threading.Thread(target=self.start, args=(name, titles, len(self.log)), daemon=True).start()
        return "ok"

    def dispatch(self, text):
        value = lambda key: (found := re.search(key + r" = " + FIELD, text)) and json.loads(f'"{found[1]}"')
        window = self.windows.get((value("window") or "").removeprefix("address:"))
        name, port = value("workspace"), value("monitor")
        if text.startswith("focus("):
            if window:
                self.active = window["address"]
            elif port:
                self.focused = port
            else:
                self.where.setdefault(name, self.focused)
                self.focused = self.where[name]
                self.view[self.focused] = name
                if self.windows.get(self.active, {}).get("desk") != name:
                    self.active = next((a for a, w in self.windows.items() if w["desk"] == name), "")
                self.event("workspace", name.removeprefix("name:"))
        elif text.startswith("workspace.move("):
            self.where[name] = port
        elif text.startswith("window.move(") and name:
            if window["address"] in self.trees.get(window["desk"], []):
                self.trees[window["desk"]].remove(window["address"])
                self.trees.setdefault(name, []).append(window["address"])
            window["desk"] = name
            self.where.setdefault(name, self.focused)
        elif text.startswith("window.float("):
            window["floating"] = '"set"' in text
        elif text.startswith("window.fullscreen("):
            window["fullscreen"] = 1 if "maximized" in text else 2
        elif text.startswith("window.resize("):
            window["size"] = [int(n) for n in re.findall(r"[xy] = (-?\d+)", text)]
        elif text.startswith("window.move("):
            window["at"] = [int(n) for n in re.findall(r"[xy] = (-?\d+)", text)]
        elif text.startswith("layout(\"closeplaces"):
            place = re.search(r"closeplaces (\d+)", text)[1]
            tree = splits.read(self.trees["=" + name].replace("_", "x"))
            tree = splits.rename(tree, {n: n for n in splits.windows(tree) if n != "x" + place})
            self.trees["=" + name] = splits.write(tree).replace("x", "_").replace("0_", "0x") if tree else ""
        elif text.startswith("layout("):
            tree = re.search(r"arrange ([^\"]+)", text)[1]
            if set(re.findall("0x[0-9a-f]+", tree)) != set(self.trees.get(name, [])):
                return "arrange needs every window of the workspace"
            self.trees["=" + name] = tree
        return "ok"
