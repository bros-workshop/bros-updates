"""Sentence coverage (HOUSE-STYLE 14: every setting and action reachable as a natural `bro` sentence).

What has to be sayable:
- every move: each documented, visible command whose executable exists (a parent is covered through its
  children);
- every setting: each key of LongBoard's deck schema, plus the component-owned keys and options the catalog
  declares with [[setting]] (what the components read beyond the schema);
- every value of a setting with a fixed list of values (schema enum, or the [[setting]]'s `values`).

A phrase covers a move when its `run` starts with the move's words; a setting when it runs
`deck set|unset KEY …` (or the setting's own `command`); a value when the phrase runs that value literally or
through a slot that can produce it. Exemptions are explicit and carry a reason (`no_sentence = "why"` on a
[[command]] or [[setting]]). `bro lingo check` prints what's missing as warnings; it never fails on them.
"""
import re

from . import grammar, values

DECK_ACTIONS = ("set", "unset")


def _run_words(ph) -> list[str]:
    # `deck set --all KEY` covers KEY like `deck set KEY` does (the scope flag is not a word of the move)
    return [word for word in ph.run.split() if word != "--all"]


def _primary(cat):
    """alias -> primary first word (`longboard` -> `deck`)."""
    out = {}
    for it in cat.of_kind("command"):
        if len(it["path"].split()) == 1:
            for a in it.get("aliases", []):
                out[a] = it["path"]
    return out


def _slot_values(name: str) -> set[str]:
    fn = grammar.SLOT_VALUES.get(name)
    try:
        return {v for v, _d in fn()} if fn else set()
    except Exception:  # noqa: BLE001 — a provider reading a missing file
        return set()


def _deck_targets(phs, alias):
    """[(key template, value word | None, phrase)] for phrases that run `deck set|unset KEY [VALUE]`."""
    out = []
    for ph in phs:
        w = _run_words(ph)
        if not w:
            continue
        first = alias.get(w[0], w[0])
        if first == "deck" and len(w) >= 3 and w[1] in DECK_ACTIONS:
            out.append((w[2], w[3] if len(w) > 3 and w[1] == "set" else None, ph))
    return out


def _cmd_match(run: list, cw: list) -> bool:
    """`send set auto.on_battery …` covers the setting whose command is `send set auto` (a dotted sub-key)."""
    if len(run) < len(cw) or run[:len(cw) - 1] != cw[:-1]:
        return False
    w = run[len(cw) - 1]
    return w == cw[-1] or w.startswith(cw[-1] + ".")


def _key_covered(key: str, template: str) -> bool:
    lit = template.split("{", 1)[0].rstrip(".")
    if "{" not in template:
        return template == key
    return lit == key or lit.startswith(key + ".") or key.startswith(lit + ".") if lit else False


def settings(cat) -> list[dict]:
    """Every setting that should be sayable: {key, values, summary, owner, command, no_sentence, waiting,
    in_schema}. `waiting = "why"`: the component reads it but no command or deck key sets it yet."""
    declared = {it["key"]: it for it in cat.of_kind("setting")}
    out, seen = [], set()

    def row(key, d, desc, in_schema):
        vals = [v for v, _x in values.provide(d["values"])] if d.get("values") else \
            [v for v, _x in values.schema_values(key)] if in_schema and values.schema_node(key).get("enum") else []
        return {"key": key, "values": vals, "summary": d.get("summary") or desc, "owner": d.get("comp", ""),
                "command": d.get("command"), "no_sentence": d.get("no_sentence"), "waiting": d.get("waiting"),
                "in_schema": in_schema, "src": d.get("src", "schema")}
    for key, desc in values.deck_keys():
        out.append(row(key, declared.get(key, {}), desc, True))
        seen.add(key)
    for key, d in declared.items():
        if key not in seen:
            out.append(row(key, d, "", False))
    return out


def _value_in(v: str, run_words: list[str]) -> bool:
    """A value appears in a run literally, as a flag (`--goofy`), inside JSON (`["fade"]`) or via a slot."""
    for w in run_words:
        if w in (v, "--" + v) or w in (f'["{v}"]', f'"{v}"'):
            return True
        m = re.search(r"\{(\w+)\}", w)
        if m and v in _slot_values(m.group(1)):
            return True
    return False


