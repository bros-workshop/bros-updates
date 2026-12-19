"""`bro welcome --text`: the same chapters as a plain walk-through in the terminal (no Quickshell, no pointer).
Every pick runs the same owner command as the window does, journaled the same way."""
from __future__ import annotations

from . import model, state
from .serve import Engine


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        return "q"


def main(st: dict) -> int:
    eng = Engine()
    eng.st = st
    data = eng.data
    ids = state.route_ids(st, data)
    i = ids.index(state.resume_at(st, data)) if state.resume_at(st, data) in ids else 0
    print("BrOS · Welcome (terminal). Enter = next, b = back, s = skip, u = put this chapter back, q = quit.\n")
    while 0 <= i < len(ids):
        cid = ids[i]
        eng.op_goto({"chapter": cid})
        ch = eng.op_chapter({"chapter": cid})["chapter"]
        if ch["hasMore"] and _ask(f"   {ch['title']} · More here? [y/N] ").lower() in ("y", "yes"):
            ch = eng.op_chapter({"chapter": cid, "more": True})["chapter"]
        print(f"\n── {ch['kicker'] + ' · ' if ch['kicker'] else ''}{ch['title']}")
        print(f"   {ch['sub']}")
        opts = [o for o in ch["options"] if o["available"] and o["type"] != "action" and o["choices"]]
        for o in opts:
            print(f"\n   {o['label']}" + (f"  ({o['help']})" if o['help'] else ""))
            for n, c in enumerate(o["choices"], 1):
                mark = "▶" if model._eq(c.get("value"), o["current"]) else " "
                star = " ★" if c.get("pick") else ""
                print(f"    {mark} {n}. {c.get('label')}{star}" + (f" — {c['help']}" if c.get("help") else ""))
            ans = _ask("   pick a number (Enter keeps it): ")
            if ans in ("q", "b", "s", "u"):
                break
            if ans.isdigit() and 1 <= int(ans) <= len(o["choices"]):
                v = o["choices"][int(ans) - 1]["value"]
                try:
                    eng._apply(cid, o["id"], v)
                    print("   ✓ done")
                except Exception as e:                      # noqa: BLE001
                    print(f"   ✗ {e}")
            ans = ""
        else:
            ans = _ask("\n   Enter = next chapter: ")
        if ans == "q":
            print("bro welcome picks up where you left off.")
            return 0
        if ans == "u":
            eng.do_undo_chapter({"chapter": cid})
            print("   put back.")
            continue
        if ans == "b":
            i -= 1
            continue
        if cid == "done" and st["route"] == "quick" and eng.op_state({})["remainingFull"]:
            if _ask("   Continue with the rest of Full? [y/N] ").lower() in ("y", "yes"):
                eng.op_local({"key": "route", "value": "full"})
                ids = state.route_ids(st, data)
                i = ids.index(state.next_stop(st, data))
                continue
        eng.op_mark({"chapter": cid, "status": "skipped" if ans == "s" else "done"})
        if cid == "done":
            break
        ids = state.route_ids(st, data)
        i = ids.index(state.next_stop(st, data))
    print("\nYou're set. welcome home, bro.")
    return 0
