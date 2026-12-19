"""`bro welcome serve`: the engine behind the UI. Line-delimited JSON on stdin/stdout.

Request  {"id": 7, "op": "set", "chapter": "glass", "option": "opacity_active", "value": 0.75}
Reply    {"id": 7, "ok": true, ...}                      (in order of completion)
Event    {"event": "busy"|"idle"|"chapter"|"apps", ...}  (unsolicited)

Changes run one at a time on a worker thread (the owners' commands are not built for concurrency); a newer `set`
for the same option replaces a queued older one (quick clicks coalesce into the last), exactly like LongBoard's
picker. Reads (state, chapter) answer right away from the main thread."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

from . import apps, env, journal, model, owned, picks, runner, state

_out_lock = threading.Lock()


def emit(obj: dict) -> None:
    with _out_lock:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
        sys.stdout.flush()


class Engine:
    def __init__(self):
        self.data = model.chapters()
        self.st = state.load()
        self.j = journal.load()
        self.q: "queue.Queue[dict]" = queue.Queue()
        self.pending: dict = {}           # (chapter, option) -> newest request id
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    # ---------------------------------------------------------------- reads
    def op_state(self, req):
        st = self.st
        return {"state": {**{k: st.get(k) for k in ("route", "guide", "text_size", "motion", "chapter", "finished")},
                          "dont_show_again": not st.get("show_again")},
                "remainingFull": sum(state.status(st, cid, "full") not in ("done", "skipped")
                                     for cid in self.data["routes"]["full"][1:-1]),
                "nextStop": state.next_stop(st, self.data),
                "progress": state.progress(st, self.data), "palette": env.palette(), "rig": _rig_summary(),
                "send": env.send_level(), "bailed": env.bailed(), "moves": st.get("moves", {}),
                "changed": journal.changed_chapters(self.j), "resume": state.resume_at(st, self.data),
                "chapters": [{"id": c["id"], "kicker": c.get("kicker", ""), "title": c["title"]["bro" if st.get("guide") == "lilbro" else "plain"]}
                             for c in self.data["chapters"]]}

    def op_chapter(self, req):
        cid = req["chapter"]
        only = None
        quick = self.st["route"] == "quick" and cid in self.data["routes"]["quick"][1:-1]
        options = model.chapter(cid, self.data).get("options", [])
        if quick and not req.get("more"):
            only = state.quick_options(self.data, cid)
        elif self.st["route"] == "full" and self.st.get("follow_remaining"):
            covered = self.st.get("quick_covered", {}).get(cid, [])
            if covered:
                only = [o["id"] for o in options if o["id"] not in covered]
        ch = model.resolve_chapter(cid, self.st, self.data, only=only)
        ch["hasMore"] = quick and len(options) > len(state.quick_options(self.data, cid))
        if ch["hasMore"] and not req.get("more"):
            ch["sub"] = {
                "glass": "Pick a glass style and the amount of frost.",
                "cursor": "Pick a pointer size and look.",
                "lock": "Choose a scene and try it in a window. Nothing locks.",
            }.get(cid, ch["sub"])
        if cid == "hello":
            route = next(o for o in ch["options"] if o["id"] == "route")
            route["paths"] = {name: ids[1:-1] for name, ids in self.data["routes"].items()}
            route["counts"] = {
                name: sum(len(state.quick_options(self.data, cid)) if name == "quick"
                          else len(model.chapter(cid, self.data).get("options", [])) for cid in ids)
                for name, ids in route["paths"].items()
            }
            route["titles"] = {c["id"]: c["title"]["plain"] for c in self.data["chapters"]}
            # Reuse the optional walkthrough owner's actions without marking Done.
            ch["tours"] = [o["id"] for o in model.chapter("done", self.data)["options"]
                           if o.get("owner") == "walkthrough" and o["id"] in ("house", "tutorial")
                           and model.availability(o)[0]]
        ch["changed"] = cid in self.j["chapters"]
        return {"chapter": ch}

    def op_presented(self, req):
        # Drop In reads this instance only. A stale file from a previous
        # session cannot clear the ring, and no desktop waits on a write.
        sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")
        runtime = os.getenv("XDG_RUNTIME_DIR", "")
        if (os.getenv("WELCOME_FIRST_FRAME") == "1" and runtime.startswith("/")
                and sig and "/" not in sig and sig not in (".", "..")):
            try:
                (Path(runtime) / "hypr" / sig / "welcome.frame").touch(mode=0o600, exist_ok=False)
            except OSError:
                pass
        return {}

    def op_apps_catalog(self, req):
        return {"catalog": apps.catalog()}

    def op_apps_status(self, req):
        return {"status": apps.status()}

    SUMMARY = [("deck", "deck", "Deck", "palette"), ("wallpaper", "mode", "Wallpapers", "wallpaper"), ("glass", "preset", "Glass", "blur"),
               ("borders", "turn", "Border", "sparkle"), ("motion", "preset", "Motion", "animation"), ("effects", "open", "Opening", "sparkle"),
               ("effects", "close", "Closing", "fire"), ("cube", "wrap", "Cube wrap", "cube"), ("cursor", "size", "Cursor", "cursor"),
               ("bar", "profile", "Bar", "apps"), ("lock", "background", "Lock scene", "lock"), ("saver", "saver", "Saver", "moon"),
               ("plasma", "enabled", "Plasma", "water"), ("power", "level", "Power", "rocket")]

    def op_summary(self, req):
        out, cache = [], {}
        for cid, oid, lab, glyph in self.SUMMARY:
            try:
                ch = cache.get(cid) or model.resolve_chapter(cid, self.st, self.data,
                                                            only=[key for c, key, *_ in self.SUMMARY if c == cid])
            except KeyError:
                continue
            cache[cid] = ch
            o = next((x for x in ch["options"] if x["id"] == oid), None)
            if not o or not o["available"]:
                continue
            cur = o["current"]
            c = next((c for c in o["choices"] if model._eq(c.get("value"), cur)), None)
            if o["type"] == "toggle":
                txt = "on" if cur else "off"
            else:
                txt = (c or {}).get("label") or ("custom" if cur is None else str(cur))
            pick = o.get("pick") is not None and cur is not None and model._eq(cur, o["pick"])
            out.append({"chapter": cid, "option": oid, "label": lab, "value": txt, "pick": bool(pick), "glyph": glyph})
        return {"summary": out}

    def op_picks(self, req):
        return {"picks": picks.merged()}

    # ---------------------------------------------------------------- navigation (cheap, synchronous)
    def op_goto(self, req):
        cid = req["chapter"]
        model.chapter(cid, self.data)
        # leaving a chapter puts away what it opened (a lock screen preview, the moves' windows)
        stale = [r["scope"] for r in owned.load() if not str(r.get("scope", "")).startswith(
            ("chapter:" + cid, "moves:") if cid == "moves" else ("chapter:" + cid,))]
        if stale:
            threading.Thread(target=lambda: [owned.release(sc) for sc in sorted(set(stale))], daemon=True).start()
        self.st["chapter"] = cid
        state.mark(self.st, cid, "seen")
        state.save(self.st)
        return {"chapter": cid}

    def op_mark(self, req):
        cid = req["chapter"]
        if req["status"] in ("done", "skipped"):
            partial = self.st.setdefault("quick_covered", {})
            if self.st["route"] == "quick" and cid in self.data["routes"]["quick"][1:-1]:
                # A glance at More here doesn't count as finishing every extra tab.
                covered = set(state.quick_options(self.data, cid))
                covered.update(self.j["chapters"].get(cid, {}).get("quick_set", []))
                if any(o["id"] not in covered for o in model.chapter(cid, self.data)["options"]):
                    if cid in partial or self.st["chapters"].get(cid) not in ("done", "skipped"):
                        partial[cid] = sorted(covered)
                else:
                    partial.pop(cid, None)
            elif self.st["route"] == "full":
                partial.pop(cid, None)
        state.mark(self.st, cid, req["status"])
        if req["chapter"] == "done" and req["status"] == "done":
            self.st["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        state.save(self.st)
        return {"progress": state.progress(self.st, self.data)}

    def op_local(self, req):
        """Welcome-local settings (route, guide, text size, motion, opt-in rows' own memory)."""
        k, v = req["key"], req["value"]
        if k in state.PREFERENCES:
            state.set_preferences({k: v})
            if self.st[k] == v:
                return {"state": {k: v}}
            if k == "route":
                self.st["follow_remaining"] = self.st["chapter"] != "hello"
            self.st[k] = v
        elif k == "dont_show_again":                      # the box on the hello / pause / closing card
            self.st["show_again"] = not bool(v)
        else:
            self.st.setdefault("local", {})[k] = v
        state.save(self.st)
        return {"state": {k: v}}

    def op_move(self, req):
        self.st.setdefault("moves", {})[req["step"]] = req.get("status", "done")
        state.save(self.st)
        return {"moves": self.st["moves"]}

    def op_lesson(self, req):
        """The move the tutorial is on (the bail hook reads it: the panic-key lesson survives Bail)."""
        f = env.wstate() / "lesson"
        if req.get("step"):
            f.write_text(req["step"] + "\n")
        else:
            f.unlink(missing_ok=True)
        return {"launcher": runner.launcher_key()} if req.get("step") == "launcher" else {}

    def op_preview(self, req):
        """Slider drag: session-only live look, no journal, no owner command."""
        lua = model.preview_lua(req["chapter"], req["option"], req["value"], self.data)
        if not lua:
            return {"previewed": False}
        r = runner.hypr_eval(lua)
        return {"previewed": r.ok}

    # ---------------------------------------------------------------- changes (worker thread)
    def submit(self, req):
        key = (req.get("op"), req.get("chapter"), req.get("option"))
        with self.lock:
            self.pending[key] = req["id"]
        self.q.put(req)
        return None                              # answered by the worker

    def _work(self):
        while True:
            req = self.q.get()
            key = (req.get("op"), req.get("chapter"), req.get("option"))
            with self.lock:
                newest = self.pending.get(key)
            if req["op"] == "set" and newest != req["id"]:
                emit({"id": req["id"], "ok": True, "superseded": True})
                continue
            emit({"event": "busy", "what": req["op"], "chapter": req.get("chapter"), "option": req.get("option")})
            try:
                res = getattr(self, "do_" + req["op"])(req)
                res = {"id": req["id"], "ok": True, **(res or {})}
            except Exception as e:                      # noqa: BLE001 - reported to the UI, never fatal
                res = {"id": req["id"], "ok": False, "error": str(e)}
            emit(res)
            emit({"event": "idle"})

    def _apply(self, cid, oid, value):
        kind, cmds, extra = model.set_commands(cid, oid, value, self.data)
        if kind == "local":
            self.op_local({"key": extra["local"], "value": value})
            return {"applied": True}
        if not cmds:
            return {"applied": True}
        jkind = "ride" if kind == "deck-name" else kind
        getter = None
        if jkind == "value":
            m = model.merged(next(o for o in model.chapter(cid, self.data)["options"] if o["id"] == oid))
            getter = (lambda m=m: model.current_value(cid, m, self.st))
        journal.before_change(self.j, cid, jkind, oid, getter)
        if jkind == "ride":
            journal.before_change(self.j, cid, "deck")
        failed = None
        for c in cmds:
            r = runner.run(c)
            if not r.ok:
                failed = r.line()
                break
        journal.after_change(self.j, cid, jkind, oid, setter=extra.get("setter"), value=value)
        if jkind == "ride":
            journal.after_change(self.j, cid, "deck")
        if not failed and self.st["route"] == "quick" and cid in self.j["chapters"]:
            changed = self.j["chapters"][cid].setdefault("quick_set", [])
            if oid not in changed:
                changed.append(oid)
        journal.save(self.j)
        if failed:
            raise RuntimeError(failed)
        return {"applied": True}

    def do_set(self, req):
        return self._apply(req["chapter"], req["option"], req["value"])

    def do_try(self, req):
        cmd = model.try_command(req["chapter"], req["option"], req["value"], self.data)
        if not cmd:
            return {"tried": False}
        if cmd[:3] == ["bro", "wallpaper", "try"]:
            journal.before_change(self.j, req["chapter"], "deck")
            r = runner.run(cmd)
            journal.after_change(self.j, req["chapter"], "deck")
            journal.save(self.j)
            if not r.ok:
                raise RuntimeError(r.line())
            return {"tried": True}
        m = model.merged(next(o for o in model.chapter(req["chapter"], self.data)["options"] if o["id"] == req["option"]))
        if m.get("try_kind") == "sound":                   # an audition: no window, nothing to dock for or put away
            pid = runner.spawn(cmd)
            return {"tried": pid > 0, "pid": pid}
        pid = owned.spawn_demo(cmd, "chapter:" + req["chapter"], on_exit=_demo_closed)
        if pid > 0:
            emit({"event": "demo", "chapter": req["chapter"], "open": True, "pid": pid})
        return {"tried": pid > 0, "pid": pid}

    def do_keep(self, req):
        """wallpaper: keep what you're trying (try -> keep)."""
        ch = model.chapter(req["chapter"], self.data)
        opt = next(o for o in ch["options"] if o["id"] == req["option"])
        journal.before_change(self.j, req["chapter"], "deck")
        r = runner.run(opt.get("keep") or ["bro", "wallpaper", "keep"])
        journal.after_change(self.j, req["chapter"], "deck")
        journal.save(self.j)
        if not r.ok:
            raise RuntimeError(r.line())
        return {"kept": True}

    def do_action(self, req):
        ch = model.chapter(req["chapter"], self.data)
        opt = next(o for o in ch["options"] if o["id"] == req["option"])
        if req.get("then") and opt.get("then"):
            opt = opt["then"]
        if opt.get("run_seq"):
            for i, c in enumerate(opt["run_seq"]):
                runner.run(c, timeout=20)
                if i < len(opt["run_seq"]) - 1:
                    time.sleep(float(opt.get("gap", 2)))
            return {"done": True}
        cmd = [str(a).replace("{deck}", journal.current_deck() or "golden-era") for a in opt["run"]]
        if opt.get("demo"):
            pid = owned.spawn_demo(cmd, "chapter:" + req["chapter"], on_exit=_demo_closed)
            if pid > 0:
                emit({"event": "demo", "chapter": req["chapter"], "open": True, "pid": pid})
            return {"pid": pid}
        if opt.get("detach"):
            return {"pid": runner.spawn(cmd)}
        r = runner.run(cmd, timeout=600)
        if not r.ok:
            raise RuntimeError(r.line())
        return {"out": r.out[-2000:]}

    def do_undo_chapter(self, req):
        res = journal.undo_chapter(self.j, req["chapter"])
        journal.save(self.j)
        bad = [f"{' '.join(c)}: {e}" for c, rc, e in res if rc != 0]
        return {"undone": len(res), "problems": bad}

    def do_undo_all(self, req):
        res = journal.undo_all(self.j)
        journal.save(self.j)
        bad = [f"{' '.join(c)}: {e}" for c, rc, e in res if rc != 0]
        return {"undone": len(res), "problems": bad}

    def do_picks_apply(self, req):
        """Use BrOS picks: every BrOS pick through its own option (journaled per chapter)."""
        pk = picks.load()
        done, problems = [], []
        order = [c["id"] for c in self.data["chapters"]]
        items = sorted((pk.get("picks") or {}).items(), key=lambda kv: order.index(kv[0].split(".")[0]) if kv[0].split(".")[0] in order else 99)
        for key, p in items:
            cid, oid = key.split(".", 1)
            if cid in ("hello", "apps"):
                continue
            try:
                ch = model.chapter(cid, self.data)
                opt = next(o for o in ch["options"] if o["id"] == oid)
            except (KeyError, StopIteration):
                continue
            m = model.merged(opt)
            ok, _why = model.availability(m)
            if not ok or m.get("type") == "action" or m.get("opt_in") or "local" in m:
                continue
            if m.get("set_many") and oid in ("opacity_active", "opacity_inactive"):
                continue
            cur = model.current_value(cid, m, self.st) if not m.get("choices_from") else None
            if cur is not None and model._eq(cur, p.get("value")):
                continue
            try:
                if m.get("choices_from"):
                    self.do_try({"chapter": cid, "option": oid, "value": p["value"]})
                    self.do_keep({"chapter": cid, "option": oid})
                else:
                    self._apply(cid, oid, p["value"])
                done.append(key)
            except Exception as e:                      # noqa: BLE001
                problems.append(f"{key}: {e}")
        return {"applied": done, "problems": problems}

    def do_apps_queue(self, req):
        return {"status": apps.queue(req["items"])}

    def do_steam_sign_in(self, req):
        """Steam's own window takes the username and password (and Steam Guard); Welcome only brings it forward."""
        return apps.sign_in()

    def do_apps_cancel(self, req):
        return {"status": apps.cancel(req["item"])}


    # ---------------------------------------------------------------- what Welcome opened (owned.py), off the main thread
    def tidy_own(self, req):
        kind, scope = req.get("kind", "window"), req["scope"]
        if kind == "window":
            rec = owned.own_window(req["address"], scope)
            return {"owned": bool(rec), "rect": (rec or {}).get("rect")}
        if kind == "shelf":
            owned.own_shelf(scope)
            return {"owned": True}
        if kind == "workspace":
            return {"owned": bool(owned.own_workspace(req.get("workspace"), scope))}
        raise ValueError(f"unknown kind {kind}")

    def tidy_release(self, req):
        done = owned.release(req.get("scope", ""))
        return {"released": [{"kind": r["kind"], "result": r["result"]} for r in done]}

    def tidy_forget(self, req):
        owned.forget(req.get("kind", "window"), **({"address": owned.norm_addr(req["address"])} if req.get("address") else {}))
        return {}

    def tidy_window(self, req):
        c = owned.window(req["address"])
        return {"rect": owned.rect(c) if c else None}


def _demo_closed(pid: int, scope: str) -> None:
    emit({"event": "demo", "chapter": scope.split(":", 1)[-1], "open": False, "pid": pid})


TIDY = {"own", "release", "forget", "window"}
SYNC = {"presented", "lesson", "summary", "state", "chapter", "apps_catalog", "apps_status", "picks", "goto", "mark", "local", "move", "preview", "ping"}


def _rig_summary() -> dict:
    r = env.rig()
    caps = r.get("caps") or {}
    now = r.get("now") or {}
    return {"tier": r.get("tier") or "solid", "why": r.get("tier_why") or "", "touchpad": bool(caps.get("gestures", True)),
            "battery": bool(caps.get("battery", False)), "monitors": now.get("monitors") or 1,
            "chassis": (r.get("machine") or {}).get("chassis") or "", "displaylink": bool(caps.get("displaylink"))}


def _tidy(eng, req):
    try:
        res = getattr(eng, "tidy_" + req["op"])(req)
        emit({"id": req.get("id"), "ok": True, **(res or {})})
    except Exception as e:                               # noqa: BLE001
        emit({"id": req.get("id"), "ok": False, "error": str(e)})


def _bye(*_a):
    owned.release("")
    raise SystemExit(0)


def main() -> int:
    import signal
    if owned.load():
        owned.release("")                                # a previous run that died without its janitor
    keep = owned.start_janitor()                         # noqa: F841 - its write end stays open until we exit
    signal.signal(signal.SIGTERM, _bye)
    eng = Engine()
    emit({"event": "ready", "pid": __import__("os").getpid()})
    try:
        _loop(eng)
    finally:
        owned.release("")
    return 0


def _loop(eng) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            emit({"ok": False, "error": "bad json"})
            continue
        op = req.get("op", "")
        if op == "quit":
            emit({"id": req.get("id"), "ok": True})
            break
        if op == "ping":
            emit({"id": req.get("id"), "ok": True, "pong": True})
            continue
        if op in TIDY:
            threading.Thread(target=_tidy, args=(eng, req), daemon=True).start()
            continue
        if op in SYNC:
            try:
                res = getattr(eng, "op_" + op)(req)
                emit({"id": req.get("id"), "ok": True, **res})
            except Exception as e:                       # noqa: BLE001
                emit({"id": req.get("id"), "ok": False, "error": str(e)})
            continue
        if hasattr(eng, "do_" + op):
            eng.submit(req)
            continue
        emit({"id": req.get("id"), "ok": False, "error": f"unknown op {op}"})