def report(cat) -> dict:
    phs = grammar.phrases(cat)
    alias = _primary(cat)
    from . import catalog
    # ---- moves
    runs = []
    for ph in phs:
        w = _run_words(ph)
        if w:
            runs.append(([alias.get(w[0], w[0])] + w[1:], ph))
    moves, missing_moves, exempt = [], [], []
    for it in cat.of_kind("command"):
        words = it["path"].split()
        if it.get("hidden") or it.get("planned") or not catalog.command_exists(words[0]):
            continue
        if any(cat.command(" ".join(words[:i])) and cat.command(" ".join(words[:i])).get("hidden")
               for i in range(1, len(words))):
            continue
        if it.get("no_sentence"):
            exempt.append(("bro " + it["path"], it["no_sentence"]))
            continue
        moves.append(it["path"])
        parent = cat.command(" ".join(words[:-1])) if len(words) > 1 else None
        is_default = parent is not None and parent.get("default") == words[-1]
        if not any(r[:len(words)] == words or (is_default and r == words[:-1]) for r, _ph in runs):
            missing_moves.append(it)
    # ---- settings and their values
    targets = _deck_targets(phs, alias)
    sets, missing_sets, missing_vals = [], [], []
    nvals = 0
    waiting = []
    for s in settings(cat):
        if s["no_sentence"]:
            exempt.append((s["key"], s["no_sentence"]))
            continue
        if s["waiting"] and not s["in_schema"]:
            waiting.append((s["key"], s["waiting"]))
            continue
        sets.append(s["key"])
        mine = [(tpl, val, ph) for tpl, val, ph in targets if _key_covered(s["key"], tpl)]
        if s.get("command"):
            cw = s["command"].split()
            mine += [(s["key"], None, ph) for r, ph in runs if _cmd_match(r, cw)]
        if not mine:
            missing_sets.append(s)
        for v in s["values"]:
            nvals += 1
            ok = any(val is not None and _value_in(v, [val]) for _tpl, val, _ph in mine)
            if not ok and s.get("command"):
                said = [_run_words(ph)[len(s["command"].split()):] for _t, _v, ph in mine]
                # `top left` says top_left.
                ok = any(_value_in(v, [*rest, "_".join(rest)]) for rest in said)
            if not ok:
                missing_vals.append((s["key"], v))
    return {"phrases": len(phs), "patterns": sum(len(p.patterns) for p in phs),
            "moves": len(moves), "missing_moves": missing_moves,
            "settings": len(sets), "missing_settings": missing_sets,
            "values": nvals, "missing_values": missing_vals, "exempt": exempt, "waiting": waiting}


def lines(rep: dict, full: bool = False) -> list[str]:
    mm, ms, mv = rep["missing_moves"], rep["missing_settings"], rep["missing_values"]
    out = [f"sentences: {rep['phrases']} phrases, {rep['patterns']} ways to say them · moves "
           f"{rep['moves'] - len(mm)}/{rep['moves']} · settings {rep['settings'] - len(ms)}/{rep['settings']} · "
           f"values {rep['values'] - len(mv)}/{rep['values']}"]
    for it in mm:
        out.append(f"  ! no sentence for the move `bro {it['path']}` — {it.get('summary', '')}")
    for s in ms:
        out.append(f"  ! no sentence for the setting {s['key']}" + (f" — {s['summary']}" if s["summary"] else ""))
    by = {}
    for k, v in mv:
        by.setdefault(k, []).append(v)
    for k, vs in by.items():
        if not any(s["key"] == k for s in ms):
            out.append(f"  ! no sentence for {k} = {', '.join(vs)}")
    if rep["waiting"]:
        out.append(f"  waiting for a command ({len(rep['waiting'])}): a sentence comes when something can set them")
        if full:
            out += [f"    - {k}: {why}" for k, why in rep["waiting"]]
        else:
            out.append("    " + ", ".join(k for k, _w in rep["waiting"]))
    if rep["exempt"]:
        if full:
            out.append(f"  exempt ({len(rep['exempt'])}), each with its reason:")
            out += [f"    - {w}: {why}" for w, why in rep["exempt"]]
        else:
            out.append(f"  {len(rep['exempt'])} exempt with a reason (bro lingo check --sentences lists them)")
    return out
